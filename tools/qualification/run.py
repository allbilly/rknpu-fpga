#!/usr/bin/env python3
"""Uniform entry point for declared family tests and replay corpus entries.

The per-family runners stay authoritative; this tool only dispatches what the
qualification manifest already declares and records a source-bound receipt. It
does not infer extra tests, skip missing simulators, or claim hardware results.

Usage:
  run.py --list
  run.py --family ppu-pool
  run.py --family conv-simple --family ppu-pool --dry-run
  run.py --replay ew-page
  run.py --replay ew-page --dry-run

Receipts are written under ``build/qualification/<UTC-stamp>/`` by default;
``--outdir`` overrides that directory. A command failure stops the remaining
commands for that item, records FAIL and exits non-zero.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import platform
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.evidence import source_revision, timestamp  # noqa: E402
from tools.qualification import audit as qualification_audit  # noqa: E402

DEFAULT_MANIFEST = ROOT / 'verification/qualification/manifest.json'
RECEIPT_SCHEMA = 1


def load_manifest(path: Path) -> dict:
    summary = qualification_audit.audit(path)
    if not summary['ok']:
        raise ValueError('manifest audit failed: ' + '; '.join(summary['errors']))
    return json.loads(path.read_text())


def family_items(manifest: dict, names: list[str], *, make: str = 'make') -> list[dict]:
    families = {entry['id']: entry for entry in manifest['families']}
    items = []
    for name in names:
        if name not in families:
            raise ValueError(f'unknown family {name!r}')
        family = families[name]
        targets = list(family['simulation']['make_targets'])
        if not targets:
            raise ValueError(f'family {name!r} declares no simulation make targets')
        items.append({
            'kind': 'family',
            'id': name,
            'family': name,
            'simulator_modes': list(family['simulation']['simulators']),
            'captures': list(family['captures']),
            'commands': [[make, target] for target in targets],
            'scope': 'Declared Makefile targets for this family; scope is in the manifest.',
        })
    return items


def replay_items(manifest: dict, names: list[str]) -> list[dict]:
    entries = {entry['id']: entry for entry in manifest['replay_corpus']}
    items = []
    for name in names:
        if name not in entries:
            raise ValueError(f'unknown replay entry {name!r}')
        entry = entries[name]
        items.append({
            'kind': 'replay',
            'id': name,
            'family': entry['family'],
            'simulator_modes': [],
            'captures': list(entry['captures']),
            'replay_kind': entry['kind'],
            'commands': [[sys.executable, entry['path'], *entry['argv']]],
            'scope': entry['scope'],
        })
    return items


def _display_path(path: Path) -> str:
    try:
        return str(path.resolve().relative_to(ROOT))
    except ValueError:
        return str(path)


def run_items(items: list[dict], outdir: Path, manifest_path: Path, *,
              timeout: int = 0) -> list[dict]:
    outdir.mkdir(parents=True, exist_ok=True)
    manifest_sha256 = hashlib.sha256(manifest_path.read_bytes()).hexdigest()
    revision = source_revision()
    results = []
    for item in items:
        receipt = {
            'schema': RECEIPT_SCHEMA,
            'tool': 'tools/qualification/run.py',
            'manifest': _display_path(manifest_path),
            'manifest_sha256': manifest_sha256,
            'source_revision': revision,
            'item': {key: value for key, value in item.items() if key != 'commands'},
            'started_utc': timestamp(),
            'status': 'RUNNING',
            'commands': [],
            'scope': ('Offline RTL/software execution only; never Vivado, FPGA or RK3588 '
                      'validation.'),
            'python_version': platform.python_version(),
        }
        for index, argv in enumerate(item['commands']):
            log = outdir / f"{item['kind']}-{item['id']}-{index}.log"
            start = time.monotonic()
            status = 'PASS'
            returncode: int | None = 0
            try:
                with log.open('w') as stream:
                    completed = subprocess.run(
                        argv, cwd=ROOT, stdout=stream, stderr=subprocess.STDOUT,
                        timeout=timeout if timeout > 0 else None, check=False)
                returncode = completed.returncode
                if returncode != 0:
                    status = 'FAIL'
            except FileNotFoundError as error:
                log.write_text(f'{error}\n')
                returncode = 127
                status = 'FAIL'
            except subprocess.TimeoutExpired:
                log.write_text(f'TIMEOUT after {timeout} seconds\n')
                returncode = None
                status = 'TIMEOUT'
            raw = log.read_bytes()
            record = {
                'argv': argv,
                'status': status,
                'returncode': returncode,
                'seconds': round(time.monotonic() - start, 3),
                'log': _display_path(log),
                'log_sha256': hashlib.sha256(raw).hexdigest(),
            }
            receipt['commands'].append(record)
            if status != 'PASS':
                break
        receipt['finished_utc'] = timestamp()
        receipt['status'] = ('PASS' if receipt['commands'] and
                             all(command['status'] == 'PASS' for command in receipt['commands'])
                             else next((command['status'] for command in receipt['commands']
                                        if command['status'] != 'PASS'), 'FAIL'))
        receipt_path = outdir / f"{item['kind']}-{item['id']}.json"
        receipt['receipt'] = _display_path(receipt_path)
        receipt_path.write_text(json.dumps(receipt, indent=2) + '\n')
        results.append(receipt)
    return results


def _list(manifest: dict) -> None:
    for family in manifest['families']:
        targets = family['simulation']['make_targets']
        if targets:
            print(f"family {family['id']}: make {' '.join(targets)}")
    for entry in manifest['replay_corpus']:
        command = ' '.join(['python3', entry['path'], *entry['argv']])
        print(f"replay {entry['id']} [{entry['kind']}]: {command}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--manifest', type=Path, default=DEFAULT_MANIFEST)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--list', action='store_true')
    group.add_argument('--family', action='append', metavar='ID')
    group.add_argument('--replay', action='append', metavar='ID')
    parser.add_argument('--dry-run', action='store_true')
    parser.add_argument('--outdir', type=Path)
    parser.add_argument('--make', default='make')
    parser.add_argument('--timeout', type=int, default=0,
                        help='seconds per command; 0 means no timeout')
    args = parser.parse_args(argv)

    try:
        manifest = load_manifest(args.manifest)
        if args.list:
            _list(manifest)
            return 0
        if args.family:
            items = family_items(manifest, args.family, make=args.make)
        else:
            items = replay_items(manifest, args.replay)
    except ValueError as error:
        print(f'FAIL: {error}', file=sys.stderr)
        return 2

    if args.dry_run:
        print(json.dumps({'cwd': str(ROOT), 'items': items}, indent=2))
        return 0

    if args.outdir:
        outdir = args.outdir.resolve()
    else:
        stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
        outdir = ROOT / 'build/qualification' / stamp
    results = run_items(items, outdir, args.manifest, timeout=args.timeout)
    for receipt in results:
        print(f"{receipt['status']} {receipt['item']['kind']} {receipt['item']['id']}: "
              f"{receipt['receipt']}")
    return 0 if all(receipt['status'] == 'PASS' for receipt in results) else 1


if __name__ == '__main__':
    raise SystemExit(main())
