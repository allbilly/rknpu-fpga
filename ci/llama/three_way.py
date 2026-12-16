#!/usr/bin/env python3
"""Verify one three-target FreeRKNPU hardware run.

The target of the hardware CI is not "a workflow went green". It is three
physical receipts that pin the same llama.cpp and FreeRKNPU revisions, ran
the same GGML cases with hardware access, and released the board cleanly.
This gate consumes those receipts and refuses anything weaker:

  * exactly rknpu, rocket and rknpu-fpga, once each;
  * identical llama.cpp commit, FreeRKNPU commit, selector and (when used)
    model digest;
  * ``status=PASS``, ``hardware_accessed=true`` and a released lease;
  * an identical, nonempty case set, with every case passed and none skipped;
  * the parity mode's existing 86-case floor and model smoke;
  * the FPGA receipt must also carry the admitted 45-word stream contract.

A silicon-only run cannot produce a three-way result. A missing, blocked or
cancelled target is a failure, not an inferred pass. Exit: 0 PASS_SUBSET or
PASS_PARITY, 1 FAIL, 2 usage.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_MANIFEST = ROOT / 'ci/llama/shared-cases.json'
TARGETS = ('rknpu', 'rocket', 'rknpu-fpga')
SHA1 = re.compile(r'[0-9a-f]{40}')
SHA256 = re.compile(r'[0-9a-f]{64}')
TAG = re.compile(r'[0-9a-f]{8}')
PARITY_MIN_CASES = 86  # scripts/ci_llamacpp.sh expected_mul_mat at be91d45


def _failure(reason: str) -> dict:
    return {'code': 'receipt', 'detail': reason}


def _time(value: str) -> datetime:
    if value.endswith('Z'):
        value = value[:-1] + '+00:00'
    parsed = datetime.fromisoformat(value)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def verify(receipts: list[dict], *, run_id: str, mode: str,
           manifest: dict, now: datetime | None = None,
           max_age_hours: float = 24.0) -> dict:
    now = now or datetime.now(timezone.utc)
    violations: list[dict] = []
    by_target: dict[str, dict] = {}
    for receipt in receipts:
        target = receipt.get('target')
        if target not in TARGETS:
            violations.append(_failure(f'unknown target {target!r}'))
            continue
        if target in by_target:
            violations.append(_failure(f'duplicate receipt for {target}'))
            continue
        by_target[target] = receipt
    for target in TARGETS:
        if target not in by_target:
            violations.append(_failure(f'missing {target} receipt'))

    pins: dict[str, object] = {}
    cases_by_target: dict[str, set[str]] = {}
    for target in TARGETS:
        receipt = by_target.get(target)
        if receipt is None:
            continue
        candidate = receipt.get('candidate') or {}
        for field, pattern in (('llama_commit', SHA1), ('freerknpu_commit', SHA1)):
            value = candidate.get(field)
            if not isinstance(value, str) or not pattern.fullmatch(value):
                violations.append(_failure(f'{target}: candidate.{field} is not a full SHA'))
            elif field in pins and pins[field] != value:
                violations.append(_failure(
                    f'{target}: candidate.{field} {value} != {pins[field]}'))
            else:
                pins[field] = value
        for field in ('selector', 'model_sha256'):
            value = candidate.get(field)
            if value is None and field == 'model_sha256':
                continue
            if field in pins and pins[field] != value:
                violations.append(_failure(
                    f'{target}: candidate.{field} {value!r} != {pins[field]!r}'))
            else:
                pins[field] = value
        if target == 'rknpu-fpga':
            image = candidate.get('image_sha256')
            tag = candidate.get('source_tag')
            if not isinstance(image, str) or not SHA256.fullmatch(image):
                violations.append(_failure('rknpu-fpga: candidate.image_sha256 is not a SHA-256'))
            else:
                pins['image_sha256'] = image
            if not isinstance(tag, str) or not TAG.fullmatch(tag):
                violations.append(_failure('rknpu-fpga: candidate.source_tag is not 8 hex digits'))
            else:
                pins['source_tag'] = tag
        elif candidate.get('image_sha256') is not None:
            violations.append(_failure(f'{target}: silicon receipt must not claim an FPGA image'))

        if receipt.get('status') != 'PASS':
            violations.append(_failure(f'{target}: status {receipt.get("status")!r}, not PASS'))
        if receipt.get('hardware_accessed') is not True:
            violations.append(_failure(f'{target}: hardware_accessed is not true'))
        if (receipt.get('cleanup') or {}).get('released') is not True:
            violations.append(_failure(f'{target}: cleanup.released is not true'))
        run = receipt.get('run') or {}
        if run.get('id') != run_id:
            violations.append(_failure(
                f'{target}: run.id {run.get("id")!r} != expected {run_id!r}'))
        try:
            finished = _time(run['finished_utc'])
        except (KeyError, TypeError, ValueError):
            violations.append(_failure(f'{target}: missing/invalid run.finished_utc'))
        else:
            if now - finished > timedelta(hours=max_age_hours):
                violations.append(_failure(
                    f'{target}: receipt is older than {max_age_hours:g} h'))
            if finished - now > timedelta(minutes=10):
                violations.append(_failure(f'{target}: finished_utc is in the future'))
        if target == 'rknpu-fpga':
            contract = receipt.get('contract') or {}
            if contract.get('ok') is not True or contract.get('body_qwords') != 45:
                violations.append(_failure(
                    'rknpu-fpga: admitted 45-QWORD stream contract is missing'))

        cases = receipt.get('cases')
        if not isinstance(cases, list) or not cases:
            violations.append(_failure(f'{target}: no cases'))
            continue
        ids = [case.get('id') for case in cases]
        if any(not isinstance(case_id, str) or not case_id for case_id in ids):
            violations.append(_failure(f'{target}: case without an id'))
        if len(ids) != len(set(ids)):
            violations.append(_failure(f'{target}: duplicate case ids'))
        passed = {case.get('id') for case in cases
                  if case.get('status') == 'passed'}
        if not passed:
            violations.append(_failure(f'{target}: no case passed'))
        cases_by_target[target] = passed
        for case in cases:
            if case.get('status') in ('failed', 'skipped', 'cancelled'):
                violations.append(_failure(
                    f'{target}: {case.get("id")} is {case.get("status")}'))
        if receipt.get('bypass') not in (False, None):
            violations.append(_failure(f'{target}: bypass/fallback is not allowed'))

    nonempty = [target for target, ids in cases_by_target.items() if ids]
    if len(nonempty) == len(TARGETS):
        reference = cases_by_target[TARGETS[0]]
        for target in TARGETS[1:]:
            if cases_by_target[target] != reference:
                missing = sorted(reference - cases_by_target[target])
                extra = sorted(cases_by_target[target] - reference)
                violations.append(_failure(
                    f'{target}: case set differs (missing {missing[:3]}, '
                    f'extra {extra[:3]})'))
        count = len(reference)
        floor = int((manifest.get('modes') or {}).get(mode, {}).get(
            'min_cases', PARITY_MIN_CASES if mode == 'parity' else 1))
        if count < floor:
            violations.append(_failure(
                f'{count} shared cases is below the {mode} floor of {floor}'))

    if mode == 'parity':
        for target in TARGETS:
            receipt = by_target.get(target)
            if receipt is None:
                continue
            model = receipt.get('model') or {}
            if model.get('status') != 'PASS' or not model.get('completed_tokens'):
                violations.append(_failure(f'{target}: parity requires a model smoke'))

    expected_pins = manifest.get('requested') or {}
    for field in ('llama_commit', 'freerknpu_commit', 'image_sha256'):
        value = expected_pins.get(field)
        if value and pins.get(field) != value:
            violations.append(_failure(
                f'candidate.{field} {pins.get(field)!r} != manifest {value!r}'))

    status = 'PASS_PARITY' if mode == 'parity' and not violations else \
             'PASS_SUBSET' if mode == 'subset' and not violations else 'FAIL'
    return {
        'schema': 1,
        'status': status,
        'mode': mode,
        'run_id': run_id,
        'targets': {target: {
            'cases': len(cases_by_target.get(target, ())),
            'receipt_sha256': hashlib.sha256(
                json.dumps(by_target[target], sort_keys=True).encode()).hexdigest(),
        } for target in TARGETS if target in by_target},
        'pins': pins,
        'violations': violations,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--receipt', type=Path, action='append', required=True)
    parser.add_argument('--expect-run', required=True)
    parser.add_argument('--mode', choices=('subset', 'parity'), required=True)
    parser.add_argument('--manifest', type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument('--max-age-hours', type=float, default=24.0)
    parser.add_argument('--json', type=Path)
    args = parser.parse_args(argv)
    try:
        manifest = json.loads(args.manifest.read_text())
        receipts = [json.loads(path.read_text()) for path in args.receipt]
    except (OSError, json.JSONDecodeError) as error:
        print(f'error: {error}', file=__import__('sys').stderr)
        return 2
    report = verify(receipts, run_id=args.expect_run, mode=args.mode,
                    manifest=manifest, max_age_hours=args.max_age_hours)
    text = json.dumps(report, indent=2, sort_keys=True) + '\n'
    if args.json:
        args.json.write_text(text)
    print(text, end='')
    return 0 if report['status'] in ('PASS_SUBSET', 'PASS_PARITY') else 1


if __name__ == '__main__':
    raise SystemExit(main())
