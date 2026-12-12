"""Directed RKOP PAGE_INDEX contract gate (no full top)."""
from __future__ import annotations
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RTL = ROOT / 'rtl/rk_op_dispatch.sv'
TB = ROOT / 'tests/tb_op_dispatch_page.sv'


class OpDispatchPageSelectorTests(unittest.TestCase):
    def _run(self, simulator: str):
        with tempfile.TemporaryDirectory(prefix='page-sel-') as tmp:
            tmp = Path(tmp)
            if simulator == 'iverilog':
                binary = tmp / 'sim.vvp'
                c = subprocess.run(
                    ['iverilog', '-g2012', '-s', 'tb_op_dispatch_page',
                     '-o', str(binary), str(RTL), str(TB)],
                    cwd=ROOT, capture_output=True, text=True, timeout=300)
                self.assertEqual(c.returncode, 0, c.stderr[-3000:])
                run = subprocess.run(['vvp', str(binary)], cwd=ROOT,
                                     capture_output=True, text=True, timeout=300)
            else:
                obj = tmp / 'obj'
                c = subprocess.run(
                    ['verilator', '--binary', '--timing', '--assert', '-Wno-fatal',
                     '--timescale', '1ns/1ps', '--top-module', 'tb_op_dispatch_page',
                     '--Mdir', str(obj), '-o', 'sim', str(RTL), str(TB)],
                    cwd=ROOT, capture_output=True, text=True, timeout=1200)
                self.assertEqual(c.returncode, 0, c.stdout[-4000:])
                run = subprocess.run([str(obj / 'sim')], cwd=ROOT,
                                     capture_output=True, text=True, timeout=300)
            text = run.stdout + run.stderr
            self.assertEqual(run.returncode, 0, text[-3000:])
            self.assertIn('PASS_OP_DISPATCH_PAGE checks=', text)
            self.assertNotIn('FAIL_OP_DISPATCH_PAGE', text)

    def test_under_icarus(self):
        if not (shutil.which('iverilog') and shutil.which('vvp')):
            self.skipTest('Icarus toolchain not installed')
        self._run('iverilog')

    def test_under_verilator(self):
        if not shutil.which('verilator'):
            self.skipTest('Verilator not installed')
        self._run('verilator')


if __name__ == '__main__':
    unittest.main()
