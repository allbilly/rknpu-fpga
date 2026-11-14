#!/usr/bin/env python3
"""Run six-family dispatch/rearm through one compiled unified top.

The bench keeps one ypcb_unified_top instance alive for EW ADD, FDIV, ew-int,
conv, fixed generated pooling page 0, and GEMM. Every descriptor is sent through
RKOP and every captured raw command BO is staged with only declared relocations.
Pool page selection remains fixed by the unified top's source map; this runner
does not claim coverage of the other 18 band pages.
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
from tools.merged.run_unified_top_gemm import (  # noqa: E402
    CASE as GEMM_CASE,
    CANARY,
    compare_surface_and_canary,
)
from tools.merged.stage_ew_page_case import (  # noqa: E402
    BANK_CONV,
    BANK_GEMM,
    BANK_POOL,
    conv_bank_map,
)
from tools.ppu import gen_pool_corpus_tables as pool_table  # noqa: E402

CONV_CASE = 'conv_simple_fp16_1x1_c4_h8_w8_oc16'
POOL_CASE = 'fp16_avg_global_k3x5_valid_c8_h3w5'
EW_CASE = 'fdiv_p1_n8'
EWINT_CASE = 'int16_add_c8_w1'
BENCH = 'tests/tb_ypcb_unified_top.sv'
STUBS = 'tests/merged/merged_primitive_stubs.sv'
STAGER = 'tools/merged/stage_ew_page_case.py'
PASS_MARKERS = (
    'PASS YPCB_UNIFIED_FDIV_REARM op=5 slot=5',
    'PASS YPCB_UNIFIED_EWINT_DISPATCH op=4 slot=3',
    'PASS YPCB_UNIFIED_MIX op=0 slot=0',
    'PASS YPCB_UNIFIED_MIX op=1 slot=4',
    'PASS YPCB_UNIFIED_MIX op=2 slot=1',
    'PASS YPCB_UNIFIED_MIX_REPEAT op=2 slot=1 tag=6e110c12',
    'PASS YPCB_UNIFIED_MIXED_SIX_FAMILY families=6 dispatched_jobs=7',
)


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def which(name: str) -> str | None:
    from shutil import which as find
    return find(name)


def revision() -> str | None:
    result = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=ROOT,
                            capture_output=True, text=True, check=False)
    return result.stdout.strip() if result.returncode == 0 else None


def run_command(argv: list[str], *, timeout: int) -> tuple[subprocess.CompletedProcess[str], float]:
    start = time.monotonic()
    try:
        result = subprocess.run(argv, cwd=ROOT, capture_output=True, text=True,
                                timeout=timeout, check=False)
    except subprocess.TimeoutExpired as exc:
        def as_text(value: str | bytes | None) -> str:
            if value is None:
                return ''
            return value.decode(errors='replace') if isinstance(value, bytes) else value
        result = subprocess.CompletedProcess(
            argv, 124, as_text(exc.stdout),
            as_text(exc.stderr) + f'\nTIMEOUT after {timeout} seconds\n')
    return result, time.monotonic() - start


def tool_version(name: str) -> str:
    exe = which(name)
    if not exe:
        return 'unavailable'
    result = subprocess.run([exe, '-V'], cwd=ROOT, capture_output=True,
                            text=True, timeout=20, check=False)
    lines = (result.stdout or result.stderr).splitlines()
    return lines[0] if lines else f'exit={result.returncode}, no version text'


def relative(path: Path) -> str:
    return str(path.relative_to(ROOT)) if path.is_relative_to(ROOT) else str(path)


def fail_report(out: Path, *, status: str, case_data: dict) -> int:
    report = {
        'schema': 1, 'status': status,
        'source_revision': revision(),
        'worktree_dirty': bool(subprocess.run(
            ['git', 'status', '--porcelain'], cwd=ROOT, capture_output=True,
            text=True, check=False).stdout.strip()),
        'coverage': 'six-family same-instance actual unified-top dispatch/rearm',
        'fixed_pool_page': POOL_CASE,
        'pool_selector_claim': 'none; slot 4 page base is fixed to generated page 0',
        'hardware_accessed': False, 'vivado_executed': False,
        'bitstream_emitted': False,
        **case_data,
    }
    (out / 'report.json').write_text(json.dumps(report, indent=2, sort_keys=True) + '\n')
    print(f'{status}: unified-top mixed replay; report={out / "report.json"}')
    return 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--out', type=Path, default=None,
                    help='fresh directory under build/ (default timestamped)')
    ap.add_argument('--compile-timeout', type=int, default=1200)
    # Mailbox-driven 64-byte BO transfer is intentionally slow in Icarus; the
    # complete three-output replay is several hours on the current host.
    ap.add_argument('--run-timeout', type=int, default=28800)
    args = ap.parse_args(argv)

    if pool_table.corpus_cases()[0] != POOL_CASE:
        raise SystemExit('fixed pool page-0 case no longer matches generated sorted READY list')
    iverilog, vvp = which('iverilog'), which('vvp')
    if not iverilog or not vvp:
        raise SystemExit('UNAVAILABLE: Icarus Verilog (iverilog and vvp) is required')

    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    out = (args.out if args.out is not None else
           ROOT / 'build/unified-image' / f'unified-top-mixed-six-family-{stamp}').resolve()
    build_root = (ROOT / 'build').resolve()
    if not out.is_relative_to(build_root) or out == build_root:
        raise SystemExit('output must be a fresh directory below build/')
    if out.exists():
        raise SystemExit(f'output already exists; refusing to overwrite: {out}')
    out.mkdir(parents=True)
    stage = out / 'stage'
    stage.mkdir()

    specs = [
        ('conv-simple', CONV_CASE), ('pooling', POOL_CASE), ('gemm', GEMM_CASE),
        ('ew-fp16', EW_CASE), ('ew-int', EWINT_CASE),
    ]
    stage_records: list[dict] = []
    for family, case in specs:
        cmd = [sys.executable, str(ROOT / STAGER), '--family', family,
               '--case', case, '--out-dir', str(stage)]
        result, elapsed = run_command(cmd, timeout=900)
        log = out / f'stage-{family}.log'
        log.write_text(result.stdout + result.stderr)
        stage_records.append({'family': family, 'case': case, 'command': cmd,
                              'exit': result.returncode, 'seconds': elapsed,
                              'log': relative(log)})
        if result.returncode:
            return fail_report(out, status='FAIL_STAGE', case_data={
                'stage_results': stage_records,
            })

    conv_prefix = stage / CONV_CASE
    pool_prefix = stage / POOL_CASE
    gemm_prefix = stage / GEMM_CASE
    ew_prefix = stage / EW_CASE
    ewint_prefix = stage / EWINT_CASE
    metas = {
        key: json.loads((stage / f'{case}_meta.json').read_text())
        for key, case in [('conv', CONV_CASE), ('pool', POOL_CASE),
                          ('gemm', GEMM_CASE)]
    }
    conv_b = {row['name']: row for row in metas['conv']['buffers']}
    pool_b = {row['name']: row for row in metas['pool']['buffers']}
    gemm_b = {row['name']: row for row in metas['gemm']['buffers']}
    conv_capture = ROOT / 'build/rk3588-example-captures/conv-simple/cases' / CONV_CASE
    pool_capture = ROOT / 'build/rk3588-example-captures/pooling/cases' / POOL_CASE
    gemm_capture = ROOT / 'build/rk3588-example-captures/conv-gemm-vendor/cases' / GEMM_CASE
    conv_manifest = json.loads((ROOT / 'tests/conv/fixtures' / CONV_CASE / 'manifest.json').read_text())
    gemm_fixture_dir = ROOT / 'tests/conv/fixtures' / GEMM_CASE
    gemm_manifest = json.loads((gemm_fixture_dir / 'manifest.json').read_text())
    pool_job = json.loads((pool_capture / 'job.json').read_text())
    gemm_job = json.loads((gemm_capture / 'job.json').read_text())
    gemm_capture_manifest = json.loads(
        (ROOT / 'build/rk3588-example-captures/conv-gemm-vendor/manifest.json').read_text())
    gemm_capture_case = next(row for row in gemm_capture_manifest['cases']
                             if row['case'] == GEMM_CASE)
    pool_output_decl = next((row for row in pool_job.get('buffers', [])
                             if row.get('name') == 'out'), None)
    gemm_output_decl = next((row for row in gemm_job.get('buffers', [])
                             if row.get('name') == 'output'), None)

    # Fail closed on all addresses, BO extents and descriptor lengths used by
    # the fixed SystemVerilog mixed sequence.
    conv_addresses = conv_manifest['command_stream']['addresses']
    expected_conv_command = conv_bank_map(conv_capture)['command']
    contracts_ok = (
        pool_b['in']['bank'] == f'0x{BANK_POOL["in"]:08x}' and
        pool_b['out']['bank'] == f'0x{BANK_POOL["out"]:08x}' and
        BANK_POOL['command'] == 0 and
        int(metas['pool']['start_amount_qwords']) == 28 and
        int(pool_b['in']['bytes']) == 4096 and int(pool_b['out']['bytes']) == 4096 and
        bool(pool_b['out'].get('source')) and pool_output_decl is not None and
        pool_output_decl.get('direction') == 'inout' and
        pool_output_decl.get('input') == 'out_init.bin' and
        int(pool_output_decl.get('size', 0)) == 4096 and
        conv_b['input']['bank'] == f'0x{int(conv_addresses["input"]):08x}' and
        conv_b['weight']['bank'] == f'0x{int(conv_addresses["weight"]):08x}' and
        conv_b['out']['bank'] == f'0x{int(conv_addresses["out"]):08x}' and
        int(conv_b['input']['bank'], 16) == BANK_CONV['input'] and
        int(conv_b['weight']['bank'], 16) == BANK_CONV['weight'] and
        int(conv_b['out']['bank'], 16) == BANK_CONV['out'] and
        expected_conv_command == BANK_CONV['command'] and
        int(metas['conv']['start_amount_qwords']) == 52 and
        int(conv_b['input']['bytes']) == 512 and int(conv_b['weight']['bytes']) == 256 and
        int(conv_b['out']['bytes']) == 4096 and
        int(next(row['size'] for row in json.loads((conv_capture / 'job.json').read_text())['buffers']
                 if row['name'] == 'out')) == 4096 and
        gemm_b['input']['bank'] == f'0x{BANK_GEMM["input"]:08x}' and
        gemm_b['weight']['bank'] == f'0x{BANK_GEMM["weight"]:08x}' and
        gemm_b['output']['bank'] == f'0x{BANK_GEMM["output"]:08x}' and
        BANK_GEMM['command'] == 0 and
        int(metas['gemm']['raw_bo_qwords']) == 50 and
        int(metas['gemm']['start_amount_qwords']) == 45 and
        (gemm_capture / 'regcmd.bin').stat().st_size == 50 * 8 and
        int(gemm_b['input']['bytes']) == 4096 and
        int(gemm_b['weight']['bytes']) == 4096 and
        int(gemm_b['output']['bytes']) == 4096 and
        gemm_output_decl is not None and gemm_output_decl.get('direction') == 'out' and
        gemm_output_decl.get('input') is None and gemm_output_decl.get('size') == 4096 and
        int(gemm_manifest['layout']['output_bytes']) == 256 and
        int(gemm_manifest['comparison']['compared_bytes']) == 256 and
        gemm_manifest['comparison'].get('mode') == 'exact' and
        int(gemm_capture_case['sizes']['output_buffer_bytes']) == 4096 and
        int(gemm_capture_case['gemm_layout']['output_bytes']) == 256
    )
    if not contracts_ok:
        return fail_report(out, status='FAIL_FIXTURE_CONTRACT', case_data={
            'stage_results': stage_records, 'pool_page_zero': POOL_CASE,
            'conv_meta': metas['conv'], 'pool_meta': metas['pool'],
            'gemm_meta': metas['gemm'],
        })

    # EW-int expected bytes and mask are a source-oracle pair. The bench reads
    # only the first cache line; its independent full-BO regression remains the
    # dispatcher sweep, while this run proves routing/rearm on the same top.
    ewint_expected = ewint_capture = (
        ROOT / 'build/rk3588-example-captures/ew-int/cases' / EWINT_CASE)
    expected_bytes = (ewint_expected / 'expected.bin').read_bytes()
    mask_bytes = (ewint_capture / 'expected.mask.bin').read_bytes()
    if len(expected_bytes) != 4096 or len(mask_bytes) != 4096:
        raise SystemExit('ew-int mixed smoke requires the captured 4096-byte expected BO and mask')
    expected_file, mask_file = stage / 'ewint_expected_words.hex', stage / 'ewint_mask_words.hex'
    for data, path in ((expected_bytes[:64], expected_file), (mask_bytes[:64], mask_file)):
        path.write_text(''.join(
            f'{int.from_bytes(data[i:i + 4], "little"):08x}\n'
            for i in range(0, len(data), 4)))

    spec = image.load_spec(profile='unified')
    source_names = list(spec['sources']) + [
        BENCH, STUBS, STAGER, 'tests/host/mailbox_scan.svh',
        'tools/merged/vivado_merged_image.py',
        'tools/merged/run_dispatcher_corpus.py',
        'tools/merged/run_unified_top_gemm.py',
        'tools/merged/run_unified_top_mixed.py',
        'tools/ppu/gen_pool_corpus_tables.py',
        'fpga/unified/unified_sources.json',
    ]
    source_hashes = {name: sha256(ROOT / name) for name in sorted(set(source_names))}
    compile_cmd = [iverilog, '-g2012', '-Itests', '-Irtl/vendor/nvdla',
                   '-DDESIGNWARE_NOEXIST', '-Ptb_ypcb_unified_top.HOLE_INDEX=0',
                   '-o', str(out / 'sim.vvp'), '-s', 'tb_ypcb_unified_top',
                   str(ROOT / STUBS)]
    compile_cmd += [str(ROOT / name) for name in spec['sources']]
    compile_cmd.append(str(ROOT / BENCH))
    compiled, compile_elapsed = run_command(compile_cmd, timeout=args.compile_timeout)
    (out / 'compile.log').write_text(compiled.stdout + compiled.stderr)
    if compiled.returncode:
        return fail_report(out, status='FAIL_COMPILE', case_data={
            'stage_results': stage_records, 'source_hashes': source_hashes,
            'compile_command': compile_cmd, 'compile_exit': compiled.returncode,
            'compile_seconds': compile_elapsed,
        })

    dumps = {
        'conv': out / 'conv_output.hex',
        'pool': out / 'pool_output.hex',
        'gemm': out / 'gemm_output.hex',
        'gemm_repeat': out / 'gemm_repeat_output.hex',
    }
    run_cmd = [
        vvp, str(out / 'sim.vvp'),
        f'+FDIV_CMD_FILE={ew_prefix}_cmd_words.hex',
        f'+EWINT_CMD_FILE={ewint_prefix}_cmd_words.hex',
        f'+EWINT_A_FILE={ewint_prefix}_a_words.hex',
        f'+EWINT_B_FILE={ewint_prefix}_b_words.hex',
        f'+EWINT_EXPECTED_FILE={expected_file}', f'+EWINT_MASK_FILE={mask_file}',
        f'+MIX_CONV_INPUT={conv_prefix}_input_words.hex',
        f'+MIX_CONV_WEIGHT={conv_prefix}_weight_words.hex',
        f'+MIX_CONV_COMMAND={conv_prefix}_cmd_words.hex',
        f'+MIX_CONV_OUTPUT={dumps["conv"]}',
        f'+MIX_POOL_INPUT={pool_prefix}_in_words.hex',
        f'+MIX_POOL_OUT_INIT={pool_prefix}_out_init_words.hex',
        f'+MIX_POOL_COMMAND={pool_prefix}_cmd_words.hex',
        f'+MIX_POOL_OUTPUT={dumps["pool"]}',
        f'+MIX_GEMM_INPUT={gemm_prefix}_input_words.hex',
        f'+MIX_GEMM_WEIGHT={gemm_prefix}_weight_words.hex',
        f'+MIX_GEMM_COMMAND={gemm_prefix}_cmd_words.hex',
        f'+MIX_GEMM_OUTPUT={dumps["gemm"]}',
        f'+MIX_GEMM_REPEAT_OUTPUT={dumps["gemm_repeat"]}',
    ]
    ran, run_elapsed = run_command(run_cmd, timeout=args.run_timeout)
    output = ran.stdout + ran.stderr
    (out / 'simulation.log').write_text(output)
    missing = [marker for marker in PASS_MARKERS if marker not in output]
    sim_ok = ran.returncode == 0 and not missing and all(path.is_file() for path in dumps.values())
    comparisons: dict[str, dict] = {}
    if sim_ok:
        conv_ok, conv_message, conv_record = corpus.compare('conv-simple', CONV_CASE, dumps['conv'])
        comparisons['conv'] = {'passed': conv_ok, 'message': conv_message, **conv_record}
        pool_ok, pool_message, pool_record = corpus.compare('pooling', POOL_CASE, dumps['pool'])
        comparisons['pooling_page0'] = {'passed': pool_ok, 'message': pool_message, **pool_record}
        gemm_ok, gemm_message, gemm_record = compare_surface_and_canary(
            dumps['gemm'], ref=(gemm_fixture_dir / 'device_out.bin').read_bytes(),
            surface_bytes=int(gemm_manifest['layout']['output_bytes']),
            output_bytes=int(gemm_b['output']['bytes']),
            tolerance=float(corpus.GEMM_TOL[GEMM_CASE]))
        comparisons['gemm'] = {'passed': gemm_ok, 'message': gemm_message, **gemm_record}
        gemm_repeat_ok, gemm_repeat_message, gemm_repeat_record = compare_surface_and_canary(
            dumps['gemm_repeat'], ref=(gemm_fixture_dir / 'device_out.bin').read_bytes(),
            surface_bytes=int(gemm_manifest['layout']['output_bytes']),
            output_bytes=int(gemm_b['output']['bytes']),
            tolerance=float(corpus.GEMM_TOL[GEMM_CASE]))
        comparisons['gemm_repeat'] = {
            'passed': gemm_repeat_ok, 'message': gemm_repeat_message,
            **gemm_repeat_record,
        }

    fixture_paths = [
        ROOT / 'tests/ew_page_cmd_for_integration.hex',
        ROOT / 'build/rk3588-example-captures/conv-simple/manifest.json',
        conv_capture / 'job.json', conv_capture / 'input.bin', conv_capture / 'weight.bin',
        conv_capture / 'regcmd.bin',
        ROOT / 'tests/conv/fixtures' / CONV_CASE / 'manifest.json',
        ROOT / 'tests/conv/fixtures' / CONV_CASE / 'device_out.bin',
        ROOT / 'build/rk3588-example-captures/pooling/manifest.json',
        pool_capture / 'job.json', pool_capture / 'in.bin', pool_capture / 'out_init.bin',
        pool_capture / 'regcmd.bin', ROOT / 'tests/ppu_pooling/fixtures' / POOL_CASE / 'manifest.json',
        ROOT / 'tests/ppu_pooling/fixtures' / POOL_CASE / 'device_out.bin',
        ROOT / 'build/rk3588-example-captures/conv-gemm-vendor/manifest.json',
        gemm_capture / 'job.json', gemm_capture / 'input.bin', gemm_capture / 'weight.bin',
        gemm_capture / 'regcmd.bin', gemm_capture / 'expected_surface.bin',
        gemm_fixture_dir / 'manifest.json',
        gemm_fixture_dir / 'device_out.bin',
        ROOT / 'build/rk3588-example-captures/ew-fp16/manifest.json',
        ROOT / 'build/rk3588-example-captures/ew-fp16/cases' / EW_CASE / 'job.json',
        ROOT / 'build/rk3588-example-captures/ew-fp16/cases' / EW_CASE / 'regcmd.bin',
        ROOT / 'build/rk3588-example-captures/ew-int/manifest.json',
        ewint_expected / 'job.json', ewint_expected / 'regcmd.bin',
        ewint_expected / 'input_a.bin', ewint_expected / 'input_b.bin',
        ewint_expected / 'expected.bin', ewint_expected / 'expected.mask.bin',
    ]
    staged_paths = [stage / f'{case}_meta.json' for case in
                    (CONV_CASE, POOL_CASE, GEMM_CASE, EW_CASE, EWINT_CASE)]
    staged_paths += [
        *[stage / f'{case}_{suffix}_words.hex' for case, suffix in (
            (CONV_CASE, 'input'), (CONV_CASE, 'weight'), (CONV_CASE, 'cmd'),
            (POOL_CASE, 'in'), (POOL_CASE, 'out_init'), (POOL_CASE, 'cmd'),
            (GEMM_CASE, 'input'), (GEMM_CASE, 'weight'), (GEMM_CASE, 'cmd'),
            (EW_CASE, 'cmd'), (EWINT_CASE, 'cmd'), (EWINT_CASE, 'a'), (EWINT_CASE, 'b'))],
        expected_file, mask_file,
    ]
    report = {
        'schema': 1,
        'status': 'PASS_BOUNDED_SIX_FAMILY_MIXED_TOP' if sim_ok and
                  all(row['passed'] for row in comparisons.values()) else 'FAIL',
        'coverage': 'one compiled ypcb_unified_top; six operation families across seven dispatches: EW ADD -> FDIV -> ew-int -> conv -> fixed pool page 0 -> GEMM -> repeated GEMM',
        'repeat_coverage': 'the same captured GEMM raw command is ACKed and submitted again with a distinct tag; both complete BOs are compared',
        'cases': {'conv-simple': CONV_CASE, 'pooling_page0': POOL_CASE,
                  'gemm': GEMM_CASE, 'ew-fp16-add': 'scaffold 1.0+8.0',
                  'fdiv': EW_CASE, 'ew-int': EWINT_CASE},
        'bounded_ew_contracts': {
            'ew_add': {'input_fp16': ['0x3c00', '0x4800'],
                       'expected_fp16': '0x4880', 'raw_command_qwords': 22},
            'fdiv': {'input_fp16': ['0x3c00', '0x4800'],
                     'expected_fp16_per_lane': '0x3000', 'lanes': 8,
                     'raw_command_qwords': 22},
            'ew_int': {'raw_command_qwords': 18,
                       'source_mask_asserted_bytes': 16,
                       'full_bo_oracle_check': 'separate dispatcher-corpus replay'},
        },
        'descriptor_boundary': 'raw captured/staged QWORDs submitted through RKOP; only declared staging relocations',
        'pool_selector_claim': 'none; unified slot 4 page base is fixed to generated sorted READY page 0',
        'gemm_output_initial_state': f'test-only 0x{CANARY:08x} canary; captured job declares output-only',
        'mixed_output_policy': 'all three complete 4096-byte output BOs are read; individual family runners also check input/command immutability',
        'source_revision': revision(),
        'worktree_dirty': bool(subprocess.run(
            ['git', 'status', '--porcelain'], cwd=ROOT, capture_output=True,
            text=True, check=False).stdout.strip()),
        'source_hashes': source_hashes,
        'fixture_hashes': {relative(path): sha256(path)
                           for path in sorted(set(fixture_paths + staged_paths))
                           if path.is_file()},
        'tools': {'iverilog': tool_version('iverilog'), 'vvp': tool_version('vvp'),
                  'python': platform.python_version()},
        'seeds': None,
        'stage_results': stage_records,
        'compile_command': compile_cmd,
        'compile_exit': compiled.returncode,
        'compile_seconds': compile_elapsed,
        'run_command': run_cmd,
        'run_exit': ran.returncode,
        'run_seconds': run_elapsed,
        'pass_markers': {marker: marker in output for marker in PASS_MARKERS},
        'missing_pass_markers': missing,
        'comparisons': comparisons,
        'output_dumps': {name: {'path': relative(path),
                                'sha256': sha256(path) if path.is_file() else None}
                         for name, path in dumps.items()},
        'hardware_accessed': False,
        'vivado_executed': False,
        'bitstream_emitted': False,
    }
    (out / 'report.json').write_text(json.dumps(report, indent=2, sort_keys=True) + '\n')
    print(f"{report['status']}: report={out / 'report.json'}")
    return 0 if report['status'].startswith('PASS') else 1


if __name__ == '__main__':
    raise SystemExit(main())
