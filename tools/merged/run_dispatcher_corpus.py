#!/usr/bin/env python3
"""Sweep dispatcher-supported frozen cases through ONE descriptor path.

Why this exists
  The per-family gates (`tests/merged/test_op_dispatch_*.py`) each prove ONE
  representative case through the dispatcher. This runner covers conv-simple,
  GEMM, pooling and ew-int. EW-FP16/FDIV and other convolution manifests still
  have separate or no unified-dispatcher sweeps; the report records those gaps
  rather than implying this command covers every manifest entry.

What it does, per family
  1. build the dispatcher bench ONCE (Verilator -- seconds, not minutes);
  2. for each case: stage the fixture, run, and compare the output against the
     family's reference under the family's own documented tolerance.

Tolerances are NOT invented here -- they come from the proven runners:
  * conv-simple   : tolerance_abs = 0.001  (tools/conv/run_conv_simple_axi.py:65)
  * gemm          : tolerance per case     (tools/cmac/run_gemm_fp32_axi.py:59-62)
   * pooling       : byte-exact BO except declared tolerant FP16 average lanes
                    (tests/ppu_pooling/fixtures/<case>/manifest.json comparison)
  * ew-int        : exact for the declared lanes
  * EW-FP16/FDIV : not swept by this descriptor-path runner; their separate page
                   runners and the inventory keep their scope explicit. The eight
                   systematic FDIV cases have no binary oracle.

Usage
  python3 tools/merged/run_dispatcher_corpus.py --family conv-simple
  python3 tools/merged/run_dispatcher_corpus.py --all --out build/unified-image/dispatcher-<run-id>
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import platform
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

CAPTURES = ROOT / 'build/rk3588-example-captures'
OUT = ROOT / 'build/dispatcher-corpus'
BUILD_RECORDS: dict[str, dict] = {}

# family -> (bench, top module, capture dir, plusargs builder)
FAMILIES = {
    'conv-simple': dict(
        tb='tests/tb_op_dispatch_conv.sv', top='tb_op_dispatch_conv',
        extra=lambda q: [f'+CQWORDS={q}'],
        ref_kind='fp32', tol=0.001,
    ),
    'gemm': dict(
        tb='tests/tb_op_dispatch_gemm.sv', top='tb_op_dispatch_gemm',
        extra=lambda q: [f'+CQWORDS={q}'],
        ref_kind='fp32', tol=None,          # per-case below
    ),
    'pooling': dict(
        tb='tests/tb_op_dispatch_pool.sv', top='tb_op_dispatch_pool',
        # Pooling pages are selected by ADDRESS inside the band, so the sweep must
        # tell the bench which corpus page to launch: +PAGE=<ready-case index>.
        extra=lambda q: [f'+CQWORDS={q}'],
        ref_kind='pool', tol=0.0625, needs_page=True,
    ),
    'ew-int': dict(
        tb='tests/tb_op_dispatch_ewint.sv', top='tb_op_dispatch_ewint',
        extra=lambda q: [],
        ref_kind='fp16_exact', tol=0.0,
    ),
}
MANIFEST_FAMILIES = (
    'conv-fp16', 'conv-gemm-vendor', 'conv-simple', 'ew-fp16', 'ew-int',
    'fdiv-systematic', 'pooling',
)

GEMM_TOL = {
    'gemm_m2_n2_k1': 0.0, 'gemm_m1_n16_k32': 0.1,
    'gemm_m2_n16_k32': 0.1, 'gemm_m4_n32_k64': 0.1,
}
CONV_C32_FP32_CASE = 'conv_simple_fp16_1x1_c32_h8_w8_oc32'
CONV_C32_FP32_UNTOUCHED_START = 6144


def _sources() -> list[str]:
    return json.loads((ROOT / 'fpga/unified/unified_sources.json').read_text())['sources']


def build(family: str, outdir: Path) -> Path:
    """Build the family's bench ONCE with Verilator."""
    spec = FAMILIES[family]
    obj = outdir / f'obj-{family}'
    cmd = [str(Path('verilator').resolve()) if False else 'verilator',
           '--binary', '--timing', '--assert', '-Wno-fatal', '--timescale', '1ns/1ps',
           '-j', '4', '--top-module', spec['top'], '--Mdir', str(obj), '-o', 'sim',
           '-Itests', '-Irtl/vendor/nvdla', '-DDESIGNWARE_NOEXIST']
    cmd += [str(ROOT / s) for s in _sources()]
    cmd.append(str(ROOT / spec['tb']))
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=3600)
    if r.returncode != 0:
        raise SystemExit(f'{family}: bench build failed\n{r.stdout[-3000:]}')
    BUILD_RECORDS[family] = {
        'command': cmd,
        'tool_version': tool_version(['verilator', '--version']),
        'testbench': spec['tb'],
        'binary': str(obj / 'sim'),
        'binary_sha256': sha_file(obj / 'sim'),
    }
    return obj / 'sim'


