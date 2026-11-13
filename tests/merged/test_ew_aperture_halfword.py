"""EW aperture halfword defect: permanent both-simulator gate.

Guards the defect documented in
`build/unified-image/EW_APERTURE_HALFWORD_DEFECT_20261112.md`: `rk_ew_aperture`
presented a 32-bit AXI4-Lite slave but drove each bank with `hwdata_q[15:0]` and
an unchanged address, so it performed ONE 16-bit halfword transaction per 32-bit
beat and SILENTLY DISCARDED every high halfword. Its header claimed it used the
reviewed `rk_axil_mem_bridge`; it instantiated none. A 4096-byte EW operand staged
through it would have contained 2048 bytes of real data and no fault would have
been raised -- the worst failure mode in this project.

The fix instantiates the reviewed `rk_axil_mem_bridge` per bank, exactly as the
proven ew-int aperture does (`rtl/rk_ew_int_aperture.sv:233-250`).

This test refuses to call it fixed unless BOTH simulators agree, because an
earlier version of a similar bench passed in Icarus and hung in Verilator.

No Vivado, no synthesis, no hardware.
"""
from __future__ import annotations

import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

BENCH = 'tests/tb_ew_aperture_halfword.sv'
SOURCES = ('rtl/rk_ew_aperture.sv', 'rtl/rk_axil_mem_bridge.sv', 'rtl/rk_bram.sv')
TOP = 'tb_ew_aperture'
PASS_MARK = 'PASS_EW_APERTURE_HALFWORD_BENCH'
EXPECTED_CHECKS = 16


class EWApertureHalfwordTests(unittest.TestCase):
    def assert_result(self, output: str, label: str) -> None:
        self.assertIn(PASS_MARK, output, f'{label} did not pass:\n{output}')
        match = re.search(r'BENCH_SUMMARY checks=(\d+) failures=(\d+)', output)
        self.assertIsNotNone(match, f'{label} printed no summary:\n{output}')
        checks, failures = int(match.group(1)), int(match.group(2))
        self.assertEqual(failures, 0, f'{label}: {failures} failing checks\n{output}')
        self.assertEqual(checks, EXPECTED_CHECKS, f'{label}: ran {checks} checks')

    @unittest.skipUnless(shutil.which('iverilog') and shutil.which('vvp'),
                         'Icarus Verilog toolchain not installed')
    def test_under_icarus(self):
        with tempfile.TemporaryDirectory(prefix='ew-ap-iv-') as tmp:
            binary = Path(tmp) / 'b.vvp'
            compiled = subprocess.run(
                [shutil.which('iverilog'), '-g2012', '-o', str(binary), '-s', TOP,
                 ] + [str(ROOT / s) for s in SOURCES] + [str(ROOT / BENCH)],
                cwd=ROOT, capture_output=True, text=True, timeout=300)
            self.assertEqual(compiled.returncode, 0, compiled.stderr[-2000:])
            ran = subprocess.run([shutil.which('vvp'), str(binary)], cwd=ROOT,
                                 capture_output=True, text=True, timeout=600)
            self.assert_result(ran.stdout + ran.stderr, 'Icarus')

    @unittest.skipUnless(shutil.which('verilator'), 'Verilator not installed')
    def test_under_verilator(self):
        with tempfile.TemporaryDirectory(prefix='ew-ap-vl-') as tmp:
            obj = Path(tmp) / 'obj'
            compiled = subprocess.run(
                [shutil.which('verilator'), '--binary', '--timing', '--assert',
                 '-Wall', '-Wno-fatal', '--timescale', '1ns/1ps', '-j', '2',
                 '--top-module', TOP, '--Mdir', str(obj), '-o', 'sim',
                 ] + [str(ROOT / s) for s in SOURCES] + [str(ROOT / BENCH)],
                cwd=ROOT, capture_output=True, text=True, timeout=900)
            self.assertEqual(compiled.returncode, 0, compiled.stdout[-3000:])
            ran = subprocess.run([str(obj / 'sim')], cwd=ROOT, capture_output=True,
                                 text=True, timeout=600)
            self.assert_result(ran.stdout + ran.stderr, 'Verilator')

    def test_source_no_longer_truncates_to_halfword(self):
        """Structural guard: the defect's exact signature must be gone.

        The old code drove the bank with `hwdata_q[15:0]` and no bridge. Assert
        both that the bridge IS instantiated and that the truncating expression is
        absent -- so a future edit cannot silently reintroduce the bug.
        """
        source = (ROOT / 'rtl/rk_ew_aperture.sv').read_text()
        self.assertIn('rk_axil_mem_bridge', source,
                      'rk_ew_aperture no longer instantiates the reviewed bridge')
        self.assertNotIn('bank_req_wdata[g*16 +: 16] = (hstate_q != H_IDLE) ? hwdata_q[15:0]',
                         source,
                         'the halfword-truncating expression is back in the source')
        self.assertNotIn('logic [31:0] haddr_q, hwdata_q;', source,
                         'the hand-rolled 32-bit host registers are back')


if __name__ == '__main__':
    unittest.main()
