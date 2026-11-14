"""Prove FINDING 7 is fixed: a SECOND descriptor on the same engine slot launches.

This is the POSITIVE test that replaces the limitation gate
(`tests/merged/test_result_latch_contract.py`). It drives the real GEMM page
through the real dispatcher + sequencer and requires BOTH jobs to complete.

Why GEMM: `rk_cmac_job_control` is the page that latches a result and refuses a
second job (`writable` needs `!result_valid`), so it is the case FINDING 7 was
measured on. The sequencer now writes COMMAND=2 (acknowledge) before arming the
next job, so job 2 must find the page writable.

The test also asserts the ACKNOWLEDGE ACTUALLY HAPPENED, not merely that it
worked: it requires exactly one write to 0x0c with data=2 in the second
sequence's write log, and requires `seq_ack_refused` to be CLEAR for job 2
(there was a result to acknowledge) while being SET for job 1 (fresh page).

Simulation only. Bench: tests/tb_op_dispatch_gemm_repeat.sv
"""
from __future__ import annotations

import json
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

RTL = json.loads((ROOT / 'fpga/unified/unified_sources.json').read_text())['sources']
TB = 'tests/tb_op_dispatch_gemm_repeat.sv'
TOP = 'tb_op_dispatch_gemm_repeat'
CASE = 'gemm_m2_n16_k32'


class RepeatDispatchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix='od-rep-'))
        cls.stim = cls.tmp / 'stim'
        subprocess.run([sys.executable,
                        str(ROOT / 'tools/merged/stage_ew_page_case.py'),
                        '--family', 'gemm', '--case', CASE,
                        '--out-dir', str(cls.stim)],
                       cwd=ROOT, check=True, capture_output=True, timeout=900)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def _build_and_run(self, sim: str) -> str:
        prefix = [str(ROOT / f) for f in RTL] + [str(ROOT / TB)]
        with tempfile.TemporaryDirectory(prefix='od-rep-') as d:
            if sim == 'icarus':
                binp = Path(d) / 'rep.vvp'
                c = subprocess.run([shutil.which('iverilog'), '-g2012', '-Itests',
                                    '-Irtl/vendor/nvdla', '-DDESIGNWARE_NOEXIST',
                                    '-o', str(binp), '-s', TOP] + prefix,
                                   cwd=ROOT, capture_output=True, text=True,
                                   timeout=1800)
                self.assertEqual(c.returncode, 0, c.stderr[-3000:])
                cmd = [shutil.which('vvp'), str(binp)]
            else:
                obj = Path(d) / 'obj'
                c = subprocess.run([shutil.which('verilator'), '--binary', '--timing',
                                    '-Wno-fatal', '--timescale', '1ns/1ps', '-j', '2',
                                    '--top-module', TOP, '--Mdir', str(obj),
                                    '-o', 'sim', '-Itests', '-Irtl/vendor/nvdla',
                                    '-DDESIGNWARE_NOEXIST'] + prefix,
                                   cwd=ROOT, capture_output=True, text=True,
                                   timeout=3600)
                self.assertEqual(c.returncode, 0, c.stdout[-4000:])
                cmd = [str(obj / 'sim')]
            r = subprocess.run(cmd + [f'+STIM={self.stim / CASE}', f'+NAME={CASE}',
                                      '+CQWORDS=50', '+AMOUNT=45'],
                               cwd=ROOT, capture_output=True, text=True, timeout=3600)
            return r.stdout + r.stderr

    def _assert(self, out: str, label: str) -> None:
        self.assertIn('PASS_OP_DISPATCH_GEMM_REPEAT', out,
                      f'{label}: repeat-dispatch did not pass:\n{out[-3000:]}')
        self.assertNotIn('FAIL_OP_DISPATCH_GEMM_REPEAT', out, out[-3000:])
        self.assertRegex(out, r'DISPATCH_GEMM_REPEAT_SUMMARY checks=\d+ failures=0')

        # Both jobs must have completed CLEANLY through the dispatcher.
        m = re.search(r'JOB1 RESULT_CODE=(\w+)', out)
        self.assertIsNotNone(m, f'{label}: no job-1 result line\n{out[-2000:]}')
        # Both simulators print the code; Icarus renders a full word, so compare
        # numerically rather than on the literal text.
        self.assertEqual(int(m.group(1), 16), 0,
                         f'{label}: job 1 did not complete (code 0x{m.group(1)})')
        m = re.search(r'JOB2 RESULT_CODE=(\w+)', out)
        self.assertIsNotNone(m, f'{label}: no job-2 result line. FINDING 7 is '
                                f'NOT fixed if this is missing:\n{out[-2000:]}')
        self.assertEqual(
            int(m.group(1), 16), 0,
            f'{label}: job 2 reported 0x{m.group(1)}. A second descriptor on the '
            'same engine slot must complete; 0x08 here means the acknowledge '
            'pre-step is missing or not reaching the page.')

        # The acknowledge must be the SECOND sequence's step 0 and must be
        # ACCEPTED (there is a result to clear), while the first sequence's
        # acknowledge is refused (fresh page).
        self.assertRegex(out, r'JOB1 RESULT_CODE=\w+ ACK_REFUSED=1',
                         f'{label}: job 1 should record a refused acknowledge '
                         f'(fresh page has nothing to clear)\n{out[-2000:]}')
        self.assertRegex(out, r'JOB2 RESULT_CODE=\w+ ACK_REFUSED=0',
                         f'{label}: job 2 should record an ACCEPTED acknowledge '
                         f'(the page still held job 1\'s result)\n{out[-2000:]}')
        self.assertRegex(out, r'ACK_WRITES=1',
                         f'{label}: job 2 must issue exactly one COMMAND=2 write')
        # And the numerics must be unchanged by the extra write.
        m = re.search(r'JOB2 NUMERICS=(\d+)/(\d+)', out)
        self.assertIsNotNone(m, f'{label}: no job-2 numerics line')
        self.assertEqual(m.group(1), m.group(2),
                         f'{label}: job 2 numerics {m.group(1)}/{m.group(2)}')

    @unittest.skipUnless(shutil.which('iverilog') and shutil.which('vvp'),
                         'Icarus toolchain not installed')
    def test_under_icarus(self):
        self._assert(self._build_and_run('icarus'), 'Icarus')

    @unittest.skipUnless(shutil.which('verilator'), 'Verilator not installed')
    def test_under_verilator(self):
        self._assert(self._build_and_run('verilator'), 'Verilator')

    def test_sequencer_now_issues_the_acknowledge(self):
        src = (ROOT / 'rtl/rk_op_dispatch_sequencer.sv').read_text()
        code = re.sub(r'//[^\n]*', '', src)
        self.assertRegex(code, r"step_data = CMD_ACKNOWLEDGE",
                         'the sequencer no longer issues COMMAND=2; FINDING 7 '
                         'has regressed')
        self.assertRegex(code, r"STEP_ACK\s*=\s*3'd0",
                         'the acknowledge is no longer step 0 (it must precede '
                         'the launch-register writes)')
        # The benign-refusal rule must stay scoped to step 0 only.
        self.assertRegex(
            code, r"if \(m_axil_bresp != 2'b00 && step_q == STEP_ACK\)",
            'the tolerated-refusal condition is no longer restricted to the '
            'acknowledge step: any refused launch register would be silently '
            'ignored, which the project rules forbid')

    def test_ack_step_is_documented_with_source_evidence(self):
        src = (ROOT / 'rtl/rk_op_dispatch_sequencer.sv').read_text()
        for cite in ('rk_cmac_job_control.sv:46',
                     'rk_conv_runtime_page_axi.sv:241'):
            self.assertIn(cite, src,
                          f'the tolerated-refusal rule must cite {cite}: an '
                          'exception to fail-closed is only admissible with the '
                           "target's own contract as evidence")

    def test_repeat_bench_uses_the_real_held_gemm_result(self):
        src = (ROOT / TB).read_text()
        self.assertIn('.completed_tasks(gemm_completed_tasks)', src)
        self.assertIn('.error(gemm_error), .error_code(gemm_error_code)', src)
        self.assertIn('assign eng_completed_tasks[1*32 +: 32] = gemm_completed_tasks;', src)
        self.assertIn('assign eng_error[1] = gemm_error;', src)
        self.assertNotIn("assign eng_completed_tasks[1*32 +: 32] = 32'd1;", src)


if __name__ == '__main__':
    unittest.main()
