"""Offline gates for normalizing test-backend-ops logs into receipts."""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from ci.llama import collect_receipt  # noqa: E402

LOG = '''Testing 1 devices

Backend 1/1: FreeRKNPU
  Device description: YPCB-00338-1P1

  MUL_MAT(type_a=f32,type_b=f16,ne_a=[32,16,1,1]): \x1b[1;32mOK\x1b[0m
  MUL_MAT(type_a=f32,type_b=f16,ne_a=[4096,4096,1,1]): not supported [FreeRKNPU]
  1/1 tests passed
  Backend FreeRKNPU: \x1b[1;32mOK\x1b[0m
1/1 backends passed
\x1b[1;32mOK\x1b[0m
'''


class Collector(unittest.TestCase):
    def run_collector(self, tmp: str, *extra: str, log: str = LOG,
                      exit_code: int = 0):
        root = Path(tmp)
        (root / 'log.txt').write_text(log)
        argv = ['--target', 'rknpu', '--log', str(root / 'log.txt'),
                '--exit-code', str(exit_code), '--llama-commit', 'a' * 40,
                '--freerknpu-commit', 'b' * 40, '--selector', 'MUL_MAT',
                '--run-id', 'run-1', '--out', str(root / 'receipt.json')]
        argv += list(extra)
        return collect_receipt.main(argv)

    def test_true_pass_and_not_supported_are_distinct(self):
        with TemporaryDirectory(dir='/tmp/opencode') as tmp:
            root = Path(tmp)
            (root / 'cleanup.json').write_text('{"released": true}')
            self.assertEqual(self.run_collector(
                tmp, '--cleanup-json', str(root / 'cleanup.json')), 0)
            receipt = json.loads((root / 'receipt.json').read_text())
            statuses = {case['id']: case['status'] for case in receipt['cases']}
            self.assertEqual(list(statuses.values()), ['passed', 'not_supported'])
            self.assertEqual(receipt['status'], 'PASS')
            self.assertTrue(receipt['cleanup']['released'])

    def test_missing_cleanup_fails_closed(self):
        with TemporaryDirectory(dir='/tmp/opencode') as tmp:
            self.assertEqual(self.run_collector(tmp), 1)
            receipt = json.loads((Path(tmp) / 'receipt.json').read_text())
            self.assertEqual(receipt['status'], 'FAIL')
            self.assertFalse(receipt['cleanup']['released'])

    def test_exit_code_and_backend_line_are_required(self):
        with TemporaryDirectory(dir='/tmp/opencode') as tmp:
            root = Path(tmp)
            (root / 'cleanup.json').write_text('{"released": true}')
            self.assertEqual(self.run_collector(
                tmp, '--cleanup-json', str(root / 'cleanup.json'),
                exit_code=1), 1)
        with TemporaryDirectory(dir='/tmp/opencode') as tmp:
            root = Path(tmp)
            (root / 'cleanup.json').write_text('{"released": true}')
            log = LOG.replace('Backend FreeRKNPU', 'Backend CPU')
            self.assertEqual(self.run_collector(
                tmp, '--cleanup-json', str(root / 'cleanup.json'),
                log=log), 1)

    def test_fpga_receipt_requires_image_tag_and_contract(self):
        with TemporaryDirectory(dir='/tmp/opencode') as tmp:
            root = Path(tmp)
            (root / 'cleanup.json').write_text('{"released": true}')
            log = root / 'log.txt'
            log.write_text(LOG)
            argv = ['--target', 'rknpu-fpga', '--log', str(log), '--exit-code', '0',
                    '--llama-commit', 'a' * 40, '--freerknpu-commit', 'b' * 40,
                    '--selector', 'MUL_MAT', '--run-id', 'run-2',
                    '--cleanup-json', str(root / 'cleanup.json'),
                    '--out', str(root / 'receipt.json')]
            self.assertEqual(collect_receipt.main(argv), 1)
            (root / 'contract.json').write_text('{"ok": true, "body_qwords": 45}')
            argv += ['--image', 'c' * 64, '--source-tag', 'a64e2a27',
                     '--contract-json', str(root / 'contract.json')]
            self.assertEqual(collect_receipt.main(argv), 0)
            receipt = json.loads((root / 'receipt.json').read_text())
            self.assertEqual(receipt['target'], 'rknpu-fpga')
            self.assertEqual(receipt['candidate']['source_tag'], 'a64e2a27')
            self.assertTrue(receipt['contract']['ok'])

    def test_model_receipt_is_copied(self):
        with TemporaryDirectory(dir='/tmp/opencode') as tmp:
            root = Path(tmp)
            (root / 'cleanup.json').write_text('{"released": true}')
            (root / 'model.json').write_text(
                '{"status": "PASS", "completed_tokens": 8}')
            self.assertEqual(self.run_collector(
                tmp, '--cleanup-json', str(root / 'cleanup.json'),
                '--model-json', str(root / 'model.json')), 0)
            receipt = json.loads((root / 'receipt.json').read_text())
            self.assertEqual(receipt['model']['completed_tokens'], 8)


if __name__ == '__main__':
    unittest.main()
