"""Permanent gate: the dispatcher must drive a SECOND engine family (ew-int).

Why this gate exists
  `test_op_dispatch_integration` proves ONE descriptor drives the EW/FP16 engine.
  But the FINAL GOAL is that the dispatcher routes to **whatever engine the
  descriptor names**, and a dispatcher that only ever works on one slot is not
  evidence of that. Until this gate, the other five slots were merely wired.

  This gate takes slot **3 = ew-int** and proves the same chain with a
  *different* engine page and a *different* command family:

    host writes ONE descriptor to RKOP (OP = 4)
      -> rk_op_dispatch            decodes OP, routes to slot 3
      -> rk_op_dispatch_sequencer  writes the ew-int page's own 4 launch registers
                                   at ABSOLUTE addresses (page_base + offset)
      -> rk_ew_int_page_axi <-> rk_ew_int_aperture (serialized 16-bit port)
      -> the int16 ADD engine runs and writes the reference output

What is asserted (12 checks, all in one run)
  * RKOP page identity;
  * staging of operand and command BOs through the real host port, **verified by
    read-back** (A/B/C banks match what was staged);
  * each descriptor field is accepted;
  * SUBMIT accepts;
  * `RESULT_CODE = 0x00`;
  * `RESULT_TAG` echoes the descriptor tag;
  * `RESULT_ENGINE = 3` -- the hardware picked slot 3, not the host's address;
  * the engine performed **8 writes**, the first at `0x1100_3000`;
  * **all 8 defined output halfwords match the reference** (`expected.bin`), while
    bytes beyond the declared region are canary and never counted;
  * the engine did not rewrite its inputs.

Two real bugs were found building this, both worth remembering:
  1. the page's control slave must receive the **page-relative** slice
     (`seq_awaddr[11:0]`); using `[15:0]` handed the page `0x4010` instead of
     `0x010`, so no register was written and the page stayed idle;
  2. the destination read-back returned zeros until a **settle** was inserted
     before it: the aperture refuses host reads while `page_busy` is high, and a
     read issued in that window returns a hole (zero) rather than data. The
     engine had in fact written the correct value all along.

Requires `EXPHEX`: a text file of `byte_offset hex_halfword` lines for the
declared expected region. Both simulators are required.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys_path_inserted = str(ROOT)
import sys
sys.path.insert(0, sys_path_inserted)

from tools.merged import stage_ew_page_case  # noqa: E402

RTL = [
    'rtl/rk_op_dispatch.sv',
    'rtl/rk_op_dispatch_sequencer.sv',
    'rtl/rk_ew_int_page_axi.sv',
    'rtl/rk_ew_int_aperture.sv',
    'rtl/rk_ew_int_regs.sv',
    'rtl/rk_ew_int_engine.sv',
    'rtl/rk_int_alu.sv',
    'rtl/rk_job_control.sv',
    'rtl/rk_axil_mem_bridge.sv',
    'rtl/rk_bram.sv',
]
TB = 'tests/tb_op_dispatch_ewint.sv'
TOP = 'tb_op_dispatch_ewint'
PASS_MARK = 'PASS_OP_DISPATCH_EWINT'
EXPECTED_CHECKS = 12
FAMILY = 'ew-int'
CASE = 'int16_add_c8_w1'


def expected_halves(case_dir: Path) -> str:
    """`byte_offset hex` lines for every non-zero expected halfword."""
    exp = (case_dir / 'expected.bin').read_bytes()
    lines = []
    for i in range(0, len(exp), 2):
        hw = int.from_bytes(exp[i:i + 2], 'little')
        if hw:
            lines.append(f'{i} {hw:04x}')
    return '\n'.join(lines) + '\n'


class OpDispatchEwIntTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix='od-ewint-')
        cls.stim = Path(cls.tmp) / 'stim'
        # Stage the frozen case using the real stager (adds the ew-int banks).
        subprocess.run([sys.executable, str(ROOT / 'tools/merged/stage_ew_page_case.py'),
                        '--family', FAMILY, '--case', CASE,
                        '--out-dir', str(cls.stim)],
                       cwd=ROOT, check=True, capture_output=True, timeout=600)
        case_dir = ROOT / 'build/rk3588-example-captures' / FAMILY / 'cases' / CASE
        cls.exphex = Path(cls.tmp) / 'expected_halves.txt'
        cls.exphex.write_text(expected_halves(case_dir))
        cls.halves = len([l for l in cls.exphex.read_text().splitlines() if l.strip()])

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def _assert_result(self, out: str, label: str) -> None:
        self.assertIn(PASS_MARK, out, f'{label} did not pass:\n{out}')
        self.assertNotIn('FAIL_OP_DISPATCH_EWINT', out, f'{label} failed:\n{out}')
        m = re.search(r'DISPATCH_EWINT_SUMMARY checks=(\d+) failures=(\d+)', out)
        self.assertIsNotNone(m, f'{label}: no summary\n{out}')
        checks, failures = int(m.group(1)), int(m.group(2))
        self.assertEqual(failures, 0, f'{label}: {failures} failing checks\n{out}')
        self.assertEqual(checks, EXPECTED_CHECKS, f'{label}: ran {checks} checks')
        # The numeric comparison must actually have run over the defined region.
        self.assertIn(f'compared {self.halves} defined halfwords, 0 mismatches', out,
                      f'{label}: the defined-region comparison did not run')

    def _run(self, sim: str, build_dir: Path) -> str:
        prefix = [str(ROOT / f) for f in RTL] + [str(ROOT / TB)]
        if sim == 'icarus':
            exe = shutil.which('iverilog')
            binp = build_dir / 'ewi.vvp'
            c = subprocess.run([exe, '-g2012', '-Itests', '-o', str(binp),
                                '-s', TOP] + prefix, cwd=ROOT,
                               capture_output=True, text=True, timeout=1200)
            self.assertEqual(c.returncode, 0, c.stderr[-2000:])
            runner = [shutil.which('vvp'), str(binp)]
        else:
            exe = shutil.which('verilator')
            obj = build_dir / 'obj'
            c = subprocess.run([exe, '--binary', '--timing', '--assert', '-Wno-fatal',
                                '--timescale', '1ns/1ps', '-j', '2', '--top-module', TOP,
                                '--Mdir', str(obj), '-o', 'sim'] + prefix,
                               cwd=ROOT, capture_output=True, text=True, timeout=2400)
            self.assertEqual(c.returncode, 0, c.stdout[-3000:])
            runner = [str(obj / 'sim')]
        run = subprocess.run(runner + [f'+STIM={self.stim}/{CASE}', f'+NAME={CASE}',
                                       '+ECASE=0', f'+EXPHEX={self.exphex}'],
                             cwd=ROOT, capture_output=True, text=True, timeout=1800)
        return run.stdout + run.stderr

    @unittest.skipUnless(shutil.which('iverilog') and shutil.which('vvp'),
                         'Icarus toolchain not installed')
    def test_under_icarus(self):
        with tempfile.TemporaryDirectory(prefix='ewi-iv-') as d:
            self._assert_result(self._run('icarus', Path(d)), 'Icarus')

    @unittest.skipUnless(shutil.which('verilator'), 'Verilator not installed')
    def test_under_verilator(self):
        with tempfile.TemporaryDirectory(prefix='ewi-vl-') as d:
            self._assert_result(self._run('verilator', Path(d)), 'Verilator')

    def test_page_relative_slice_guard(self):
        """Structural guard: the page slave must get the [11:0] slice.

        Using [15:0] handed the page 0x4010 instead of the page-relative 0x010,
        so no register was written and the page stayed idle -- with RESULT_CODE
        still 0x00, which is exactly the kind of silent wrongness this project
        must not accept.
        """
        src = (ROOT / TB).read_text()
        self.assertIn('.s_axil_awaddr(seq_awaddr[11:0])', src,
                      'the ew-int page slave no longer receives the page-relative '
                      'slice; register writes will land at the wrong offset')
        self.assertNotIn('.s_axil_awaddr(seq_awaddr[15:0])', src,
                         'the [15:0] slice is back: absolute-page addresses will be '
                         'truncated into the wrong page-relative offset')

    def test_slot3_is_bound_to_the_real_page(self):
        """Structural guard: slot 3 must report the REAL page's busy/done/error."""
        src = (ROOT / TB).read_text()
        self.assertIn('assign eng_busy[3]  = page_busy;', src,
                      'slot 3 busy is stubbed; the dispatcher cannot observe the job')
        self.assertIn('assign eng_done[3]  = page_done;', src,
                      'slot 3 done is stubbed; every job will hit the watchdog')
        self.assertIn('assign eng_error[3] = page_error;', src, 'slot 3 error is stubbed')
