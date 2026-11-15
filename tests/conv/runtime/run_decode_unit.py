#!/usr/bin/env python3
"""Decoder-only unit driver for the runtime conv decoder prototype.

Compiles `tb_runtime_decode_unit.sv` (one small compile) and feeds every
captured command stream to the RTL decoder, comparing the decoded configuration
against the golden model `conv_runtime_model.py`. This is the fast debugging
loop for the decoder; the full old-vs-new equivalence replay is
`run_runtime_equiv.py`.

Launch through the host guard (required):

    BENCH_MIN_BATTERY=30 BENCH_CPUS=0-1 BENCH_CPU_QUOTA=60 \
      build/verif/host_guard/safe_run.sh \
      python3 tests/conv/runtime/run_decode_unit.py

`--vendor-negative [BUNDLE|all]` replaces the positive set with the
no-runner vendor-conv bundles. Each stream is fed to the RTL decoder with
the golden model's rejection as the expectation: DECODE_ERROR with the same
code is PASS, DECODE_OK is a recorded model/RTL divergence (FAIL), and a
stream longer than the bench's MAX_WORDS is SKIPPED_BENCH_CAPACITY (the
bench protocol is not extended here).
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent
TB = HERE / 'tb_runtime_decode_unit.sv'
MODEL = HERE / 'conv_runtime_model.py'
OUT_ROOT = ROOT / 'build/runtime-conv-lab/decode-unit'
GUARD = ROOT / 'build/verif/host_guard/safe_run.sh'
DONOR_RTL = ROOT / 'rtl/vendor/nvdla'

sys.path.insert(0, str(HERE))
import conv_runtime_model as model  # noqa: E402

SOURCES = [
    'rtl/cmac/experimental/runtime/rk_conv_runtime_decode.sv',
    'tests/conv/runtime/tb_runtime_decode_unit.sv',
]
DONOR_SOURCES = [
    'compat/nv_assert_never.v',
    'compat/nv_assert_no_x.v',
]

# cfg field names in the DECODE_OK line and their golden-model keys.
FIELDS = {
    'ih': 'input_height', 'iw': 'input_width',
    'oh': 'output_height', 'ow': 'output_width',
    'kh': 'kernel_h', 'kw': 'kernel_w', 'stride': 'stride',
    'dw': 'depthwise', 'ic': 'input_channels',
    'ical': 'input_channel_align', 'pack': 'pack_c2',
    'planes': 'planes', 'oc': 'output_channels',
    'kernels': 'kernels', 'blocks': 'c1_blocks',
    'wmode': 'weight_mode_id', 'align': 'align_c',
    'fp16': 'output_fp16', 'in_base': 'input_base',
    'w_base': 'weight_base', 'out_base': 'output_base',
    'in_bytes': 'input_bytes', 'w_bytes': 'weight_bytes',
    'out_bytes': 'output_bytes', 'surface_add': 'surface_add',
    'taps': 'taps',
    'frame_w': 'frame_weight_halfwords',
    'w_hw': 'weight_halfwords', 'w_lanes': 'weight_lanes',
    'block_stride': 'block_stride', 'total_atoms': 'total_atoms',
    'plane_words': 'plane_words', 'pixel_bytes': 'pixel_bytes',
    'plane_bytes': 'plane_bytes', 'block_bytes': 'block_bytes',
    'chunk_bytes': 'chunk_stride_bytes',
    'block_plane_bytes': 'block_plane_bytes',
    'real_mask': 'real_mask',
}


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def golden(loaded: dict) -> dict:
    config = loaded['config']
    config = dict(config)
    # oc_major reports the same RTL weight mode as kh_major (wmode 0): at
    # taps == 1 the conv_gemm [OC][kh][kw][aligned_in] walk is byte-identical
    # to the kh-major walk, so the decoder cannot (and must not) distinguish
    # them beyond the redundant WEIGHT_SIZE0/1 tie that selected the order.
    config['weight_mode_id'] = {'kh_major': 0, 'oc_major': 0,
                                'depthwise_spatial': 1,
                                'chunked': 2}[config['weight_mode']]
    config['planes'] = -(-config['input_channels'] // config['pack_c2'])
    config['block_stride'] = config['output_height'] * config['output_width']
    config['plane_words'] = (config['input_height'] * config['input_width'] *
                             config['pack_c2'])
    config['pixel_bytes'] = config['pack_c2'] * 2
    config['plane_bytes'] = config['plane_words'] * 2
    config['block_bytes'] = config['block_stride'] * 16
    config['chunk_stride_bytes'] = config['weight_lanes'] * config['taps'] * 2
    config['block_plane_bytes'] = ((config['kernels'] // 4) *
                                   (config['block_stride'] * 16))
    config['real_mask'] = ((1 << config['input_channels']) - 1
                           if config['input_channels'] < 32 else 0xffffffff)
    return config


def fixture_hex(directory: Path, loaded: dict) -> int:
    directory.mkdir(parents=True, exist_ok=True)
    commands = loaded['commands']
    (directory / 'commands.hex').write_text(
        ''.join(f'{word:016x}\n' for word in __import__('struct').unpack(
            f'<{len(commands) // 8}Q', commands)))
    return len(commands) // 8


def guarded(command: list[str]) -> list[str]:
    if 'BENCH_MIN_BATTERY' not in os.environ:
        raise RuntimeError(
            'heavy work refused: launch through '
            f'`BENCH_MIN_BATTERY=30 BENCH_CPUS=0-1 BENCH_CPU_QUOTA=60 '
            f'{GUARD} python3 {Path(__file__).relative_to(ROOT)} ...`')
    return command


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--case', action='append', default=None)
    parser.add_argument('--vendor-negative', nargs='?', const='all',
                        default=None, metavar='BUNDLE',
                        help='replay the no-runner vendor-conv bundles as '
                             'negative decodes: "all" or one bundle name')
    args = parser.parse_args(argv)
    if args.vendor_negative is None:
        mode = 'positive'
        cases = args.case or (list(model.CASES) + list(model.BUNDLE_CASES))
    elif args.vendor_negative == 'all':
        mode = 'vendor-negative'
        cases = sorted(model.VENDOR_NEGATIVE_BUNDLES)
    elif args.vendor_negative in model.VENDOR_NEGATIVE_BUNDLES:
        mode = 'vendor-negative'
        cases = [args.vendor_negative]
    else:
        raise SystemExit(f'{args.vendor_negative}: not a registered '
                         f'vendor-negative bundle')
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    outdir = (OUT_ROOT / f'vendor-negative-{stamp}' if mode == 'vendor-negative'
              else OUT_ROOT / f'iverilog-{stamp}')
    outdir.mkdir(parents=True, exist_ok=True)
    # Bench command capacity, parsed from the testbench itself so the driver
    # can never silently feed a stream the bench cannot hold.
    max_words = None
    if mode == 'vendor-negative':
        match = re.search(r'localparam int unsigned MAX_WORDS = (\d+);',
                          TB.read_text())
        max_words = int(match.group(1)) if match else None
    donor = [str(DONOR_RTL / name) for name in DONOR_SOURCES]
    rtl = [str(ROOT / name) for name in SOURCES]
    build = outdir / 'dec_unit.vvp'
    iverilog = shutil.which('iverilog')
    compile_cmd = guarded([
        iverilog, '-g2012', '-DDESIGNWARE_NOEXIST', '-DASSERT_ON',
        '-Irtl', f'-I{DONOR_RTL}', '-s', 'tb_runtime_decode_unit',
        '-o', str(build), *donor, *rtl])
    result = subprocess.run(compile_cmd, cwd=ROOT, text=True,
                            capture_output=True, check=False, timeout=600)
    compile_text = result.stdout + result.stderr
    (outdir / 'compile.log').write_text(compile_text)
    failures = 0
    report = {'status': 'RUNNING', 'tool': 'iverilog',
              'tool_version': subprocess.run(
                  [iverilog, '-V'], text=True, capture_output=True,
                  check=True).stdout.splitlines()[0],
              'cases': {}, 'hardware_accessed': False}
    if result.returncode or re.search(r'warning:|sorry:', compile_text, re.I):
        report['status'] = 'FAIL'
        report['failure'] = f'compile: {compile_text[-4000:]}'
        failures = len(cases)
    else:
        vvp = shutil.which('vvp')
        if mode == 'vendor-negative':
            for case in cases:
                loaded = model.load_vendor_negative(case)
                entry = {'status': 'FAIL', 'log': f'{case}.log',
                         'qwords': loaded['qwords'],
                         'expected_code': loaded['expected_code'],
                         'expected_message': loaded['expected_message']}
                if loaded['test_defect'] is not None:
                    entry['failure'] = loaded['test_defect']
                elif max_words is None:
                    entry['failure'] = 'could not parse MAX_WORDS from ' \
                                       'tb_runtime_decode_unit.sv'
                elif loaded['qwords'] > max_words:
                    entry['status'] = 'SKIP'
                    entry['failure'] = (f'SKIPPED_BENCH_CAPACITY: stream has '
                                        f'{loaded["qwords"]} QWORDs, bench '
                                        f'capacity is {max_words}; extending '
                                        f'the cmd_last protocol is a separate '
                                        f'change')
                else:
                    fdir = outdir / 'fixtures' / case
                    num_cmd = fixture_hex(fdir, loaded)
                    run = subprocess.run(guarded([
                        vvp, str(build), f'+FIXTURE={fdir}',
                        f'+NUM_CMD={num_cmd}']),
                        cwd=ROOT, text=True, capture_output=True, check=False,
                        timeout=600)
                    text = run.stdout + run.stderr
                    (outdir / f'{case}.log').write_text(text)
                    ok_match = re.search(r'^DECODE_OK (.*)$', text, re.M)
                    err_match = re.search(r'^DECODE_ERROR (.*)$', text, re.M)
                    if err_match:
                        code = re.search(r'code=(\d+)', err_match.group(1))
                        rtl_code = int(code.group(1)) if code else None
                        entry['rtl_code'] = rtl_code
                        if rtl_code == loaded['expected_code']:
                            entry['status'] = 'PASS'
                            entry['note'] = (
                                'RTL rejected with the golden model code')
                        else:
                            entry['failure'] = (
                                f'code mismatch: rtl={rtl_code} '
                                f'model={loaded["expected_code"]} '
                                f'({loaded["expected_message"]})')
                    elif ok_match:
                        entry['failure'] = (
                            f'DECODE_OK divergence: model rejects with code '
                            f'{loaded["expected_code"]} '
                            f'({loaded["expected_message"]}) but the RTL '
                            f'decoder accepted: {ok_match.group(1)}')
                    else:
                        entry['failure'] = 'no DECODE line'
                report['cases'][case] = entry
                if entry['status'] == 'PASS':
                    print(f'PASS {case}: RTL rejection code {entry["rtl_code"]}'
                          f' equals the golden model code')
                elif entry['status'] == 'SKIP':
                    print(f'SKIP {case}: {entry["failure"]}')
                else:
                    failures += 1
                    print(f'FAIL {case}: {entry.get("failure", "")}',
                          file=sys.stderr)
        else:
            for case in cases:
                loaded = (model.load_bundle(case) if case in model.BUNDLE_CASES
                          else model.load_case(case))
                fdir = outdir / 'fixtures' / case
                num_cmd = fixture_hex(fdir, loaded)
                run = subprocess.run(guarded([
                    vvp, str(build), f'+FIXTURE={fdir}',
                    f'+NUM_CMD={num_cmd}']),
                    cwd=ROOT, text=True, capture_output=True, check=False,
                    timeout=600)
                text = run.stdout + run.stderr
                (outdir / f'{case}.log').write_text(text)
                ok_match = re.search(r'^DECODE_OK (.*)$', text, re.M)
                err_match = re.search(r'^DECODE_ERROR (.*)$', text, re.M)
                entry = {'status': 'FAIL', 'log': f'{case}.log'}
                if err_match:
                    entry['failure'] = err_match.group(1)
                elif not ok_match:
                    entry['failure'] = 'no DECODE line'
                else:
                    got = {part.split('=')[0]: int(part.split('=')[1])
                           for part in ok_match.group(1).split()}
                    want = golden(loaded)
                    bad = []
                    for key, model_key in FIELDS.items():
                        expected = int(want[model_key])
                        if got.get(key) != expected:
                            bad.append(f'{key}: rtl={got.get(key)} model={expected}')
                    if bad:
                        entry['failure'] = '; '.join(bad)
                    else:
                        entry['status'] = 'PASS'
                report['cases'][case] = entry
                if entry['status'] != 'PASS':
                    failures += 1
                    print(f'FAIL {case}: {entry.get("failure", "")}', file=sys.stderr)
                else:
                    print(f'PASS {case}: decoder config equals the golden model')
    report['status'] = 'PASS' if failures == 0 else 'FAIL'
    report['source_hashes'] = {name: sha(ROOT / name) for name in SOURCES}
    if mode == 'vendor-negative':
        report['mode'] = mode
        report['model_hash'] = sha(MODEL)
        report['bench_capacity_words'] = max_words
    report['finished_utc'] = datetime.now(timezone.utc).isoformat()
    (outdir / 'report.json').write_text(
        json.dumps(report, indent=2, sort_keys=True) + '\n')
    if not args.case:
        for name in ('dec_unit.vvp',):
            target = outdir / name
            if target.exists():
                target.unlink()
    if mode == 'vendor-negative':
        skips = sum(1 for entry in report['cases'].values()
                    if entry['status'] == 'SKIP')
        print(f'{"PASS" if failures == 0 else "FAIL"} vendor-negative '
              f'decoder unit: {len(cases) - failures - skips}/{len(cases)} '
              f'matched, {skips} skipped -> {outdir / "report.json"}')
    else:
        print(f'{"PASS" if failures == 0 else "FAIL"} decoder unit: '
              f'{len(cases) - failures}/{len(cases)} cases -> '
              f'{outdir / "report.json"}')
    return 0 if failures == 0 else 1


if __name__ == '__main__':
    raise SystemExit(main())
