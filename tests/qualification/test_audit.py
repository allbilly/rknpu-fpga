"""The qualification matrix must fail closed, not merely render.

The mutation tests are the important half: a gate that stays green when an
oracle disappears, an RTL file loses its owner or a hardware row is promoted
without evidence is worse than no gate.
"""
from __future__ import annotations

import contextlib
import copy
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
TOOL = ROOT / 'tools/qualification/audit.py'
MANIFEST = ROOT / 'verification/qualification/manifest.json'
DOC = ROOT / 'docs/REMAINING_WORK.md'
CAPTURES = ROOT / 'build/rk3588-example-captures'
SPEC = importlib.util.spec_from_file_location('qualification_audit', TOOL)
AUDIT = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(AUDIT)


class QualificationAuditTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.manifest = json.loads(MANIFEST.read_text())

    def audit_mutation(self, mutate):
        manifest = copy.deepcopy(self.manifest)
        mutate(manifest)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'manifest.json'
            path.write_text(json.dumps(manifest))
            summary = AUDIT.audit(path)
        return summary

    def assert_rejected(self, mutate, needle: str):
        summary = self.audit_mutation(mutate)
        self.assertFalse(summary['ok'])
        self.assertTrue(any(needle in error for error in summary['errors']),
                        summary['errors'])

    def test_checked_in_matrix_passes_with_preserved_denominator(self):
        summary = AUDIT.audit(MANIFEST)
        self.assertTrue(summary['ok'], summary['errors'])
        # Deliberate counts: adding a family, capture or RTL source must be an
        # explicit edit here, not an accidental green run.
        self.assertEqual(summary['families'], 25)
        self.assertEqual(summary['by_status']['candidate'], 9)
        self.assertEqual(summary['rtl_files_claimed'], summary['rtl_files_inventory'])
        self.assertEqual(summary['rtl_files_inventory'], 320)
        self.assertEqual(summary['blocked'], 3)
        self.assertEqual(summary['replay_entries'], 8)
        self.assertEqual(summary['cross_checks'], 4)
        self.assertEqual(summary['flows'], 6)
        self.assertEqual(summary['lessons'], 10)
        self.assertEqual(summary['by_status']['qualified_sim'], 12)
        self.assertEqual(summary['hardware'].get('qualified', 0), 0)

    def test_generated_remaining_work_is_current(self):
        self.assertEqual(AUDIT.render(MANIFEST), DOC.read_text(),
                         'docs/REMAINING_WORK.md is stale; run make qualification-report')

    def test_unknown_schema_key_is_rejected(self):
        self.assert_rejected(
            lambda m: m['families'][0].update({'silently_ignored': True}),
            'unknown keys')

    def test_missing_oracle_path_is_rejected(self):
        self.assert_rejected(
            lambda m: m['families'][0]['oracle']['paths'].append('model/does_not_exist.py'),
            'does not exist')

    def test_hardware_qualified_without_evidence_is_rejected(self):
        def mutate(m):
            m['families'][0]['hardware'] = {'status': 'qualified', 'evidence': []}
        self.assert_rejected(mutate, 'qualified requires named evidence')

    def test_duplicate_family_id_is_rejected(self):
        self.assert_rejected(
            lambda m: m['families'][1].update({'id': m['families'][0]['id']}),
            'duplicate')

    def test_double_rtl_ownership_is_rejected(self):
        def mutate(m):
            m['families'][1]['rtl'].append(m['families'][0]['rtl'][0])
        self.assert_rejected(mutate, 'already claimed')

    def test_empty_unverified_list_is_rejected(self):
        self.assert_rejected(
            lambda m: m['families'][0].update({'unverified': []}),
            'every family states what is not established')

    def test_unknown_makefile_target_is_rejected(self):
        self.assert_rejected(
            lambda m: m['families'][0]['simulation']['make_targets'].append('no-such-target'),
            'no such Makefile target')

    def test_blocked_family_requires_a_blocked_entry(self):
        def mutate(m):
            m['families'][0]['status'] = 'blocked'
        self.assert_rejected(mutate, 'needs a blocked entry')

    def test_blocked_lesson_requires_a_known_blocked_item(self):
        def lesson(m):
            return next(entry for entry in m['lessons'] if entry['id'] == 'uniform-sim-harness')

        def unknown(m):
            lesson(m)['disposition'] = 'blocked'
            lesson(m)['blocked_on'] = 'invented-blocker'
        self.assert_rejected(unknown, 'unknown blocked item')

        def missing(m):
            lesson(m)['disposition'] = 'blocked'
        self.assert_rejected(missing, 'must name its blocked item')

        def not_blocked(m):
            lesson(m)['blocked_on'] = 'pcie-bringup'
        self.assert_rejected(not_blocked, 'only a blocked lesson')

    def test_unknown_cross_check_is_rejected(self):
        self.assert_rejected(
            lambda m: m['families'][0]['cross_check'].append('invented-check'),
            'unknown cross-check')

    @unittest.skipUnless(CAPTURES.is_dir(), 'capture root is not present in this checkout')
    def test_declared_capture_must_exist_on_disk(self):
        self.assert_rejected(
            lambda m: m['families'][0]['captures'].append('invented-capture'),
            'unknown capture family')

    def test_python_model_without_entry_is_rejected(self):
        def mutate(m):
            m['families'][0]['oracle']['entry'] = ''
        self.assert_rejected(mutate, 'requires an entry symbol')

    def test_python_model_entry_must_exist_in_paths(self):
        def mutate(m):
            m['families'][0]['oracle']['entry'] = 'invented_symbol'
        self.assert_rejected(mutate, 'not defined in the declared oracle paths')

    def test_every_family_replay_path_must_be_indexed(self):
        def mutate(m):
            m['replay_corpus'] = [e for e in m['replay_corpus'] if e['id'] != 'ew-page']
        self.assert_rejected(mutate, 'not indexed in replay_corpus')

    def test_replay_entry_must_reference_a_declared_family_path(self):
        def mutate(m):
            m['replay_corpus'][0]['path'] = 'tools/replay_demo.py'
        self.assert_rejected(mutate, 'is not listed in family')

    def test_replay_entry_unknown_family_is_rejected(self):
        def mutate(m):
            m['replay_corpus'][0]['family'] = 'invented-family'
        self.assert_rejected(mutate, 'unknown family')

    def test_replay_entry_unknown_capture_is_rejected(self):
        def mutate(m):
            m['replay_corpus'][0]['captures'].append('invented-capture')
        self.assert_rejected(mutate, 'unknown capture family')

    def test_replay_entry_missing_input_is_rejected(self):
        def mutate(m):
            m['replay_corpus'][0]['inputs'].append('tests/does_not_exist.sv')
        self.assert_rejected(mutate, 'does not exist')

    def test_replay_entry_duplicate_id_is_rejected(self):
        def mutate(m):
            m['replay_corpus'][1]['id'] = m['replay_corpus'][0]['id']
        self.assert_rejected(mutate, 'duplicate')

    def test_every_model_oracle_path_must_be_linked_from_the_contract(self):
        def mutate(m):
            m['families'][0]['oracle']['paths'].append('model/__init__.py')
        self.assert_rejected(mutate, 'is not linked from')

    def test_stale_generated_document_fails_the_check_mode(self):
        with tempfile.TemporaryDirectory() as directory:
            stale = Path(directory) / 'REMAINING_WORK.md'
            stale.write_text('# stale\n')
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(AUDIT.main(['--check', str(stale)]), 1)


if __name__ == '__main__':
    unittest.main()
