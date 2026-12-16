#!/usr/bin/env python3
"""Turn one `test-backend-ops` log into a hardware receipt.

The silicon jobs already run the upstream tool; the FPGA job must not invent
a different pass criterion. This collector is the single normalizer:

  * strips ANSI colours and reads the console `op(params): OK/FAIL` lines;
  * treats "not supported" as unexecuted, never as passed;
  * requires exit 0, at least one passed case and the exact backend OK line;
  * copies the reviewer-approved pins and the FPGA stream-contract verdict;
  * records cleanup only when the job's cleanup trap actually released the
    lease. A missing cleanup file is a failed receipt, not an inferred pass.

The output is consumed by `ci/llama/three_way.py`.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re

ANSI = re.compile(r'\x1b\[[0-9;]*m')
CASE = re.compile(r'^\s*(?P<id>[A-Z][A-Z0-9_]*(?:\(.*\))?): (?P<state>OK|FAIL)$')
NOT_SUPPORTED = re.compile(r'^\s*(?P<id>[A-Z][A-Z0-9_]*(?:\(.*\))?): not supported')
BACKEND = re.compile(r'^\s*Backend (?P<name>[^:]+): OK$')
SKIP = re.compile(r'^\s*(?P<id>[A-Z][A-Z0-9_]*(?:\(.*\))?): skipping')


def parse_log(text: str, backend: str) -> tuple[list[dict], bool]:
    cases: dict[str, str] = {}
    backend_ok = False
    for raw in text.splitlines():
        line = ANSI.sub('', raw)
        match = CASE.match(line)
        if match:
            cases[match.group('id')] = 'passed' if match.group('state') == 'OK' else 'failed'
            continue
        match = NOT_SUPPORTED.match(line)
        if match:
            cases.setdefault(match.group('id'), 'not_supported')
            continue
        match = SKIP.match(line)
        if match:
            cases.setdefault(match.group('id'), 'skipped')
            continue
        match = BACKEND.match(line)
        if match and match.group('name').strip() == backend:
            backend_ok = True
    return ([{'id': case_id, 'status': status}
             for case_id, status in sorted(cases.items())], backend_ok)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--target', choices=('rknpu', 'rocket', 'rknpu-fpga'),
                        required=True)
    parser.add_argument('--backend', default='FreeRKNPU')
    parser.add_argument('--log', type=Path, required=True)
    parser.add_argument('--exit-code', type=int, required=True)
    parser.add_argument('--llama-commit', required=True)
    parser.add_argument('--freerknpu-commit', required=True)
    parser.add_argument('--selector', required=True)
    parser.add_argument('--run-id', required=True)
    parser.add_argument('--attempt', type=int, default=1)
    parser.add_argument('--image', help='required for rknpu-fpga')
    parser.add_argument('--source-tag', help='required for rknpu-fpga')
    parser.add_argument('--contract-json', type=Path,
                        help='stream_contract.py report (required for rknpu-fpga)')
    parser.add_argument('--model-json', type=Path)
    parser.add_argument('--cleanup-json', type=Path)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args(argv)

    try:
        text = args.log.read_text(errors='replace')
    except OSError as error:
        print(f'error: {error}', file=__import__('sys').stderr)
        return 2
    cases, backend_ok = parse_log(text, args.backend)
    passed = sum(case['status'] == 'passed' for case in cases)
    failures = []
    if args.exit_code != 0:
        failures.append(f'exit code {args.exit_code}')
    if not backend_ok:
        failures.append(f'missing "Backend {args.backend}: OK"')
    if not passed:
        failures.append('no passed case')
    if args.target == 'rknpu-fpga':
        if not args.image or not args.source_tag or not args.contract_json:
            failures.append('FPGA receipt needs --image, --source-tag and --contract-json')
    cleanup = {'released': False}
    if args.cleanup_json:
        try:
            cleanup = json.loads(args.cleanup_json.read_text())
        except (OSError, json.JSONDecodeError) as error:
            failures.append(f'invalid cleanup receipt: {error}')
    if cleanup.get('released') is not True:
        failures.append('cleanup did not release the lease')
    contract = None
    if args.contract_json:
        try:
            contract = json.loads(args.contract_json.read_text())
        except (OSError, json.JSONDecodeError) as error:
            failures.append(f'invalid stream contract: {error}')
    model = None
    if args.model_json:
        try:
            model = json.loads(args.model_json.read_text())
        except (OSError, json.JSONDecodeError) as error:
            failures.append(f'invalid model receipt: {error}')

    candidate = {
        'llama_commit': args.llama_commit,
        'freerknpu_commit': args.freerknpu_commit,
        'selector': args.selector,
    }
    if args.target == 'rknpu-fpga':
        candidate.update(image_sha256=args.image, source_tag=args.source_tag)
    receipt = {
        'schema': 1,
        'target': args.target,
        'candidate': candidate,
        'run': {
            'id': args.run_id,
            'attempt': args.attempt,
            'finished_utc': datetime.now(timezone.utc).isoformat(),
            'log_sha256': hashlib.sha256(text.encode()).hexdigest(),
        },
        'status': 'PASS' if not failures else 'FAIL',
        'hardware_accessed': True,
        'cleanup': cleanup,
        'cases': cases,
        'contract': contract,
        'model': model,
        'failures': failures,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(receipt, indent=2, sort_keys=True) + '\n')
    print(f'{args.target}: {receipt["status"]} {passed} passed, '
          f'{sum(c["status"] == "not_supported" for c in cases)} not supported, '
          f'{len(failures)} failures')
    for failure in failures:
        print(f'  - {failure}')
    return 0 if not failures else 1


if __name__ == '__main__':
    raise SystemExit(main())