def sha_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def tool_version(command: list[str]) -> str:
    try:
        result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True,
                                check=False, timeout=20)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f'unavailable: {type(exc).__name__}: {exc}'
    text = (result.stdout or result.stderr).strip()
    return text.splitlines()[0] if text else f'exit {result.returncode}, no version text'


def git_revision() -> str | None:
    result = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=ROOT,
                            capture_output=True, text=True, check=False)
    return result.stdout.strip() if result.returncode == 0 else None


def source_provenance() -> dict:
    names = set(_sources())
    names.update(spec['tb'] for spec in FAMILIES.values())
    names.update((
        'fpga/unified/unified_sources.json',
        'tools/merged/run_dispatcher_corpus.py',
        'tools/merged/stage_ew_page_case.py',
        'tools/merged/run_ew_page_corpus.py',
        'tools/merged/run_ew_int_page_replay.py',
    ))
    capture_manifests = {
        family: CAPTURES / family / 'manifest.json'
        for family in MANIFEST_FAMILIES
    }
    names.update(str(path.relative_to(ROOT)) for path in capture_manifests.values())
    source_hashes = {
        name: sha_file(ROOT / name) for name in sorted(names)
        if (ROOT / name).is_file()
    }
    missing_source_inputs = sorted(name for name in names
                                   if not (ROOT / name).is_file())
    manifest_hashes = {
        family: sha_file(path) for family, path in capture_manifests.items()
        if path.is_file()
    }
    status = subprocess.run(['git', 'status', '--porcelain'], cwd=ROOT,
                            capture_output=True, text=True, check=False)
    return {
        'source_revision': git_revision(),
        'worktree_dirty': bool(status.stdout.strip()),
        'source_hashes': source_hashes,
        'missing_source_inputs': missing_source_inputs,
        'manifest_hashes': manifest_hashes,
        'python': platform.python_version(),
        'verilator': tool_version(['verilator', '--version']),
    }


def stage(family: str, case: str, outdir: Path) -> Path:
    r = subprocess.run([sys.executable, str(ROOT / 'tools/merged/stage_ew_page_case.py'),
                        '--family', family, '--case', case, '--out-dir', str(outdir)],
                       cwd=ROOT, capture_output=True, text=True, timeout=900)
    if r.returncode != 0:
        raise SystemExit(f'{family}/{case}: staging failed\n{r.stdout}{r.stderr}')
    return outdir / case


def staged_hashes(stem: Path) -> dict[str, str]:
    """Hash the prefix-named files emitted by stage_ew_page_case.py.

    `stem` is the case filename prefix (not a directory). Keep the optional
    directory walk for callers that deliberately stage a per-case directory,
    but the regular stager contract is the sibling-file branch above.
    """
    files = sorted(path for path in stem.parent.iterdir()
                   if path.is_file() and
                   (path == stem.with_name(f'{stem.name}_meta.json') or
                    path.name.startswith(stem.name + '_')))
    if stem.is_dir():
        files.extend(path for path in stem.iterdir() if path.is_file())
    return {str(path.relative_to(stem.parent)): sha_file(path)
            for path in sorted(set(files))}


def staged_buffer_bytes(stem: Path, name: str) -> int:
    """Get a BO's declared size from the stager metadata, not the oracle."""
    meta_path = stem.with_name(f'{stem.name}_meta.json')
    if not meta_path.is_file():
        raise ValueError(f'missing stage metadata: {meta_path}')
    meta = json.loads(meta_path.read_text())
    matches = [int(row['bytes']) for row in meta.get('buffers', [])
               if row.get('name') == name]
    if len(matches) != 1 or matches[0] <= 0:
        raise ValueError(f'expected one positive declared {name!r} BO size in '
                         f'{meta_path}, found {matches}')
    return matches[0]


def case_seed(family: str, case: str, row: dict) -> object:
    if row.get('seed') is not None:
        return row['seed']
    capture_family = 'conv-gemm-vendor' if family == 'gemm' else family
    candidates = (
        CAPTURES / capture_family / 'cases' / case / 'manifest.json',
        ROOT / 'tests/ppu_pooling/fixtures' / case / 'manifest.json',
        ROOT / 'tests/conv/fixtures' / case / 'manifest.json',
    )
    for path in candidates:
        if path.is_file():
            manifest = json.loads(path.read_text())
            if 'seed' in manifest:
                return manifest['seed']
    return None


def oracle_record(path: Path, kind: str, compared_bytes: int | None = None) -> dict:
    try:
        display_path = str(path.relative_to(ROOT))
    except ValueError:
        display_path = str(path)
    return dict(oracle=path.name, oracle_path=display_path,
                oracle_kind=kind,
                oracle_sha256=sha_file(path),
                oracle_bytes=path.stat().st_size,
                compared_bytes=(path.stat().st_size if compared_bytes is None
                                else compared_bytes),
                oracle_is_device_capture=(kind == 'device-captured-BO'))


