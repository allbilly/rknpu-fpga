"""Offline gates for the accepted unified-image GEMM command contract.

These tests bind the checker to the RTL key table and prove it fails closed on
a foreign writer. They touch no board, cable, lease or Vivado process.
"""
from __future__ import annotations

import json
import struct
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from ci.llama import stream_contract as sc  # noqa: E402


class ProfileContract(unittest.TestCase):
    def test_profile_has_the_exact_rtl_body_and_tail(self):
        profile = sc.Profile()
        self.assertEqual(sorted(i for i, _ in profile.body.values()), list(range(45)))
        self.assertEqual(len(profile.body), 45)
        self.assertEqual({i for i, _ in profile.entries.values() if i >= 45}, {45, 46, 47})
        # The DMA, not the profile, requires the fourth tail word.
        dma = (ROOT / 'rtl/cmac/rk_cmac_nvdla_dma.sv').read_text()
        self.assertIn("32'h00010000", dma)
        self.assertIn("32'h01010014", dma)
        self.assertIn("32'h00410000", dma)
        self.assertIn("32'h00810008", dma)
        self.assertIn('memory_ready', (ROOT / 'rtl/cmac/rk_cmac_gemm_axi.sv').read_text())

    def test_profile_parser_rejects_a_truncated_table(self):
        import tempfile
        with tempfile.TemporaryDirectory(dir='/tmp/opencode') as tmp:
            path = Path(tmp) / 'profile.sv'
            path.write_text('case (key)\n32\'h10014004: index=0;\nendcase\n')
            with self.assertRaises(sc.ContractError):
                sc.Profile(path)


class ProductionStreamsAdmitted(unittest.TestCase):
    def test_actual_backend_writer_captures_are_admitted(self):
        captures = json.loads((ROOT / 'tests/backend_cmac_captures.json').read_text())
        self.assertEqual(captures['backend_commit'],
                         '078eee94d8f1912bb63ce786c250d2c24984844a')
        for case in captures['cases']:
            with self.subTest(case=case['name']):
                words = [int(word, 16) for word in case['raw_words']]
                report = sc.analyze(words, 'fp16')
                self.assertTrue(report['ok'], report['violations'])
                self.assertEqual(report['body_qwords'], 45)

    def test_hardware_gemm_fixtures_are_admitted(self):
        for case in ('gemm_m1_n16_k32', 'gemm_m2_n2_k1',
                     'gemm_m2_n16_k32', 'gemm_m4_n32_k64'):
            with self.subTest(case=case):
                raw = (ROOT / 'tests/conv/fixtures' / case / 'regcmd.bin').read_bytes()
                words = list(struct.unpack(f'<{len(raw) // 8}Q', raw))
                report = sc.analyze(words[:sc.TOTAL_QWORDS], 'fp32')
                self.assertTrue(report['ok'], report['violations'])
                self.assertEqual(report['shape'], {
                    'rows': int(case.split('_')[1][1:]),
                    'input_channels': 64 if case == 'gemm_m4_n32_k64' else 32,
                    'output_channels': 32,
                })


class ForeignWriterRejected(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.words = sc.words_from_file(
            ROOT / 'ci/llama/fixtures/freerknpu-be91d45-m1_n16_k32.hex')

    def test_freerknpu_body_is_rejected_with_reasons(self):
        report = sc.analyze(self.words, 'fp32')
        self.assertFalse(report['ok'])
        self.assertEqual(report['body_qwords'], 108)
        codes = {item['code'] for item in report['violations']}
        # Structural mismatch is the primary blocker; the same stream also
        # changes fixed fields the RTL checks.
        self.assertIn('body-qwords', codes)
        self.assertIn('duplicate-key', codes)
        self.assertIn('fixed-value', codes)
        fixed = [i for i in report['violations'] if i['code'] == 'fixed-value']
        self.assertGreaterEqual(len(fixed), 3)

    def test_fixture_provenance_matches_the_bytes(self):
        prov = json.loads((ROOT / 'ci/llama/fixtures/'
                           'freerknpu-be91d45-m1_n16_k32.json').read_text())
        self.assertEqual(prov['words'], len(self.words))
        self.assertEqual(prov['body_qwords'], len(self.words) - 4)
        self.assertEqual(prov['producer'].split()[0], 'allbilly/freerknpu')

    def test_single_field_mutations_fail(self):
        canonical = self._canonical()
        mutations = {
            'fixed-value': (1, 'fixed-value'),
            'tail': (48, 'tail'),
            'duplicate': (2, 'duplicate-key'),
            'missing': (None, 'missing-key'),
        }
        for name, (index, code) in mutations.items():
            with self.subTest(mutation=name):
                words = list(canonical)
                if name == 'fixed-value':
                    words[1] ^= 1 << 16
                elif name == 'tail':
                    words[-1] ^= 1 << 16
                elif name == 'duplicate':
                    words[2] = words[1]
                else:
                    del words[0]
                report = sc.analyze(words, 'fp32')
                self.assertFalse(report['ok'])
                self.assertIn(code, {item['code'] for item in report['violations']})
        self.assertTrue(sc.analyze(canonical, 'fp32')['ok'])

    def _canonical(self) -> list[int]:
        raw = (ROOT / 'tests/conv/fixtures/gemm_m1_n16_k32/regcmd.bin').read_bytes()
        return list(struct.unpack('<49Q', raw[:49 * 8]))


class CommandLine(unittest.TestCase):
    def test_cli_exit_codes_and_json(self):
        import tempfile
        with tempfile.TemporaryDirectory(dir='/tmp/opencode') as tmp:
            out = Path(tmp) / 'report.json'
            rc = sc.main(['--stream', str(ROOT / 'ci/llama/fixtures/'
                                          'freerknpu-be91d45-m1_n16_k32.hex'),
                          '--output', 'fp32', '--json', str(out)])
            self.assertEqual(rc, 1)
            self.assertFalse(json.loads(out.read_text())['ok'])


if __name__ == '__main__':
    unittest.main()
