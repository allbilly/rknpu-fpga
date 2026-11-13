"""Gate: the RKOP page transport must match the RTL, and the driver must run
end-to-end THROUGH it.

Why this gate exists
  `tools/host/rkop_dispatch.py` (the descriptor client) and
  `tools/host/rkop_transport.py` (the frame layer) together are the only host
  path to the unified image's op-dispatch page. `tools/host/transport.py` -- the
  audited EW transport -- verifies `RKEW_ID` and a fixed `READ_REGISTERS`
  frozenset, so it CANNOT reach RKOP. The unified path therefore needs its own
  ABI description, and that description must be pinned to the RTL it drives.

What it asserts
  1. FRAME FORMAT: bit positions of payload/address/strobes/opcode/sequence/magic
     equal `tools/host/transport.py:_command`, so both paths build the same
     frame the reviewed bridge expects.
  2. PAGE ABI: base, identity, ABI version, and the readable/writable offset sets
     equal `rtl/rk_op_dispatch.sv`. A drifted map is the silent-wrongness class.
  3. IDENTITY GATE: no write is transmitted before the identity registers have
     been read and matched, and a mismatched identity poisons the transport.
  4. STATUS HANDLING: a nonzero device status is an error carrying its code; a
     bad magic/reserved/sequence is an error; none is ever retried silently.
  5. THROUGH-THE-STACK: the descriptor driver, wired to `PageAccess` over a
     fake scan, submits and completes -- proving the two halves compose.
"""
from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from tools.host import rkop_dispatch as driver      # noqa: E402
from tools.host import rkop_transport as page       # noqa: E402
from tools.host import transport as ewt             # noqa: E402

RTL = ROOT / 'rtl/rk_op_dispatch.sv'


def rtl_code() -> str:
    text = RTL.read_text()
    text = re.sub(r'//[^\n]*', '', text)
    return re.sub(r'/\*.*?\*/', '', text, flags=re.S)


class FakeScan:
    """A mailbox that answers RKOP register frames from a register file.

    It validates that every REQUEST it receives is a well-formed frame, so a
    malformed transport is caught rather than mirrored back.
    """

    def __init__(self, ident=page.RKOP_ID, abi=page.RKOP_ABI):
        self.regs = dict.fromkeys(range(0, 0x34), 0)
        self.regs[0x00] = ident
        self.regs[0x04] = abi
        self.frames = []          # (opcode, address, payload)
        self.busy = False
        self.done = False
        self.error = 0
        self.have = {'op': False, 'addr': False, 'amount': False}
        self.complete_after = 3
        self.ticks = 0
        self.pending = None
        self.fail_with = None
        self.status_override = None

    # -- frame plumbing ----------------------------------------------------
    def __call__(self, frame: int) -> int:
        opcode = (frame >> 548) & 0xFF
        address = (frame >> 512) & 0xFFFFFFFF
        payload = frame & ((1 << 512) - 1)
        sequence = (frame >> 556) & 0xFFFF
        assert (frame >> 572) & 0xFFFFFFFF == page.MAGIC, 'bad magic'
        assert frame >> 640 == 0, 'frame too wide'
        assert sequence, 'zero sequence'
        assert address & 3 == 0, 'unaligned address'
        self.frames.append((opcode, address, payload))
        offset = address - page.RKOP_BASE
        if offset < 0 or offset >= 0x40:
            return self._response(sequence, 0x04, 0)
        self.tick()
        if opcode == page.OP_READ32:
            if offset == 0x08:
                status = self.status_override if self.status_override is not None \
                    else self._status_word()
                return self._response(sequence, 0, status)
            return self._response(sequence, 0, self.regs.get(offset, 0))
        if opcode == page.OP_WRITE32:
            if offset in (0x00, 0x04, 0x08, 0x20, 0x24, 0x28, 0x2C, 0x30):
                return self._response(sequence, 0x02, 0)   # SLVERR: read-only
            self.write(offset, payload)
            return self._response(sequence, 0, 0)
        return self._response(sequence, 0x03, 0)

    def _response(self, sequence: int, status: int, payload: int) -> int:
        return (payload & ((1 << 512) - 1)) | (status << 512) | \
               (sequence << 520) | (page.MAGIC << 536)

    def _status_word(self) -> int:
        word = 0
        word |= int(self.have['amount']) << driver.ST_HAVE_AMOUNT
        word |= int(self.have['addr']) << driver.ST_HAVE_ADDR
        word |= int(self.have['op']) << driver.ST_HAVE_OP
        word |= int(self.busy) << driver.ST_BUSY
        word |= int(self.done) << driver.ST_DONE
        word |= int(bool(self.error)) << driver.ST_ERROR
        word |= (self.regs[0x28] & 0xFF) << 8
        return word

    def tick(self):
        self.ticks += 1
        if self.busy and self.pending is not None and self.ticks >= self.pending:
            self.busy = False
            self.done = True
            if self.fail_with is not None:
                self.error = 1
                self.regs[0x28] = self.fail_with
                self.regs[0x30] = self.fail_with
            else:
                self.regs[0x28] = 0
                self.regs[0x30] = 0
            self.regs[0x20] = self.regs[0x1C]
            self.regs[0x24] = 1
            self.regs[0x2C] = driver.OPS[self.regs[0x10]][1]

    def write(self, offset: int, value: int):
        if offset == 0x0C:
            if value == driver.CMD_SUBMIT:
                self._submit()
            elif value == driver.CMD_ACKNOWLEDGE:
                self._ack()
            else:
                raise page.TransportError(f'COMMAND {value} undocumented')
            return
        if self.busy:
            raise page.TransportError('write while busy')
        self.regs[offset] = value
        if offset == 0x10:
            self.have['op'] = True
        if offset == 0x14:
            self.have['addr'] = True
        if offset == 0x18:
            self.have['amount'] = True

    def _submit(self):
        if self.busy:
            self.error = 1
            self.regs[0x28] = 0x05
            return
        if not (self.have['op'] and self.have['amount']):
            self.error = 1
            self.regs[0x28] = 0x01
            return
        if self.regs[0x10] not in driver.OPS:
            self.error = 1
            self.regs[0x28] = 0x01
            return
        if self.regs[0x18] == 0:
            self.error = 1
            self.regs[0x28] = 0x02
            return
        if self.regs[0x14] & 3:
            self.error = 1
            self.regs[0x28] = 0x03
            return
        self.done = False
        self.error = 0
        self.busy = True
        self.pending = self.ticks + self.complete_after

    def _ack(self):
        if self.busy:
            raise page.TransportError('COMMAND=2 while busy')
        if not self.done:
            raise page.TransportError('nothing to acknowledge')
        self.done = False
        self.error = 0
        self.have = {'op': False, 'addr': False, 'amount': False}