def path_record(path: Path) -> str:
    try:
        return str(path.relative_to(ROOT))
    except ValueError:
        return str(path)


def pool_page_index(case: str) -> int:
    """The corpus page index of a pooling case (sorted READY order)."""
    man = json.loads((CAPTURES / 'pooling/manifest.json').read_text())
    ready = sorted(man.get('ready_cases') or [])
    return ready.index(case) if case in ready else -1


def case_inventory(family: str, capdir: Path) -> dict[str, dict]:
    """Return case metadata from the authored corpus inventory when available.

    Capture manifests are authoritative for the denominator and statuses. Bundle
    directories are unioned only to expose undeclared payloads, never used to
    silently drop blocked entries. BLOCKED records remain visible as skips;
    READY and device-refused records retain their original pass/fail meaning.
    """
    manifest_path = capdir.parent / 'manifest.json'
    manifest = json.loads(manifest_path.read_text())
    rows = manifest.get('cases', [])
    if isinstance(rows, dict):
        normalized = []
        for name, value in rows.items():
            row = dict(value) if isinstance(value, dict) else {}
            row.setdefault('case', name)
            normalized.append(row)
        rows = normalized
    inventory = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError(f'{manifest_path}: cases must contain objects')
        name = row.get('case', row.get('name'))
        if not isinstance(name, str):
            raise ValueError(f'{manifest_path}: case record missing string name')
        inventory[name] = dict(row, case=name,
                               status=row.get('status', 'READY'))
    # Preserve any observed bundle absent from its manifest as an explicit
    # failure candidate; never silently drop it or label it READY.
    if capdir.is_dir():
        for path in capdir.iterdir():
            if path.is_dir() and path.name not in inventory:
                inventory[path.name] = dict(case=path.name,
                                            status='UNDECLARED_BUNDLE')
    return inventory


def corpus_inventory_summary() -> dict:
    """Recompute the denominator from all seven frozen family manifests.

    Blocked and non-numeric cases stay in the inventory. The compatibility key
    `full_corpus_cases` means numeric-comparable entries; raw and execution-only
    counts are reported alongside it so neither category is hidden.
    """
    by_family = {}
    total_entries = 0
    numeric_comparable = 0
    execution_only = 0
    status_counts: dict[str, int] = {}
    for family in MANIFEST_FAMILIES:
        path = CAPTURES / family / 'manifest.json'
        manifest = json.loads(path.read_text())
        rows = manifest.get('cases', [])
        if not isinstance(rows, list):
            raise ValueError(f'{path}: cases must be a list')
        family_status: dict[str, int] = {}
        family_numeric = 0
        family_execution_only = 0
        for row in rows:
            status = str(row.get('status', 'UNSPECIFIED'))
            family_status[status] = family_status.get(status, 0) + 1
            status_counts[status] = status_counts.get(status, 0) + 1
            total_entries += 1
            if status == 'BLOCKED':
                continue
            # The systematic FDIV set characterizes behavior but has no binary
            # expected output. Keep it visible, never label it a numeric PASS.
            if family == 'fdiv-systematic' or row.get('oracle') == 'none':
                execution_only += 1
                family_execution_only += 1
            else:
                numeric_comparable += 1
                family_numeric += 1
        by_family[family] = dict(
            entries=len(rows), statuses=family_status,
            numeric_comparable=family_numeric,
            execution_only=family_execution_only,
        )
    return dict(total_entries=total_entries, statuses=status_counts,
                numeric_comparable_cases=numeric_comparable,
                execution_only_cases=execution_only, families=by_family)


def sweep_acceptance(total: int, passed: int, skipped: int) -> dict:
    """Compute runner status without removing skipped entries from its total."""
    if min(total, passed, skipped) < 0 or passed + skipped > total:
        raise ValueError('invalid sweep accounting')
    runnable = total - skipped
    runnable_pass = runnable > 0 and passed == runnable
    configured_pass = total > 0 and runnable_pass and skipped == 0
    status = ('CONFIGURED_SWEEP_PASS_NOT_FULL_CORPUS' if configured_pass else
              'RUNNABLE_CASES_PASS_WITH_SKIPS_NOT_FULL_CORPUS'
              if runnable_pass else 'INCOMPLETE_OR_FAILED_SWEEP')
    return dict(total=total, passed=passed, skipped=skipped,
                runnable_total=runnable,
                runnable_passed=runnable_pass,
                configured_passed=configured_pass,
                acceptance_status=status)


