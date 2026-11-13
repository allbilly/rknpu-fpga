#!/usr/bin/env python3
"""Submit a TASK DESCRIPTOR to the unified image's RKOP command page.

WHY THIS EXISTS
  `fpga/ypcb_unified_top.sv` puts an op-dispatch command page ("RKOP") at
  `0x0002_0000`. The goal's central claim is that ONE descriptor written there
  names an operation and the HARDWARE routes it to the engine that implements it.
  Until this file existed, every host-side tool in this repository targeted a
  *different* top (`ypcb_jtag_dual_top`, `ypcb_jtag_ew_top`), so no host tool could
  write RKOP at all -- `grep 0002_0000 tools/host/*.py` returned nothing. The
  image could accept a descriptor; nothing could send one.

WHAT IT IS
  A transport-agnostic descriptor client. It performs no arithmetic on the
  descriptor: OP / CMD_ADDR / CMD_AMOUNT / TAG are written VERBATIM, because the
  engine's own decoder is the only interpreter of a command stream (AGENTS.md).
  It also never converts a device refusal into a success.

  The transport is injected as two callbacks (`read32(offset)`,
  `write32(offset, value)`) over the RKOP page. Offsets are PAGE-RELATIVE
  (`0x00`..`0x30`); the top slices `write_addr_q[11:0]` for this page, so a host
  writing `0x0002_0000 + offset` lands on `offset`.

REGISTER MAP (pinned to rtl/rk_op_dispatch.sv:126-140, checked by the unit test)
  0x00  DEVICE_ID     RO  0x524b4f50 ("RKOP")
  0x04  ABI_VERSION   RO  0x0001_0000
  0x08  STATUS        RO  status_word (layout below)
  0x0c  COMMAND       WO  1 = submit, 2 = acknowledge the completed result
  0x10  OP            RW  0=conv 1=pool 2=GEMM 3=EW-FP16 4=ew-int 5=FDIV
  0x14  CMD_ADDR      RW  raw command BO address (VERBATIM)
  0x18  CMD_AMOUNT    RW  raw command BO QWORD count (VERBATIM)
  0x1c  TAG           RW  echoed in RESULT_TAG
  0x20  RESULT_TAG    RO
  0x24  RESULT_TASKS  RO
  0x28  RESULT_CODE   RO  0x00 ok, 0x01..0x08 refusals/faults
  0x2c  RESULT_ENGINE RO  the slot the hardware chose
  0x30  ENG_CODE      RO  the forwarded engine fault code

STATUS WORD (rtl/rk_op_dispatch.sv:213-216)
  [0] reserved 0   [1] have_amount  [2] have_addr  [3] have_op
  [4] busy         [5] done (sticky) [6] error (sticky) [7] error alias
  [15:8] error_code

FAIL-CLOSED CONTRACT (this module refuses, and never guesses)
  * unknown OP (>5) -> ValueError before any write
  * CMD_AMOUNT == 0 -> ValueError
  * CMD_ADDR not word-aligned -> ValueError
  * identity/ABI mismatch -> ProtocolError
  * a second submit while the page reports busy -> client call is refused locally
  * device RESULT_CODE != 0 -> returned as a failure with the code, never as PASS

CLI
  --check     offline: validate the image package/admission and the exact
              bitstream SHA, print the descriptor this tool would send, and
              refuse to touch USB. No hardware, no Vivado.
  (no other mode is implemented here on purpose: the hardware path is the
  reviewed board harness, which must also pass its own lease/admission gates.)

Exit codes: 0 PASS/PASS_CHECK, 1 FAIL, 2 REFUSED.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from dataclasses import dataclass, asdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

# ---- register map (MUST equal rtl/rk_op_dispatch.sv) -----------------------
R_DEVICE_ID = 0x00
R_ABI = 0x04
R_STATUS = 0x08
R_COMMAND = 0x0C
R_OP = 0x10
R_CMD_ADDR = 0x14
R_CMD_AMOUNT = 0x18
R_TAG = 0x1C
R_RES_TAG = 0x20
R_RES_TASKS = 0x24
R_RES_CODE = 0x28
R_RES_ENGINE = 0x2C
R_ENG_CODE = 0x30

DEVICE_ID = 0x524B4F50          # "RKOP"
ABI_VERSION = 0x0001_0000
CMD_SUBMIT = 1
CMD_ACKNOWLEDGE = 2

# STATUS bit positions
ST_HAVE_AMOUNT = 1
ST_HAVE_ADDR = 2
ST_HAVE_OP = 3
ST_BUSY = 4
ST_DONE = 5
ST_ERROR = 6

# OP -> engine slot the HARDWARE chooses. This table is evidence only: the
# driver does not route anything, and the device's RESULT_ENGINE is what the
# caller must check. Pinned to rtl/rk_op_dispatch.sv:112-179.
OPS = {
    0: ('conv', 0),
    1: ('pool', 4),
    2: ('gemm', 1),
    3: ('ew-fp16', 2),
    4: ('ew-int', 3),
    5: ('fdiv', 5),
}

# Refusal / fault codes from rtl/rk_op_dispatch.sv:20-32.
RESULT_CODES = {
    0x00: 'no error',
    0x01: 'incomplete descriptor or unknown OP',
    0x02: 'zero CMD_AMOUNT',
    0x03: 'CMD_ADDR not word-aligned',
    0x04: 'OP names a slot with no engine (or routed/served slot mismatch)',
    0x05: 'engine already busy with another job',
    0x06: 'engine never asserted start_ready (configuration error)',
    0x07: 'engine reported an error (see ENG_CODE)',
    0x08: 'completion watchdog: engine claimed busy but never done',
}


class DescriptorError(ValueError):
    """A descriptor was rejected BEFORE any write reached the device."""


class ProtocolError(IOError):
    """The device answered something the documented contract does not allow."""


@dataclass(frozen=True)
class Descriptor:
    op: int
    cmd_addr: int
    cmd_amount: int
    tag: int

    def validate(self) -> None:
        if self.op not in OPS:
            raise DescriptorError(
                f'OP {self.op} is not one this image can route; valid: '
                + ', '.join(f'{k}={v[0]}' for k, v in OPS.items()))
        if not 0 <= self.cmd_amount <= 0xFFFFFFFF:
            raise DescriptorError('CMD_AMOUNT must be a uint32')
        if self.cmd_amount == 0:
            raise DescriptorError('CMD_AMOUNT must be nonzero (code 0x02 otherwise)')
        if not 0 <= self.cmd_addr <= 0xFFFFFFFF:
            raise DescriptorError('CMD_ADDR must be a uint32')
        if self.cmd_addr & 0b11:
            raise DescriptorError('CMD_ADDR must be word-aligned (code 0x03 otherwise)')
        if not 0 <= self.tag <= 0xFFFFFFFF:
            raise DescriptorError('TAG must be a uint32')


@dataclass(frozen=True)
class JobResult:
    op: int
    op_name: str
    expected_slot: int
    result_code: int
    result_code_text: str
    result_engine: int
    result_tag: int
    result_tasks: int
    engine_code: int
    polls: int
    completed: bool

    @property
    def ok(self) -> bool:
        return self.result_code == 0

    def to_json(self) -> dict:
        return asdict(self)


class RkopClient:
    """Descriptor client over injected RKOP-page accessors.

    `read32(offset) -> int` and `write32(offset, value) -> None` must operate on
    the RKOP page (page-relative offsets). This class owns no transport and
    never resets, reprograms or reconfigures anything.
    """

    def __init__(self, read32, write32, *, timeout=30.0, poll_interval=0.001,
                 clock=time.monotonic, sleep=time.sleep):
        if not callable(read32) or not callable(write32):
            raise TypeError('read32 and write32 callables are required')
        self._read32 = read32
        self._write32 = write32
        self.timeout = float(timeout)
        self.poll_interval = float(poll_interval)
        self._clock = clock
        self._sleep = sleep
        self._identity_checked = False
        self._busy = False

    # -- identity gate -----------------------------------------------------
    def check_identity(self) -> None:
        """Read DEVICE_ID/ABI before writing anything. Writes are gated on this."""
        ident = self._read(R_DEVICE_ID)
        abi = self._read(R_ABI)
        if (ident, abi) != (DEVICE_ID, ABI_VERSION):
            raise ProtocolError(
                f'RKOP identity/ABI mismatch: got 0x{ident:08x}/0x{abi:08x}, '
                f'expected 0x{DEVICE_ID:08x}/0x{ABI_VERSION:08x}. This is not the '
                'op-dispatch page of the unified image (check PAGE_MASK bit 8).')
        self._identity_checked = True

    # -- accessors with shape checks --------------------------------------
    def _read(self, offset: int) -> int:
        value = self._read32(offset)
        if type(value) is not int or not 0 <= value <= 0xFFFFFFFF:
            raise ProtocolError(f'malformed read at 0x{offset:02x}: {value!r}')
        return value

    def _write(self, offset: int, value: int) -> None:
        if not self._identity_checked:
            raise ProtocolError(
                'refusing to write before the RKOP identity gate has passed')
        result = self._write32(offset, value)
        if result is not None:
            raise ProtocolError('write32 must complete or raise, not return a value')

    # -- status ------------------------------------------------------------
    def status(self) -> dict:
        word = self._read(R_STATUS)
        return {
            'raw': word,
            'have_op': bool(word >> ST_HAVE_OP & 1),
            'have_addr': bool(word >> ST_HAVE_ADDR & 1),
            'have_amount': bool(word >> ST_HAVE_AMOUNT & 1),
            'busy': bool(word >> ST_BUSY & 1),
            'done': bool(word >> ST_DONE & 1),
            'error': bool(word >> ST_ERROR & 1),
            'error_code': (word >> 8) & 0xFF,
        }

    # -- the descriptor ----------------------------------------------------
    def load(self, desc: Descriptor) -> None:
        """Write the four descriptor fields VERBATIM. Does not submit."""
        desc.validate()
        self.check_identity()
        st = self.status()
        if st['busy']:
            raise DescriptorError(
                f'the dispatch page is busy (STATUS=0x{st["raw"]:08x}); a second '
                'descriptor is refused locally rather than sent and refused by '
                'the device (code 0x05)')
        self._write(R_OP, desc.op)
        self._write(R_CMD_ADDR, desc.cmd_addr)
        self._write(R_CMD_AMOUNT, desc.cmd_amount)
        self._write(R_TAG, desc.tag)

    def submit(self, desc: Descriptor, *, expect_complete=True) -> JobResult:
        """Load and submit ONE descriptor; poll for completion; read the result."""
        self.load(desc)
        self._write(R_COMMAND, CMD_SUBMIT)
        self._busy = True
        deadline = self._clock() + self.timeout
        polls = 0
        while True:
            st = self.status()
            if st['done'] or st['error']:
                break
            polls += 1
            if self._clock() >= deadline:
                raise ProtocolError(
                    f'no completion after {self.timeout:.1f}s and {polls} polls; '
                    f'STATUS=0x{st["raw"]:08x}. The device watchdog (code 0x08) '
                    'should have fired; treat this as a transport fault, not a '
                    'result')
            self._sleep(self.poll_interval)
        self._busy = False

        code = self._read(R_RES_CODE) & 0xFF
        engine = self._read(R_RES_ENGINE) & 0xFF
        tag = self._read(R_RES_TAG)
        tasks = self._read(R_RES_TASKS)
        eng_code = self._read(R_ENG_CODE) & 0xFF
        return JobResult(
            op=desc.op, op_name=OPS[desc.op][0], expected_slot=OPS[desc.op][1],
            result_code=code,
            result_code_text=RESULT_CODES.get(code, f'undocumented code 0x{code:02x}'),
            result_engine=engine, result_tag=tag, result_tasks=tasks,
            engine_code=eng_code, polls=polls, completed=code == 0)

    def acknowledge(self) -> None:
        """Write COMMAND=2 to clear the latched result.

        Required between jobs on any page that holds a result slot
        (`rk_cmac_job_control.sv:46,86-90`). The unified sequencer now issues
        this itself before arming the next job (FINDING 7), so a host only needs
        it when it wants the result slot free *without* submitting.
        """
        self.check_identity()
        self._write(R_COMMAND, CMD_ACKNOWLEDGE)


# ---------------------------------------------------------------------------
# Offline check: prove the package/admission/bitstream, and print the descriptor
# this tool WOULD send. Touches no USB, no Vivado, no board.
# ---------------------------------------------------------------------------
DEFAULT_IMAGE_SHA = 'db7b3d21f5f0f8e7fdee8f57f033fc35cb2b8f7349296ee9114d666944c91e02'
BUILD_DIR_NAME = 'unified-disp9-20261113T065000Z'


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check(build_dir: Path | None, expect_sha: str, desc: Descriptor) -> int:
    problems = []
    if build_dir is None:
        build_dir = ROOT / 'build/unified-image' / BUILD_DIR_NAME
    inputs = build_dir / 'inputs.json'
    if not inputs.is_file():
        print(f'REFUSED: no build receipt at {inputs}')
        return 2
    rec = json.loads(inputs.read_text())
    bit = build_dir / 'implementation' / rec.get('bitstream', 'host-merged.bit')
    have = _sha(bit) if bit.is_file() else None

    print(f'build            : {build_dir.name}')
    print(f'status           : {rec.get("status")}')
    print(f'page_mask        : {rec.get("page_mask")}')
    print(f'bitstream        : {have}')
    print(f'hardware_accessed: {rec.get("hardware_accessed")}')

    if rec.get('status') != 'PASS':
        problems.append(f'build status is {rec.get("status")}')
    if have != expect_sha:
        problems.append(
            f'bitstream sha256 is {have}, expected {expect_sha}. Refusing to plan '
            'a session against an image this tool was not reviewed for')
    if rec.get('hardware_accessed') is not False:
        problems.append('receipt does not say hardware_accessed=false')
    mask = rec.get('page_mask') or ''
    if len(mask) < 9 or mask[8] != '1':
        problems.append(
            f'page_mask={mask!r} does not set bit 8 (BIT_DISPATCH); RKOP would '
            'decode UNMAPPED (see build/unified-image/PAGE_MASK_WIDTH_AUDIT.md)')

    desc.validate()
    print()
    print('descriptor this tool would write (VERBATIM, no arithmetic):')
    print(f'  0x10 OP         = {desc.op}  ({OPS[desc.op][0]} -> '
          f'engine slot {OPS[desc.op][1]})')
    print(f'  0x14 CMD_ADDR   = 0x{desc.cmd_addr:08x}')
    print(f'  0x18 CMD_AMOUNT = {desc.cmd_amount} QWORDs')
    print(f'  0x1c TAG        = 0x{desc.tag:08x}')
    print('  0x0c COMMAND    = 1 (submit)')

    print()
    if problems:
        print('RESULT: REFUSED')
        for p in problems:
            print(f'  - {p}')
        return 2
    print('RESULT: PASS_CHECK (offline only; nothing was sent, no USB, no Vivado)')
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--check', action='store_true',
                    help='offline validation only (no USB, no Vivado)')
    ap.add_argument('--op', type=int, default=3,
                    help='OP number (0=conv 1=pool 2=GEMM 3=EW-FP16 4=ew-int 5=FDIV)')
    ap.add_argument('--cmd-addr', type=lambda s: int(s, 0), default=0x1000,
                    help='raw command BO address (verbatim)')
    ap.add_argument('--cmd-amount', type=lambda s: int(s, 0), default=22,
                    help='raw command BO QWORD count (verbatim)')
    ap.add_argument('--tag', type=lambda s: int(s, 0), default=0x0)
    ap.add_argument('--expect-sha', default=DEFAULT_IMAGE_SHA)
    ap.add_argument('--build-dir', type=Path, default=None)
    args = ap.parse_args(argv)

    desc = Descriptor(op=args.op, cmd_addr=args.cmd_addr,
                      cmd_amount=args.cmd_amount, tag=args.tag)
    if args.check:
        return check(args.build_dir, args.expect_sha, desc)

    print('REFUSED: no hardware mode in this tool. The board path is the reviewed '
          'harness (tools/host/run_jtag_*_hardware.py), which also requires the '
          'shared lease, the human board-review admission and explicit '
          'volatile-load authorization. Use --check here.', file=sys.stderr)
    return 2


if __name__ == '__main__':
    sys.exit(main())
