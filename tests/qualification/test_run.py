"""Uniform qualification runner: dispatch declared work, never invent it."""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
from pathlib import Path
import stat
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.qualification import run  # noqa: E402

MANIFEST = ROOT / 'verification/qualification/manifest.json'


class QualificationRunnerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.manifest = run.load_manifest(MANIFEST)

    def test_family_plan_uses_only_declared_targets(self):
        items = run.family_items(self.manifest, ['ew-demo-bram'])
        self.assertEqual(items[0]['simulator_modes'], ['verilator', 'iverilog'])
        self.assertEqual(items[0]['commands'],
                         [['make', 'rtl-test'], ['make', 'four-state-test']])

    def test_family_without_make_targets_is_rejected(self):
        with self.assertRaisesRegex(ValueError, 'declares no simulation make targets'):
            run.family_items(self.manifest, ['cmac-demo'])

    def test_unknown_family_and_replay_are_rejected(self):
        with self.assertRaisesRegex(ValueError, 'unknown family'):
            run.family_items(self.manifest, ['not-a-family'])
        with self.assertRaisesRegex(ValueError, 'unknown replay entry'):
            run.replay_items(self.manifest, ['not-a-replay'])

    def test_replay_plan_preserves_manifest_argv_and_scope(self):
        items = run.replay_items(self.manifest, ['demo-software-model'])
        item = items[0]
        self.assertEqual(item['replay_kind'], 'software_model')
        self.assertEqual(item['commands'][0][0], sys.executable)
        self.assertEqual(item['commands'][0][1:], ['tools/replay_demo.py'])
        self.assertEqual(item['captures'], [])
        self.assertIn('python ew/dma emulators', item['scope'].lower())

    def test_dry_run_prints_plan_without_creating_output(self):
        with tempfile.TemporaryDirectory() as directory:
            outdir = Path(directory) / 'receipts'
            stdout = io.StringIO()
            with contextlib.redirect_stdout(stdout):
                code = run.main(['--family', 'ew-demo-bram', '--dry-run',
                                 '--outdir', str(outdir)])
            self.assertEqual(code, 0)
            self.assertFalse(outdir.exists())
            plan = json.loads(stdout.getvalue())
            self.assertEqual(plan['items'][0]['id'], 'ew-demo-bram')
            self.assertEqual(plan['items'][0]['commands'][0], ['make', 'rtl-test'])

    def _fake_make(self, directory: Path, code: int) -> Path:
        script = directory / 'fake-make'
        script.write_text(f'#!/bin/sh\nexit {code}\n')
        script.chmod(script.stat().st_mode | stat.S_IXUSR)
        return script

    def test_successful_run_records_source_bound_receipt(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            fake = self._fake_make(root, 0)
            items = run.family_items(self.manifest, ['ew-demo-bram'], make=str(fake))
            receipts = run.run_items(items, root / 'receipts', MANIFEST)
            self.assertEqual(len(receipts), 1)
            receipt = receipts[0]
            self.assertEqual(receipt['status'], 'PASS')
            self.assertEqual(len(receipt['commands']), 2)
            self.assertTrue(all(c['status'] == 'PASS' for c in receipt['commands']))
            self.assertEqual(receipt['manifest_sha256'],
                             hashlib.sha256(MANIFEST.read_bytes()).hexdigest())
            self.assertIn('source_revision', receipt)
            path = root / 'receipts' / 'family-ew-demo-bram.json'
            self.assertEqual(json.loads(path.read_text())['status'], 'PASS')
            for index in range(2):
                log = root / 'receipts' / f'family-ew-demo-bram-{index}.log'
                self.assertTrue(log.is_file())
                self.assertEqual(receipt['commands'][index]['log_sha256'],
                                 hashlib.sha256(log.read_bytes()).hexdigest())

    def test_failure_stops_item_and_records_fail(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            fake = self._fake_make(root, 7)
            items = run.family_items(self.manifest, ['ew-demo-bram'], make=str(fake))
            receipts = run.run_items(items, root / 'receipts', MANIFEST)
            receipt = receipts[0]
            self.assertEqual(receipt['status'], 'FAIL')
            self.assertEqual(len(receipt['commands']), 1)
            self.assertEqual(receipt['commands'][0]['returncode'], 7)

    def test_missing_make_is_a_recorded_failure_not_a_pass(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            items = run.family_items(self.manifest, ['ew-demo-bram'],
                                     make=str(root / 'no-such-make'))
            receipts = run.run_items(items, root / 'receipts', MANIFEST)
            self.assertEqual(receipts[0]['status'], 'FAIL')
            self.assertEqual(receipts[0]['commands'][0]['returncode'], 127)


if __name__ == '__main__':
    unittest.main()
