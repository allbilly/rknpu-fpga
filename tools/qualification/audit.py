#!/usr/bin/env python3
"""Audit the checked-in qualification matrix and render the remaining work.

The matrix is an inventory with evidence pointers, not a new execution result.
It preserves the denominator: every RTL source file must be claimed by one
family (or explicitly unclaimed with a reason), every declared evidence path
must exist, and a hardware-qualified row must name its evidence. The gate fails
closed on unknown schema keys, duplicate ownership, missing oracles and
contradictory status fields.

Usage:
  audit.py                       audit and print a summary
  audit.py --json                audit and print the machine summary
  audit.py --render              print the generated Markdown document
  audit.py --check PATH          fail if PATH differs from the generated text
  audit.py --manifest PATH       audit a different matrix (used by tests)
"""
from __future__ import annotations

import argparse
import glob
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_MANIFEST = ROOT / 'verification/qualification/manifest.json'
CAPTURES = ROOT / 'build/rk3588-example-captures'
MAKEFILE = ROOT / 'Makefile'

FAMILY_KEYS = {
    'id', 'title', 'rtl', 'oracle', 'simulation', 'captures', 'replay',
    'cross_check', 'hardware', 'status', 'unverified', 'notes',
}
ORACLE_KEYS = {'kind', 'paths', 'entry'}
SIM_KEYS = {'make_targets', 'tests', 'simulators'}
HARDWARE_KEYS = {'status', 'evidence'}
TOP_KEYS = {
    'schema', 'reviewed', 'scope', 'numerics_contract', 'families',
    'unclaimed_rtl', 'replay_corpus', 'cross_checks', 'flows', 'blocked',
    'lessons',
}
UNCLAIMED_KEYS = {'glob', 'reason'}
CROSS_KEYS = {'id', 'status', 'paths', 'note'}
FLOW_KEYS = {'id', 'status', 'make_targets', 'paths', 'note'}
BLOCKED_KEYS = {'id', 'reason', 'plan', 'requires'}
REPLAY_KEYS = {'id', 'family', 'path', 'argv', 'captures', 'inputs', 'kind', 'scope'}
REPLAY_KIND = {'rtl_simulation', 'offline_plan', 'software_model'}
LESSON_KEYS = {'id', 'disposition', 'artifacts', 'note', 'blocked_on'}
LESSON_DISPOSITION = {'implemented', 'already_present', 'partial', 'blocked'}

FAMILY_STATUS = {
    'qualified_sim', 'candidate', 'blocked', 'experimental', 'platform', 'vendor',
}
ORACLE_KIND = {'python_model', 'embedded_test', 'device_capture', 'none'}
HARDWARE_STATUS = {'not_established', 'documented', 'qualified'}
SIMULATORS = {'verilator', 'iverilog'}
CROSS_STATUS = {'vendor_source', 'captured_fixture', 'none'}
FLOW_STATUS = {'available', 'unavailable', 'not_run'}
ID = re.compile(r'^[a-z0-9][a-z0-9-]*$')
MARKDOWN_LINK = re.compile(r'\]\(([^)#\s]+)(?:#[^)]*)?\)')


class AuditError(Exception):
    pass


def fail(errors: list[str], message: str) -> None:
    errors.append(message)


def _object(value, keys: set[str], where: str, errors: list[str],
            *, optional: set[str] | None = None) -> dict:
    if not isinstance(value, dict):
        raise AuditError(f'{where}: expected an object')
    unknown = set(value) - keys
    missing = keys - (optional or set()) - set(value)
    if unknown:
        fail(errors, f'{where}: unknown keys {sorted(unknown)}')
    if missing:
        fail(errors, f'{where}: missing keys {sorted(missing)}')
    return value


def _string(value, where: str, errors: list[str], *, allow_empty: bool = False) -> str:
    if not isinstance(value, str) or (not allow_empty and not value):
        fail(errors, f'{where}: expected a non-empty string')
        return ''
    return value


def _strings(value, where: str, errors: list[str]) -> list[str]:
    if not isinstance(value, list) or any(not isinstance(v, str) or not v for v in value):
        fail(errors, f'{where}: expected a list of non-empty strings')
        return []
    return value


