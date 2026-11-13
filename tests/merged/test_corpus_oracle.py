"""Permanent gate: the corpus comparison must use the DEVICE capture oracle.

Why this gate exists
  The sweep originally compared every conv/GEMM dump against the fixture's
  `expected.bin` and reported:

      gemm_m2_n16_k32: 32 elements, 7 bit-exact, worst |delta|=8.091e+00, FAIL
      gemm_m2_n2_k1  : 4 elements, 2 bit-exact, worst |delta|=1.000e+01, FAIL

  Two multi-row GEMM shapes "exactly half correct" looked like a row-placement
  defect in the engine. It was a COMPARISON defect: `expected.bin` is the
  LOGICAL host repack (m rows x n real columns) while the hardware writes a
  ROW-SCATTERED surface with stride `layout.align_out`. Comparing a surface
  against a logical repack makes exactly row 0 match and every later row appear
  misplaced.

  The proven runners never had this problem because they use the device BO:
    tools/conv/run_conv_simple_axi.py:153  stages `device_out.bin` as expected.hex
    tools/cmac/run_gemm_fp32_axi.py:127    reads `fixture/'device_out.bin'`

What this gate asserts
  1. `run_dispatcher_corpus.compare()` reads `device_out.bin`, not
     `expected.bin`, for the conv-simple and gemm families.
  2. The scatter rule is real and reconstructible: for every GEMM fixture,
     scattering `expected.bin` by `layout.align_out` reproduces the fixture's
     own `device_out.bin` over the manifest's `compared_bytes`. This proves the
     two files differ for a DOCUMENTED layout reason, not because one is wrong.
  3. The conv-simple output base is taken from the fixture manifest, and no
     corpus case places its output BO on top of its weight BO.
  4. The newly pinned C32 1x1 capture is compared against its device BO, not
     reported as `NO DEVICE ORACLE` or compared against the host repack.

Read-only over frozen fixtures. No simulation.
"""
from __future__ import annotations

import json
import struct
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

FX = ROOT / 'tests/conv/fixtures'
SWEEP = ROOT / 'tools/merged/run_dispatcher_corpus.py'
GEMM_CASES = ('gemm_m1_n16_k32', 'gemm_m2_n16_k32', 'gemm_m2_n2_k1',
              'gemm_m4_n32_k64')


def f32(bits: int) -> float:
    return struct.unpack('<f', struct.pack('<I', bits))[0]


