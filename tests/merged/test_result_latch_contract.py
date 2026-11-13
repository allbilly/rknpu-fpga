"""RETIRED 2026-11-13 — FINDING 7 is fixed; the limitation this file pinned is gone.

This file asserted the THREE facts that produced the one-job-per-GEMM-slot
limitation:

  A. `rk_op_dispatch_sequencer` only ever wrote COMMAND=1 (never acknowledge);
  B. `rk_cmac_job_control` gates its registers on `!result_valid`, cleared only
     by COMMAND=2;
  C. the top had no acknowledge path.

Its own failure message said: "THE SEQUENCER NOW ISSUES COMMAND=2. FINDING 7 may
be FIXED -- replace this limitation gate with a POSITIVE test that dispatches the
same op twice and requires both jobs to complete." That is what happened:

  * rtl/rk_op_dispatch_sequencer.sv now issues a five-step sequence beginning
    with COMMAND=2 (acknowledge) and tolerates its refusal ONLY on step 0, with
    the target contract cited inline;
  * the replacement gate is `tests/merged/test_op_dispatch_gemm_repeat.py`:
    two descriptors on slot 1, both must complete, with the acknowledge proved
    ACCEPTED for job 2 and REFUSED for job 1, and bit-identical numerics.

Nothing here is asserted any more, because there is nothing left to assert:
keeping the old assertions would now FAIL by design, and keeping them passing
would require weakening them to `assertNotIn('step_data = 32\'d2', ...)`, which
is the opposite of the truth.

The evidence for the fix lives in:
  build/unified-image/NEXT_ACK_PRESTEP_DESIGN_20261113.md   (the design)
  tests/merged/test_op_dispatch_gemm_repeat.py               (the proof)
  build/unified-image/ROUND31_BUILD_RESULT_20261113.md §10   (the gate swap)
"""
import unittest


class FindingSevenFixed(unittest.TestCase):
    def test_the_replacement_gate_exists(self):
        """A retirement that leaves no successor is a deletion. Verify the
        successor is present and still asserts the positive case."""
        from pathlib import Path
        successor = Path(__file__).with_name('test_op_dispatch_gemm_repeat.py')
        self.assertTrue(successor.is_file(),
                        'the positive repeat-dispatch gate is missing; FINDING 7 '
                        'would have no regression test')
        text = successor.read_text()
        self.assertIn('PASS_OP_DISPATCH_GEMM_REPEAT', text)
        self.assertIn('acknowledge', text.lower(),
                      'the successor no longer asserts the acknowledge path')
        bench = successor.with_name('..').with_name('..') / 'tb_op_dispatch_gemm_repeat.sv'
        self.assertTrue(bench.is_file(),
                        'the repeat bench itself is missing')
        self.assertIn('job 2 completed with RESULT_CODE=0x00', bench.read_text(),
                      'the bench no longer asserts that the SECOND descriptor '
                      'completes -- it would not catch FINDING 7 regressing')

    def test_the_sequencer_really_does_acknowledge_now(self):
        """Belt-and-braces: the retirement is only valid while the fix is in."""
        import re
        from pathlib import Path
        root = Path(__file__).resolve().parents[2]
        code = (root / 'rtl/rk_op_dispatch_sequencer.sv').read_text()
        code = re.sub(r'//[^\n]*', '', code)
        self.assertRegex(code, r'CMD_ACKNOWLEDGE',
                         'the sequencer no longer has an acknowledge command; '
                         'FINDING 7 has regressed, so the retirement is invalid '
                         'and the limitation gate must be restored')
        self.assertRegex(code, r"STEP_ACK\s*=\s*3'd0",
                         'the acknowledge is not step 0')


if __name__ == '__main__':
    unittest.main()
