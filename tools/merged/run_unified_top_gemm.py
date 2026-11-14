#!/usr/bin/env python3
"""Replay one captured GEMM command through RKOP on the actual unified top.

The captured job declares its 4096-byte output BO as output-only, with no initial
contents. This test therefore preloads a documented canary (test stimulus),
compares the source-declared output surface to the device capture, and checks the
entire remaining BO byte-exactly against the canary. It does not claim that the
capture's undocumented output-allocation initial state was replayed.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import platform
import struct
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from tools.merged import run_dispatcher_corpus as corpus  # noqa: E402
from tools.merged import vivado_merged_image as image  # noqa: E402
from tools.merged.stage_ew_page_case import BANK_GEMM  # noqa: E402

CASE = 'gemm_m2_n2_k1'
BENCH = 'tests/tb_ypcb_unified_gemm.sv'
STUBS = 'tests/merged/merged_primitive_stubs.sv'
STAGER = 'tools/merged/stage_ew_page_case.py'
CANARY = 0xA5C35A3C


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def command_result(argv: list[str], *, timeout: int,
                   cwd: Path = ROOT) -> tuple[subprocess.CompletedProcess[str], float]:
    start = time.monotonic()
    try:
        result = subprocess.run(argv, cwd=cwd, capture_output=True, text=True,
                                timeout=timeout, check=False)
    except subprocess.TimeoutExpired as exc:
        def text(value: str | bytes | None) -> str:
            if value is None:
                return ''
            return value.decode(errors='replace') if isinstance(value, bytes) else value
        result = subprocess.CompletedProcess(
            argv, 124, text(exc.stdout),
            text(exc.stderr) + f'\nTIMEOUT after {timeout} seconds\n')
    return result, time.monotonic() - start


def which(name: str) -> str | None:
    from shutil import which as find
    return find(name)


def tool_version(name: str) -> str:
    exe = which(name)
    if not exe:
        return 'unavailable'
    result = subprocess.run([exe, '-V'], cwd=ROOT, capture_output=True,
                            text=True, timeout=20, check=False)
    text = (result.stdout or result.stderr).splitlines()
    return text[0] if text else f'exit={result.returncode}, no version text'


def revision() -> str | None:
    result = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=ROOT,
                            capture_output=True, text=True, check=False)
    return result.stdout.strip() if result.returncode == 0 else None


def compare_surface_and_canary(dump: Path, *, ref: bytes, surface_bytes: int,
                               output_bytes: int, tolerance: float) -> tuple[bool, str, dict]:
    words = corpus.parse_dump(dump)
    actual = corpus.dump_words_to_bytes(words)
    if len(actual) != output_bytes or len(ref) != output_bytes:
        return False, (f'complete output BO length actual={len(actual)} reference='
                       f'{len(ref)} expected={output_bytes}'), {}
    if surface_bytes <= 0 or surface_bytes > output_bytes or surface_bytes % 64:
        return False, f'invalid source-declared surface extent {surface_bytes}', {}

    failures = 0
    exact = 0
    worst = 0.0
    for offset in range(0, surface_bytes, 4):
        got_bytes = actual[offset:offset + 4]
        if any(value is None for value in got_bytes):
            failures += 1
            continue
        got = corpus._f32(struct.unpack('<I', bytes(got_bytes))[0])
        expected = corpus._f32(struct.unpack('<I', ref[offset:offset + 4])[0])
        if not math.isfinite(got) or not math.isfinite(expected):
            failures += 1
            continue
        expected_bytes = ref[offset:offset + 4]
        bit_exact = bytes(got_bytes) == expected_bytes
        if bit_exact:
            exact += 1
        delta = abs(got - expected)
        worst = max(worst, delta)
        # This captured case declares exact comparison. A numeric zero delta
        # alone would incorrectly accept +0.0 versus -0.0, so zero tolerance
        # means byte-exact FP32 representation; nonzero tolerances retain the
        # numeric comparator for other explicitly admitted capture contracts.
        if (not bit_exact if tolerance == 0.0 else delta > tolerance):
            failures += 1

    canary = struct.pack('<I', CANARY)
    expected_tail = canary * ((output_bytes - surface_bytes) // 4)
    tail = actual[surface_bytes:]
    tail_failures = sum(value is None or value != expected
                        for value, expected in zip(tail, expected_tail))
    ok = failures == 0 and tail_failures == 0
    message = (f'{surface_bytes} device-captured output-surface bytes: '
               f'{surface_bytes // 4} FP32 values, {exact} bit-exact, '
               f'worst |delta|={worst:.3e} <= tol {tolerance}; '
               f'{len(tail)} remaining declared BO bytes exactly preserve test canary '
               f'(mismatches={tail_failures}); surface failures={failures}')
    record = {
        'output_bytes': output_bytes,
        'device_surface_bytes': surface_bytes,
        'device_surface_values': surface_bytes // 4,
        'device_surface_exact': exact,
        'device_surface_failures': failures,
        'device_surface_tolerance': tolerance,
        'device_surface_compare_mode': 'bit-exact' if tolerance == 0.0 else 'numeric-tolerance',
        'device_surface_worst_delta': worst,
        'tail_bytes': len(tail),
        'tail_canary_word': f'0x{CANARY:08x}',
        'tail_canary_failures': tail_failures,
        'oracle_kind': 'device-captured-BO, source-declared GEMM output surface only',
    }
    return ok, message, record


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--case', default=CASE,
                    help='only the captured complete-BO GEMM fixture is admitted')
    ap.add_argument('--out', type=Path, default=None,
                    help='fresh output directory (default: timestamped under build/)')
    ap.add_argument('--compile-timeout', type=int, default=1200)
    # The unified-top conv replay takes 2729 s on this Icarus host. GEMM checks
    # two full input BOs, command immutability, a complete output canary and the
    # output readback, so retain a multi-hour host allowance; RTL watchdog and
    # comparison requirements are unchanged.
    ap.add_argument('--run-timeout', type=int, default=14400)
    args = ap.parse_args(argv)
    if args.case != CASE:
        raise SystemExit(f'unsupported GEMM case {args.case!r}; expected {CASE}')

    iverilog, vvp = which('iverilog'), which('vvp')
    if not iverilog or not vvp:
        raise SystemExit('UNAVAILABLE: Icarus Verilog (iverilog and vvp) is required')

    run_id = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    out = (args.out if args.out is not None else
           ROOT / 'build/unified-image' / f'unified-top-gemm-{CASE}-{run_id}').resolve()
    build_root = (ROOT / 'build').resolve()
    if not out.is_relative_to(build_root) or out == build_root:
        raise SystemExit('output must be a fresh directory below build/')
    if out.exists():
        raise SystemExit(f'output already exists; refusing to overwrite: {out}')
    out.mkdir(parents=True)
    stage_dir = out / 'stage'
    stage_dir.mkdir()

    stage_cmd = [sys.executable, str(ROOT / STAGER), '--family', 'gemm',
                 '--case', CASE, '--out-dir', str(stage_dir)]
    staged, stage_elapsed = command_result(stage_cmd, timeout=900)
    (out / 'stage.log').write_text(staged.stdout + staged.stderr)
    if staged.returncode:
        report = {
            'schema': 1, 'status': 'FAIL_STAGE', 'case': CASE,
            'source_revision': revision(), 'stage_command': stage_cmd,
            'stage_exit': staged.returncode, 'stage_seconds': stage_elapsed,
        }
        (out / 'report.json').write_text(json.dumps(report, indent=2, sort_keys=True) + '\n')
        print(f'FAIL unified-top GEMM staging; report={out / "report.json"}')
        return 1

    prefix = stage_dir / CASE
    meta_path = stage_dir / f'{CASE}_meta.json'
    meta = json.loads(meta_path.read_text())
    buffers = {row['name']: row for row in meta['buffers']}
    if not {'input', 'weight', 'output'} <= buffers.keys():
        raise SystemExit(f'stager omitted GEMM BOs: {sorted(buffers)}')
    if any(int(buffers[name]['bytes']) <= 0 for name in ('input', 'weight', 'output')):
        raise SystemExit('stager produced an empty GEMM BO')
    capture_dir = ROOT / 'build/rk3588-example-captures/conv-gemm-vendor/cases' / CASE
    fixture_dir = ROOT / 'tests/conv/fixtures' / CASE
    fixture_manifest_path = fixture_dir / 'manifest.json'
    fixture_manifest = json.loads(fixture_manifest_path.read_text())
    capture_manifest = json.loads((ROOT / 'build/rk3588-example-captures/conv-gemm-vendor/manifest.json').read_text())
    capture_case = next(row for row in capture_manifest['cases'] if row['case'] == CASE)
    job = json.loads((capture_dir / 'job.json').read_text())
    output_decl = next((row for row in job.get('buffers', [])
                        if row.get('name') == 'output'), None)
    if (output_decl is None or output_decl.get('direction') != 'out' or
            output_decl.get('input') is not None):
        raise SystemExit('GEMM canary policy requires the captured output-only BO declaration')
    surface_bytes = int(fixture_manifest['layout']['output_bytes'])
    compared_bytes = int(fixture_manifest['comparison']['compared_bytes'])
    output_bytes = int(buffers['output']['bytes'])
    if (output_bytes != 4096 or surface_bytes != compared_bytes or
            fixture_manifest['comparison'].get('mode') != 'exact' or
            capture_case['sizes']['output_buffer_bytes'] != output_bytes or
            capture_case['gemm_layout']['output_bytes'] != surface_bytes or
            output_decl.get('size') != output_bytes):
        raise SystemExit('GEMM output BO/surface declarations disagree across bundles')
    if not (capture_dir / 'job.json').is_file() or not (fixture_dir / 'device_out.bin').is_file():
        raise SystemExit('captured GEMM job or device output oracle is unavailable')
    raw_bo_qwords = int(meta['raw_bo_qwords'])
    start_amount_qwords = int(meta['start_amount_qwords'])
    if (raw_bo_qwords != 50 or start_amount_qwords != 45 or
            (capture_dir / 'regcmd.bin').stat().st_size != raw_bo_qwords * 8):
        raise SystemExit('GEMM requires a 50-QWORD raw BO and 45-QWORD body amount')
    input_base = int(buffers['input']['bank'], 16)
    weight_base = int(buffers['weight']['bank'], 16)
    output_base = int(buffers['output']['bank'], 16)
    command_base = BANK_GEMM['command']
    source_addresses = fixture_manifest['command_stream']['addresses']
    if (input_base != int(source_addresses['input']) or
            weight_base != int(source_addresses['weight']) or
            output_base != int(source_addresses['output']) or
            input_base != BANK_GEMM['input'] or weight_base != BANK_GEMM['weight'] or
            output_base != BANK_GEMM['output']):
        raise SystemExit('staged GEMM BO bases differ from the captured address contract')

    spec = image.load_spec(profile='unified')
    source_names = list(spec['sources']) + [
        BENCH, STUBS, STAGER, 'tests/host/mailbox_scan.svh',
        'tools/merged/vivado_merged_image.py',
        'tools/merged/run_dispatcher_corpus.py',
        'tools/merged/run_unified_top_gemm.py',
        'fpga/unified/unified_sources.json',
    ]
    source_hashes = {name: sha256(ROOT / name) for name in sorted(set(source_names))}
    compile_cmd = [iverilog, '-g2012', '-Itests', '-Irtl/vendor/nvdla',
                   '-DDESIGNWARE_NOEXIST', '-s', 'tb_ypcb_unified_gemm',
                   '-o', str(out / 'sim.vvp'), str(ROOT / STUBS)]
    compile_cmd += [str(ROOT / name) for name in spec['sources']]
    compile_cmd.append(str(ROOT / BENCH))
    compiled, compile_elapsed = command_result(
        compile_cmd, timeout=args.compile_timeout)
    (out / 'compile.log').write_text(compiled.stdout + compiled.stderr)
    if compiled.returncode:
        report = {
            'schema': 1, 'status': 'FAIL_COMPILE', 'case': CASE,
            'source_revision': revision(), 'source_hashes': source_hashes,
            'compile_command': compile_cmd, 'compile_seconds': compile_elapsed,
            'compile_exit': compiled.returncode,
        }
        (out / 'report.json').write_text(json.dumps(report, indent=2, sort_keys=True) + '\n')
        print(f'FAIL unified-top GEMM compile; report={out / "report.json"}')
        return 1

    dump = out / 'output_dump.hex'
    run_cmd = [vvp, str(out / 'sim.vvp'),
               f'+INPUT_FILE={prefix}_input_words.hex',
               f'+WEIGHT_FILE={prefix}_weight_words.hex',
               f'+COMMAND_FILE={prefix}_cmd_words.hex',
               f'+OUTPUT_FILE={dump}',
               f'+INPUT_BASE={input_base:08x}',
               f'+WEIGHT_BASE={weight_base:08x}',
               f'+OUTPUT_BASE={output_base:08x}',
               f'+COMMAND_BASE={command_base:08x}',
               f'+INPUT_BYTES={int(buffers["input"]["bytes"])}',
               f'+WEIGHT_BYTES={int(buffers["weight"]["bytes"])}',
                f'+COMMAND_QWORDS={raw_bo_qwords}',
                f'+START_AMOUNT={start_amount_qwords}',
               f'+OUTPUT_BYTES={output_bytes}',
               f'+SURFACE_BYTES={surface_bytes}']
    ran, run_elapsed = command_result(run_cmd, timeout=args.run_timeout)
    stdout = ran.stdout + ran.stderr
    (out / 'simulation.log').write_text(stdout)
    passed_marker = 'PASS YPCB_UNIFIED_GEMM op=2 slot=1'
    sim_pass = ran.returncode == 0 and passed_marker in stdout and dump.is_file()
    if sim_pass:
        ref = (fixture_dir / 'device_out.bin').read_bytes()
        tolerance = float(corpus.GEMM_TOL[CASE])
        compare_ok, compare_message, compare_record = compare_surface_and_canary(
            dump, ref=ref, surface_bytes=surface_bytes,
            output_bytes=output_bytes, tolerance=tolerance)
    else:
        compare_ok, compare_message, compare_record = (
            False, 'simulation did not produce a valid GEMM output dump', {})

    fixture_paths = [
        meta_path, prefix.with_name(f'{CASE}_input_words.hex'),
        prefix.with_name(f'{CASE}_weight_words.hex'),
        prefix.with_name(f'{CASE}_cmd_words.hex'),
        ROOT / 'build/rk3588-example-captures/conv-gemm-vendor/manifest.json',
        capture_dir / 'job.json', capture_dir / 'input.bin',
        capture_dir / 'weight.bin', capture_dir / 'regcmd.bin',
        capture_dir / 'expected_surface.bin',
        fixture_manifest_path, fixture_dir / 'device_out.bin',
        fixture_dir / 'expected_surface.bin', fixture_dir / 'capture.json',
    ]
    report = {
        'schema': 1,
        'status': 'PASS_BOUNDED_TOP_REPLAY' if sim_pass and compare_ok else 'FAIL',
        'case': CASE,
        'coverage': 'one raw captured GEMM descriptor through ypcb_unified_top / RKOP',
        'output_initial_state': 'job declares output-only; test harness stages a fixed canary',
        'device_oracle_scope': 'captured output surface only; initial output padding was not declared',
        'source_revision': revision(),
        'worktree_dirty': bool(subprocess.run(
            ['git', 'status', '--porcelain'], cwd=ROOT, capture_output=True,
            text=True, check=False).stdout.strip()),
        'source_hashes': source_hashes,
        'fixture_hashes': {str(path.relative_to(ROOT)): sha256(path)
                           for path in sorted(set(fixture_paths)) if path.is_file()},
        'tools': {'iverilog': tool_version('iverilog'), 'vvp': tool_version('vvp'),
                  'python': platform.python_version()},
        'stage_command': stage_cmd,
        'stage_exit': staged.returncode,
        'stage_seconds': stage_elapsed,
        'compile_command': compile_cmd,
        'compile_exit': compiled.returncode,
        'compile_seconds': compile_elapsed,
        'run_command': run_cmd,
        'run_exit': ran.returncode,
        'run_seconds': run_elapsed,
        'pass_marker': passed_marker in stdout,
        'comparison': {'passed': compare_ok, 'message': compare_message,
                       **compare_record},
        'output_dump': str(dump.relative_to(ROOT)),
        'output_dump_sha256': sha256(dump) if dump.is_file() else None,
        'hardware_accessed': False,
        'vivado_executed': False,
        'bitstream_emitted': False,
    }
    (out / 'report.json').write_text(json.dumps(report, indent=2, sort_keys=True) + '\n')
    print(f"{'PASS' if report['status'].startswith('PASS') else 'FAIL'} unified-top GEMM {CASE}: "
          f"{compare_message}; report={out / 'report.json'}")
    return 0 if report['status'].startswith('PASS') else 1


if __name__ == '__main__':
    raise SystemExit(main())