class RkopTransportTests(unittest.TestCase):
    def test_frame_format_matches_the_audited_transport(self):
        """The unified path must build the SAME frame as transport.py:_command."""
        src = (ROOT / 'tools/host/transport.py').read_text()
        m = re.search(r"frame = data \| address << (\d+) \| (\d+) << (\d+) \| "
                      r"opcode << (\d+) \| sequence << (\d+) \| MAGIC << (\d+)", src)
        self.assertIsNotNone(m, 'cannot find the frame expression in transport.py')
        addr_shift, strobe, strobe_shift, op_shift, seq_shift, magic_shift = \
            (int(g) for g in m.groups())
        self.assertEqual(addr_shift, 512)
        self.assertEqual(strobe, 15)
        self.assertEqual(strobe_shift, 544)
        self.assertEqual(op_shift, 548)
        self.assertEqual(seq_shift, 556)
        self.assertEqual(magic_shift, 572)
        self.assertEqual(ewt.MAGIC, page.MAGIC,
                         'the two paths must share the mailbox magic')
        frame = page.build_frame(page.OP_WRITE32, page.RKOP_BASE + 0x10, 5, 7)
        self.assertEqual((frame >> 512) & 0xFFFFFFFF, page.RKOP_BASE + 0x10)
        self.assertEqual((frame >> 544) & 0xF, 0xF)
        self.assertEqual((frame >> 548) & 0xFF, page.OP_WRITE32)
        self.assertEqual((frame >> 556) & 0xFFFF, 7)
        self.assertEqual((frame >> 572) & 0xFFFFFFFF, page.MAGIC)

    def test_page_abi_matches_the_rtl(self):
        code = rtl_code()
        regs = {m.group(1): int(m.group(2).replace('_', ''), 16) for m in
                re.finditer(r"R_(\w+)\s*=\s*32'h([0-9a-fA-F_]+)", code)}
        readable = {regs[n] for n in ('DEVICE_ID', 'ABI', 'STATUS', 'OP',
                                      'CMD_ADDR', 'CMD_AMOUNT', 'TAG', 'RES_TAG',
                                      'RES_TASKS', 'RES_CODE', 'RES_ENGINE',
                                      'ENG_CODE')}
        writable = {regs[n] for n in ('COMMAND', 'OP', 'CMD_ADDR', 'CMD_AMOUNT',
                                      'TAG')}
        self.assertEqual(readable, set(page.RKOP_READ_REGISTERS))
        self.assertEqual(writable, set(page.RKOP_WRITE_REGISTERS))
        ident = re.search(r"DEVICE_ID = 32'h([0-9a-fA-F_]+)", code)
        self.assertEqual(int(ident.group(1).replace('_', ''), 16), page.RKOP_ID)
        abi = re.search(r"ABI_VERSION = 32'h([0-9a-fA-F_]+)", code)
        self.assertEqual(int(abi.group(1).replace('_', ''), 16), page.RKOP_ABI)

    def test_transport_does_not_reuse_the_ew_identity(self):
        """Guard against silently driving RKOP through the RKEW-checked path."""
        src = (ROOT / 'tools/host/rkop_transport.py').read_text()
        code = re.sub(r'""".*?"""', '', src, flags=re.S)
        code = re.sub(r'//[^\n]*', '', code)
        self.assertNotIn('RKEW_ID', code,
                         'the unified transport must not import the EW identity '
                         'check; that path verifies 0x524B4557 and would refuse '
                         'RKOP')
        self.assertNotIn('from tools.host.transport import',
                         src,
                         'the unified transport must stay independent of the '
                         'audited EW transport so neither can mutate the other')
        self.assertIn('0x524B4F50', src)

    def test_identity_gate_precedes_writes(self):
        scan = FakeScan(ident=0x524B4356)      # a conv page, not RKOP
        access = page.PageAccess(scan)
        with self.assertRaises(page.TransportError):
            access.verify_identity()
        self.assertEqual([f for f in scan.frames if f[0] == page.OP_WRITE32], [],
                         'a write reached the device before the identity gate')
        self.assertTrue(scan_poisoned(access), 'transport must latch failure')

    def test_write_before_identity_is_refused_locally(self):
        scan = FakeScan()
        access = page.PageAccess(scan)
        with self.assertRaises(page.TransportError):
            access.write(0x10, 3)
        self.assertEqual(scan.frames, [],
                         'no frame may be transmitted before identity')

    def test_bad_response_shapes_are_rejected(self):
        bad_magic = (0x1 << 512) | (7 << 520) | (0xDEAD << 536)
        with self.assertRaises(page.TransportError):
            page.parse_response(bad_magic)
        with self.assertRaises(page.TransportError):
            page.parse_response(page.MAGIC << 536)          # zero sequence
        with self.assertRaises(page.TransportError):
            page.parse_response((1 << 568) | (page.MAGIC << 536) | (5 << 520))

    def test_device_status_is_an_error_with_its_code(self):
        """A nonzero device status must raise, and must not be silently accepted.

        This is the assertion that the negative control caught missing: a
        mutated transport that ignores `status` would return the payload and
        look like a successful read.
        """
        raised = []

        def scan_with_error(frame):
            seq = (frame >> 556) & 0xFFFF
            return (0x1 << 512) | (seq << 520) | (page.MAGIC << 536)

        access = page.PageAccess(scan_with_error)
        # Force the identity gate open so the error path itself is what raises.
        access._verified = True
        with self.assertRaises(page.TransportError):
            access._exchange(page.OP_READ32, 0x08)
        raised.append(True)
        self.assertTrue(getattr(access, '_failed', False),
                        'a device error must poison the transport, not be retried')

        # An error response carrying a payload is also a contract violation.
        def scan_error_with_payload(frame):
            seq = (frame >> 556) & 0xFFFF
            return (0x02 << 512) | (0xDEAD << 0) | (seq << 520) | (page.MAGIC << 536)

        access2 = page.PageAccess(scan_error_with_payload)
        access2._verified = True
        with self.assertRaises(page.TransportError):
            access2._exchange(page.OP_READ32, 0x08)

    def test_driver_composes_through_the_page_transport(self):
        scan = FakeScan()
        access = page.PageAccess(scan)
        client = driver.RkopClient(lambda o: access.read(o),
                                   lambda o, v: access.write(o, v),
                                   sleep=lambda s: None, clock=lambda: 0.0,
                                   timeout=10.0)
        result = client.submit(driver.Descriptor(op=2, cmd_addr=0x1000,
                                                 cmd_amount=45, tag=0x33))
        self.assertTrue(result.ok, result)
        self.assertEqual(result.result_engine, 1)
        self.assertEqual(result.result_tag, 0x33)
        # The frames on the wire must be exactly the documented sequence.
        writes = [(a - page.RKOP_BASE, p) for op, a, p in scan.frames
                  if op == page.OP_WRITE32]
        self.assertEqual([w[0] for w in writes],
                         [driver.R_OP, driver.R_CMD_ADDR, driver.R_CMD_AMOUNT,
                          driver.R_TAG, driver.R_COMMAND])
        self.assertEqual(writes[-1][1], driver.CMD_SUBMIT)

    def test_check_mode_agrees_with_the_rtl(self):
        self.assertEqual(page.check(page.DEFAULT_IMAGE_SHA), 0)
        self.assertEqual(
            page.check('0' * 64), 2,
            'a bitstream hash the tool was not reviewed for must be refused')


def scan_poisoned(access) -> bool:
    return bool(getattr(access, '_failed', False))


if __name__ == '__main__':
    unittest.main()
