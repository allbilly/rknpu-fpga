"""Stage 2 gate: INT8 integer MAC/bias/requant core, complete-BO byte-exact.

For each READY capture: stage with --int8-bias, build the memory image from the
staged input/weight/bias words, feed the patched 70-QWORD command through the
Stage 1 decoder, run the core, and compare the dumped output BO to expected.bin.
No hardware.
"""
from __future__ import annotations

import pathlib
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
RTL = [
    ROOT / 'rtl/cmac/experimental/runtime/rk_conv_int8_decode.sv',
    ROOT / 'rtl/cmac/experimental/runtime/rk_conv_int8_core.sv',
]
TB = ROOT / 'tests/conv/tb_conv_int8_core.sv'
CASES = (
    'simple_conv_int8_5x5_c8_h8_w8_oc32',
    'simple_conv_int8_depthwise_3x3_c64_h8_w8_oc64_g64',
)


class ConvInt8CoreTests(unittest.TestCase):
    TB = TB
    RTL = RTL
    MARKER = 'PASS_CONV_INT8_CORE'
    TOP = 'tb_conv_int8_core'

    @classmethod
    def setUpClass(cls):
        cls.tmp = pathlib.Path(tempfile.mkdtemp(prefix='int8-core-'))
        cls.vectors = {}
        for index, case in enumerate(CASES):
            stage = cls.tmp / f'stage{index}'
            stage.mkdir()
            subprocess.run(
                [sys.executable, str(ROOT / 'tools/merged/stage_ew_page_case.py'),
                 '--family', 'conv-simple', '--case', case,
                 '--out-dir', str(stage), '--int8-bias'],
                cwd=ROOT, check=True, capture_output=True, timeout=300)
            meta = __import__('json').loads((stage / f'{case}_meta.json').read_text())
            buffers = {row['name']: row for row in meta['buffers']}
            memory = []
            for name in ('input', 'weight', 'bias'):
                row = buffers[name]
                bank = int(row['bank'], 16)
                words = [int(x, 16) for x in pathlib.Path(row['hex']).read_text().split()]
                for offset, word in enumerate(words):
                    memory.append((bank // 2 + 2 * offset, word & 0xFFFF))
                    memory.append((bank // 2 + 2 * offset + 1, (word >> 16) & 0xFFFF))
            mem_file = stage / 'memory.hex'
            mem_file.write_text(''.join(
                f'@{address:04x}\n{word:04x}\n' for address, word in memory))
            cmd_words = [int(x, 16) for x in
                         pathlib.Path(meta['cmd_hex']).read_text().split()]
            qwords = [cmd_words[i] | (cmd_words[i + 1] << 32)
                      for i in range(0, len(cmd_words), 2)]
            cmd_file = stage / 'command.hex'
            cmd_file.write_text(''.join(f'{word:016x}\n' for word in qwords))
            expected = (ROOT / 'build/rk3588-example-captures/conv-simple/cases' /
                        case / 'expected.bin').read_bytes()
            cls.vectors[case] = {
                'mem': mem_file, 'cmd': cmd_file,
                'out_base': int(buffers['out']['bank'], 16),
                'out_bytes': len(expected), 'expected': expected,
            }

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def _run(self, simulator: str):
        for case, vec in self.vectors.items():
            with self.subTest(case=case, simulator=simulator):
                out = self.tmp / f'{case}-{simulator}.out'
                if simulator == 'iverilog':
                    image = self.tmp / f'{case}.vvp'
                    compiled = subprocess.run(
                        ['iverilog', '-g2012', '-s', self.TOP,
                         '-o', str(image), str(self.TB)] + [str(path) for path in self.RTL],
                        cwd=ROOT, capture_output=True, text=True, timeout=120)
                    self.assertEqual(compiled.returncode, 0, compiled.stderr[-3000:])
                    run = subprocess.run(
                        ['vvp', str(image), f'+MEM={vec["mem"]}',
                         f'+CMD={vec["cmd"]}', f'+OUT={out}',
                         f'+OUT_BYTES={vec["out_bytes"]}'],
                        cwd=ROOT, capture_output=True, text=True, timeout=300)
                else:
                    obj = self.tmp / f'obj-{case}'
                    compiled = subprocess.run(
                        ['verilator', '--binary', '--timing', '--assert', '-Wno-fatal',
                         '--top-module', self.TOP, '--Mdir', str(obj),
                         '-o', 'sim', str(self.TB)] + [str(path) for path in self.RTL],
                        cwd=ROOT, capture_output=True, text=True, timeout=600)
                    self.assertEqual(compiled.returncode, 0, compiled.stdout[-4000:])
                    run = subprocess.run(
                        [str(obj / 'sim'), f'+MEM={vec["mem"]}',
                         f'+CMD={vec["cmd"]}', f'+OUT={out}',
                         f'+OUT_BYTES={vec["out_bytes"]}'],
                        cwd=ROOT, capture_output=True, text=True, timeout=300)
                text = run.stdout + run.stderr
                self.assertEqual(run.returncode, 0, text[-4000:])
                self.assertIn(self.MARKER, text)
                self.assertNotIn(self.MARKER.replace('PASS', 'FAIL'), text)
                got = bytes(int(line, 16) for line in out.read_text().split())
                self.assertEqual(len(got), len(vec['expected']))
                bad = [i for i, (a, b) in enumerate(zip(got, vec['expected'])) if a != b]
                self.assertEqual(bad, [], f'{case}: {len(bad)} mismatches, first {bad[:5]}')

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


class ConvInt8EngineTests(ConvInt8CoreTests):
    TB = ROOT / 'tests/conv/tb_conv_int8_engine.sv'
    RTL = RTL + [ROOT / 'rtl/cmac/experimental/runtime/rk_conv_int8_engine.sv']
    MARKER = 'PASS_CONV_INT8_ENGINE'
    TOP = 'tb_conv_int8_engine'