def _path(value: str, where: str, errors: list[str]) -> None:
    if value and not (ROOT / value).exists():
        fail(errors, f'{where}: referenced path does not exist: {value}')


def _glob(value: str, where: str, errors: list[str]) -> list[Path]:
    matches = sorted(Path(p).relative_to(ROOT)
                     for p in glob.glob(str(ROOT / value), recursive=True)
                     if Path(p).is_file())
    if not matches:
        fail(errors, f'{where}: glob matched no files: {value}')
    return matches


def check_markdown_links(relative: str, errors: list[str]) -> None:
    """Every relative link in the numerical contract must resolve.

    Other documents deliberately link to workspace-local build receipts that
    are absent from a source checkout; the contract document must not.
    """
    path = ROOT / relative
    for target in MARKDOWN_LINK.findall(path.read_text()):
        if '://' in target or target.startswith('mailto:'):
            continue
        if not (path.parent / target).exists():
            fail(errors, f'{relative}: broken link {target}')


def makefile_targets() -> set[str]:
    targets: set[str] = set()
    for line in MAKEFILE.read_text().splitlines():
        match = re.match(r'^([A-Za-z0-9_.%/-]+)\s*:(?!=)', line)
        if match and not line.startswith('.'):
            targets.add(match.group(1))
    return targets


def capture_families() -> set[str] | None:
    if not CAPTURES.is_dir():
        return None
    return {p.name for p in CAPTURES.iterdir() if p.is_dir()}


