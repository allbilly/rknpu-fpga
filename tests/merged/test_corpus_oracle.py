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
    def test_report_denominator_is_recomputed_from_all_manifests(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location('dispatcher_corpus', SWEEP)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)

        summary = module.corpus_inventory_summary()
        manifests = ROOT / 'build/rk3588-example-captures'
        entries = 0
        numeric = 0
        execution_only = 0
        status_counts = {}
        for family in module.MANIFEST_FAMILIES:
            rows = json.loads((manifests / family / 'manifest.json').read_text())['cases']
            entries += len(rows)
            for row in rows:
                status = row.get('status', 'UNSPECIFIED')
                status_counts[status] = status_counts.get(status, 0) + 1
                if status == 'BLOCKED':
                    continue
                if family == 'fdiv-systematic' or row.get('oracle') == 'none':
                    execution_only += 1
                else:
                    numeric += 1

        self.assertEqual(summary['total_entries'], entries)
        self.assertEqual(summary['numeric_comparable_cases'], numeric)
        self.assertEqual(summary['execution_only_cases'], execution_only)
        self.assertEqual(summary['statuses'], status_counts)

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
        self.assertEqual(refused['status'], 'READY')
        self.assertEqual(c32['status'], 'READY')
        # The 324-pixel runtime decoder promotion moved this captured case from
        # READY_DEVICE_CAPTURED_ENGINE_REFUSED to READY; the hardware replay on
        # 39becf93 compared 4096/4096 elements bit-exact. The sweep still keeps
        # the historical status in its accepted list for older manifests, but a
        # BLOCKED entry is still the only authored skip.
        src = SWEEP.read_text()
        self.assertIn("row.get('status') == 'BLOCKED'", src)
        self.assertIn("'READY_DEVICE_CAPTURED_ENGINE_REFUSED'", src)

    def test_dispatch_inventory_preserves_manifest_only_blockers(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location('dispatcher_corpus', SWEEP)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)

        for family, capture_family, expected, blocked in (
                ('ew-int', 'ew-int', 18, 3),
                ('pooling', 'pooling', 21, 2)):
            with self.subTest(family=family):
                capdir = (ROOT / 'build/rk3588-example-captures' /
                          capture_family / 'cases')
                inventory = module.case_inventory(family, capdir)
                self.assertEqual(len(inventory), expected)
                self.assertEqual(sum(row['status'] == 'BLOCKED'
                                     for row in inventory.values()), blocked)

    def test_sweep_acceptance_keeps_skips_in_manifest_denominator(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location('dispatcher_corpus', SWEEP)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)

        partial = module.sweep_acceptance(total=3, passed=2, skipped=1)
        self.assertEqual(partial['total'], 3)
        self.assertEqual(partial['runnable_total'], 2)
        self.assertTrue(partial['runnable_passed'])
        self.assertFalse(partial['configured_passed'])
        self.assertEqual(partial['acceptance_status'],
                         'RUNNABLE_CASES_PASS_WITH_SKIPS_NOT_FULL_CORPUS')
        failed = module.sweep_acceptance(total=3, passed=1, skipped=1)
        self.assertFalse(failed['runnable_passed'])

    def test_pool_complete_bo_and_precision(self):
        from tools.merged import run_dispatcher_corpus as corpus

        cases = json.loads((ROOT / 'build/rk3588-example-captures/pooling/'
                            'manifest.json').read_text())['ready_cases']
        with tempfile.TemporaryDirectory() as temp:
            dump = Path(temp) / 'pool.hex'

            def check(payload):
                dump.write_text(''.join(f'{word:08x}\n' for word, in
                                        struct.iter_unpack('<I', payload)))
                return corpus.compare('pooling', case, dump)

            for case in cases:
                with self.subTest(case=case):
                    fx = ROOT / 'tests/ppu_pooling/fixtures' / case
                    ref = fx / 'expected.bin'
                    data = (ref if ref.exists() else fx / 'device_out.bin').read_bytes()
                    ok, message, metrics = check(data)
                    self.assertTrue(ok, message)
                    if case.startswith('int8_'):
                        self.assertEqual(metrics['lanes'], 32 if '_c32_' in case else 16)
                    # NaN as FP16 used to compare equal even for integer bytes.
                    self.assertFalse(check(b'\x01\x7e' + data[2:])[0])
                    for offset in ([16, 32, 47, 4095] if '_index_' in case else [4095]):
                        changed = bytearray(data)
                        changed[offset] ^= 1
                        self.assertFalse(check(changed)[0], (case, offset))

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

    def test_c32_fp32_untouched_tail_is_byte_exact(self):
        """Computed-value tolerance must not admit a write into the BO tail."""
        import importlib.util
        spec = importlib.util.spec_from_file_location('dispatcher_corpus', SWEEP)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)

        case = 'conv_simple_fp16_1x1_c32_h8_w8_oc32'
        fixture = ROOT / 'build/rk3588-example-captures/conv-simple/cases' / case
        device = (fixture / 'device_out.bin').read_bytes()
        self.assertEqual(len(device), 8192)
        self.assertEqual(device[6144:], bytes(8192 - 6144))

        with tempfile.TemporaryDirectory() as temp:
            dump = Path(temp) / 'exact-device-dump.hex'
            words = struct.unpack(f'<{len(device) // 4}I', device)
            dump.write_text(''.join(f'{word:08x}\n' for word in words))
            ok, _, metrics = module.compare('conv-simple', case, dump)
            self.assertTrue(ok)
            self.assertEqual(metrics['untouched_tail_byte_mismatches'], 0)

            dump.write_text('7fc00000\n' + ''.join(f'{word:08x}\n' for word in words[1:]))
            self.assertFalse(module.compare('conv-simple', case, dump)[0])

            # A small finite FP32 value is within the 0.001 arithmetic
            # tolerance, but bytes in this untouched tail must still fail.
            words = list(words)
            words[6144 // 4] = struct.unpack('<I', struct.pack('<f', 1e-5))[0]
            dump.write_text(''.join(f'{word:08x}\n' for word in words))
            ok, detail, metrics = module.compare('conv-simple', case, dump)

        self.assertFalse(ok)
        self.assertIn('failures=0', detail)
        self.assertIn('untouched-tail byte mismatches=4', detail)
        self.assertEqual(metrics['untouched_tail_byte_mismatches'], 4)

    def test_conv_comparison_rejects_short_or_oversized_bo_dumps(self):
        """A matching prefix is not evidence for a complete output BO."""
        import importlib.util
        spec = importlib.util.spec_from_file_location('dispatcher_corpus', SWEEP)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)

        case = 'conv_simple_fp16_1x1_c32_h8_w8_oc32'
        fixture = ROOT / 'build/rk3588-example-captures/conv-simple/cases' / case
        device = (fixture / 'device_out.bin').read_bytes()
        with tempfile.TemporaryDirectory() as temp:
            dump = Path(temp) / 'surface.hex'

            def write(payload):
                words = struct.unpack(f'<{len(payload) // 4}I', payload)
                dump.write_text(''.join(f'{word:08x}\n' for word in words))

            write(device)
            ok, _, _ = module.compare('conv-simple', case, dump)
            self.assertTrue(ok)

            write(device[:-4])
            ok, detail, _ = module.compare('conv-simple', case, dump)
            self.assertFalse(ok)
            self.assertIn('complete BO dump 8188 B != device BO 8192 B', detail)

            write(device + bytes(4))
            ok, detail, _ = module.compare('conv-simple', case, dump)
            self.assertFalse(ok)
            self.assertIn('complete BO dump 8196 B != device BO 8192 B', detail)

    def test_staged_hashes_accepts_prefix_files_from_case_stager(self):
        """The stager emits siblings named <case>_*.hex, not a case directory."""
        import importlib.util
        spec = importlib.util.spec_from_file_location('dispatcher_corpus', SWEEP)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            stem = root / 'case-a'
            payloads = {
                'case-a_meta.json': b'{"case":"case-a"}\n',
                'case-a_a_words.hex': b'00003c00\n',
                'case-a_cmd_words.hex': b'0000000000000000\n',
                'case-b_meta.json': b'{"case":"case-b"}\n',
            }
            for name, data in payloads.items():
                (root / name).write_bytes(data)

            got = module.staged_hashes(stem)
            self.assertEqual(set(got), {
                'case-a_meta.json', 'case-a_a_words.hex', 'case-a_cmd_words.hex'})
            self.assertNotIn('case-b_meta.json', got)
            self.assertEqual(got['case-a_a_words.hex'],
                             module.sha_file(root / 'case-a_a_words.hex'))

    def test_conv_dump_span_comes_from_declared_staged_output_bo(self):
        """Never infer the transport length from whichever oracle is present."""
        import importlib.util
        spec = importlib.util.spec_from_file_location('dispatcher_corpus', SWEEP)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            stem = root / 'small-conv'
            metadata = stem.with_name('small-conv_meta.json')
            metadata.write_text(json.dumps({
                'buffers': [
                    {'name': 'input', 'bytes': 4096},
                    {'name': 'out', 'bytes': 512},
                ],
            }))
            self.assertEqual(module.staged_buffer_bytes(stem, 'out'), 512)
            self.assertEqual(module.staged_buffer_bytes(stem, 'input'), 4096)

            metadata.write_text(json.dumps({'buffers': [
                {'name': 'out', 'bytes': 512},
                {'name': 'out', 'bytes': 1024},
            ]}))
            with self.assertRaisesRegex(ValueError, 'found \\[512, 1024\\]'):
                module.staged_buffer_bytes(stem, 'out')

        runner = SWEEP.read_text()
        bench = (ROOT / 'tests/tb_op_dispatch_conv.sv').read_text()
        self.assertIn("f'+OUTBYTES={staged_buffer_bytes(stem, \"out\")}'", runner)
        self.assertIn('k2 < output_bytes / 4', bench)

    def test_ewint_dispatch_comparison_uses_full_bo_mask(self):
        """Assert every masked byte, including expected zero-valued lanes."""
        import importlib.util
        spec = importlib.util.spec_from_file_location('dispatcher_corpus', SWEEP)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)

        case = 'int16_add_c8_w1'
        fixture = ROOT / 'build/rk3588-example-captures/ew-int/cases' / case
        expected = (fixture / 'expected.bin').read_bytes()
        mask = (fixture / 'expected.mask.bin').read_bytes()
        asserted_zero = next(i for i, (value, enabled) in
                             enumerate(zip(expected, mask))
                             if enabled and value == 0)
        with tempfile.TemporaryDirectory() as temp:
            dump = Path(temp) / 'ewint.hex'

            def write_dump(payload):
                words = struct.unpack(f'<{len(payload) // 4}I', payload)
                dump.write_text(''.join(f'{word:08x}\n' for word in words))

            write_dump(expected)
            ok, _, metrics = module.compare('ew-int', case, dump)
            self.assertTrue(ok)
            self.assertEqual(metrics['asserted_bytes'], sum(v != 0 for v in mask))
            self.assertFalse(metrics['oracle_is_device_capture'])
            self.assertEqual(metrics['oracle_kind'], 'host-python-formula')
            self.assertEqual(metrics['output_bytes'], len(expected))

            corrupted = bytearray(expected)
            corrupted[asserted_zero] = 1
            write_dump(corrupted)
            ok, detail, _ = module.compare('ew-int', case, dump)
            self.assertFalse(ok)
            self.assertIn('mismatches=1', detail)

            # Unknowns must not be coerced to zero and accepted against an
            # expected zero in an asserted lane.
            words = struct.unpack(f'<{len(expected) // 4}I', expected)
            first_word = asserted_zero // 4
            dump.write_text(''.join('xxxxxxxx\n' if i == first_word else
                                    f'{word:08x}\n'
                                    for i, word in enumerate(words)))
            ok, detail, _ = module.compare('ew-int', case, dump)
            self.assertFalse(ok)
            self.assertIn('mismatches=', detail)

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
