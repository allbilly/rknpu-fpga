"""Gate: the RKOP host driver must match the RTL it drives, and must be executed
end-to-end against a faithful model of that RTL.

Why this gate exists
  `tools/host/rkop_dispatch.py` is the only host-side code that can write the
  unified image's op-dispatch page. A driver that drifts from the register map,
  or that trusts the device status word without the engine having run, would
  reproduce exactly the defect class this project keeps finding: a plausible
  success over nothing.

What it asserts
  1. REGISTER MAP: every offset, DEVICE_ID and ABI the driver hardcodes equals
     `rtl/rk_op_dispatch.sv` -- read from the RTL, not from the driver's comment.
  2. OP -> SLOT: the driver's expectation equals `slot_for_op()` in the RTL, so a
     RESULT_ENGINE mismatch is detectable by the caller.
  3. STATUS BITS: the driver's bit positions equal the RTL's `status_word`.
  4. LOCAL REFUSALS: unknown OP, zero amount, misaligned address are refused
     BEFORE any write, and the RTL has a documented code for each.
  5. EXECUTION: the driver code runs end-to-end against `FakeRkop`, a model whose
     behaviour is copied field-for-field from the RTL (status bits, sticky
     done/error, result registers, code meanings). This catches driver bugs
     (polling, tag echo, slot check, ordering) without needing a simulator.
  6. FAIL-CLOSED: a device refusal is reported as a failure, never as success.
  7. WRITE-ORDER: the four descriptor fields are written in the documented order
     OP, CMD_ADDR, CMD_AMOUNT, TAG and then COMMAND=1 -- and NOTHING else is
     written before the identity gate passes.
"""
from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from tools.host import rkop_dispatch as driver  # noqa: E402

RTL = ROOT / 'rtl/rk_op_dispatch.sv'


def rtl_code() -> str:
    """RTL with comments stripped -- prose in this file quotes old names."""
    text = RTL.read_text()
    text = re.sub(r'//[^\n]*', '', text)
    return re.sub(r'/\*.*?\*/', '', text, flags=re.S)