def audit(manifest_path: Path = DEFAULT_MANIFEST) -> dict:
    errors: list[str] = []
    try:
        manifest = json.loads(manifest_path.read_text())
    except (OSError, json.JSONDecodeError) as exc:
        raise AuditError(f'{manifest_path}: {exc}') from exc
    _object(manifest, TOP_KEYS, 'manifest', errors)
    if manifest.get('schema') != 1:
        fail(errors, 'manifest.schema: expected 1')
    _string(manifest.get('reviewed'), 'manifest.reviewed', errors)
    _string(manifest.get('scope'), 'manifest.scope', errors)
    contract = _string(manifest.get('numerics_contract'), 'manifest.numerics_contract', errors)
    _path(contract, 'manifest.numerics_contract', errors)
    contract_text = ''
    if contract and (ROOT / contract).is_file():
        check_markdown_links(contract, errors)
        contract_text = (ROOT / contract).read_text()

    targets = makefile_targets()
    families = manifest.get('families')
    if not isinstance(families, list) or not families:
        raise AuditError('manifest.families: expected a non-empty list')
    ids: set[str] = set()
    owners: dict[Path, str] = {}
    capture_root = capture_families()
    declared_captures: set[str] = set()
    family_replay_paths: dict[str, set[str]] = {}
    cross_ids: set[str] = set()
    cross_checks = manifest.get('cross_checks', [])
    if not isinstance(cross_checks, list):
        fail(errors, 'manifest.cross_checks: expected a list')
        cross_checks = []
    for index, entry in enumerate(cross_checks):
        where = f'cross_checks[{index}]'
        _object(entry, CROSS_KEYS, where, errors)
        ident = _string(entry.get('id'), f'{where}.id', errors)
        if ident in cross_ids:
            fail(errors, f'{where}.id: duplicate {ident}')
        cross_ids.add(ident)
        if entry.get('status') not in CROSS_STATUS:
            fail(errors, f'{where}.status: expected one of {sorted(CROSS_STATUS)}')
        for path in _strings(entry.get('paths'), f'{where}.paths', errors):
            _path(path, f'{where}.paths', errors)

    for index, entry in enumerate(families):
        where = f'families[{index}]'
        _object(entry, FAMILY_KEYS, where, errors)
        ident = _string(entry.get('id'), f'{where}.id', errors)
        if ident and not ID.match(ident):
            fail(errors, f'{where}.id: invalid identifier {ident!r}')
        if ident in ids:
            fail(errors, f'{where}.id: duplicate {ident}')
        ids.add(ident)
        _string(entry.get('title'), f'{where}.title', errors)
        status = entry.get('status')
        if status not in FAMILY_STATUS:
            fail(errors, f'{where}.status: expected one of {sorted(FAMILY_STATUS)}')

        rtl = _strings(entry.get('rtl'), f'{where}.rtl', errors)
        for pattern in rtl:
            for path in _glob(pattern, f'{where}.rtl', errors):
                if path in owners:
                    fail(errors, f'{where}.rtl: {path} already claimed by {owners[path]}')
                owners[path] = ident or where

        oracle = _object(entry.get('oracle'), ORACLE_KEYS, f'{where}.oracle', errors)
        kind = oracle.get('kind')
        if kind not in ORACLE_KIND:
            fail(errors, f'{where}.oracle.kind: expected one of {sorted(ORACLE_KIND)}')
        oracle_paths = _strings(oracle.get('paths'), f'{where}.oracle.paths', errors)
        for path in oracle_paths:
            _path(path, f'{where}.oracle.paths', errors)
            if contract_text and path.startswith('model/') and path not in contract_text:
                fail(errors, f'{where}.oracle.paths: {path} is not linked from {contract}')
        if kind != 'none' and not oracle_paths:
            fail(errors, f'{where}.oracle: kind {kind} requires evidence paths')
        if kind == 'none' and oracle_paths:
            fail(errors, f'{where}.oracle: kind none must not name paths')
        entry_symbol = _string(oracle.get('entry'), f'{where}.oracle.entry',
                               errors, allow_empty=True)
        if kind == 'python_model':
            if not entry_symbol:
                fail(errors, f'{where}.oracle.entry: python_model requires an entry symbol')
            else:
                symbol = entry_symbol.split('.')[0]
                definition = re.compile(
                    rf'\b(?:def|class)\s+{re.escape(symbol)}\b|\b{re.escape(symbol)}\s*=')
                found = any((ROOT / path).is_file() and
                            definition.search((ROOT / path).read_text(errors='ignore'))
                            for path in oracle_paths)
                if not found:
                    fail(errors, f'{where}.oracle.entry: {entry_symbol!r} is not '
                                 'defined in the declared oracle paths')

        simulation = _object(entry.get('simulation'), SIM_KEYS, f'{where}.simulation', errors)
        make_targets = _strings(simulation.get('make_targets'),
                                f'{where}.simulation.make_targets', errors)
        for target in make_targets:
            if target not in targets:
                fail(errors, f'{where}.simulation.make_targets: no such Makefile target: {target}')
        checks = _strings(simulation.get('tests'), f'{where}.simulation.tests', errors)
        for check in checks:
            _path(check, f'{where}.simulation.tests', errors)
        simulators = _strings(simulation.get('simulators'),
                              f'{where}.simulation.simulators', errors)
        for simulator in simulators:
            if simulator not in SIMULATORS:
                fail(errors, f'{where}.simulation.simulators: unknown {simulator!r}')
        if status == 'qualified_sim':
            if not make_targets:
                fail(errors, f'{where}: qualified_sim requires a Makefile target')
            if not (checks or oracle_paths):
                fail(errors, f'{where}: qualified_sim requires a testbench or oracle path')

        captures = _strings(entry.get('captures'), f'{where}.captures', errors)
        for capture in captures:
            declared_captures.add(capture)
            if capture_root is not None and capture not in capture_root:
                fail(errors, f'{where}.captures: unknown capture family {capture}')
        replay_paths = _strings(entry.get('replay'), f'{where}.replay', errors)
        for replay in replay_paths:
            _path(replay, f'{where}.replay', errors)
        if ident:
            family_replay_paths[ident] = set(replay_paths)
        for cross in _strings(entry.get('cross_check'), f'{where}.cross_check', errors):
            if cross not in cross_ids:
                fail(errors, f'{where}.cross_check: unknown cross-check {cross}')

        hardware = _object(entry.get('hardware'), HARDWARE_KEYS, f'{where}.hardware', errors)
        hardware_status = hardware.get('status')
        if hardware_status not in HARDWARE_STATUS:
            fail(errors, f'{where}.hardware.status: expected one of {sorted(HARDWARE_STATUS)}')
        evidence = _strings(hardware.get('evidence'), f'{where}.hardware.evidence', errors)
        for path in evidence:
            _path(path, f'{where}.hardware.evidence', errors)
        if hardware_status == 'qualified' and not evidence:
            fail(errors, f'{where}.hardware: qualified requires named evidence')
        if hardware_status != 'qualified' and evidence and status != 'platform':
            # Documentation pointers are allowed, but a claimed hardware
            # qualification must use the qualified status.
            pass

        if not _strings(entry.get('unverified'), f'{where}.unverified', errors):
            fail(errors, f'{where}.unverified: every family states what is not established')
        _string(entry.get('notes'), f'{where}.notes', errors)

    capture_extras: list[str] = []
    if capture_root is not None:
        for missing in sorted(declared_captures - capture_root):
            fail(errors, f'captures: declared family {missing!r} is absent on disk')
        # build/ is not source-controlled and contains staging directories as
        # well as family manifests, so extras are reported but not failed. A
        # declared family that disappears is still an error.
        capture_extras = sorted(capture_root - declared_captures)

    replay_entries = manifest.get('replay_corpus')
    if not isinstance(replay_entries, list):
        fail(errors, 'manifest.replay_corpus: expected a list')
        replay_entries = []
    replay_ids: set[str] = set()
    indexed_replays: set[tuple[str, str]] = set()
    for index, entry in enumerate(replay_entries):
        where = f'replay_corpus[{index}]'
        _object(entry, REPLAY_KEYS, where, errors)
        ident = _string(entry.get('id'), f'{where}.id', errors)
        if ident in replay_ids:
            fail(errors, f'{where}.id: duplicate {ident}')
        replay_ids.add(ident)
        family = _string(entry.get('family'), f'{where}.family', errors)
        if family and family not in ids:
            fail(errors, f'{where}.family: unknown family {family!r}')
        path = _string(entry.get('path'), f'{where}.path', errors)
        _path(path, f'{where}.path', errors)
        if family and path:
            if path not in family_replay_paths.get(family, set()):
                fail(errors, f'{where}.path: {path} is not listed in '
                             f'family {family!r} replay')
            indexed_replays.add((family, path))
        _strings(entry.get('argv'), f'{where}.argv', errors)
        for capture in _strings(entry.get('captures'), f'{where}.captures', errors):
            if capture not in declared_captures:
                fail(errors, f'{where}.captures: unknown capture family {capture}')
        for input_path in _strings(entry.get('inputs'), f'{where}.inputs', errors):
            _path(input_path, f'{where}.inputs', errors)
        if entry.get('kind') not in REPLAY_KIND:
            fail(errors, f'{where}.kind: expected one of {sorted(REPLAY_KIND)}')
        _string(entry.get('scope'), f'{where}.scope', errors)
    for family in families:
        ident = family.get('id')
        for path in family.get('replay', []) if isinstance(family.get('replay'), list) else []:
            if (ident, path) not in indexed_replays:
                fail(errors, f'family {ident!r}: replay path {path!r} is not '
                             'indexed in replay_corpus')

    unclaimed = manifest.get('unclaimed_rtl')
    if not isinstance(unclaimed, list):
        fail(errors, 'manifest.unclaimed_rtl: expected a list')
        unclaimed = []
    for index, entry in enumerate(unclaimed):
        where = f'unclaimed_rtl[{index}]'
        _object(entry, UNCLAIMED_KEYS, where, errors)
        pattern = _string(entry.get('glob'), f'{where}.glob', errors)
        _string(entry.get('reason'), f'{where}.reason', errors)
        for path in _glob(pattern, f'{where}.glob', errors):
            if path in owners:
                fail(errors, f'{where}.glob: {path} is also claimed by {owners[path]}')
            owners[path] = where

    inventory = sorted(
        p.relative_to(ROOT) for base in ('rtl', 'fpga')
        for p in (ROOT / base).rglob('*.sv'))
    for path in inventory:
        if path not in owners:
            fail(errors, f'rtl inventory: {path} is not claimed by any family or unclaimed entry')

    for index, entry in enumerate(manifest.get('flows', [])):
        where = f'flows[{index}]'
        _object(entry, FLOW_KEYS, where, errors)
        _string(entry.get('id'), f'{where}.id', errors)
        if entry.get('status') not in FLOW_STATUS:
            fail(errors, f'{where}.status: expected one of {sorted(FLOW_STATUS)}')
        for target in _strings(entry.get('make_targets'), f'{where}.make_targets', errors):
            if target not in targets:
                fail(errors, f'{where}.make_targets: no such Makefile target: {target}')
        for path in _strings(entry.get('paths'), f'{where}.paths', errors):
            _path(path, f'{where}.paths', errors)
        _string(entry.get('note'), f'{where}.note', errors)

    blocked_ids = set()
    for index, entry in enumerate(manifest.get('blocked', [])):
        where = f'blocked[{index}]'
        _object(entry, BLOCKED_KEYS, where, errors)
        ident = _string(entry.get('id'), f'{where}.id', errors)
        blocked_ids.add(ident)
        _string(entry.get('reason'), f'{where}.reason', errors)
        _string(entry.get('plan'), f'{where}.plan', errors)
        _string(entry.get('requires'), f'{where}.requires', errors)
    for index, entry in enumerate(families):
        if entry.get('status') == 'blocked' and entry.get('id') not in blocked_ids:
            fail(errors, f'families[{index}]: blocked family {entry.get("id")!r} needs a blocked entry')

    lessons = manifest.get('lessons', [])
    if not isinstance(lessons, list):
        fail(errors, 'manifest.lessons: expected a list')
        lessons = []
    lesson_ids: set[str] = set()
    for index, entry in enumerate(lessons):
        where = f'lessons[{index}]'
        _object(entry, LESSON_KEYS, where, errors, optional={'blocked_on'})
        ident = _string(entry.get('id'), f'{where}.id', errors)
        if ident in lesson_ids:
            fail(errors, f'{where}.id: duplicate {ident}')
        lesson_ids.add(ident)
        if entry.get('disposition') not in LESSON_DISPOSITION:
            fail(errors, f'{where}.disposition: expected one of {sorted(LESSON_DISPOSITION)}')
        blocked_on = entry.get('blocked_on')
        if entry.get('disposition') == 'blocked':
            if blocked_on is None:
                fail(errors, f'{where}: a blocked lesson must name its blocked item')
            elif blocked_on not in blocked_ids:
                fail(errors, f'{where}.blocked_on: unknown blocked item {blocked_on!r}')
        elif blocked_on is not None:
            fail(errors, f'{where}.blocked_on: only a blocked lesson may name a blocked item')
        artifacts = _strings(entry.get('artifacts'), f'{where}.artifacts', errors)
        if not artifacts:
            fail(errors, f'{where}.artifacts: a lesson names what implements it')
        for path in artifacts:
            _path(path, f'{where}.artifacts', errors)
        _string(entry.get('note'), f'{where}.note', errors)
    if lessons and len(lessons) != 10:
        fail(errors, f'manifest.lessons: expected the ten reviewed lessons, got {len(lessons)}')

    summary = {
        'schema': manifest.get('schema'),
        'reviewed': manifest.get('reviewed'),
        'families': len(families),
        'by_status': {},
        'by_oracle': {},
        'simulator_targets': {},
        'hardware': {},
        'rtl_files_claimed': len(owners),
        'rtl_files_inventory': len(inventory),
        'capture_families_declared': len(declared_captures),
        'capture_root_available': capture_root is not None,
        'capture_root_extras': capture_extras,
        'blocked': len(manifest.get('blocked', [])),
        'replay_entries': len(replay_entries),
        'cross_checks': len(cross_checks),
        'flows': len(manifest.get('flows', [])),
        'lessons': len(lessons),
        'by_lesson': {},
        'errors': errors,
        'ok': not errors,
    }
    for entry in lessons:
        disposition = entry.get('disposition')
        summary['by_lesson'][disposition] = summary['by_lesson'].get(disposition, 0) + 1
    for entry in families:
        summary['by_status'][entry.get('status')] = summary['by_status'].get(entry.get('status'), 0) + 1
        oracle_kind = (entry.get('oracle') or {}).get('kind')
        summary['by_oracle'][oracle_kind] = summary['by_oracle'].get(oracle_kind, 0) + 1
        for simulator in (entry.get('simulation') or {}).get('simulators', []):
            summary['simulator_targets'][simulator] = summary['simulator_targets'].get(simulator, 0) + 1
        hardware_status = (entry.get('hardware') or {}).get('status')
        summary['hardware'][hardware_status] = summary['hardware'].get(hardware_status, 0) + 1
    return summary


