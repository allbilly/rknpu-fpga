#!/usr/bin/env python3
"""Transport route for the unified image's OP-DISPATCH page (RKOP).

WHY THIS FILE EXISTS
  `tools/host/transport.py` is the audited USER2 mailbox transport for the EW
  image. It verifies `RKEW_ID = 0x524B4557` on construction and its
  `READ_REGISTERS` / `WRITE_REGISTERS` frozensets are keyed to the EW page's
  offsets. It therefore cannot reach the unified top's RKOP page at
  `0x0002_0000` without either editing audited code or lying about which page it
  is talking to. Neither is acceptable.

  This module takes the FIRST route deliberately: it does not modify
  `transport.py` at all. It wraps the SAME linker/scan layer with a page-relative
  ABI description, so:
    * the EW harness keeps its audited, unchanged transport;
    * the unified path gets its own identity gate, register map and refusal
      semantics, pinned to `rtl/rk_op_dispatch.sv`;
    * exactly one of the two can be "the page under test" in a session, and the
      wrapper says so.

WHAT IT IS NOT
  Not a hardware driver. It performs no programming, no reset, no reconfiguration
  and no discovery. The caller must supply an already-open, exclusively-owned
  link; this layer only converts (offset, value) pairs into raw 640-bit
  mailbox frames and back, exactly as the reviewed bridge expects.

FRAME FORMAT (must match rtl/host/rk_jtag_axil_bridge.sv and
tools/host/transport.py:_command)
  bits [511:0]   payload           (32-bit value for opcodes 1/2, else 512-bit)
  bits [543:512] address           (byte address)
  bits [547:544] strobes           (0xF for a 32-bit word write)
  bits [555:548] opcode            (1=read32, 2=write32, 3=read64B, 4=write64B)
  bits [571:556] sequence          (nonzero, advancing uint16)
  bits [603:572] magic             (0x4F54504A)
  bits [639:604] reserved          (must be zero)

RESPONSE
  bits [511:0]   payload
  bits [519:512] status            (0 = OKAY, nonzero = error)
  bits [535:520] sequence echo
  bits [567:536] magic
  bits [639:568] reserved          (must be zero)

FAIL-CLOSED
  * identity gate must pass before the first write (same rule as the driver);
  * every write offset must be in the RKOP write set; every read in the read set;
  * COMMAND may only be written with 1 or 2;
  * a device error status is reported as an error with its code, never retried;
  * a malformed/uncorrelated response poisons the transport permanently.

Exit codes for --check: 0 PASS_CHECK, 1 FAIL, 2 REFUSED.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

MAGIC = 0x4F54504A
FRAME_BITS = 640
OP_READ32 = 1
OP_WRITE32 = 2
STROBE_WORD = 0xF
ADDRESS_LIMIT = 1 << 31

# ---- RKOP page ABI (MUST equal rtl/rk_op_dispatch.sv, checked by the gate) ---
RKOP_BASE = 0x0002_0000
RKOP_ID = 0x524B4F50          # "RKOP"
RKOP_ABI = 0x0001_0000
RKOP_READ_REGISTERS = frozenset((0x00, 0x04, 0x08, 0x10, 0x14, 0x18, 0x1C,
                                 0x20, 0x24, 0x28, 0x2C, 0x30))
RKOP_WRITE_REGISTERS = frozenset((0x0C, 0x10, 0x14, 0x18, 0x1C))
RKOP_COMMAND_VALUES = frozenset((1, 2))


class TransportError(IOError):
    """A frame failed the documented contract (or the device rejected it)."""


class PageAbiError(ValueError):
    """A caller asked for an offset this page ABI does not allow."""


def build_frame(opcode: int, address: int, payload: int, sequence: int) -> int:
    """One 640-bit request frame; refuses anything outside the documented shape."""
    if opcode not in (OP_READ32, OP_WRITE32):
        raise PageAbiError(f'opcode {opcode} is not a 32-bit access')
    if type(address) is not int or not 0 <= address < ADDRESS_LIMIT or address & 3:
        raise PageAbiError('address must be a word-aligned device byte address')
    if type(payload) is not int or not 0 <= payload <= 0xFFFFFFFF:
        raise PageAbiError('payload must be a uint32 for opcode 1/2')
    if type(sequence) is not int or not 1 <= sequence <= 0xFFFF:
        raise PageAbiError('sequence must be a nonzero uint16')
    frame = (payload | (address << 512) | (STROBE_WORD << 544) |
             (opcode << 548) | (sequence << 556) | (MAGIC << 572))
    if frame >> FRAME_BITS or (frame >> 572) & 0xFFFFFFFF != MAGIC:
        raise PageAbiError('frame violates the raw-frame contract')
    return frame


def parse_response(frame: int) -> tuple[int, int, int]:
    """Return (sequence, status, payload) or raise on a malformed frame."""
    if type(frame) is not int or frame < 0 or frame >> FRAME_BITS:
        raise TransportError('response is not a 640-bit frame')
    if frame >> 568:
        raise TransportError('response reserved bits are set')
    if (frame >> 536) & 0xFFFFFFFF != MAGIC:
        raise TransportError('response magic is wrong (not this mailbox)')
    sequence = (frame >> 520) & 0xFFFF
    status = (frame >> 512) & 0xFF
    payload = frame & ((1 << 512) - 1)
    if sequence == 0:
        raise TransportError('response sequence must be nonzero')
    return sequence, status, payload


@dataclass
class PageAccess:
    """Page-relative 32-bit ABI over an injected raw-frame scan callback.

    `scan(frame) -> frame` must transmit one exact 640-bit request and return one
    exact 640-bit response. The caller owns that link exclusively; this class
    never opens, resets or reconfigures anything.
    """
    scan: object
    base: int = RKOP_BASE
    identity: int = RKOP_ID
    abi: int = RKOP_ABI
    read_registers: frozenset = RKOP_READ_REGISTERS
    write_registers: frozenset = RKOP_WRITE_REGISTERS

    def __post_init__(self):
        if not callable(self.scan):
            raise TypeError('scan(frame) callable is required')
        self._seq = 0
        self._verified = False
        self._failed = False

    # -- internal ----------------------------------------------------------
    def _exchange(self, opcode: int, offset: int, value: int = 0) -> int:
        if self._failed:
            raise TransportError('transport is poisoned; joint recovery required')
        self._seq = self._seq % 0xFFFF + 1
        request = build_frame(opcode, self.base + offset, value, self._seq)
        try:
            response = self.scan(request)
            sequence, status, payload = parse_response(response)
            if sequence != self._seq:
                raise TransportError(
                    f'response sequence {sequence} != request {self._seq}: '
                    'stale or uncorrelated frame')
            if status:
                if payload:
                    raise TransportError(
                        f'error response carried a payload ({payload:#x})')
                raise TransportError(f'device returned status {status:#04x} '
                                     f'for offset 0x{offset:02x}')
            return payload
        except BaseException:
            self._failed = True
            raise

    # -- public ------------------------------------------------------------
    def verify_identity(self) -> None:
        ident = self._exchange(OP_READ32, 0x00)
        abi = self._exchange(OP_READ32, 0x04)
        if (ident, abi) != (self.identity, self.abi):
            self._failed = True
            raise TransportError(
                f'page identity {ident:#010x}/{abi:#010x} != expected '
                f'{self.identity:#010x}/{self.abi:#010x}; this is not the RKOP '
                'page of the unified image (check PAGE_MASK bit 8)')
        self._verified = True

    def read(self, offset: int) -> int:
        if offset not in self.read_registers:
            raise PageAbiError(f'0x{offset:02x} is not a readable RKOP register')
        if not self._verified:
            # Self-verifying reads: the identity gate is performed on demand by
            # the FIRST two reads, so a caller that asks for STATUS first still
            # gets a fail-closed check rather than an unverified page.
            if offset not in (0x00, 0x04):
                self.verify_identity()
        return self._exchange(OP_READ32, offset) & 0xFFFFFFFF

    def write(self, offset: int, value: int) -> None:
        if offset not in self.write_registers:
            raise PageAbiError(f'0x{offset:02x} is not a writable RKOP register')
        if not self._verified:
            raise TransportError(
                'refusing to write before the identity gate has passed')
        if offset == 0x0C and value not in self.command_values:
            raise PageAbiError(f'COMMAND may only be 1 or 2, got {value}')
        if not 0 <= value <= 0xFFFFFFFF:
            raise PageAbiError('value must be a uint32')
        self._exchange(OP_WRITE32, offset, value)

    command_values: frozenset = RKOP_COMMAND_VALUES


def read32(self):
    """Bind the driver's callback shape to this page accessor."""
    return lambda offset: self.read(offset)