class FakeRkop:
    """Behavioural model of the RKOP page, transcribed from rk_op_dispatch.sv.

    Fields and semantics that matter to a host driver:
      * STATUS bits 1..3 = have_amount/have_addr/have_op, 4 = busy, 5 = done
        (sticky until COMMAND=2), 6 = error (sticky)  (sv:213-216)
      * SUBMIT validates fail-closed with codes 1..5 (sv:277-293)
      * completion sets done and copies tag/tasks/engine (sv:397-425)
      * COMMAND=2 clears the sticky result and the descriptor (sv:306-317)
      * writes to read-only registers return SLVERR (sv:344-348)
    """

    def __init__(self, *, complete_after=3, fail_with=None):
        self.regs = dict.fromkeys(range(0x00, 0x34), 0)
        self.regs[driver.R_DEVICE_ID] = driver.DEVICE_ID
        self.regs[driver.R_ABI] = driver.ABI_VERSION
        self.busy = False
        self.done = False
        self.error = 0
        self.have = {'op': False, 'addr': False, 'amount': False}
        self.pending = None
        self.ticks = 0
        self.complete_after = complete_after
        self.fail_with = fail_with
        self.writes = []          # (offset, value) in order
        self.reads = []

    # -- helpers -----------------------------------------------------------
    def status_word(self) -> int:
        word = 0
        word |= int(self.have['amount']) << driver.ST_HAVE_AMOUNT
        word |= int(self.have['addr']) << driver.ST_HAVE_ADDR
        word |= int(self.have['op']) << driver.ST_HAVE_OP
        word |= int(self.busy) << driver.ST_BUSY
        word |= int(self.done) << driver.ST_DONE
        word |= int(bool(self.error)) << driver.ST_ERROR
        word |= (self.regs[driver.R_RES_CODE] & 0xFF) << 8
        return word

    # -- the two callbacks the driver takes --------------------------------
    def read32(self, offset: int) -> int:
        self.reads.append(offset)
        self.tick()
        if offset == driver.R_STATUS:
            return self.status_word()
        return self.regs.get(offset, 0)

    def write32(self, offset: int, value: int) -> None:
        self.writes.append((offset, value))
        self.tick()
        if offset in (driver.R_DEVICE_ID, driver.R_ABI, driver.R_STATUS,
                      driver.R_RES_TAG, driver.R_RES_TASKS, driver.R_RES_CODE,
                      driver.R_RES_ENGINE, driver.R_ENG_CODE):
            raise driver.ProtocolError(f'write to read-only 0x{offset:02x}')
        if offset == driver.R_COMMAND:
            if value == driver.CMD_SUBMIT:
                self._submit()
            elif value == driver.CMD_ACKNOWLEDGE:
                self._ack()
            else:
                raise driver.ProtocolError(f'COMMAND {value} is not documented')
            return
        if self.busy:
            raise driver.ProtocolError('write while busy')
        self.regs[offset] = value
        if offset == driver.R_OP:
            self.have['op'] = True
        if offset == driver.R_CMD_ADDR:
            self.have['addr'] = True
        if offset == driver.R_CMD_AMOUNT:
            self.have['amount'] = True

    # -- internal FSM ------------------------------------------------------
    def tick(self):
        self.ticks += 1
        if self.busy:
            if self.pending is not None and self.ticks >= self.pending:
                self.busy = False
                self.done = True
                if self.fail_with is not None:
                    self.error = 1
                    self.regs[driver.R_RES_CODE] = self.fail_with
                    self.regs[driver.R_ENG_CODE] = self.fail_with
                else:
                    self.regs[driver.R_RES_CODE] = 0
                    self.regs[driver.R_ENG_CODE] = 0
                self.regs[driver.R_RES_TAG] = self.regs[driver.R_TAG]
                self.regs[driver.R_RES_TASKS] = 1
                self.regs[driver.R_RES_ENGINE] = driver.OPS[self.regs[driver.R_OP]][1]

    def _submit(self) -> None:
        if self.busy:
            self.error = 1
            self.regs[driver.R_RES_CODE] = 0x05
            return
        if not (self.have['op'] and self.have['amount']):
            self.error = 1
            self.regs[driver.R_RES_CODE] = 0x01
            return
        if self.regs[driver.R_OP] not in driver.OPS:
            self.error = 1
            self.regs[driver.R_RES_CODE] = 0x01
            return
        if self.regs[driver.R_CMD_AMOUNT] == 0:
            self.error = 1
            self.regs[driver.R_RES_CODE] = 0x02
            return
        if self.regs[driver.R_CMD_ADDR] & 3:
            self.error = 1
            self.regs[driver.R_RES_CODE] = 0x03
            return
        self.done = False
        self.error = 0
        self.busy = True
        self.pending = self.ticks + self.complete_after

    def _ack(self) -> None:
        if self.busy:
            raise driver.ProtocolError('COMMAND=2 while busy')
        if not self.done:
            raise driver.ProtocolError('nothing to acknowledge')
        self.done = False
        self.error = 0
        self.regs[driver.R_RES_CODE] = 0
        self.have = {'op': False, 'addr': False, 'amount': False}


