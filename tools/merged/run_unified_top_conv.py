#!/usr/bin/env python3
"""Replay one pinned conv-simple fixture through the actual unified top.

The bench uses the unified image's real mailbox/JTAG/AXI path to stage all BOs,
submit one raw descriptor at RKOP, and read the complete output BO. Its coverage
is intentionally limited to the captured C4 1x1 FP32-output profile; the general
conv-simple family sweep remains a separate dispatcher test.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import platform
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from tools.merged import run_dispatcher_corpus as corpus  # noqa: E402
from tools.merged import vivado_merged_image as image  # noqa: E402

CASE = 'conv_simple_fp16_1x1_c4_h8_w8_oc16'
BENCH = 'tests/tb_ypcb_unified_conv.sv'
STUBS = 'tests/merged/merged_primitive_stubs.sv'
STAGER = 'tools/merged/stage_ew_page_case.py'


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


def tool_version(name: str) -> str:
    exe = shutil_which(name)
    if not exe:
        return 'unavailable'
    result = subprocess.run([exe, '-V'], cwd=ROOT, capture_output=True,
                            text=True, timeout=20, check=False)
    text = (result.stdout or result.stderr).splitlines()
    return text[0] if text else f'exit={result.returncode}, no version text'


def shutil_which(name: str) -> str | None:
    # Resolve through the active PATH so receipts bind the same executable the
    # subprocess runner invokes (including a PATH-qualified OSS CAD suite).
    from shutil import which
    return which(name)


def revision() -> str | None:
    result = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=ROOT,
                            capture_output=True, text=True, check=False)
    return result.stdout.strip() if result.returncode == 0 else None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--case', default=CASE,
                    help='only the exact captured C4 1x1 profile is admitted')
    ap.add_argument('--out', type=Path, default=None,
                    help='fresh output directory (default: timestamped under build/)')
    ap.add_argument('--compile-timeout', type=int, default=1200)
    ap.add_argument('--run-timeout', type=int, default=3600)
    args = ap.parse_args(argv)
    if args.case != CASE:
        raise SystemExit(f'unsupported case {args.case!r}; this runner admits only {CASE}')

    iverilog = shutil_which('iverilog')
    vvp = shutil_which('vvp')
    if not iverilog or not vvp:
        raise SystemExit('UNAVAILABLE: Icarus Verilog (iverilog and vvp) is required')

    run_id = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    out = (args.out if args.out is not None else
           ROOT / 'build/unified-image' / f'unified-top-conv-c4-{run_id}').resolve()
    build_root = (ROOT / 'build').resolve()
    if not out.is_relative_to(build_root) or out == build_root:
        raise SystemExit('output must be a fresh directory below build/')
    if out.exists():
        raise SystemExit(f'output already exists; refusing to overwrite: {out}')
    out.mkdir(parents=True)
    stage_dir = out / 'stage'
    stage_dir.mkdir()

    stage_cmd = [sys.executable, str(ROOT / STAGER), '--family', 'conv-simple',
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
        print(f'FAIL unified-top conv staging; report={out / "report.json"}')
        return 1

    prefix = stage_dir / CASE
    meta_path = stage_dir / f'{CASE}_meta.json'
    meta = json.loads(meta_path.read_text())
    buffers = {row['name']: row for row in meta['buffers']}
    required = ('input', 'weight', 'out')
    if any(name not in buffers for name in required):
        raise SystemExit(f'stager did not produce required buffers: {sorted(buffers)}')
    if any(int(buffers[name]['bytes']) <= 0 for name in required):
        raise SystemExit('stager produced an empty required BO')
    if int(buffers['out']['bytes']) != 4096:
        raise SystemExit('selected source contract expects a 4096-byte output BO')
    input_base = int(buffers['input']['bank'], 16)
    weight_base = int(buffers['weight']['bank'], 16)
    output_base = int(buffers['out']['bank'], 16)
    from tools.merged.stage_ew_page_case import conv_bank_map  # noqa: E402
    case_dir = ROOT / 'build/rk3588-example-captures/conv-simple/cases' / CASE
    command_base = conv_bank_map(case_dir)['command']
    fixture_manifest = json.loads(
        (ROOT / 'tests/conv/fixtures' / CASE / 'manifest.json').read_text())
    source_addresses = fixture_manifest['command_stream']['addresses']
    if (input_base != int(source_addresses['input']) or
            weight_base != int(source_addresses['weight']) or
            output_base != int(source_addresses['out'])):
        raise SystemExit('staged conv BO bases differ from the fixture command-stream contract')

    spec = image.load_spec(profile='unified')
    source_names = list(spec['sources']) + [BENCH, STUBS, STAGER,
                                             'tools/merged/run_unified_top_conv.py',
                                             'tests/host/mailbox_scan.svh',
                                             'tools/merged/vivado_merged_image.py',
                                             'tools/merged/run_dispatcher_corpus.py',
                                             'fpga/unified/unified_sources.json']
    source_hashes = {name: sha256(ROOT / name) for name in sorted(set(source_names))}
    compile_cmd = [iverilog, '-g2012', '-Itests', '-Irtl/vendor/nvdla',
                   '-DDESIGNWARE_NOEXIST', '-s', 'tb_ypcb_unified_conv',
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
        print(f'FAIL unified-top conv compile; report={out / "report.json"}')
        return 1

    dump = out / 'output_dump.hex'
    run_cmd = [vvp, str(out / 'sim.vvp'),
               f'+INPUT_FILE={prefix}_input_words.hex',
               f'+WEIGHT_FILE={prefix}_weight_words.hex',
               f'+COMMAND_FILE={prefix}_cmd_words.hex',
               f'+OUTPUT_FILE={dump}',
               f'+INPUT_BASE={input_base:08x}',
               f'+WEIGHT_BASE={weight_base:08x}',
               f'+COMMAND_BASE={command_base:08x}',
               f'+OUTPUT_BASE={output_base:08x}',
                f'+INPUT_BYTES={int(buffers["input"]["bytes"])}',
                f'+WEIGHT_BYTES={int(buffers["weight"]["bytes"])}',
                f'+COMMAND_QWORDS={int(meta["start_amount_qwords"])}',
                f'+OUTPUT_BYTES={int(buffers["out"]["bytes"])}']
    ran, run_elapsed = command_result(run_cmd, timeout=args.run_timeout)
    stdout = ran.stdout + ran.stderr
    (out / 'simulation.log').write_text(stdout)
    passed_marker = 'PASS YPCB_UNIFIED_CONV op=0 slot=0'
    sim_pass = ran.returncode == 0 and passed_marker in stdout and dump.is_file()
    compare_ok, compare_message, compare_record = (False, 'simulation did not produce output', {})
    if sim_pass:
        compare_ok, compare_message, compare_record = corpus.compare('conv-simple', CASE, dump)

    staged_paths = [meta_path, prefix.with_name(f'{CASE}_input_words.hex'),
                    prefix.with_name(f'{CASE}_weight_words.hex'),
                    prefix.with_name(f'{CASE}_cmd_words.hex'),
                    ROOT / 'build/rk3588-example-captures/conv-simple/manifest.json',
                    case_dir / 'job.json', case_dir / 'input.bin', case_dir / 'weight.bin',
                    case_dir / 'regcmd.bin', case_dir / 'manifest.json',
                    ROOT / 'tests/conv/fixtures' / CASE / 'manifest.json']
    device_output = ROOT / 'tests/conv/fixtures' / CASE / 'device_out.bin'
    if device_output.is_file():
        staged_paths.append(device_output)
    report = {
        'schema': 1,
        'status': 'PASS' if sim_pass and compare_ok else 'FAIL',
        'case': CASE,
        'coverage': 'one captured conv-simple job through ypcb_unified_top / RKOP',
        'source_revision': revision(),
        'worktree_dirty': bool(subprocess.run(
            ['git', 'status', '--porcelain'], cwd=ROOT, capture_output=True,
            text=True, check=False).stdout.strip()),
        'source_hashes': source_hashes,
        'fixture_hashes': {str(path.relative_to(ROOT)): sha256(path)
                           for path in sorted(set(staged_paths)) if path.is_file()},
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
        'output_dump': (str(dump.relative_to(ROOT)) if dump.is_relative_to(ROOT)
                        else str(dump)),
        'output_dump_sha256': sha256(dump) if dump.is_file() else None,
        'hardware_accessed': False,
        'vivado_executed': False,
        'bitstream_emitted': False,
    }
    (out / 'report.json').write_text(json.dumps(report, indent=2, sort_keys=True) + '\n')
    print(f"{'PASS' if report['status'] == 'PASS' else 'FAIL'} unified-top conv {CASE}: "
          f"{compare_message}; report={out / 'report.json'}")
    return 0 if report['status'] == 'PASS' else 1


if __name__ == '__main__':
    raise SystemExit(main())