def gemm_command_lengths(meta: dict) -> tuple[int, int]:
    """Return the complete raw BO length and GEMM body amount separately."""
    try:
        raw_bo_qwords = int(meta['raw_bo_qwords'])
        regcmd_qwords = int(meta['regcmd_words_qwords'])
        start_amount_qwords = int(meta['start_amount_qwords'])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f'incomplete GEMM command-length metadata: {exc}') from exc
    if raw_bo_qwords != regcmd_qwords:
        raise ValueError(
            f'GEMM raw BO length {raw_bo_qwords} != staged command length '
            f'{regcmd_qwords}')
    if start_amount_qwords <= 0 or start_amount_qwords > raw_bo_qwords:
        raise ValueError(
            f'invalid GEMM body amount {start_amount_qwords} for '
            f'{raw_bo_qwords}-QWORD raw BO')
    return raw_bo_qwords, start_amount_qwords


def conv_buffer_bases(case: str) -> dict[str, int]:
    """Return the capture-bound input/weight/output placement for a conv case.

    Frozen fixtures live under tests/conv/fixtures; newly authored donor captures
    live under build/rk3588-example-captures/conv-simple/cases. Their recorded
    command_stream.addresses are authoritative. Stage operands at those same
    addresses patched into the raw command words; do not relocate implicitly.
    """
    manifests = (ROOT / 'tests/conv/fixtures' / case / 'manifest.json',
                 CAPTURES / 'conv-simple/cases' / case / 'manifest.json')
    for man_path in manifests:
        if not man_path.is_file():
            continue
        addrs = json.loads(man_path.read_text()).get(
            'command_stream', {}).get('addresses') or {}
        if addrs:
            result = {'input': 0x1000, 'weight': 0x2000, 'out': 0x3000}
            for name in result:
                value = addrs.get(name, result[name])
                result[name] = int(value) if isinstance(value, int) else int(value, 16)
            return result
    return {'input': 0x1000, 'weight': 0x2000, 'out': 0x3000}


def run_case(sim: Path, family: str, stem: Path, dump: Path) -> dict:
    qwords = 0
    start_amount = None
    case_meta = {}
    meta = stem.parent / f'{stem.name}_meta.json'
    if meta.is_file():
        case_meta = json.loads(meta.read_text())
        qwords = int(case_meta.get('regcmd_words_qwords', 0))
    # GEMM's DMA validates the 45-QWORD body amount, while the staged raw BO is
    # the complete 50-QWORD capture (including its padded QWORDs). Keep those
    # independent values at their respective boundaries.
    if family == 'gemm':
        qwords, start_amount = gemm_command_lengths(case_meta)
    args = [f'+STIM={stem}', f'+NAME={stem.name}', '+ECASE=0', f'+OUT={dump}']
    if FAMILIES[family].get('needs_page'):
        idx = pool_page_index(stem.name)
        if idx < 0:
            return {'output': 'SKIP_NOT_READY', 'command': None,
                    'returncode': None}
        args.append(f'+PAGE={idx}')
    if family == 'conv-simple':
        bases = conv_buffer_bases(stem.name)
        args += [f'+INBASE={bases["input"]:x}',
                 f'+WTBASE={bases["weight"]:x}',
                 f'+OUTBASE={bases["out"]:x}',
                 f'+OUTBYTES={staged_buffer_bytes(stem, "out")}']
    if start_amount is not None:
        args.append(f'+AMOUNT={start_amount}')
    # NOTE: the bench appends "_out.hex" to +OUT.
    args += FAMILIES[family]['extra'](qwords)
    command = [str(sim)] + args
    started = time.monotonic()
    try:
        r = subprocess.run(command, cwd=ROOT, capture_output=True, text=True,
                           timeout=1800)
    except Exception as exc:
        return {'output': f'RUNNER_ERROR: {type(exc).__name__}: {exc}',
                'command': command, 'returncode': None,
                'duration_seconds': time.monotonic() - started,
                'failure': f'{type(exc).__name__}: {exc}'}
    return {'output': r.stdout + r.stderr,
            'command': command,
            'returncode': r.returncode,
            'duration_seconds': time.monotonic() - started}


def _f32(w: int) -> float:
    return struct.unpack('<f', struct.pack('<I', w))[0]


def _f16(w: int) -> float:
    return struct.unpack('<e', struct.pack('<H', w))[0]


def parse_dump(p: Path) -> list[int | None]:
    vals = []
    for line in p.read_text().split():
        if not line.strip():
            continue
        low = line.lower()
        vals.append(None if ('x' in low or 'z' in low) else int(line, 16))
    return vals


def dump_words_to_bytes(words: list[int | None]) -> list[int | None]:
    result: list[int | None] = []
    for word in words:
        if word is None:
            result.extend((None,) * 4)
        else:
            result.extend(struct.pack('<I', word))
    return result


