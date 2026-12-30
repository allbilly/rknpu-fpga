#!/usr/bin/env python3
"""Source-bound native test of the standalone C32 x K8 INT8 arithmetic array.

It runs the exhaustive signed 8x8 cell test, directed C32/K8 and C32/K1
dot-product tests, and the captured RK3588 INT8 conv operand corpus.  Icarus
supplies four-state checks; Verilator supplies a second two-state run.
No board, FPGA image, command decoder or full-top build is involved.
"""
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from evidence import ROOT, fingerprint, timestamp

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--tool', choices=('iverilog', 'verilator', 'both'), default='both')
p.add_argument('--capture-source', type=Path,
               default=ROOT / 'build/rk3588-example-captures')
a = p.parse_args()
if not __debug__:
    p.error('INT8 verification requires Python assertions enabled')
out = ROOT / f'build/rknpu-int8-cmac/run-{time.time_ns()}'
out.mkdir(parents=True, exist_ok=False)

sources = [
    ROOT / 'rtl/cmac/rk_cmac_int8_cell.sv',
    ROOT / 'rtl/cmac/rk_cmac_int8_array.sv',
    ROOT / 'tests/cmac/tb_cmac_int8_cell.sv',
    ROOT / 'tests/cmac/tb_cmac_int8_array.sv',
    ROOT / 'tests/cmac/tb_cmac_int8_array_k8.sv',
    ROOT / 'tests/cmac/tb_cmac_int8_array_k1.sv',
    ROOT / 'tools/cmac/gen_int8_array_vectors.py',
    ROOT / 'tools/cmac/prepare_int8_captures.py',
    ROOT / 'tools/cmac/gen_int8_capture_vectors.py',
    ROOT / 'tools/cmac/test_int8_array.py',
    ROOT / 'tools/evidence.py',
]
tracked = sources
report = dict(status='RUNNING', started_utc=timestamp(), source=fingerprint(tracked),
              commands=[], scope=('Standalone INT8 arithmetic only; no command decode, '
                                  'CACC, DPU conversion, full-top build, board or FPGA execution.'))
for path in tracked:
    dest = out / 'snapshot' / path.relative_to(ROOT)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(path.read_bytes())


def save():
    (out / 'report.json').write_text(json.dumps(report, indent=2) + '\n')


def run(argv, name, cwd=ROOT, clean=True, timeout=1800):
    step = dict(argv=list(map(str, argv)), status='RUNNING',
                log=str((out / (name + '.log')).relative_to(ROOT)))
    report['commands'].append(step)
    save()
    started = time.monotonic()
    try:
        with (ROOT / step['log']).open('w') as log:
            result = subprocess.run(step['argv'], cwd=cwd, stdout=log,
                                    stderr=subprocess.STDOUT, timeout=timeout)
        text = (ROOT / step['log']).read_text()
        step['returncode'] = result.returncode
        assert result.returncode == 0, text[-6000:]
        if clean:
            assert not re.search(r'warning:|%Warning|sorry:', text, re.I), text[-6000:]
        assert 'ERROR :' not in text and 'Error:' not in text, text[-6000:]
        step['status'] = 'PASS'
        return text
    except Exception:
        step['status'] = 'FAIL'
        raise
    finally:
        step['seconds'] = round(time.monotonic() - started, 3)
        save()


def check_generated(path: Path, status: str, **expected):
    data = json.loads(path.read_text())
    assert data['status'] == status, data
    for key, value in expected.items():
        assert data[key] == value, (key, data.get(key), value)
    return data


def parse_array_pass(text: str, K: int, frames: int):
    m = re.search(r'^PASS INT8 array C=(\d+) K=(\d+) frames=(\d+) outputs=(\d+) '
                  r'holds=(\d+) reset_drops=(\d+)$', text, re.M)
    assert m, text[-3000:]
    got = tuple(map(int, m.groups()))
    # The bench holds each frame for f % 4 cycles; validate the reported
    # hold count against that schedule instead of accepting any value.
    assert got[0] == 32 and got[1] == K and got[2] == frames and got[3] == frames * K
    assert got[4] == sum(f % 4 for f in range(frames))
    assert got[5] == 1
    return got