class CorpusOracleTests(unittest.TestCase):
    def test_sweep_uses_the_device_capture(self):
        src = SWEEP.read_text()
        body = src[src.index('def compare('):]
        self.assertIn("ref = fx / 'device_out.bin'", body,
                      'the sweep no longer reads the fixture device capture; '
                      'comparing a hardware surface against the logical '
                      'expected.bin reports a "row placement defect" for every '
                      'multi-row GEMM that is actually a comparison defect')
        self.assertNotIn("ref = ROOT / 'tests/conv/fixtures' / case / 'expected.bin'",
                         body,
                          'the sweep is back on the logical repack oracle')

    def test_conv_simple_inventory_keeps_blockers_out_of_dispatch_runs(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location('dispatcher_corpus', SWEEP)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        capdir = ROOT / 'build/rk3588-example-captures/conv-simple/cases'
        inventory = module.case_inventory('conv-simple', capdir)
        blocked = inventory['conv_simple_fp16_3x3_c8_h8_w8_oc16_samepad']
        refused = inventory['conv_simple_fp16_3x3_c16_h18_w18_oc16']
        c32 = inventory['conv_simple_fp16_1x1_c32_h8_w8_oc32']
        self.assertEqual(blocked['status'], 'BLOCKED')
        self.assertEqual(refused['status'], 'READY_DEVICE_CAPTURED_ENGINE_REFUSED')
        self.assertEqual(c32['status'], 'READY')
        # The sweep must skip only the authored BLOCKED status. A captured case
        # that the engine refuses remains runnable and therefore remains a fail
        # until the engine actually supports it.
        src = SWEEP.read_text()
        self.assertIn("row.get('status') == 'BLOCKED'", src)
        self.assertIn("'READY_DEVICE_CAPTURED_ENGINE_REFUSED'", src)

    def test_c32_capture_compares_against_its_device_bo(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location('dispatcher_corpus', SWEEP)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)

        case = 'conv_simple_fp16_1x1_c32_h8_w8_oc32'
        fixture = ROOT / 'build/rk3588-example-captures/conv-simple/cases' / case
        host = (fixture / 'expected.bin').read_bytes()
        words = struct.unpack(f'<{len(host) // 4}I', host)
        with tempfile.TemporaryDirectory() as temp:
            dump = Path(temp) / 'host-oracle-dump.hex'
            dump.write_text(''.join(f'{word:08x}\n' for word in words))
            ok, detail, metrics = module.compare('conv-simple', case, dump)

        self.assertFalse(ok, 'the host-layout output must not pass as device BO')
        self.assertIn('vs device capture', detail)
        self.assertNotIn('NO DEVICE ORACLE', detail)
        self.assertEqual(metrics['oracle'], 'device_out.bin')
        self.assertEqual(metrics['elements'], 2048)
        self.assertGreater(metrics['failures'], 0)

    def test_gemm_scatter_rule_reproduces_the_device_surface(self):
        """`expected.bin` scattered by align_out must equal `device_out.bin`."""
        for case in GEMM_CASES:
            with self.subTest(case=case):
                d = FX / case
                man = json.loads((d / 'manifest.json').read_text())
                lay, cmp_ = man['layout'], man['comparison']
                m, n, ao = lay['m'], lay['n'], lay['align_out']
                nbytes = int(cmp_['compared_bytes'])
                exp = (d / 'expected.bin').read_bytes()
                self.assertEqual(len(exp), m * n * 4,
                                 f'{case}: expected.bin is not m*n fp32 values')
                logical = [struct.unpack('<I', exp[i * 4:i * 4 + 4])[0]
                           for i in range(len(exp) // 4)]
                pred = [0] * (m * ao)
                for k, v in enumerate(logical):
                    r, c = divmod(k, n)
                    pred[r * ao + c] = v
                dev = (d / 'device_out.bin').read_bytes()[:nbytes]
                got = [struct.unpack('<I', dev[i * 4:i * 4 + 4])[0]
                       for i in range(len(dev) // 4)]
                self.assertEqual(len(pred), len(got),
                                 f'{case}: scatter length {len(pred)} != device '
                                 f'words {len(got)} for compared_bytes={nbytes}')
                for i, (a, b) in enumerate(zip(pred, got)):
                    self.assertLessEqual(
                        abs(f32(a) - f32(b)), 1e-5,
                        f'{case}: scattered expected.bin disagrees with the '
                        f'device capture at word {i}: {f32(a)} vs {f32(b)}. '
                        'The two files must differ ONLY by the documented '
                        'row stride; if they disagree numerically the fixtures '
                        'themselves are inconsistent and the oracle choice '
                        'needs re-deciding')

    def test_conv_output_base_comes_from_the_manifest(self):
        from tools.merged.stage_ew_page_case import conv_bank_map
        watch = ('conv_simple_fp16_3x3_c16_h8_w8_oc32',
                 'conv_simple_fp16_5x5_c4_h8_w8_oc16')
        for case in watch:
            with self.subTest(case=case):
                man = json.loads((FX / case / 'manifest.json').read_text())
                want = man['command_stream']['addresses']['out']
                bank = conv_bank_map(
                    ROOT / 'build/rk3588-example-captures/conv-simple/cases' / case)
                self.assertEqual(bank['out'], want,
                                 f'{case}: stager out base {bank["out"]:#x} != '
                                 f'fixture manifest {want:#x}; staging the output '
                                 'anywhere else either silently overwrites the '
                                 'weight BO or makes the result INVISIBLE in the '
                                 'dump')
                self.assertGreaterEqual(
                    bank['out'],
                    bank['weight'] + (FX / case / 'weight.bin').stat().st_size,
                    f'{case}: output BO overlaps the weight BO')

    def test_no_corpus_case_places_output_on_top_of_an_operand(self):
        """Every case the stager accepts must have disjoint BO ranges."""
        for case in sorted(p.name for p in
                           (ROOT / 'build/rk3588-example-captures/conv-simple/cases').iterdir()
                           if p.is_dir()):
            if not (FX / case / 'manifest.json').is_file():
                continue
            man = json.loads((FX / case / 'manifest.json').read_text())
            addrs = man['command_stream']['addresses']
            job = ROOT / 'build/rk3588-example-captures/conv-simple/cases' / case / 'job.json'
            if not job.is_file():
                continue
            sizes = {b['name']: int(b.get('size', 0))
                     for b in json.loads(job.read_text())['buffers']}
            ranges = []
            for name, base in addrs.items():
                key = {'out': 'out', 'output': 'out'}.get(name, name)
                ranges.append((name, int(base), int(base) + sizes.get(key, 0)))
            for i in range(len(ranges)):
                for j in range(i + 1, len(ranges)):
                    a, b = ranges[i], ranges[j]
                    self.assertFalse(a[1] < b[2] and b[1] < a[2],
                                     f'{case}: {a[0]} [{a[1]:#x},{a[2]:#x}) overlaps '
                                     f'{b[0]} [{b[1]:#x},{b[2]:#x}) in the captured '
                                     'placement')


if __name__ == '__main__':
    unittest.main()