def write32(self):
    return lambda offset, value: self.write(offset, value)


# ---------------------------------------------------------------------------
# --check: validate the ABI against the RTL and the built image, offline.
# ---------------------------------------------------------------------------
DEFAULT_IMAGE_SHA = 'db7b3d21f5f0f8e7fdee8f57f033fc35cb2b8f7349296ee9114d666944c91e02'
RTL = ROOT / 'rtl/rk_op_dispatch.sv'


def _rtl_code() -> str:
    text = RTL.read_text()
    text = re.sub(r'//[^\n]*', '', text)
    return re.sub(r'/\*.*?\*/', '', text, flags=re.S)


def check(expect_sha: str) -> int:
    problems = []
    code = _rtl_code()
    regs = {m.group(1): int(m.group(2), 16) for m in
            re.finditer(r"R_(\w+)\s*=\s*32'h([0-9a-fA-F_]+)", code)}
    rmap = {k: int(v) for k, v in regs.items()}
    read_set = {rmap[n] for n in ('DEVICE_ID', 'ABI', 'STATUS', 'OP', 'CMD_ADDR',
                                  'CMD_AMOUNT', 'TAG', 'RES_TAG', 'RES_TASKS',
                                  'RES_CODE', 'RES_ENGINE', 'ENG_CODE')}
    write_set = {rmap[n] for n in ('COMMAND', 'OP', 'CMD_ADDR', 'CMD_AMOUNT', 'TAG')}
    ident = re.search(r"DEVICE_ID = 32'h([0-9a-fA-F_]+)", code)
    abi = re.search(r"ABI_VERSION = 32'h([0-9a-fA-F_]+)", code)
    base = re.search(r"BIT_DISPATCH\s*=\s*(\d+)", (ROOT / 'fpga/ypcb_unified_top.sv').read_text())

    print('RKOP page ABI check')
    print(f'  base                 : 0x{RKOP_BASE:08x}')
    print(f'  identity             : 0x{RKOP_ID:08x}  (RTL 0x{int(ident.group(1).replace("_", ""), 16):08x})'
          if ident else '  identity             : UNPARSED')
    print(f'  abi                  : 0x{RKOP_ABI:08x}  (RTL 0x{int(abi.group(1).replace("_", ""), 16):08x})'
          if abi else '  abi                  : UNPARSED')
    print(f'  readable offsets     : {sorted(hex(r) for r in read_set)}')
    print(f'  writable offsets     : {sorted(hex(w) for w in write_set)}')

    if ident and int(ident.group(1).replace('_', ''), 16) != RKOP_ID:
        problems.append('identity differs from rtl/rk_op_dispatch.sv')
    if abi and int(abi.group(1).replace('_', ''), 16) != RKOP_ABI:
        problems.append('ABI differs from rtl/rk_op_dispatch.sv')
    if read_set != RKOP_READ_REGISTERS:
        problems.append(f'readable set {sorted(read_set)} != {sorted(RKOP_READ_REGISTERS)}')
    if write_set != RKOP_WRITE_REGISTERS:
        problems.append(f'writable set {sorted(write_set)} != {sorted(RKOP_WRITE_REGISTERS)}')

    build = ROOT / 'build/unified-image/unified-disp9-20261113T065000Z'
    rec_path = build / 'inputs.json'
    if rec_path.is_file():
        rec = json.loads(rec_path.read_text())
        mask = rec.get('page_mask') or ''
        print(f'  built page_mask      : {mask}')
        if len(mask) < 9 or mask[8] != '1':
            problems.append('built image does not set PAGE_MASK bit 8')
        import hashlib
        bit = build / 'implementation' / rec.get('bitstream', 'host-merged.bit')
        have = hashlib.sha256(bit.read_bytes()).hexdigest() if bit.is_file() else None
        print(f'  built bitstream      : {have}')
        if have != expect_sha:
            problems.append('bitstream sha256 does not match --expect-sha')

    print()
    if problems:
        print('RESULT: REFUSED')
        for p in problems:
            print(f'  - {p}')
        return 2
    print('RESULT: PASS_CHECK (offline; no USB, no Vivado, nothing transmitted)')
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--check', action='store_true')
    ap.add_argument('--expect-sha', default=DEFAULT_IMAGE_SHA)
    args = ap.parse_args(argv)
    if not args.check:
        print('REFUSED: no hardware mode here. This layer converts frames only; '
              'the board path stays in the reviewed harness.', file=sys.stderr)
        return 2
    return check(args.expect_sha)


if __name__ == '__main__':
    sys.exit(main())
