"""Offline gates for the three-target hardware receipt verifier."""
from __future__ import annotations

import copy
import json
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from ci.llama import three_way  # noqa: E402

NOW = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)
MANIFEST = json.loads((ROOT / 'ci/llama/shared-cases.json').read_text())
LLAMA = '8da63fac06afe28ae86ea7500cf192c054f4eaca'
RUNTIME = 'be91d45487c7941a61db634d2558efe6870cdfcf'
IMAGE = '0aaa72a17b64c25e421e4b0f3574667fc621037ea5cf7e971a690e8fbb6a8562'


def receipt(target: str, *, cases: list[str] | None = None,
            status: str = 'PASS', run: str = 'run-1', model: bool = False,
            contract: bool = True) -> dict:
    ids = cases if cases is not None else ['MUL_MAT(type_a=f32,type_b=f16,ne=[32,16,1,1])']
    candidate = {
        'llama_commit': LLAMA,
        'freerknpu_commit': RUNTIME,
        'selector': 'MUL_MAT',
    }
    if target == 'rknpu-fpga':
        candidate.update(image_sha256=IMAGE, source_tag='a64e2a27')
    data = {
        'schema': 1,
        'target': target,
        'candidate': candidate,
        'run': {'id': run, 'attempt': 1,
                'finished_utc': (NOW - timedelta(minutes=5)).isoformat()},
        'status': status,
        'hardware_accessed': True,
        'cleanup': {'released': True},
        'cases': [{'id': case_id, 'status': 'passed'} for case_id in ids],
        'bypass': False,
    }
    if target == 'rknpu-fpga' and contract:
        data['contract'] = {'ok': True, 'body_qwords': 45}
    if model:
        data['model'] = {'status': 'PASS', 'completed_tokens': 8}
    return data


def verify(receipts, *, mode='subset', run='run-1', now=NOW):
    return three_way.verify(receipts, run_id=run, mode=mode,
                            manifest=copy.deepcopy(MANIFEST), now=now)


class ThreeWayGate(unittest.TestCase):
    def test_subset_pass(self):
        report = verify([receipt(t) for t in three_way.TARGETS])
        self.assertEqual(report['status'], 'PASS_SUBSET', report['violations'])
        self.assertEqual(len(report['targets']), 3)

    def test_parity_pass_at_the_existing_floor(self):
        ids = [f'MUL_MAT(case={i})' for i in range(three_way.PARITY_MIN_CASES)]
        report = verify([receipt(t, cases=ids, model=True)
                         for t in three_way.TARGETS], mode='parity')
        self.assertEqual(report['status'], 'PASS_PARITY', report['violations'])

    def test_silicon_only_is_not_a_three_way_result(self):
        report = verify([receipt('rknpu'), receipt('rocket')])
        self.assertEqual(report['status'], 'FAIL')
        self.assertIn('missing rknpu-fpga receipt',
                      [item['detail'] for item in report['violations']])

    def test_mismatched_llama_commit_fails(self):
        receipts = [receipt(t) for t in three_way.TARGETS]
        receipts[1]['candidate']['llama_commit'] = 'a' * 40
        report = verify(receipts)
        self.assertEqual(report['status'], 'FAIL')
        self.assertTrue(any('llama_commit' in item['detail']
                            for item in report['violations']))

    def test_skipped_case_fails(self):
        receipts = [receipt(t) for t in three_way.TARGETS]
        receipts[0]['cases'][0]['status'] = 'skipped'
        report = verify(receipts)
        self.assertEqual(report['status'], 'FAIL')

    def test_not_supported_cases_are_not_passes(self):
        receipts = [receipt(t) for t in three_way.TARGETS]
        for item in receipts:
            item['cases'].append({'id': 'MUL_MAT(huge=1)', 'status': 'not_supported'})
        self.assertEqual(verify(receipts)['status'], 'PASS_SUBSET')
        # One target supporting a case the others do not is still unequal.
        receipts[2]['cases'][-1]['status'] = 'passed'
        report = verify(receipts)
        self.assertEqual(report['status'], 'FAIL')
        self.assertTrue(any('case set differs' in item['detail']
                            for item in report['violations']))

    def test_target_only_case_fails(self):
        receipts = [receipt(t) for t in three_way.TARGETS]
        receipts[2]['cases'].append({'id': 'MUL_MAT(only=fpga)', 'status': 'passed'})
        report = verify(receipts)
        self.assertEqual(report['status'], 'FAIL')
        self.assertTrue(any('case set differs' in item['detail']
                            for item in report['violations']))

    def test_stale_receipt_fails(self):
        receipts = [receipt(t) for t in three_way.TARGETS]
        receipts[1]['run']['finished_utc'] = (NOW - timedelta(days=2)).isoformat()
        report = verify(receipts)
        self.assertEqual(report['status'], 'FAIL')

    def test_replayed_run_id_fails(self):
        receipts = [receipt(t) for t in three_way.TARGETS]
        receipts[2]['run']['id'] = 'older-run'
        report = verify(receipts)
        self.assertEqual(report['status'], 'FAIL')

    def test_fpga_contract_is_required(self):
        receipts = [receipt(t) for t in three_way.TARGETS]
        receipts[2]['contract'] = {}
        report = verify(receipts)
        self.assertEqual(report['status'], 'FAIL')

    def test_silicon_cannot_claim_fpga_image(self):
        receipts = [receipt(t) for t in three_way.TARGETS]
        receipts[0]['candidate']['image_sha256'] = IMAGE
        report = verify(receipts)
        self.assertEqual(report['status'], 'FAIL')

    def test_parity_floor_and_model_are_enforced(self):
        ids = [f'MUL_MAT(case={i})' for i in range(3)]
        report = verify([receipt(t, cases=ids, model=True)
                         for t in three_way.TARGETS], mode='parity')
        self.assertEqual(report['status'], 'FAIL')
        self.assertTrue(any('below the parity floor' in item['detail']
                            for item in report['violations']))
        ids = [f'MUL_MAT(case={i})' for i in range(three_way.PARITY_MIN_CASES)]
        report = verify([receipt(t, cases=ids) for t in three_way.TARGETS],
                        mode='parity')
        self.assertEqual(report['status'], 'FAIL')
        self.assertTrue(any('model smoke' in item['detail']
                            for item in report['violations']))

    def test_manifest_image_pin_is_enforced(self):
        receipts = [receipt(t) for t in three_way.TARGETS]
        for item in receipts:
            if item['target'] == 'rknpu-fpga':
                item['candidate']['image_sha256'] = 'b' * 64
        report = verify(receipts)
        self.assertEqual(report['status'], 'FAIL')
        self.assertTrue(any('manifest' in item['detail']
                            for item in report['violations']))

    def test_cli_round_trip(self):
        import tempfile
        with tempfile.TemporaryDirectory(dir='/tmp/opencode') as tmp:
            paths = []
            recent = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
            for target in three_way.TARGETS:
                data = receipt(target)
                data['run']['finished_utc'] = recent
                path = Path(tmp) / f'{target}.json'
                path.write_text(json.dumps(data))
                paths.append(path)
            out = Path(tmp) / 'result.json'
            argv = ['--expect-run', 'run-1', '--mode', 'subset', '--json', str(out)]
            for path in paths:
                argv += ['--receipt', str(path)]
            self.assertEqual(three_way.main(argv), 0)
            self.assertEqual(json.loads(out.read_text())['status'], 'PASS_SUBSET')


if __name__ == '__main__':
    unittest.main()