save()
try:
    versions = {'python': [sys.executable, '--version']}
    if a.tool in ('iverilog', 'both'):
        versions['iverilog'] = ['iverilog', '-V']
    if a.tool in ('verilator', 'both'):
        versions.update(verilator=['verilator', '--version'], cxx=['c++', '--version'])
    report['tool_versions'] = {
        name: run(cmd, f'version_{name}', clean=False).splitlines()[0]
        for name, cmd in versions.items()
    }

    directed8 = out / 'directed-k8'
    directed1 = out / 'directed-k1'
    captured_src = out / 'captures'
    captured = out / 'captured-k8'
    run([sys.executable, 'tools/cmac/gen_int8_array_vectors.py',
         '--channels', '32', '--kernels', '8', '--out', directed8], 'generate_directed_k8')
    run([sys.executable, 'tools/cmac/gen_int8_array_vectors.py',
         '--channels', '32', '--kernels', '1', '--out', directed1], 'generate_directed_k1')
    run([sys.executable, 'tools/cmac/prepare_int8_captures.py',
         '--source', a.capture_source, '--out', captured_src], 'prepare_captures')
    run([sys.executable, 'tools/cmac/gen_int8_capture_vectors.py',
         '--captures', captured_src, '--out', captured], 'generate_captured')

    d8 = check_generated(directed8 / 'report.json',
                         'PASS_INT8_ARRAY_VECTOR_GENERATION', channels=32, kernels=8)
    d1 = check_generated(directed1 / 'report.json',
                         'PASS_INT8_ARRAY_VECTOR_GENERATION', channels=32, kernels=1)
    cap = check_generated(captured / 'report.json',
                          'PASS_INT8_CAPTURE_VECTOR_GENERATION', channels=32, kernels=8,
                          frames=2752, meaningful_outputs=2816)
    assert cap['cases']['simple_conv_int8_5x5_c8_h8_w8_oc32']['device_mismatches'] == 7
    assert cap['cases']['simple_conv_int8_depthwise_3x3_c64_h8_w8_oc64_g64']['device_mismatches'] == 13
    assert all(cap['cases'][c]['all_device_deltas_plus_one']
               for c in cap['cases'])
    report['vectors'] = dict(directed_k8=d8, directed_k1=d1, captured=cap)

    cell_src = [ROOT / 'rtl/cmac/rk_cmac_int8_cell.sv',
                ROOT / 'tests/cmac/tb_cmac_int8_cell.sv']
    array_src = [ROOT / 'rtl/cmac/rk_cmac_int8_cell.sv',
                 ROOT / 'rtl/cmac/rk_cmac_int8_array.sv',
                 ROOT / 'tests/cmac/tb_cmac_int8_array.sv',
                 ROOT / 'tests/cmac/tb_cmac_int8_array_k8.sv',
                 ROOT / 'tests/cmac/tb_cmac_int8_array_k1.sv']

    if a.tool in ('iverilog', 'both'):
        cell_bin = out / 'cell.vvp'
        run(['iverilog', '-g2012', '-s', 'tb_cmac_int8_cell', '-o', cell_bin, *cell_src],
            'iverilog_compile_cell')
        text = run(['vvp', cell_bin], 'iverilog_test_cell')
        assert re.search(r'^PASS INT8 cell products=65536 masks=2 checks=65538$', text, re.M), text

        for name, K, vec, frames in (
            ('k8_directed', 8, directed8, d8['frames']),
            ('k1_directed', 1, directed1, d1['frames']),
            ('k8_captured', 8, captured, cap['frames']),
        ):
            binary = out / f'array_{name}.vvp'
            top = f'tb_cmac_int8_array_k{K}'
            run(['iverilog', '-g2012', '-s', top, '-o', binary, *array_src],
                f'iverilog_compile_array_{name}')
            text = run(['vvp', binary], f'iverilog_test_array_{name}', cwd=vec)
            parse_array_pass(text, K, frames)

    if a.tool in ('verilator', 'both'):
        flags = ['--timing', '--assert', '-Wall', '--timescale-override', '1ns/1ps']
        run(['verilator', '--lint-only', *flags, '--top-module', 'rk_cmac_int8_array', *array_src[:2]],
            'verilator_lint_array')
        run(['verilator', '--lint-only', *flags, '--top-module', 'tb_cmac_int8_cell', *cell_src],
            'verilator_lint_cell')
        run(['verilator', '--lint-only', *flags, '--top-module', 'tb_cmac_int8_array_k8', *array_src],
            'verilator_lint_bench')

        cell_bin = out / 'obj_cell/sim'
        run(['verilator', '--binary', *flags, '-j', '2', '--top-module', 'tb_cmac_int8_cell',
             '--Mdir', out / 'obj_cell', '-o', 'sim', *cell_src], 'verilator_compile_cell')
        text = run([cell_bin], 'verilator_test_cell')
        assert re.search(r'^PASS INT8 cell products=65536 masks=2 checks=65538$', text, re.M), text

        for name, K, vec, frames in (
            ('k8_directed', 8, directed8, d8['frames']),
            ('k1_directed', 1, directed1, d1['frames']),
            ('k8_captured', 8, captured, cap['frames']),
        ):
            mdir = out / f'obj_array_{name}'
            binary = mdir / 'sim'
            top = f'tb_cmac_int8_array_k{K}'
            run(['verilator', '--binary', *flags, '-j', '2', '--top-module', top,
                 '--Mdir', mdir, '-o', 'sim', *array_src],
                f'verilator_compile_array_{name}')
            text = run([binary], f'verilator_test_array_{name}', cwd=vec)
            parse_array_pass(text, K, frames)

    assert fingerprint(tracked) == report['source']
    report['status'] = 'PASS_INT8_ARRAY_NATIVE_ARITHMETIC'
    report['scope'] = ('Standalone signed-INT8 arithmetic and captured operand/weight '
                       'comparison only; no CACC, DPU conversion, host/command integration, '
                       'full-top synthesis, board or FPGA execution.')
    report['result'] = dict(
        directed_k8_frames=d8['frames'],
        directed_k1_frames=d1['frames'],
        captured_frames=cap['frames'],
        captured_meaningful_positions=cap['meaningful_outputs'],
        captured_meaningful_array_outputs=cap['meaningful_array_outputs'],
        captured_device_plus_one={
            '5x5': cap['cases']['simple_conv_int8_5x5_c8_h8_w8_oc32']['device_mismatches'],
            'depthwise': cap['cases']['simple_conv_int8_depthwise_3x3_c64_h8_w8_oc64_g64']['device_mismatches'],
        },
    )
except Exception as exc:
    report['status'] = 'FAIL'
    report['reason'] = str(exc)
    raise
finally:
    report['finished_utc'] = timestamp()
    save()
    print(out / 'report.json')
print(report['status'])
