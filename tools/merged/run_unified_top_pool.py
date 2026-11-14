#!/usr/bin/env python3
"""Replay the fixed page-0 captured pooling job through the actual unified top.

This deliberately does not expose a pooling-page selector. The generated band
order pins page 0 to one case and RKOP's slot-4 page base is fixed to that page.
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
from tools.merged.stage_ew_page_case import BANK_POOL  # noqa: E402
from tools.ppu import gen_pool_corpus_tables as pool_table  # noqa: E402

CASE = 'fp16_avg_global_k3x5_valid_c8_h3w5'
BENCH = 'tests/tb_ypcb_unified_pool.sv'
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


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--case', default=CASE,
                    help='only the generated page-0 READY case is admitted')
    ap.add_argument('--out', type=Path, default=None,
                    help='fresh output directory (default: timestamped under build/)')
    ap.add_argument('--compile-timeout', type=int, default=1200)
    # The fixed-page run checks/stages both 4 KiB BOs, then checks the complete
    # output plus input/command immutability through mailbox scans. The initial
    # 1800 s attempt timed out without a simulator fatal; a conv replay with
    # fewer transferred bytes took 2729 s on this Icarus host. Keep a generous
    # host allowance without changing the RTL watchdog or any comparison.
    ap.add_argument('--run-timeout', type=int, default=14400)
    args = ap.parse_args(argv)
    if args.case != CASE:
        raise SystemExit(f'unsupported fixed page-0 case {args.case!r}; expected {CASE}')
    cases = pool_table.corpus_cases()
    if not cases or cases[0] != CASE:
        raise SystemExit(f'pooling generated page 0 is {cases[0] if cases else None!r}, '
                         f'not the pinned case {CASE!r}')

    iverilog, vvp = which('iverilog'), which('vvp')
    if not iverilog or not vvp:
        raise SystemExit('UNAVAILABLE: Icarus Verilog (iverilog and vvp) is required')

    run_id = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    out = (args.out if args.out is not None else
           ROOT / 'build/unified-image' / f'unified-top-pool-page0-{run_id}').resolve()
    build_root = (ROOT / 'build').resolve()
    if not out.is_relative_to(build_root) or out == build_root:
        raise SystemExit('output must be a fresh directory below build/')
    if out.exists():
        raise SystemExit(f'output already exists; refusing to overwrite: {out}')
    out.mkdir(parents=True)
    stage_dir = out / 'stage'
    stage_dir.mkdir()

    stage_cmd = [sys.executable, str(ROOT / STAGER), '--family', 'pooling',
                 '--case', CASE, '--out-dir', str(stage_dir)]
    staged, stage_elapsed = command_result(stage_cmd, timeout=900)
    (out / 'stage.log').write_text(staged.stdout + staged.stderr)
    if staged.returncode:
        report = {
            'schema': 1, 'status': 'FAIL_STAGE', 'case': CASE,
            'page_index': 0, 'source_revision': revision(),
            'stage_command': stage_cmd, 'stage_exit': staged.returncode,
            'stage_seconds': stage_elapsed,
        }
        (out / 'report.json').write_text(json.dumps(report, indent=2, sort_keys=True) + '\n')
        print(f'FAIL unified-top pooling staging; report={out / "report.json"}')
        return 1

    prefix = stage_dir / CASE
    meta_path = stage_dir / f'{CASE}_meta.json'
    meta = json.loads(meta_path.read_text())
    buffers = {row['name']: row for row in meta['buffers']}
    if not {'in', 'out'} <= buffers.keys():
        raise SystemExit(f'stager omitted pooling BOs: {sorted(buffers)}')
    if int(buffers['in']['bytes']) != 4096 or int(buffers['out']['bytes']) != 4096:
        raise SystemExit('page-0 fixture contract requires complete 4096-byte input/output BOs')
    input_base = int(buffers['in']['bank'], 16)
    output_base = int(buffers['out']['bank'], 16)
    command_base = BANK_POOL['command']
    if not buffers['out'].get('source'):
        raise SystemExit('pooling output preload provenance is missing from staged metadata')
    if (input_base != BANK_POOL['in'] or output_base != BANK_POOL['out'] or
            command_base != BANK_POOL['command']):
        raise SystemExit('staged pooling BO bases differ from the reviewed BANK_POOL map')

    spec = image.load_spec(profile='unified')
    source_names = list(spec['sources']) + [
        BENCH, STUBS, STAGER, 'tests/host/mailbox_scan.svh',
        'tools/merged/vivado_merged_image.py',
        'tools/merged/run_dispatcher_corpus.py',
        'tools/merged/run_unified_top_pool.py',
        'tools/ppu/gen_pool_corpus_tables.py',
        'fpga/unified/unified_sources.json',
    ]
    source_hashes = {name: sha256(ROOT / name) for name in sorted(set(source_names))}
    compile_cmd = [iverilog, '-g2012', '-Itests', '-Irtl/vendor/nvdla',
                   '-DDESIGNWARE_NOEXIST', '-s', 'tb_ypcb_unified_pool',
                   '-o', str(out / 'sim.vvp'), str(ROOT / STUBS)]
    compile_cmd += [str(ROOT / name) for name in spec['sources']]
    compile_cmd.append(str(ROOT / BENCH))
    compiled, compile_elapsed = command_result(
        compile_cmd, timeout=args.compile_timeout)
    (out / 'compile.log').write_text(compiled.stdout + compiled.stderr)
    if compiled.returncode:
        report = {
            'schema': 1, 'status': 'FAIL_COMPILE', 'case': CASE,
            'page_index': 0, 'source_revision': revision(),
            'source_hashes': source_hashes,
            'compile_command': compile_cmd, 'compile_seconds': compile_elapsed,
            'compile_exit': compiled.returncode,
        }
        (out / 'report.json').write_text(json.dumps(report, indent=2, sort_keys=True) + '\n')
        print(f'FAIL unified-top pooling compile; report={out / "report.json"}')
        return 1

    dump = out / 'output_dump.hex'
    run_cmd = [vvp, str(out / 'sim.vvp'),
               f'+INPUT_FILE={prefix}_in_words.hex',
               f'+OUT_INIT_FILE={prefix}_out_init_words.hex',
               f'+COMMAND_FILE={prefix}_cmd_words.hex',
               f'+OUTPUT_FILE={dump}',
               f'+INPUT_BASE={input_base:08x}',
               f'+OUTPUT_BASE={output_base:08x}',
               f'+COMMAND_BASE={command_base:08x}',
               f'+INPUT_BYTES={int(buffers["in"]["bytes"])}',
               f'+OUT_INIT_BYTES={int(buffers["out"]["bytes"])}',
               f'+COMMAND_QWORDS={int(meta["start_amount_qwords"])}',
               f'+OUTPUT_BYTES={int(buffers["out"]["bytes"])}']
    ran, run_elapsed = command_result(run_cmd, timeout=args.run_timeout)
    stdout = ran.stdout + ran.stderr
    (out / 'simulation.log').write_text(stdout)
    passed_marker = 'PASS YPCB_UNIFIED_POOL op=1 slot=4 page=0'
    sim_pass = ran.returncode == 0 and passed_marker in stdout and dump.is_file()
    compare_ok, compare_message, compare_record = (False, 'simulation did not produce output', {})
    if sim_pass:
        compare_ok, compare_message, compare_record = corpus.compare('pooling', CASE, dump)

    capture_dir = ROOT / 'build/rk3588-example-captures/pooling/cases' / CASE
    fixture_dir = ROOT / 'tests/ppu_pooling/fixtures' / CASE
    fixture_paths = [meta_path, prefix.with_name(f'{CASE}_in_words.hex'),
                     prefix.with_name(f'{CASE}_out_init_words.hex'),
                     prefix.with_name(f'{CASE}_cmd_words.hex'),
                     ROOT / 'build/rk3588-example-captures/pooling/manifest.json',
                     capture_dir / 'job.json', capture_dir / 'in.bin',
                     capture_dir / 'out_init.bin', capture_dir / 'regcmd.bin',
                     fixture_dir / 'manifest.json', fixture_dir / 'expected.bin',
                     fixture_dir / 'device_out.bin', fixture_dir / 'out_init.bin']
    report = {
        'schema': 1,
        'status': 'PASS' if sim_pass and compare_ok else 'FAIL',
        'case': CASE,
        'page_index': 0,
        'coverage': 'fixed generated pooling page 0 through ypcb_unified_top / RKOP',
        'page_selector_claim': 'none; slot 4 page base is fixed at POOL_BAND_BASE',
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
    print(f"{'PASS' if report['status'] == 'PASS' else 'FAIL'} unified-top pooling page0 {CASE}: "
          f"{compare_message}; report={out / 'report.json'}")
    return 0 if report['status'] == 'PASS' else 1


if __name__ == '__main__':
    raise SystemExit(main())
