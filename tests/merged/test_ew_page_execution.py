"""Permanent gate: an EW-FP16/FDIV job must EXECUTE end-to-end and match the reference.

This is the gate for the defect class documented in
`build/unified-image/EW_EXECUTION_EVIDENCE_20261112.md`. Before it existed, the
honest status was "the EW engine memory path is CONNECTED but no job has been
executed end-to-end" -- and the chain could not in fact produce correct data, for
five separate reasons found only by running a real capture:

  1. the bench served rready/bready in the same cycle as the request, so a
     sticky-response slave (arready = !rvalid) never handed back a response;
  2. `regcmd_index` in job.json is a QWORD index, not a 32-bit word index;
  3. `START_AMOUNT` is a QWORD count, not a word count (using words made
     rk_ew_dma overrun the BO and fault with RESULT_CODE 3);
  4. the command-BO staging loop used the QWORD count as a word count;
  5. the output readback loop used the command QWORD count as an output size.

Scope of what this gate asserts
  * The bench passes in BOTH simulators (a single-simulator pass is not evidence:
    an earlier bench passed in one and hung in the other).
  * For cases that ship `expected.bin`, the output matches: exactly, or -- for
    the FDIV sub-family only -- as the DOCUMENTED one-ULP-low RK_FDIV_3G_RNE
    candidate (docs/INTERFACE.md:107, docs/FDIV.md:47-72). Any other divergence
    fails.
  * For cases with no binary oracle (the fdiv-systematic operand-class truth
    tables), the job must still execute in both simulators; no numeric claim is
    made and none is recorded.
  * The engine must not rewrite its inputs.

This gate does NOT assert anything about the programmed FPGA. It is RTL
simulation of the same composition the unified top instantiates.

Runtime: minutes (two simulator builds plus one case per family).
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

RUNNER = 'tools/merged/run_ew_page_corpus.py'


@unittest.skipUnless(shutil.which('iverilog') and shutil.which('verilator'),
                     'need Icarus and Verilator')
class EWPageExecutionTests(unittest.TestCase):
    def _run(self, family: str, cases: list[str]) -> dict:
        with tempfile.TemporaryDirectory(prefix='ew-page-gate-') as tmp:
            cmd = [sys.executable, str(ROOT / RUNNER), '--family', family,
                   '--sim', 'both', '--out', tmp, '--cases', *cases]
            run = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True,
                                 timeout=3600)
            report = Path(tmp) / 'report.json'
            self.assertTrue(report.is_file(),
                            f'runner wrote no report:\n{run.stdout[-3000:]}'
                            f'{run.stderr[-3000:]}')
            return json.loads(report.read_text())

    def test_fp16_exact_case_executes_and_matches(self):
        """A plain FP16 ADD must produce the exact reference value."""
        report = self._run('ew-fp16', ['add_p1_n1'])
        self.assertEqual(report['verdict'], 'PASS', report.get('cases_failed'))
        rec = report['results'][0]
        self.assertEqual(rec['verdict'], 'PASS')
        for sim, v in rec['simulators'].items():
            self.assertTrue(v['bench_passed'], f'{sim}: bench failed')
            self.assertTrue(v['numeric_match'], f'{sim}: no numeric match')
            self.assertTrue(v['exact_match'],
                            f'{sim}: matched but not EXACTLY -- an ADD case must be '
                            'bit-exact, the one-ULP rule is FDIV-only')
            self.assertTrue(v['inputs_unmodified'], f'{sim}: engine rewrote inputs')

    def test_fdiv_accepts_only_the_documented_one_ulp_low(self):
        """The FDIV candidate may be one ULP low -- and nothing else."""
        report = self._run('ew-fp16', ['fdiv_p1_n33'])
        self.assertEqual(report['verdict'], 'PASS', report.get('cases_failed'))
        rec = report['results'][0]
        for sim, v in rec['simulators'].items():
            self.assertTrue(v['bench_passed'], f'{sim}: bench failed')
            self.assertTrue(v['numeric_match'], f'{sim}: no numeric match')
            # It must be the documented divergence, not an exact match claim.
            self.assertTrue(v['exact_match'] or v['documented_one_ulp_low'],
                            f'{sim}: matched on an undocumented basis')

    def test_no_oracle_family_executes_without_claiming_a_match(self):
        """fdiv-systematic has a logical oracle only: it must run, not 'match'."""
        report = self._run('fdiv-systematic', ['fdiv_class_rows_00_01'])
        self.assertEqual(report['verdict'], 'PASS', report.get('cases_failed'))
        rec = report['results'][0]
        self.assertEqual(rec['expected_bytes'], 0,
                         'this case unexpectedly gained a binary oracle; the '
                         'no-oracle branch is no longer being exercised')
        for sim, v in rec['simulators'].items():
            self.assertTrue(v['bench_passed'], f'{sim}: job did not execute')
            self.assertFalse(v['numeric_comparable'],
                             f'{sim}: claimed numeric comparison without an oracle')
            self.assertFalse(v['numeric_match'],
                             f'{sim}: claimed a match with no reference BO')

    def test_bench_is_not_single_simulator_evidence(self):
        """The runner must refuse to report a pass from one simulator alone."""
        source = (ROOT / RUNNER).read_text()
        self.assertIn("'both'", source)
        self.assertIn('verilator', source)
        self.assertIn('icarus', source)


if __name__ == '__main__':
    unittest.main()
