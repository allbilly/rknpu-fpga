"""The differential corpus must stay oracle-derived and must not mint hardware claims."""
from __future__ import annotations

import copy
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
TOOL = ROOT / 'tools/qualification/differential.py'
SPEC = importlib.util.spec_from_file_location('qualification_differential', TOOL)
DIFF = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(DIFF)


class DifferentialCorpusTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.corpus = DIFF.build_corpus()

    def simulation_results(self, corpus=None):
        corpus = corpus or self.corpus
        return {
            'corpus_sha256': DIFF.corpus_sha256(corpus),
            'source_revision': corpus['source_revision'],
            'target': {'kind': 'simulation', 'name': 'verilator'},
            'families': {name: list(family['expected'])
                         for name, family in corpus['families'].items()},
        }

    def test_corpus_is_deterministic_and_oracle_bound(self):
        again = DIFF.build_corpus()
        self.assertEqual(self.corpus['families'], again['families'])
        for name, family in self.corpus['families'].items():
            self.assertTrue((ROOT / family['rtl']).is_file(), name)
            self.assertEqual(len(family['vectors']), len(family['expected']), name)

    def test_simulation_results_compare_cleanly(self):
        ok, errors, label = DIFF.compare(self.corpus, self.simulation_results())
        self.assertTrue(ok, errors)
        self.assertEqual(label, 'simulation')

    def test_one_bit_mismatch_is_rejected(self):
        results = self.simulation_results()
        results['families']['fp16-alu'][0] ^= 1
        ok, errors, _ = DIFF.compare(self.corpus, results)
        self.assertFalse(ok)
        self.assertTrue(any('fp16-alu' in error for error in errors), errors)

    def test_stale_corpus_hash_is_rejected(self):
        results = self.simulation_results()
        results['corpus_sha256'] = '0' * 64
        ok, errors, _ = DIFF.compare(self.corpus, results)
        self.assertFalse(ok)
        self.assertTrue(any('corpus_sha256' in error for error in errors), errors)

    def test_hardware_label_needs_target_bitstream_and_revision(self):
        results = self.simulation_results()
        results['target'] = {'kind': 'hardware', 'name': 'somewhere'}
        ok, errors, label = DIFF.compare(self.corpus, results)
        self.assertFalse(ok)
        self.assertNotEqual(label, 'hardware')
        self.assertTrue(any('YPCB' in error for error in errors), errors)
        self.assertTrue(any('bitstream_sha256' in error for error in errors), errors)

        results['target'] = {
            'kind': 'hardware',
            'name': 'YPCB_00338_1P1 / xc7k480tffg1156-2',
            'bitstream_sha256': 'a' * 64,
        }
        ok, errors, label = DIFF.compare(self.corpus, results)
        self.assertTrue(ok, errors)
        self.assertEqual(label, 'hardware')

    def test_missing_family_results_are_rejected(self):
        results = self.simulation_results()
        del results['families']['ppu-int-max']
        ok, errors, _ = DIFF.compare(self.corpus, results)
        self.assertFalse(ok)
        self.assertTrue(any('ppu-int-max' in error for error in errors), errors)

    def test_collect_round_trips_raw_family_results(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name, family in self.corpus['families'].items():
                (root / f'{name}.json').write_text(json.dumps(family['expected']))
            results = DIFF.collect(self.corpus, root)
            ok, errors, label = DIFF.compare(self.corpus, results)
            self.assertTrue(ok, errors)
            self.assertEqual(label, 'simulation')
            with self.assertRaises(ValueError):
                DIFF.collect(self.corpus, root, kind='hardware',
                             target_name='YPCB_00338_1P1')

    def test_corpus_hash_round_trips_through_json(self):
        corpus = copy.deepcopy(self.corpus)
        corpus['sha256'] = DIFF.corpus_sha256(corpus)
        reparsed = json.loads(json.dumps(corpus))
        self.assertEqual(DIFF.corpus_sha256(reparsed), corpus['sha256'])


if __name__ == '__main__':
    unittest.main()
