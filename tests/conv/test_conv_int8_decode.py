"""Stage 1 gate: 70-QWORD INT8 decoder + directed negatives.

Both READY capture commands must decode to the pinned geometry/requant fields;
wrong tag, wrong length, nonzero padding and unsupported shape must fail closed.
No hardware.
"""
from __future__ import annotations

import pathlib
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
RTL = ROOT / 'rtl/cmac/experimental/runtime/rk_conv_int8_decode.sv'
TB = ROOT / 'tests/conv/tb_conv_int8_decode.sv'
CASES = {
    'a': 'simple_conv_int8_5x5_c8_h8_w8_oc32',
    'b': 'simple_conv_int8_depthwise_3x3_c64_h8_w8_oc64_g64',
}


class ConvInt8DecodeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = pathlib.Path(tempfile.mkdtemp(prefix='int8-decode-'))
        for tag, case in CASES.items():
            raw = (ROOT / 'build/rk3588-example-captures/conv-simple/cases' /
                   case / 'regcmd.bin').read_bytes()
            words = struct.unpack('<70Q', raw)
            (cls.tmp / f'{tag}.hex').write_text(
                ''.join(f'{word:016x}\n' for word in words))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def _run(self, text: str):
        self.assertIn('PASS_CONV_INT8_DECODE', text)
        self.assertNotIn('FAIL_CONV_INT8_DECODE', text)
        self.assertRegex(text, r'PASS_CONV_INT8_DECODE checks=\d+')
        self.assertIn('checks=383', text)

    def test_under_icarus(self):
        if not (shutil.which('iverilog') and shutil.which('vvp')):
            self.skipTest('Icarus toolchain not installed')
        image = self.tmp / 'dec.vvp'
        compiled = subprocess.run(
            ['iverilog', '-g2012', '-s', 'tb_conv_int8_decode', '-o', str(image),
             str(TB), str(RTL)], cwd=ROOT, capture_output=True, text=True, timeout=120)
        self.assertEqual(compiled.returncode, 0, compiled.stderr[-3000:])
        run = subprocess.run(
            ['vvp', str(image), f'+CMD_A={self.tmp / "a.hex"}',
             f'+CMD_B={self.tmp / "b.hex"}'],
            cwd=ROOT, capture_output=True, text=True, timeout=120)
        self.assertEqual(run.returncode, 0, (run.stdout + run.stderr)[-3000:])
        self._run(run.stdout + run.stderr)

    def test_under_verilator(self):
        if not shutil.which('verilator'):
            self.skipTest('Verilator not installed')
        obj = self.tmp / 'obj'
        compiled = subprocess.run(
            ['verilator', '--binary', '--timing', '--assert', '-Wno-fatal',
             '--top-module', 'tb_conv_int8_decode', '--Mdir', str(obj), '-o', 'sim',
             str(TB), str(RTL)], cwd=ROOT, capture_output=True, text=True, timeout=600)
        self.assertEqual(compiled.returncode, 0, compiled.stdout[-4000:])
        run = subprocess.run(
            [str(obj / 'sim'), f'+CMD_A={self.tmp / "a.hex"}',
             f'+CMD_B={self.tmp / "b.hex"}'],
            cwd=ROOT, capture_output=True, text=True, timeout=120)
        self.assertEqual(run.returncode, 0, (run.stdout + run.stderr)[-3000:])
        self._run(run.stdout + run.stderr)


if __name__ == '__main__':
    unittest.main()
