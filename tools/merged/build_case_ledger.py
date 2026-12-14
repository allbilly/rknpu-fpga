#!/usr/bin/env python3
"""Build a manifest-derived, denominator-preserving example case ledger.

The ledger is an inventory artifact, not execution evidence. It keeps blocked,
execution-only, refused and not-yet-swept cases alongside runnable cases and
records missing source/command/oracle fields explicitly as null.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[2]
CAPTURES = ROOT / 'build/rk3588-example-captures'
FAMILIES = (
    'conv-fp16', 'conv-gemm-vendor', 'conv-simple', 'ew-fp16', 'ew-int',
    'fdiv-systematic', 'pooling',
)
ENGINE = {
    'conv-fp16': 'conv-fp16 runtime candidate',
    'conv-simple': 'conv-simple CMAC path',
    'ew-fp16': 'EW-FP16 / FDIV page',
    'ew-int': 'ew-int page',
    'fdiv-systematic': 'FDIV page',
    'pooling': 'pooling band / PPU',
}
UNIFIED_DISPATCHER = 'tools/merged/run_dispatcher_corpus.py'
PAGE_RUNNER = 'tools/merged/run_ew_page_corpus.py'
RUNNER_HINTS = {
    'conv-fp16': ['tests/conv/runtime/run_runtime_equiv.py'],
    'conv-simple': ['tools/conv/run_conv_simple_dma.py'],
    'ew-fp16': [PAGE_RUNNER],
    'ew-int': ['tools/merged/run_ew_int_page_replay.py'],
    'fdiv-systematic': [PAGE_RUNNER],
    'pooling': ['tests/ppu_pooling/', 'tools/ppu/'],
}
HEX64 = re.compile(r'^[0-9a-fA-F]{64}$')


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _rows(manifest: dict, path: Path) -> list[dict]:
    rows = manifest.get('cases', [])
    if isinstance(rows, dict):
        rows = list(rows.values())
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise ValueError(f'{path}: manifest cases must be a list of objects')
    return rows


def _source_hashes(manifest: dict) -> dict[str, str]:
    result: dict[str, str] = {}
    values = manifest.get('source_hashes', {})
    if isinstance(values, dict):
        for path, value in values.items():
            digest = value.get('sha256') if isinstance(value, dict) else value
            if isinstance(digest, str):
                result[str(path)] = digest
    values = manifest.get('source_examples', {})
    if isinstance(values, list):
        for value in values:
            if isinstance(value, dict) and value.get('path') and value.get('sha256'):
                result[str(value['path'])] = str(value['sha256'])
    elif isinstance(values, dict):
        for path, value in values.items():
            digest = value.get('sha256') if isinstance(value, dict) else value
            if isinstance(digest, str):
                result[str(path)] = digest
    revision = manifest.get('source_revision')
    if isinstance(revision, dict):
        selected = revision.get('selected_source')
        digest = revision.get('selected_source_sha256')
        if selected and digest:
            result[str(selected)] = str(digest)
        examples = revision.get('examples', {})
        if isinstance(examples, dict):
            for value in examples.values():
                if isinstance(value, dict) and value.get('path') and value.get('sha256'):
                    result[str(value['path'])] = str(value['sha256'])
    return result


def _file_records(row: dict, declaration_source: str = 'family_manifest') -> dict[str, dict]:
    """Normalize manifest-declared payload files without guessing content."""
    result: dict[str, dict] = {}
    for field in ('files', 'hashes', 'bundle'):
        values = row.get(field)
        if not isinstance(values, dict):
            continue
        for name, record in values.items():
            if not isinstance(name, str) or not ('.' in name):
                continue
            item = result.setdefault(name, {
                'declared': {}, 'declarations': [], 'observed': []})
            fields = {}
            if isinstance(record, dict):
                for key in ('bytes', 'size', 'sha256'):
                    if key in record:
                        fields['bytes' if key == 'size' else key] = record[key]
            elif isinstance(record, str) and HEX64.fullmatch(record):
                fields['sha256'] = record
            if fields:
                item['declarations'].append({
                    'source': declaration_source, 'fields': fields})
                # Keep `declared` as the family-manifest primary for concise
                # consumers; independent bundle declarations stay separate.
                if declaration_source == 'family_manifest' or not item['declared']:
                    item['declared'].update(fields)
    return result


def _case_dirs(family: str, case: str, row: dict) -> list[Path]:
    family_root = CAPTURES / family
    candidates: list[Path] = []
    for key in ('case_dir', 'bundle_dir'):
        value = row.get(key)
        if isinstance(value, str):
            path = Path(value)
            candidates.append(path if path.is_absolute() else family_root / path)
    candidates.extend((
        family_root / 'cases' / case,
        ROOT / 'tests/conv/fixtures' / case,
        ROOT / 'tests/ppu_pooling/fixtures' / case,
    ))
    result = []
    seen = set()
    for candidate in candidates:
        if candidate.is_dir():
            resolved = candidate.resolve()
            if resolved not in seen:
                result.append(resolved)
                seen.add(resolved)
    return result


def _report_index(cases: set[str]) -> dict[str, list[dict]]:
    matches = {case: [] for case in cases}
    build = ROOT / 'build'
    for path in build.rglob('*.json'):
        if path.name not in ('report.json', 'corpus-report.json', 'report.jsonl'):
            continue
        try:
            doc = json.loads(path.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(doc, dict):
            continue
        rows = []
        case = doc.get('case') if isinstance(doc, dict) else None
        if isinstance(case, str) and case in matches:
            rows.append((case, doc))
        families = doc.get('families')
        if isinstance(families, dict):
            for family in families.values():
                if not isinstance(family, dict):
                    continue
                rows.extend((row['case'], row) for row in family.get('results', [])
                            if isinstance(row, dict) and
                            isinstance(row.get('case'), str) and
                            row.get('case') in matches)
        for case, row in rows:
            matches[case].append({
                'path': str(path.relative_to(ROOT)),
                'mtime_ns': path.stat().st_mtime_ns,
                'status': row.get('status', 'PASS' if row.get('ok') else None),
                'ok': row.get('ok'),
                'completed': row.get('completed'),
                'result_code': row.get('result_code'),
                'finished_utc': row.get('finished_utc', doc.get('finished_utc')),
                'tool_version': row.get('tool_version', doc.get('tool_version')),
                'hardware_accessed': row.get('hardware_accessed',
                                              doc.get('hardware_accessed')),
                'detail': row.get('detail', row.get('failure')),
                'source_revision': row.get('source_revision', doc.get('source_revision')),
                'source_hashes': row.get('source_hashes', doc.get('source_hashes_after')),
            })
    return matches


def _family_engine(family: str, case: str) -> str:
    if family == 'conv-gemm-vendor':
        return 'GEMM' if case.startswith('gemm_') else 'vendor convolution'
    return ENGINE[family]


def _oracle_audit(family: str, case: str, numeric_kind: str, oracle: object,
                  host_oracle: object, files: dict[str, dict]) -> dict:
    """Separate a declared reference from the availability of device output."""
    if isinstance(oracle, dict):
        kind = oracle.get('kind')
    elif isinstance(oracle, str):
        kind = oracle
    else:
        kind = None
    kind_text = str(kind or '').lower()
    host_kind = (host_oracle.get('kind') if isinstance(host_oracle, dict)
                 else host_oracle if isinstance(host_oracle, str) else None)
    device_records = files.get('device_out.bin', {}).get('observed', [])
    device_capture_available = bool(device_records)
    if numeric_kind == 'blocked':
        classification = 'blocked_no_comparison_claim'
    elif numeric_kind == 'execution_only':
        classification = 'execution_only_no_binary_oracle'
    elif 'device' in kind_text or 'capture' in kind_text:
        classification = 'captured_device_output_oracle'
    elif kind is not None:
        classification = 'source_or_model_oracle'
    elif device_capture_available:
        classification = 'device_output_available_oracle_unspecified'
    else:
        classification = 'missing_oracle_and_device_output'
    selected_reference = None
    selected_reference_kind = None
    if numeric_kind == 'blocked':
        selected_reference_kind = 'blocked; no comparison run'
    elif family == 'conv-simple' or (family == 'conv-gemm-vendor' and
                                     case.startswith('gemm_')):
        selected_reference = 'device_out.bin'
        selected_reference_kind = 'captured device BO (dispatcher comparator)'
    elif family == 'conv-gemm-vendor':
        selected_reference_kind = 'no unified dispatcher comparator mapped'
    elif family == 'pooling':
        selected_reference = 'expected.bin'
        selected_reference_kind = 'source/model pooling reference'
    elif family == 'ew-int':
        selected_reference = 'expected.bin + expected.mask.bin'
        selected_reference_kind = 'host Python formula with source-derived BO mask'
    elif family == 'ew-fp16':
        selected_reference = 'expected.bin'
        selected_reference_kind = 'donor CPU/NumPy reference'
    elif family == 'fdiv-systematic':
        selected_reference_kind = 'execution-only; no binary oracle'
    return {
        'classification': classification,
        'declared_kind': kind,
        'host_oracle_kind': host_kind,
        'host_oracle_is_source_or_model': host_kind is not None,
        'device_output_available': device_capture_available,
        'device_output_files': device_records,
        'unified_sweep_reference': selected_reference,
        'unified_sweep_reference_kind': selected_reference_kind,
        'oracle_role_resolved': classification not in (
            'device_output_available_oracle_unspecified',
            'missing_oracle_and_device_output'),
    }


def _runner_audit(family: str, case: str, status: str) -> dict:
    dispatcher = (
        f'python3 {UNIFIED_DISPATCHER} --family {{family}} --case {{case}} '
        '--out <fresh-empty-directory>')
    if family == 'conv-gemm-vendor' and case.startswith('gemm_'):
        commands = [] if status == 'BLOCKED' else [
            dispatcher.format(family='gemm', case=case),
            f'python3 tools/cmac/run_gemm_fp32.py --case {case} '
            '--simulator both',
        ]
        return {
            'unified_dispatcher': UNIFIED_DISPATCHER,
            'unified_dispatcher_scope': 'case-in-sweep-family',
            'engine_runner_hints': ['tools/cmac/run_gemm_fp32.py'],
            'reproducible_command_templates': commands,
            'coverage_status': 'runner-exists; current run recorded separately',
        }
    if family == 'conv-gemm-vendor':
        fixture_manifest = ROOT / 'tests/conv/fixtures' / case / 'manifest.json'
        return {
            'unified_dispatcher': None,
            'unified_dispatcher_scope': 'vendor-convolution-not-in-current-sweep',
            'engine_runner_hints': [],
            'reproducible_command_templates': [],
            'fixture_status': ('hash-bound-fixture' if fixture_manifest.is_file()
                               else 'no-admitted-fixture'),
            'fixture_manifest': (str(fixture_manifest.relative_to(ROOT))
                                 if fixture_manifest.is_file() else None),
            'fixture_scope_note': (
                'Fixture is pinned, but no RTL leaf or unified dispatcher runner '
                'executes this vendor-convolution capture.'
                if fixture_manifest.is_file() else
                'READY capture has no admitted hash-bound per-case fixture; see '
                'tests/conv/test_conv_gemm_vendor_fixture_contract.py and '
                'docs/CONV_GEMM_VENDOR_FIXTURES.md. No runner is mapped.'),
            'coverage_status': ('blocked-by-manifest' if status == 'BLOCKED' else
                                'no-runner-mapped'),
        }
    unified = family in ('conv-simple', 'ew-int', 'pooling')
    commands = []
    if family == 'conv-fp16' and status != 'BLOCKED':
        commands = [
            f'python3 tests/conv/runtime/run_runtime_equiv.py --case {case} '
            '--simulator iverilog',
            f'python3 tests/conv/runtime/run_runtime_equiv.py --case {case} '
            '--simulator verilator',
        ]
    elif unified and status != 'BLOCKED':
        commands = [dispatcher.format(family=family, case=case)]
        if family == 'ew-int':
            commands.append('python3 tools/merged/run_ew_int_page_replay.py '
                            '--simulator both')
    elif family == 'ew-fp16' and status != 'BLOCKED':
        commands = [
            f'python3 {PAGE_RUNNER} --family ew-fp16 --cases {case} '
            '--sim both --out <fresh-directory>',
        ]
    elif family == 'fdiv-systematic' and status != 'BLOCKED':
        commands = [
            f'python3 {PAGE_RUNNER} --family fdiv-systematic --cases {case} '
            '--sim both --out <fresh-directory>',
        ]
    return {
        'unified_dispatcher': UNIFIED_DISPATCHER if unified else None,
        'unified_dispatcher_scope': ('case-in-sweep-family' if unified else
                                     'not-in-current-unified-sweep'),
        'engine_runner_hints': RUNNER_HINTS.get(family, []),
        'reproducible_command_templates': commands,
        'coverage_status': ('blocked-by-manifest' if status == 'BLOCKED' else
                             'runner-exists; current run recorded separately'
                             if RUNNER_HINTS.get(family) or unified else
                             'no-runner-mapped'),
    }


def build_ledger() -> dict:
    ledger_cases = []
    status_counts: dict[str, int] = {}
    family_counts = {}
    numeric = 0
    execution_only = 0
    blocked = 0
    runner_counts: dict[str, int] = {}
    oracle_class_counts: dict[str, int] = {}
    file_hash_checks = {'observed': 0, 'matched': 0, 'mismatched': 0,
                        'without_declaration': 0,
                        'cross_bundle_declaration_conflicts': 0}

    manifests = {}
    all_rows: dict[str, list[dict]] = {}
    all_cases: set[str] = set()
    for family in FAMILIES:
        manifest_path = CAPTURES / family / 'manifest.json'
        manifest = json.loads(manifest_path.read_text())
        rows = _rows(manifest, manifest_path)
        manifests[family] = manifest
        all_rows[family] = rows
        all_cases.update(str(row.get('case', row.get('name', 'UNNAMED')))
                         for row in rows)
    reports = _report_index(all_cases)

    for family in FAMILIES:
        manifest_path = CAPTURES / family / 'manifest.json'
        manifest = manifests[family]
        rows = all_rows[family]
        source_map = _source_hashes(manifest)
        family_status: dict[str, int] = {}
        family_ledger_rows = []
        for row in rows:
            case = str(row.get('case', row.get('name', 'UNNAMED')))
            status = str(row.get('status', 'UNSPECIFIED'))
            status_counts[status] = status_counts.get(status, 0) + 1
            family_status[status] = family_status.get(status, 0) + 1
            oracle = row.get('oracle', row.get('expected_oracle'))
            if status == 'BLOCKED':
                blocked += 1
                numeric_kind = 'blocked'
            elif family == 'fdiv-systematic' or oracle == 'none':
                execution_only += 1
                numeric_kind = 'execution_only'
            else:
                numeric += 1
                numeric_kind = 'numeric_comparable'

            files = _file_records(row)
            case_dirs = _case_dirs(family, case, row)
            case_dir = case_dirs[0] if case_dirs else None
            for evidence_dir in case_dirs:
                for path in evidence_dir.iterdir():
                    if not path.is_file():
                        continue
                    observed = {'path': str(path.relative_to(ROOT)),
                                'bytes': path.stat().st_size,
                                'sha256': sha256(path)}
                    record = files.setdefault(
                        path.name, {'declared': {}, 'declarations': [], 'observed': []})
                    record['observed'].append(observed)
            job_path = next((directory / 'job.json' for directory in case_dirs
                             if (directory / 'job.json').is_file()), None)
            job = {}
            if job_path is not None and job_path.is_file():
                try:
                    job = json.loads(job_path.read_text())
                except json.JSONDecodeError:
                    job = {}
            case_manifest_path = next((directory / 'manifest.json'
                                       for directory in case_dirs
                                       if (directory / 'manifest.json').is_file()), None)
            case_manifest = {}
            if case_manifest_path is not None:
                try:
                    case_manifest = json.loads(case_manifest_path.read_text())
                except json.JSONDecodeError:
                    case_manifest = {}

            case_file_records = _file_records(
                {'files': case_manifest.get('files', {})}, 'case_manifest')
            for name, declared_record in case_file_records.items():
                target = files.setdefault(
                    name, {'declared': {}, 'declarations': [], 'observed': []})
                conflicts = target.setdefault('declaration_conflicts', [])
                target['declarations'].extend(declared_record['declarations'])
                for key, value in declared_record['declared'].items():
                    existing = target['declared'].get(key)
                    if existing is not None and existing != value:
                        conflicts.append({
                            'field': key,
                            'existing': existing,
                            'case_manifest': value,
                        })
                    else:
                        target['declared'][key] = value
            declaration_roots = {
                'family_manifest': case_dir,
                'case_manifest': case_manifest_path.parent
                if case_manifest_path is not None else None,
            }
            for record in files.values():
                if record.get('declaration_conflicts'):
                    file_hash_checks['cross_bundle_declaration_conflicts'] += 1
                for observed in record['observed']:
                    applicable = []
                    for declaration in record['declarations']:
                        root = declaration_roots.get(declaration['source'])
                        if root is None or Path(observed['path']).parent != root.relative_to(ROOT):
                            continue
                        fields = declaration['fields']
                        checks = []
                        if 'bytes' in fields:
                            checks.append(fields['bytes'] == observed['bytes'])
                        if 'sha256' in fields:
                            checks.append(fields['sha256'] == observed['sha256'])
                        applicable.append({
                            'source': declaration['source'],
                            'matches': all(checks) if checks else None,
                        })
                    observed['declared_checks'] = applicable
                    observed['matches_declared'] = (
                        all(item['matches'] for item in applicable
                            if item['matches'] is not None)
                        if any(item['matches'] is not None for item in applicable)
                        else None)
                observed_checks = [o['matches_declared'] for o in record['observed']
                                   if o['matches_declared'] is not None]
                record['observed_matches_declared'] = (
                    all(observed_checks) if observed_checks else None)
                for observed in record['observed']:
                    file_hash_checks['observed'] += 1
                    if observed['matches_declared'] is True:
                        file_hash_checks['matched'] += 1
                    elif observed['matches_declared'] is False:
                        file_hash_checks['mismatched'] += 1
                    else:
                        file_hash_checks['without_declaration'] += 1

            source = row.get('source_example')
            source_hash = row.get('source_example_sha256')
            if source and not source_hash:
                source_hash = source_map.get(str(source))

            command_fields = {
                key: row[key] for key in (
                    'regcmd_words', 'regcmd_qwords', 'regcmd_file_words',
                    'regcmd_fetch_words', 'regcmd_padding_words', 'regcmd_size_bytes',
                    'command_stream', 'task_count', 'task_descriptor_contract',
                ) if key in row
            }
            command_stream = case_manifest.get('command_stream')
            if isinstance(command_stream, dict):
                command_fields['command_stream'] = command_stream
            task_records = job.get('tasks')
            if isinstance(task_records, list):
                command_fields['task_records'] = task_records
            elif 'tasks' in row:
                command_fields['task_count'] = row['tasks']
            command_files = {
                name: record for name, record in files.items()
                if any(token in name.lower() for token in
                       ('regcmd', 'command', 'descriptor', 'job.json'))
            }
            relocations = row.get('patches', row.get('relocations'))
            if relocations is None:
                relocations = job.get('patches', job.get('relocations'))
            buffer_files = {
                name: record for name, record in files.items()
                if name.lower().endswith('.bin') and
                not any(token in name.lower() for token in
                        ('expected', 'oracle', 'mask', 'regcmd', 'command', 'job'))
            }
            output_initial = {
                name: record for name, record in files.items()
                if any(token in name.lower() for token in
                       ('out_init', 'output_init', 'initial_output'))
            }
            comparison = row.get('comparison')
            if comparison is None:
                comparison = case_manifest.get('comparison')
            if comparison is None and isinstance(row.get('output'), dict):
                comparison = row['output'].get('comparison')
            if comparison is None and isinstance(oracle, dict):
                comparison = oracle.get('compare', oracle.get('comparison'))

            latest = reports.get(case, [])
            latest_result = max(latest, key=lambda item: item['mtime_ns']) if latest else None
            entry = {
                'family': family,
                'case': case,
                'status': status,
                'blocker_or_notes': row.get('blocker', row.get('caveats', row.get('notes'))),
                'source': {
                    'example': source,
                    'sha256': source_hash,
                    'source_lines': row.get('source_lines'),
                    'family_revision': manifest.get('source_revision'),
                    'other_source_hashes': source_map,
                },
                'generation': {
                    'seed': row.get('seed', manifest.get('seed')),
                    'pattern': row.get('pattern'),
                    'shape': row.get('shape', row.get('shapes')),
                },
                'execution': {
                    'engine': _family_engine(family, case),
                    'command_fields': command_fields or None,
                    'command_files': command_files or None,
                    'relocations': relocations,
                    'buffers': {
                        'declared_sizes': row.get('sizes', row.get('buffers')),
                        'payload_files': buffer_files or None,
                        'output_initial_files': output_initial or None,
                    },
                },
                'oracle': {
                    'numeric_disposition': numeric_kind,
                    'provenance': oracle,
                    'audit': _oracle_audit(family, case, numeric_kind,
                                           oracle, row.get('host_oracle'), files),
                    'host_reference_provenance': row.get('host_oracle'),
                    'manifest_policy': manifest.get('oracle_policy'),
                    'comparison': comparison,
                    'output': case_manifest.get('output'),
                },
                'runner_reconciliation': _runner_audit(family, case, status),
                'file_evidence': files,
                'bundle_dir': str(case_dir.relative_to(ROOT)) if case_dir else None,
                'evidence_dirs': [str(path.relative_to(ROOT)) for path in case_dirs],
                'latest_result': latest_result,
            }
            runner_status = entry['runner_reconciliation']['coverage_status']
            runner_counts[runner_status] = runner_counts.get(runner_status, 0) + 1
            oracle_class = entry['oracle']['audit']['classification']
            oracle_class_counts[oracle_class] = (
                oracle_class_counts.get(oracle_class, 0) + 1)
            family_ledger_rows.append(entry)
            ledger_cases.append(entry)
        family_counts[family] = {
            'entries': len(rows),
            'statuses': family_status,
            'cases': family_ledger_rows,
        }

    return {
        'schema': 'unified-example-case-ledger/v1',
        'generated_utc': datetime.now(timezone.utc).isoformat(timespec='seconds'),
        'inventory': {
            'manifest_families': list(FAMILIES),
            'total_entries': len(ledger_cases),
            'statuses': status_counts,
            'blocked_cases': blocked,
            'numeric_comparable_cases': numeric,
            'execution_only_cases': execution_only,
            'runner_reconciliation_statuses': runner_counts,
            'oracle_classifications': oracle_class_counts,
            'denominator_preserved': True,
            'payload_file_hash_checks': file_hash_checks,
        },
        'families': family_counts,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path,
                        default=ROOT / 'build/unified-image/case-ledger.json')
    args = parser.parse_args()
    ledger = build_ledger()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(ledger, indent=2, sort_keys=True) + '\n')
    inv = ledger['inventory']
    print(f"Wrote {args.out}: {inv['total_entries']} entries, "
          f"{inv['blocked_cases']} BLOCKED, "
          f"{inv['numeric_comparable_cases']} numeric-comparable, "
          f"{inv['execution_only_cases']} execution-only")
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