def compare(family: str, case: str, dump: Path) -> tuple[bool, str, dict]:
    """Compare the dump against the family's frozen reference.

    ORACLE RULE: the reference is the fixture's OWN `device_out.bin` -- the
    device capture -- exactly as the proven runners stage it
    (`tools/conv/run_conv_simple_axi.py:153` writes `device_out.bin` as
    `expected.hex`; `tools/cmac/run_gemm_fp32_axi.py:127` reads
    `fixture/'device_out.bin'` and compares the complete output BO).
    `expected.bin` in those fixtures is the LOGICAL host repack; comparing a
    hardware SURFACE against a logical repack reports a "row-placement defect"
    for every multi-row GEMM that is actually a COMPARISON defect.
    """
    spec = FAMILIES[family]
    if not dump.is_file():
        return False, 'no output dump', {}

    if family in ('conv-simple', 'gemm'):
        fx = ROOT / 'tests/conv/fixtures' / case
        if not fx.is_dir():
            fx = CAPTURES / 'conv-gemm-vendor/cases' / case
        ref = fx / 'device_out.bin'
        if not ref.is_file():
            # AUTHORED cases live in the capture bundle and carry their device BO
            # there; tests/conv/fixtures/ is only populated for frozen fixtures.
            alt = CAPTURES / 'conv-simple/cases' / case / 'device_out.bin'
            if alt.is_file():
                ref = alt
                fx = alt.parent
        if not ref.is_file():
            return False, f'NO DEVICE ORACLE for {case} (not compared)', {}
        man_p = fx / 'manifest.json'
        man = json.loads(man_p.read_text()) if man_p.is_file() else {}
        exp = ref.read_bytes()
        got = parse_dump(dump)
        gb = dump_words_to_bytes(got)
        if len(gb) != len(exp):
            return False, (f'complete BO dump {len(gb)} B != device BO '
                           f'{len(exp)} B'), {}
        # Element width from the fixture's own declared output dtype.
        dtype = str(man.get('dtype', {}).get('output', ''))
        fp16 = 'float16' in dtype
        elem = 2 if fp16 else 4
        n = len(exp) // elem
        if spec['tol'] is not None:
            tol = float(spec['tol'])
        else:
            tol = float(GEMM_TOL.get(case, 0.0))
        bad, exact, worst = [], 0, 0.0
        for i in range(0, n * elem, elem):
            if fp16:
                e = _f16(struct.unpack('<H', exp[i:i + 2])[0])
                raw = gb[i:i + 2]
                g = (None if any(value is None for value in raw) else
                     _f16(struct.unpack('<H', bytes(raw))[0]))
            else:
                e = _f32(struct.unpack('<I', exp[i:i + 4])[0])
                raw = gb[i:i + 4]
                g = (None if any(value is None for value in raw) else
                     _f32(struct.unpack('<I', bytes(raw))[0]))
            if g is None:
                bad.append(i // elem)
                continue
            if e == g:
                exact += 1
                continue
            d = abs(e - g)
            worst = max(worst, d)
            if not d <= tol:
                bad.append(i // elem)
        untouched_mismatches = 0
        if case == CONV_C32_FP32_CASE:
            # The pinned device BO and its initialized zero tail establish that
            # bytes 6144..8191 are not written by the C32 FP32 surface walk.
            # Keep this exact even though computed FP32 values use a tolerance.
            tail = CONV_C32_FP32_UNTOUCHED_START
            if len(exp) != 8192 or tail > len(exp):
                return False, 'C32 FP32 output/tail contract size changed', {}
            untouched_mismatches = sum(
                actual is None or actual != expected
                for actual, expected in zip(gb[tail:], exp[tail:]))
        ok = not bad and untouched_mismatches == 0
        msg = (f'{n} {dtype or "fp32"} elements vs device capture, {exact} bit-exact, '
               f'worst |delta|={worst:.3e} <= tol {tol}, failures={len(bad)}, '
               f'untouched-tail byte mismatches={untouched_mismatches}')
        return ok, msg, dict(elements=n, exact=exact, worst=worst, tol=tol,
                             failures=len(bad),
                             untouched_tail_byte_mismatches=untouched_mismatches,
                             **oracle_record(ref, 'device-captured-BO', len(exp)))

    if family == 'pooling':
        fx = ROOT / 'tests/ppu_pooling/fixtures' / case
        if not (fx / 'manifest.json').is_file():
            return False, f'NO FIXTURE for {case} (not compared)', {}
        man = json.loads((fx / 'manifest.json').read_text())
        cmp_ = man['comparison']
        dtype = case.partition('_')[0]
        width = {'int8': 1, 'int16': 2, 'fp16': 2}.get(dtype)
        size = int(cmp_.get('logical_value_bytes',
                            2 * cmp_.get('logical_value_lanes_fp16', 0)))
        if not width or not 0 < size <= 4096 or size % width:
            return False, f'invalid pool value extent or type for {case}', {}
        lanes = size // width
        # The original valid average records its source atol in the scope
        # text. Global average instead requires exact device bytes.
        default_tol = spec['tol'] if case == 'fp16_avg_k2s1_valid_c8_h4w4' else 0
        tol = float(cmp_.get('tolerance', default_tol))
        if tol and (not case.startswith('fp16_avg_') or tol != spec['tol']):
            return False, f'unsupported pool tolerance for {case}', {}
        # Some fixtures ship the reference as device_out.bin (the capture itself),
        # others as expected.bin (the recomputed oracle). Prefer expected.bin.
        ref = fx / 'expected.bin'
        if not ref.is_file():
            ref = fx / 'device_out.bin'
        if not ref.is_file():
            return False, f'NO REFERENCE for {case} (not compared)', {}
        exp = ref.read_bytes()
        got = parse_dump(dump)
        gb = dump_words_to_bytes(got)
        if len(exp) != 4096:
            return False, f'invalid pool reference size {len(exp)} for {case}', {}
        if len(gb) != len(exp):
            return False, (f'complete BO dump {len(gb)} B != reference BO '
                           f'{len(exp)} B for {case}'), {}
        bad = 0
        worst = 0.0
        for i in range(0, size, width):
            raw = gb[i:i + width]
            if None in raw:
                bad += 1
                continue
            expected = exp[i:i + width]
            actual = bytes(raw)
            if actual == expected:
                continue
            if dtype == 'fp16':
                d = abs(struct.unpack('<e', expected)[0] - struct.unpack('<e', actual)[0])
            else:
                d = abs(int.from_bytes(expected, 'little', signed=True) -
                        int.from_bytes(actual, 'little', signed=True))
            worst = max(worst, d)
            if not tol or not d <= tol:  # exact bytes or ordered FP16 comparison
                bad += 1
        # The complete reference includes page 7's gap AND index atom.
        tail_ok = gb[size:] == list(exp[size:])
        if 'tail_start' in cmp_:
            init = fx / 'out_init.bin'
            tail_ok = (tail_ok and int(cmp_['tail_start']) == size and
                       init.is_file() and init.read_bytes()[size:] == exp[size:])
        ok = (bad == 0) and tail_ok
        msg = (f'{lanes} {dtype} lanes, tol={tol}, failures={bad}, '
               f'non-value bytes exact={tail_ok}')
        return ok, msg, dict(lanes=lanes, worst=worst, failures=bad,
                             tail_ok=tail_ok,
                             **oracle_record(ref, str(man.get('oracle', {}).get(
                                 'kind', 'unspecified')), len(exp)))

    if family == 'ew-int':
        case_dir = CAPTURES / 'ew-int/cases' / case
        ref = case_dir / 'expected.bin'
        exp = ref.read_bytes()
        mask_path = case_dir / 'expected.mask.bin'
        mask = mask_path.read_bytes()
        if len(mask) != len(exp):
            return False, f'expected mask {len(mask)} B != reference {len(exp)} B', {}
        if any(value not in (0x00, 0xFF) for value in mask):
            return False, 'expected mask contains values other than 00/ff', {}
        gb = dump_words_to_bytes(parse_dump(dump))
        if len(gb) != len(exp):
            return False, f'complete BO dump {len(gb)} B != masked BO {len(exp)} B', {}
        bad = [i for i, (actual, expected, asserted) in
               enumerate(zip(gb, exp, mask))
               if asserted and (actual is None or actual != expected)]
        ok = not bad
        asserted_bytes = sum(value != 0 for value in mask)
        if asserted_bytes == 0:
            return False, 'expected mask asserts no output bytes', {}
        msg = (f'{asserted_bytes} asserted bytes in complete BO mask, '
               f'mismatches={len(bad)}')
        return ok, msg, dict(asserted_bytes=asserted_bytes, failures=len(bad),
                             **oracle_record(ref, 'host-python-formula', len(exp)),
                             mask_path=str(mask_path.relative_to(ROOT)),
                             mask_sha256=sha_file(mask_path),
                             output_bytes=len(gb))

    return False, f'unhandled family {family}', {}


def sweep(family: str, cases: list[str] | None, keep: bool) -> dict:
    spec = FAMILIES[family]
    capdir = (CAPTURES / ('conv-gemm-vendor' if family == 'gemm' else family) / 'cases')
    if not (capdir.parent / 'manifest.json').is_file():
        return dict(family=family, error=f'no family manifest beside {capdir}')
    inventory = case_inventory(family, capdir)
    all_cases = sorted(inventory)
    # conv-gemm-vendor holds conv cases too; a GEMM sweep must only walk gemm_*.
    if family == 'gemm':
        all_cases = [c for c in all_cases if c.startswith('gemm_')]
    if cases:
        all_cases = [c for c in all_cases if c in cases]
    outdir = OUT / family
    outdir.mkdir(parents=True, exist_ok=True)
    try:
        sim = build(family, outdir)
    except (SystemExit, Exception) as exc:
        results = []
        for case in all_cases:
            row = inventory[case]
            blocked = row.get('status') == 'BLOCKED'
            results.append(dict(
                case=case, ok=False, completed=False, result_code=None,
                skipped=blocked, status=row.get('status'),
                seed=case_seed(family, case, row),
                detail=(f'BLOCKED: {row.get("blocker", "no runnable capture")}'
                        if blocked else f'BUILD FAILED: {exc}')))
        return dict(family=family, cases=len(all_cases), passed=0,
                    skipped=sum(1 for row in results if row.get('skipped')),
                    results=results, build_failure=str(exc))

    results = []
    for case in all_cases:
        row = inventory[case]
        if row.get('status') == 'BLOCKED':
            results.append(dict(case=case, ok=False, completed=False,
                                result_code=None, skipped=True,
                                status=row.get('status'), seed=case_seed(family, case, row),
                                detail=f'BLOCKED: {row.get("blocker", "no runnable capture")}'))
            continue
        if row.get('status') not in ('READY', 'READY_DEVICE_CAPTURED_ENGINE_REFUSED'):
            results.append(dict(case=case, ok=False, completed=False,
                                result_code=None,
                                status=row.get('status'), seed=case_seed(family, case, row),
                                detail=f'unsupported manifest status {row.get("status")!r}'))
            continue
        stem_dir = outdir / 'stim'
        stem_dir.mkdir(exist_ok=True)
        try:
            stem = stage(family, case, stem_dir)
        except (SystemExit, Exception) as e:
            results.append(dict(case=case, ok=False, detail=str(e),
                                completed=False, result_code=None,
                                status=row.get('status'), seed=case_seed(family, case, row),
                                stage_command=[sys.executable,
                                    str(ROOT / 'tools/merged/stage_ew_page_case.py'),
                                    '--family', family, '--case', case,
                                    '--out-dir', str(stem_dir)]))
            continue
        dump = outdir / case
        staged_file_hashes = staged_hashes(stem)
        invocation = run_case(sim, family, stem, dump)
        out = invocation['output']
        if out == 'SKIP_NOT_READY':
            results.append(dict(case=case, ok=False, completed=False,
                                result_code=None,
                                detail='NOT A READY CASE (no band page; not compared)',
                                skipped=True, status=row.get('status'),
                                seed=case_seed(family, case, row),
                                staged_file_hashes=staged_file_hashes,
                                dispatch_command=invocation['command']))
            continue
        passed = (invocation['returncode'] == 0 and
                  'PASS_OP_DISPATCH' in out and 'failures=0' in out)
        rc = None
        import re
        m = re.search(r'RESULT_CODE = (\w+)', out)
        if m:
            rc = m.group(1)
        result_code_ok = rc == '00'
        passed = passed and result_code_ok
        dump_file = Path(f'{dump}_out.hex')
        try:
            ok, msg, stats = compare(family, case, dump_file)
        except Exception as exc:
            ok, msg, stats = False, (
                f'comparison error {type(exc).__name__}: {exc}'), {}
        log_file = outdir / f'{case}.log'
        log_file.write_text(out)
        if not dump_file.is_file():
            sys.stderr.write(f'{case}: bench produced no dump\n{out[-1500:]}\n')
        results.append(dict(case=case, ok=bool(ok and passed), detail=msg,
                            completed=passed, result_code=rc,
                            expected_result_code='00', result_code_ok=result_code_ok,
                            runner_returncode=invocation['returncode'],
                            runner_duration_seconds=invocation.get('duration_seconds'),
                            runner_failure=invocation.get('failure'),
                            status=row.get('status'), seed=case_seed(family, case, row),
                            stage_command=[sys.executable,
                                str(ROOT / 'tools/merged/stage_ew_page_case.py'),
                             '--family', family, '--case', case,
                             '--out-dir', str(stem_dir)],
                            dispatch_command=invocation['command'],
                            simulator_log=str(log_file.relative_to(OUT)),
                            simulator_log_sha256=sha_file(log_file),
                            output_dump_sha256=(sha_file(dump_file)
                                                if dump_file.is_file() else None),
                            output_dump_bytes=(dump_file.stat().st_size
                                               if dump_file.is_file() else None),
                            staged_file_hashes=staged_file_hashes, **stats))
    if not keep:
        pass
    return dict(family=family, cases=len(all_cases), results=results)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--family', choices=sorted(FAMILIES))
    ap.add_argument('--all', action='store_true')
    ap.add_argument('--case', action='append', default=None)
    ap.add_argument('--keep', action='store_true')
    ap.add_argument('--out', type=Path, default=None,
                    help='fresh evidence directory (must be empty or absent)')
    args = ap.parse_args()

    fams = sorted(FAMILIES) if args.all else [args.family] if args.family else []
    if not fams:
        ap.error('choose --family or --all')
    global OUT
    if args.out is None:
        run_id = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
        selected_out = ROOT / 'build/unified-image' / f'dispatcher-corpus-{run_id}'
    else:
        selected_out = args.out if args.out.is_absolute() else ROOT / args.out
    if selected_out.exists() and (not selected_out.is_dir() or
                                  any(selected_out.iterdir())):
        ap.error(f'--out must be fresh or empty: {selected_out}')
    selected_out.mkdir(parents=True, exist_ok=True)
    OUT = selected_out

    started_utc = datetime.now(timezone.utc).isoformat(timespec='seconds')
    provenance_before = source_provenance()
    summary = []
    for fam in fams:
        print(f'\n=== {fam} ===', flush=True)
        r = sweep(fam, args.case, args.keep)
        if 'error' in r:
            print(f'  {r["error"]}')
            summary.append(r)
            continue
        n_ok = sum(1 for x in r['results'] if x['ok'])
        n_skip = sum(1 for x in r['results'] if x.get('skipped'))
        n_runnable = r['cases'] - n_skip
        print(f'  {n_ok}/{r["cases"]} manifest entries PASS; '
              f'{n_ok}/{n_runnable} runnable pass, {n_skip} skipped')
        for x in r['results']:
            mark = 'SKIP' if x.get('skipped') else 'PASS' if x['ok'] else 'FAIL'
            print(f'    [{mark}] {x["case"]}: {x["detail"]}' +
                  (f'  (RESULT_CODE={x.get("result_code")})' if not x['ok'] else ''))
        r['passed'] = n_ok
        r['skipped'] = n_skip
        summary.append(r)

    total = sum(r.get('cases', 0) for r in summary if 'cases' in r)
    total_ok = sum(r.get('passed', 0) for r in summary if 'passed' in r)
    total_skip = sum(r.get('skipped', 0) for r in summary if 'skipped' in r)
    acceptance = sweep_acceptance(total, total_ok, total_skip)
    runnable_total = acceptance['runnable_total']
    runnable_pass = acceptance['runnable_passed']
    configured_pass = acceptance['configured_passed']
    print(f'\n=== CONFIGURED DISPATCHER SWEEP: {total_ok}/{total} manifest entries PASS '
          f'({total_ok}/{runnable_total} runnable, {total_skip} skipped) ===')

    report = OUT / 'corpus-report.json'
    report.parent.mkdir(parents=True, exist_ok=True)
    merged = {}
    if report.is_file():
        try:
            merged = json.loads(report.read_text()).get('families', {}) or {}
        except json.JSONDecodeError:
            merged = {}
    for r in summary:
        if 'cases' in r:
            merged[r['family']] = r
    all_total = sum(v.get('cases', 0) for v in merged.values())
    all_ok = sum(v.get('passed', 0) for v in merged.values())
    all_skip = sum(v.get('skipped', 0) for v in merged.values())
    all_runnable = all_total - all_skip
    inventory = corpus_inventory_summary()
    provenance_after = source_provenance()
    changed_sources = sorted(
        name for name in set(provenance_before['source_hashes']) |
        set(provenance_after['source_hashes'])
        if provenance_before['source_hashes'].get(name) !=
        provenance_after['source_hashes'].get(name))
    not_yet_swept = sorted(set(FAMILIES) - set(merged))
    manifest_gaps = [
        'conv-fp16', 'conv-gemm-vendor-convolution',
        'ew-fp16', 'fdiv-systematic',
    ]
    doc = dict(families=merged, swept_total=all_total, swept_passed=all_ok,
               swept_skipped=all_skip,
               swept_runnable_total=all_runnable,
               swept_runnable_passed=(all_ok == all_runnable and all_runnable > 0),
               full_corpus_cases=inventory['numeric_comparable_cases'],
               full_inventory=inventory,
               not_yet_swept=not_yet_swept,
               not_yet_swept_manifest_components=manifest_gaps,
                acceptance_status=acceptance['acceptance_status'],
                configured_sweep_passed=configured_pass,
                configured_runnable_cases_passed=runnable_pass,
               full_manifest_sweep_complete=False,
               required_manifest_families=list(MANIFEST_FAMILIES),
               fresh_output_directory=path_record(OUT),
               started_utc=started_utc,
               finished_utc=datetime.now(timezone.utc).isoformat(timespec='seconds'),
               tools=provenance_after,
               source_hashes_before=provenance_before['source_hashes'],
               source_hashes_after=provenance_after['source_hashes'],
               changed_sources_during_run=changed_sources,
               build_commands=BUILD_RECORDS,
               # These counts are executed by separate EW page runners, not by
               # the unified descriptor-path benches in this script.
               separate_page_runner_cases=dict(
                   ew_fp16=inventory['families']['ew-fp16']['numeric_comparable'],
                   fdiv_systematic=inventory['families']['fdiv-systematic']
                   ['execution_only']),
                # These manifest components are not yet swept through the
                # unified descriptor-path benches here. Some have page-level
                # evidence, but that is not dispatcher-path evidence.
                )
    report.write_text(json.dumps(doc, indent=2) + '\n')
    print(f'  report: {report}')
    return 0 if configured_pass else 1


if __name__ == '__main__':
    sys.exit(main())