class RkopContractTests(unittest.TestCase):
    def test_register_map_matches_rtl(self):
        code = rtl_code()
        regs = {m.group(1): int(m.group(2), 16) for m in
                re.finditer(r"R_(\w+)\s*=\s*32'h([0-9a-fA-F]+)", code)}
        for name in ('DEVICE_ID', 'ABI', 'STATUS', 'COMMAND', 'OP', 'CMD_ADDR',
                     'CMD_AMOUNT', 'TAG', 'RES_TAG', 'RES_TASKS', 'RES_CODE',
                     'RES_ENGINE', 'ENG_CODE'):
            self.assertIn(name, regs, f'RTL has no R_{name}')
            self.assertEqual(regs[name], getattr(driver, f'R_{name}'),
                             f'R_{name}: driver 0x{getattr(driver, f"R_{name}"):02x}'
                             f' vs RTL 0x{regs[name]:02x}')

    def test_identity_and_abi_match_rtl(self):
        code = rtl_code()
        ident = re.search(r"DEVICE_ID = 32'h([0-9a-fA-F]+)", code)
        self.assertIsNotNone(ident)
        self.assertEqual(int(ident.group(1), 16), driver.DEVICE_ID,
                         'the driver must verify exactly the identity this RTL '
                         'reports, or it cannot tell RKOP from another page')
        abi = re.search(r"ABI_VERSION = 32'h([0-9a-fA-F_]+)", code)
        self.assertIsNotNone(abi)
        self.assertEqual(int(abi.group(1).replace('_', ''), 16), driver.ABI_VERSION)

    def test_op_to_slot_matches_slot_for_op(self):
        code = rtl_code()
        consts = {m.group(1): int(m.group(2), 16) for m in
                  re.finditer(r"(OP_[A-Z0-9_]+)\s*=\s*8'd(\d+)", code)}
        mapping = {}
        for m in re.finditer(r"(OP_[A-Z0-9_]+):\s*slot_for_op = (\d+);", code):
            mapping[consts[m.group(1)]] = int(m.group(2))
        for op, (name, expected_slot) in driver.OPS.items():
            self.assertIn(op, mapping,
                          f'driver claims OP {op} ({name}) is routable but '
                          'slot_for_op has no case for it')
            self.assertEqual(mapping[op], expected_slot,
                             f'OP {op} ({name}): driver expects slot '
                             f'{expected_slot}, RTL routes to {mapping[op]}')

    def test_status_bits_match_status_word(self):
        code = rtl_code()
        m = re.search(r'wire \[31:0\] status_word = \{(.*?)\};', code, re.S)
        self.assertIsNotNone(m, 'cannot find status_word')
        # Concatenation is MSB-first: walk the fields right-to-left.
        fields = [f.strip() for f in m.group(1).split(',')]
        bit = 0
        pos = {}
        for field in reversed(fields):
            lit = re.fullmatch(r"(\d+)'b([01]+)", field)
            if lit:
                bit += int(lit.group(1))
                continue
            pos[field] = bit
            bit += 1
        for field, expected in (('have_amount_q', driver.ST_HAVE_AMOUNT),
                                ('have_addr_q', driver.ST_HAVE_ADDR),
                                ('have_op_q', driver.ST_HAVE_OP),
                                ('busy_q', driver.ST_BUSY),
                                ('done_q', driver.ST_DONE)):
            self.assertIn(field, pos,
                          f'status_word no longer exposes {field}; the driver '
                          'bit positions are stale')
            self.assertEqual(pos[field], expected,
                             f'{field} sits at bit {pos[field]}, driver assumes '
                             f'{expected}')

    # ---- the driver code, executed ---------------------------------------

    def test_end_to_end_completes(self):
        fake = FakeRkop(complete_after=3)
        client = driver.RkopClient(fake.read32, fake.write32,
                                   sleep=lambda s: None, clock=lambda: 0.0,
                                   timeout=10.0)
        desc = driver.Descriptor(op=2, cmd_addr=0x1000, cmd_amount=45, tag=0xA1)
        result = client.submit(desc)
        self.assertTrue(result.ok, result)
        self.assertEqual(result.result_code, 0)
        self.assertEqual(result.result_engine, 1, 'OP 2 (GEMM) must land on slot 1')
        self.assertEqual(result.result_tag, 0xA1, 'RESULT_TAG must echo the TAG')
        self.assertEqual(result.result_tasks, 1)

    def test_write_order_is_documented_and_minimal(self):
        fake = FakeRkop(complete_after=2)
        client = driver.RkopClient(fake.read32, fake.write32,
                                   sleep=lambda s: None, clock=lambda: 0.0,
                                   timeout=10.0)
        client.submit(driver.Descriptor(op=3, cmd_addr=0x2000, cmd_amount=22, tag=7))
        offsets = [o for o, _ in fake.writes]
        for ro in (driver.R_DEVICE_ID, driver.R_ABI, driver.R_STATUS,
                   driver.R_RES_CODE, driver.R_RES_TAG, driver.R_RES_TASKS,
                   driver.R_RES_ENGINE, driver.R_ENG_CODE):
            self.assertNotIn(ro, offsets,
                             f'0x{ro:02x} is read-only and must never be written')
        self.assertEqual(offsets,
                         [driver.R_OP, driver.R_CMD_ADDR, driver.R_CMD_AMOUNT,
                          driver.R_TAG, driver.R_COMMAND],
                         f'the descriptor sequence changed: {offsets}')
        values = [v for _, v in fake.writes]
        self.assertEqual(values[0], 3)
        self.assertEqual(values[1], 0x2000)
        self.assertEqual(values[2], 22)
        self.assertEqual(values[3], 7)
        self.assertEqual(values[-1], driver.CMD_SUBMIT)

    def test_identity_gate_precedes_every_write(self):
        """A page that is not RKOP must be refused BEFORE anything is written."""
        fake = FakeRkop(complete_after=1)
        fake.regs[driver.R_DEVICE_ID] = 0x524B4356   # "RKCV": the conv page
        client = driver.RkopClient(fake.read32, fake.write32,
                                   sleep=lambda s: None, clock=lambda: 0.0,
                                   timeout=10.0)
        with self.assertRaises(driver.ProtocolError):
            client.submit(driver.Descriptor(op=2, cmd_addr=0x1000,
                                            cmd_amount=45, tag=0))
        self.assertEqual(fake.writes, [],
                         'the driver wrote to a page whose identity it had not '
                         'verified -- exactly the fail-open behaviour this '
                         'project forbids')

    def test_device_refusal_is_a_failure_not_a_pass(self):
        fake = FakeRkop(complete_after=2, fail_with=0x07)
        client = driver.RkopClient(fake.read32, fake.write32,
                                   sleep=lambda s: None, clock=lambda: 0.0,
                                   timeout=10.0)
        result = client.submit(driver.Descriptor(op=2, cmd_addr=0x1000,
                                                 cmd_amount=45, tag=0x5A))
        self.assertFalse(result.ok,
                         'a device that reported an engine error must not be '
                         'reported as success')
        self.assertEqual(result.result_code, 0x07)
        self.assertEqual(result.engine_code, 0x07)
        self.assertIn('engine reported an error',
                      result.result_code_text.lower())

    def test_local_refusals_match_rtl_codes(self):
        for desc, why, code in (
                (driver.Descriptor(9, 0x1000, 1, 0), 'unknown OP', 0x01),
                (driver.Descriptor(2, 0x1000, 0, 0), 'zero amount', 0x02),
                (driver.Descriptor(2, 0x1002, 1, 0), 'misaligned address', 0x03)):
            with self.assertRaises(driver.DescriptorError, msg=why):
                desc.validate()
            self.assertIn(code, driver.RESULT_CODES,
                          f'RTL has no documented code 0x{code:02x} for {why}')

    def test_refuses_a_second_descriptor_while_busy(self):
        fake = FakeRkop(complete_after=5)
        client = driver.RkopClient(fake.read32, fake.write32,
                                   sleep=lambda s: None, clock=lambda: 0.0,
                                   timeout=10.0)
        desc = driver.Descriptor(op=2, cmd_addr=0x1000, cmd_amount=45, tag=1)
        client.load(desc)
        fake._submit()          # device is now busy
        with self.assertRaises(driver.DescriptorError):
            client.load(desc)
        self.assertEqual(len(fake.writes), 4,
                         'load() writes the four descriptor fields only; a second '
                         'load() must be refused before adding more writes')

    def test_acknowledge_clears_the_result_slot(self):
        fake = FakeRkop(complete_after=2)
        client = driver.RkopClient(fake.read32, fake.write32,
                                   sleep=lambda s: None, clock=lambda: 0.0,
                                   timeout=10.0)
        client.submit(driver.Descriptor(op=2, cmd_addr=0x1000,
                                        cmd_amount=45, tag=0x11))
        self.assertTrue(client.status()['done'])
        client.acknowledge()
        self.assertFalse(client.status()['done'])

    def test_check_mode_validates_the_built_image(self):
        """The offline --check path must pass on the current build and refuse a
        wrong hash."""
        build = ROOT / 'build/unified-image' / driver.BUILD_DIR_NAME
        if not (build / 'inputs.json').is_file():
            self.skipTest(f'no {driver.BUILD_DIR_NAME} receipt to check')
        desc = driver.Descriptor(op=3, cmd_addr=0x1000, cmd_amount=22, tag=0)
        self.assertEqual(driver.check(build, driver.DEFAULT_IMAGE_SHA, desc), 0)
        self.assertEqual(driver.check(build, '0' * 64, desc), 2,
                         'a mismatched bitstream SHA must be refused, not '
                         'silently accepted')


if __name__ == '__main__':
    unittest.main()