def _table(header: list[str], rows: list[list[str]]) -> str:
    lines = ['| ' + ' | '.join(header) + ' |',
             '|' + '|'.join('---' for _ in header) + '|']
    lines.extend('| ' + ' | '.join(row) + ' |' for row in rows)
    return '\n'.join(lines)


def render(manifest_path: Path = DEFAULT_MANIFEST) -> str:
    manifest = json.loads(manifest_path.read_text())
    summary = audit(manifest_path)
    families = manifest['families']
    lines = [
        '# Remaining work and qualification status',
        '',
        f'Generated from `{manifest_path.relative_to(ROOT)}` by',
        '`tools/qualification/audit.py --render`. Reviewed ' + manifest['reviewed'] + '.',
        'Do not hand-edit: `make qualification-doc-check` fails on drift.',
        '',
        manifest['scope'],
        '',
        'This document separates what is established from what is only a',
        'candidate or is blocked. It is an inventory with evidence pointers, not',
        'a new execution result.',
        '',
        '## Summary',
        '',
        f'- Families: {summary["families"]}'
        + (f' ({", ".join(f"{k}: {v}" for k, v in sorted(summary["by_status"].items()))})' if summary['by_status'] else ''),
        f'- Oracle kinds: ' + ', '.join(f'{k}: {v}' for k, v in sorted(summary['by_oracle'].items())),
        f'- Simulator modes named: ' + (', '.join(f'{k}: {v}' for k, v in sorted(summary['simulator_targets'].items())) or 'none'),
        f'- Hardware status: ' + ', '.join(f'{k}: {v}' for k, v in sorted(summary['hardware'].items())),
        f'- RTL inventory: {summary["rtl_files_claimed"]}/{summary["rtl_files_inventory"]} files claimed',
        f'- Capture families declared: {summary["capture_families_declared"]}'
        + ('' if summary['capture_root_available'] else ' (capture root absent in this checkout)'),
        f'- Replay corpus entries: {summary["replay_entries"]}',
        f'- Blocked items: {summary["blocked"]}; cross-checks: {summary["cross_checks"]}; flows: {summary["flows"]}',
        '',
        '## Lessons reviewed from the ANE reference',
        '',
        _table(['Lesson', 'Disposition', 'Artifact', 'Note'],
               [[f'`{entry["id"]}`', entry['disposition'],
                 ', '.join(f'`{p}`' for p in entry['artifacts']),
                 entry['note'] + (f' Blocked on `{entry["blocked_on"]}`.' if entry.get('blocked_on') else '')]
                for entry in manifest.get('lessons', [])]),
        '',
        '## Family matrix',
        '',
        _table(
            ['Family', 'Status', 'Oracle', 'Simulation', 'Captures', 'Hardware'],
            [[f'`{entry["id"]}`', entry['status'],
              (entry['oracle']['kind'] + (f' (`{entry["oracle"]["entry"]}`)' if entry['oracle']['entry'] else '')),
              ', '.join(entry['simulation']['simulators']) or 'none',
              ', '.join(entry['captures']) or 'none',
              entry['hardware']['status']] for entry in families]),
        '',
        '## What is established',
        '',
        _table(
            ['Family', 'Established evidence'],
            [[f'`{entry["id"]}`',
              '; '.join(
                  ([('oracle: ' + ', '.join(f'`{p}`' for p in entry['oracle']['paths']))]
                   if entry['oracle']['paths'] else
                   (['no numerical oracle (control/memory row)']
                    if entry['oracle']['kind'] == 'none' else []))
                  + ([('simulation: ' + ', '.join(f'`{t}`' for t in entry['simulation']['make_targets']))]
                     if entry['simulation']['make_targets'] else [])
                  + ([('hardware evidence: ' + ', '.join(f'`{p}`' for p in entry['hardware']['evidence']))]
                     if entry['hardware']['evidence'] else []))]
             for entry in families if entry['status'] == 'qualified_sim']),
        '',
        '## Not established',
        '',
    ]
    for entry in families:
        lines.append(f'### `{entry["id"]}` - {entry["title"]}')
        lines.append('')
        lines.append(f'Status: **{entry["status"]}**; hardware: **{entry["hardware"]["status"]}**.')
        lines.append('')
        for item in entry['unverified']:
            lines.append(f'- {item}')
        if entry['notes']:
            lines.append('')
            lines.append(entry['notes'])
        lines.append('')
    lines.extend(['## Replay corpus', ''])
    replay_entries = manifest.get('replay_corpus', [])
    if replay_entries:
        lines.append(_table(
            ['Entry', 'Family', 'Kind', 'Command', 'Captures', 'Scope'],
            [[f'`{entry["id"]}`', f'`{entry["family"]}`', entry['kind'],
              '`python3 ' + entry['path'] + ''.join(' ' + a for a in entry['argv']) + '`',
              ', '.join(entry['captures']) or 'none', entry['scope']]
             for entry in replay_entries]))
    else:
        lines.append('None.')
    lines.extend(['', '## Blocked', ''])
    blocked = manifest.get('blocked', [])
    if not blocked:
        lines.append('None.')
    for entry in blocked:
        lines.append(f'### `{entry["id"]}`')
        lines.append('')
        lines.append(f'- Requires: {entry["requires"]}')
        lines.append(f'- Reason: {entry["reason"]}')
        lines.append(f'- Plan: {entry["plan"]}')
        lines.append('')
    lines.extend(['## Cross-checks', ''])
    lines.append(_table(['Check', 'Status', 'Evidence'],
                        [[f'`{entry["id"]}`', entry['status'],
                          ', '.join(f'`{p}`' for p in entry['paths']) or 'none']
                         for entry in manifest.get('cross_checks', [])]))
    lines.extend(['', '## Tool flows', ''])
    lines.append(_table(['Flow', 'Status', 'Targets', 'Note'],
                        [[f'`{entry["id"]}`', entry['status'],
                          ', '.join(f'`{t}`' for t in entry['make_targets']) or 'none',
                          entry['note']] for entry in manifest.get('flows', [])]))
    lines.append('')
    return '\n'.join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--manifest', type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument('--json', action='store_true')
    parser.add_argument('--render', action='store_true')
    parser.add_argument('--check', type=Path)
    args = parser.parse_args(argv)
    try:
        summary = audit(args.manifest)
    except AuditError as exc:
        print(f'FAIL: {exc}', file=sys.stderr)
        return 2
    if not summary['ok']:
        print(f'FAIL: {len(summary["errors"])} qualification audit error(s):',
              file=sys.stderr)
        for error in summary['errors']:
            print(f'  - {error}', file=sys.stderr)
        return 1
    if args.check:
        generated = render(args.manifest)
        try:
            current = args.check.read_text()
        except OSError as exc:
            print(f'FAIL: cannot read {args.check}: {exc}', file=sys.stderr)
            return 1
        if current != generated:
            print(f'FAIL: {args.check} is stale; run '
                  f'make qualification-report > {args.check}', file=sys.stderr)
            return 1
        print(f'OK {args.check} matches the qualification manifest')
        return 0
    if args.render:
        print(render(args.manifest), end='')
        return 0
    if args.json:
        print(json.dumps(summary, indent=2, sort_keys=True))
        return 0
    print(f'OK qualification matrix: {summary["families"]} families, '
          f'{summary["rtl_files_claimed"]}/{summary["rtl_files_inventory"]} RTL files claimed, '
          f'{summary["blocked"]} blocked, {summary["replay_entries"]} replay entries, '
          f'{summary["cross_checks"]} cross-checks, {summary["flows"]} flows')
    print('   status: ' + ', '.join(f'{k}={v}' for k, v in sorted(summary['by_status'].items())))
    print('   oracle: ' + ', '.join(f'{k}={v}' for k, v in sorted(summary['by_oracle'].items())))
    print('   hardware: ' + ', '.join(f'{k}={v}' for k, v in sorted(summary['hardware'].items())))
    print('   lessons: ' + ', '.join(f'{k}={v}' for k, v in sorted(summary['by_lesson'].items())))
    if not summary['capture_root_available']:
        print('   captures: root absent; family reconciliation skipped in this checkout')
    elif summary['capture_root_extras']:
        print(f'   captures: {len(summary["capture_root_extras"])} extra build directories '
              'are not part of the declared family inventory')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
