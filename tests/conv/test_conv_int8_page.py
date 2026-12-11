"""Stage 3b gate: the real conv page executes the two INT8 captures.

Each case is staged with ``--int8-bias``; the staged input/weight/bias BOs and
the canonical 70-QWORD command stream are written into one 64 KiB memory image.
The page is driven through its AXI4-Lite registers, fetches the stream, selects
the INT8 family from the declared 70-QWORD length, runs the integer engine, and
the complete output BO is compared byte-exactly to ``expected.bin``.

No hardware, no bitstream.
"""
from __future__ import annotations

import json
import pathlib
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
TB = ROOT / 'tests/conv/tb_conv_int8_page.sv'
STUBS = ROOT / 'tests/merged/merged_primitive_stubs.sv'
FP16_STUB = ROOT / 'tests/conv/rk_conv_runtime_core_stub.sv'
CMD_BASE = 0xE900
CASES = (
    'simple_conv_int8_5x5_c8_h8_w8_oc32',
    'simple_conv_int8_depthwise_3x3_c64_h8_w8_oc64_g64',
)


def _page_sources() -> list[pathlib.Path]:
    """The page's dependency closure (real FP16 core, INT8 engine, vendor cells)."""
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        'run_page_contract', ROOT / 'tests/conv/runtime/run_page_contract.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return [ROOT / name for name in module.SOURCES
            if not name.endswith('tb_page_axi_contract.sv')]


def sources() -> list[str]:
    return [str(path) for path in _page_sources()]


def stub_sources() -> list[str]:
    """Same page, but the idle FP16 CMAC array is replaced by a test-only stub."""
    return [str(path) for path in _page_sources()
            if path.name != 'rk_conv_runtime_core.sv'] + [str(FP16_STUB)]


def words_to_bytes(words: list[int]) -> bytes:
    return b''.join(struct.pack('<I', word) for word in words)


class ConvInt8PageTests(unittest.TestCase):
    SOURCE_FN = staticmethod(sources)
    # The real FP16 CMAC array makes an Icarus INT8 page run take hours (the
    # idle array is evaluated every cycle). The stub subclass enables Icarus;
    # the real-core Icarus FP16 path is covered by tb_page_axi_contract.
    ALLOW_ICARUS = False

    @classmethod
    def setUpClass(cls):
        cls.tmp = pathlib.Path(tempfile.mkdtemp(prefix='int8-page-'))
        cls.vectors = {}
        for index, case in enumerate(CASES):
            stage = cls.tmp / f'stage{index}'
            stage.mkdir()
            subprocess.run(
                [sys.executable, str(ROOT / 'tools/merged/stage_ew_page_case.py'),
                 '--family', 'conv-simple', '--case', case,
                 '--out-dir', str(stage), '--int8-bias'],
                cwd=ROOT, check=True, capture_output=True, timeout=300)
            meta = json.loads((stage / f'{case}_meta.json').read_text())
            buffers = {row['name']: row for row in meta['buffers']}
            memory = bytearray(65536)
            for name in ('input', 'weight', 'bias'):
                row = buffers[name]
                base = int(row['bank'], 16)
                words = [int(x, 16) for x in pathlib.Path(row['hex']).read_text().split()]
                data = words_to_bytes(words)
                memory[base:base + len(data)] = data
            cmd_words = [int(x, 16) for x in
                         pathlib.Path(meta['cmd_hex']).read_text().split()]
            cmd = words_to_bytes(cmd_words)
            memory[CMD_BASE:CMD_BASE + len(cmd)] = cmd
            mem_file = stage / 'memory.hex'
            mem_file.write_text(''.join(
                f'@{(address >> 1):04x}\n{int.from_bytes(memory[address:address + 2], "little"):04x}\n'
                for address in range(0, 65536, 2)))
            expected = (ROOT / 'build/rk3588-example-captures/conv-simple/cases' /
                        case / 'expected.bin').read_bytes()
            out_base = int(buffers['out']['bank'], 16)
            cls.vectors[case] = {
                'mem': mem_file, 'out_base': out_base,
                'out_bytes': len(expected), 'expected': expected,
            }

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def _run(self, simulator: str):
        srcs = self.SOURCE_FN()
        for case, vec in self.vectors.items():
            with self.subTest(case=case, simulator=simulator):
                out = self.tmp / f'{case}-{simulator}.out'
                if simulator == 'iverilog':
                    image = self.tmp / f'{case}.vvp'
                    compiled = subprocess.run(
                        ['iverilog', '-g2012', '-DDESIGNWARE_NOEXIST',
                         '-Itests', '-Irtl/vendor/nvdla', '-s', 'tb_conv_int8_page',
                         '-o', str(image), str(STUBS), *srcs, str(TB)],
                        cwd=ROOT, capture_output=True, text=True, timeout=180)
                    self.assertEqual(compiled.returncode, 0, compiled.stderr[-3000:])
                    run = subprocess.run(
                        ['vvp', str(image), f'+MEM={vec["mem"]}',
                         f'+OUT={out}', f'+OUT_BASE={vec["out_base"]:x}',
                         f'+OUT_BYTES={vec["out_bytes"]}'],
                        cwd=ROOT, capture_output=True, text=True, timeout=3600)
                else:
                    obj = self.tmp / f'obj-{case}'
                    compiled = subprocess.run(
                        ['verilator', '--binary', '--timing', '-Wno-fatal',
                         '--timescale', '1ns/1ps', '-j', '2',
                         '--top-module', 'tb_conv_int8_page', '--Mdir', str(obj),
                         '-o', 'sim', '-DDESIGNWARE_NOEXIST',
                         '-Itests', '-Irtl/vendor/nvdla',
                         str(STUBS), *srcs, str(TB)],
                        cwd=ROOT, capture_output=True, text=True, timeout=1800)
                    self.assertEqual(compiled.returncode, 0, compiled.stdout[-4000:])
                    run = subprocess.run(
                        [str(obj / 'sim'), f'+MEM={vec["mem"]}',
                         f'+OUT={out}', f'+OUT_BASE={vec["out_base"]:x}',
                         f'+OUT_BYTES={vec["out_bytes"]}'],
                        cwd=ROOT, capture_output=True, text=True, timeout=3600)
                text = run.stdout + run.stderr
                self.assertEqual(run.returncode, 0, text[-4000:])
                self.assertIn('PASS_CONV_INT8_PAGE', text)
                self.assertNotIn('FAIL_CONV_INT8_PAGE', text)
                got = bytes(int(line, 16) for line in out.read_text().split())
                self.assertEqual(len(got), len(vec['expected']))
                bad = [i for i, (a, b) in enumerate(zip(got, vec['expected'])) if a != b]
                self.assertEqual(bad, [], f'{case}: {len(bad)} mismatches, first {bad[:5]}')

    def test_under_icarus(self):
        if not self.ALLOW_ICARUS:
            self.skipTest('real FP16 CMAC array makes the Icarus page run impractically long; '
                          'use ConvInt8PageStubTests for the fast Icarus page gate')
        if not (shutil.which('iverilog') and shutil.which('vvp')):
            self.skipTest('Icarus toolchain not installed')
        self._run('iverilog')

    def test_under_verilator(self):
        if not shutil.which('verilator'):
            self.skipTest('Verilator not installed')
        self._run('verilator')


if __name__ == '__main__':
    unittest.main()


class ConvInt8PageStubTests(ConvInt8PageTests):
    """Fast page wiring gate with the idle FP16 CMAC array stubbed out."""
    SOURCE_FN = staticmethod(stub_sources)
    ALLOW_ICARUS = True
