#!/usr/bin/env python3
"""Supervised full512 DDR FreeRKNPU run.

This is a hardware driver, not a test substitute. It:
  1. optionally loads the reviewed full512 bitstream into volatile SRAM;
  2. starts the supervised DDR service on the shared lease;
  3. runs the provider's tiled test and llama.cpp's MUL_MAT suite;
  4. preserves logs and releases the lease.

It never writes flash, resets fabric state or reparses tensor operations.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
import os
import re
from pathlib import Path
import signal
import socket
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from tools.host import run_jtag_dual_hardware as hw  # noqa: E402

IMAGE = 'd627b7155c4a4ad6b948424fbd28240a666ea6071bfe8c5d5b19f7da051b0031'
TAG = '5e99f881'
TARGET = 'localhost:3125/xilinx_tcf/Xilinx/80802026a77a01'
LEASE = Path('/home/fedora/ypcb/build/hardware-locks/ypcb-jtag.lock')
TEMPLATE = ROOT / 'build/fpga-bringup/full512-ddr-trained-prep-v6/physical-test/load-1/program.tcl'
BITSTREAM = Path('/home/fedora/rknpu-fpga/build/full512-ddr-preparation/'
                 'full512-image-prep-v12/emission/full512-ddr-ch1-user2.bit')
VIVADO = Path('/home/fedora/vivado/2026.1.1/Vivado_Lab/bin/vivado_lab')
HWSERVER = VIVADO.with_name('hw_server')
PROVIDER = ROOT / 'build/fpga-ci/install'
LLAMA = ROOT / 'build/fpga-ci/llama'


def sha(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open('rb') as handle:
        for block in iter(lambda: handle.read(1 << 20), b''):
            digest.update(block)
    return digest.hexdigest()


def wait_port(port: int, timeout: float, process: subprocess.Popen) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f'process exited before port {port}')
        try:
            with socket.create_connection(('127.0.0.1', port), 0.2):
                return
        except OSError:
            time.sleep(0.2)
    raise TimeoutError(f'port {port} did not open')


def load_image(out: Path, record: dict) -> dict:
    if sha(BITSTREAM) != IMAGE:
        raise RuntimeError('reviewed bitstream hash changed')
    text = TEMPLATE.read_text()
    receipt = (out / 'load' / 'program.tsv').resolve()
    marker = 'set receipt {'
    line = next(row for row in text.splitlines() if row.startswith(marker))
    text = text.replace(line, f'{marker}{receipt}}}')
    load_dir = out / 'load'
    load_dir.mkdir(parents=True, exist_ok=True)
    script = load_dir / 'program.tcl'
    script.write_text(text)
    record['program_tcl_sha256'] = sha(script)
    record['bitstream_sha256'] = IMAGE
    fd = hw.acquire_lease(str(LEASE))
    server = None
    try:
        server = subprocess.Popen([str(HWSERVER), '-s', 'tcp::3125'],
                                  cwd=load_dir, stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT, text=True)
        wait_port(3125, 30, server)
        command = [str(VIVADO), '-mode', 'batch', '-source', str(script),
                   '-log', str(load_dir / 'vivado.log'),
                   '-journal', str(load_dir / 'vivado.jou')]
        run = subprocess.run(command, cwd=load_dir, capture_output=True,
                             text=True, timeout=900)
        (load_dir / 'stdout.log').write_text(run.stdout)
        (load_dir / 'stderr.log').write_text(run.stderr)
        record['load_returncode'] = run.returncode
        if run.returncode != 0:
            raise RuntimeError(f'bitstream load failed: {run.stdout[-2000:]}')
        values = {}
        for row in receipt.read_text().splitlines():
            key, value = row.split('\t', 1)
            values[key] = value
        record['load_receipt'] = values
        if values.get('PASS') != '1' or values.get('PROGRAMMED') != '1':
            raise RuntimeError(f'bitstream load receipt is not PASS: {values}')
        return record
    finally:
        if server is not None:
            server.terminate()
            try:
                server.wait(timeout=15)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait(timeout=5)
        hw.release_lease(fd, str(LEASE))


def run_command(argv: list[str], *, env: dict, timeout: float, log: Path) -> int:
    with log.open('x') as stream:
        run = subprocess.run(argv, env=env, stdout=stream, stderr=subprocess.STDOUT,
                             timeout=timeout)
    return run.returncode


def compare_stories(out: Path, hardware: bool) -> list[dict]:
    def parse(name):
        lines = (out / f'{name}.log').read_text().splitlines()
        logits = [line.split() for line in lines if line.startswith('LOGITS ')]
        if len(logits) != 2:
            raise ValueError(f'{name}: missing prefill/decode')
        return lines, logits

    cpu, ref = parse('cpu')
    mixed, got = parse('fpga')
    receipt = 'submissions.json' if hardware else 'loopback.json'
    jobs = json.loads((out / 'service' / receipt).read_text())['submissions']
    if len(jobs) != 126:
        raise ValueError(f'expected 126 tiles, got {len(jobs)}')
    for tag, job in enumerate(jobs, 1):
        result = job['result']
        if (job['hardware_accessed'] != hardware or job['tag'] != tag or
                result['tag'] != tag or result['tasks'] != 1 or
                not job.get('ack') or (hardware and result['status'] != 0x714)):
            raise ValueError(f'invalid tile {tag}')
    metrics = []
    expected = {f'blk.{layer}.{name}.weight' for layer in range(5)
                for name in ('attn_q', 'attn_k', 'attn_v', 'attn_output',
                             'ffn_gate', 'ffn_up', 'ffn_down')} | {'output.weight'}
    for phase, (a, b) in enumerate(zip(ref, got)):
        if len(a) != 516 or len(b) != 516 or a[:4] != b[:4] or int(a[1]) != phase:
            raise ValueError(f'phase {phase}: token or logit count mismatch')
        prefix = f'MUL_MAT {phase} '
        if int(a[2]) != (5 if phase == 0 else 1):
            raise ValueError('unexpected prompt or decode length')
        for lines, backend in ((cpu, 'CPU'), (mixed, 'FreeRKNPU')):
            names = [line.split()[-2] for line in lines
                     if line.startswith(prefix) and line.endswith(' ' + backend)]
            if len(names) != len(expected) or set(names) != expected:
                raise ValueError(f'phase {phase}: unexpected {backend} placement')
        weights = set()
        for job in jobs[phase*63:(phase+1)*63]:
            weights.add(job['buffers']['weight'])
            if job['amount'] != 45 or (phase and job['shape']['rows'] != 1):
                raise ValueError('unexpected tile descriptor')
        if len(weights) != 63 or (phase and weights != prefill_weights):
            raise ValueError('missing resident weight tiles')
        prefill_weights = weights
        x, y = list(map(float, a[4:])), list(map(float, b[4:]))
        if any(max(range(512), key=values.__getitem__) != int(a[3]) for values in (x, y)):
            raise ValueError('greedy token disagrees with logits')
        nmse = sum((u-v)**2 for u, v in zip(x, y)) / sum(u*u for u in x)
        if not math.isfinite(nmse) or nmse > 1e-4:
            raise ValueError(f'phase {phase}: logit NMSE {nmse}')
        metrics.append(dict(phase=phase, token=int(a[3]), nmse=nmse, nodes=36, tiles=63))
    return metrics


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path)
    parser.add_argument('--load', action='store_true',
                        help='load the reviewed full512 bitstream first')
    parser.add_argument('--skip-matmul', action='store_true')
    parser.add_argument('--provider-only', action='store_true')
    parser.add_argument('--focused', action='store_true',
                        help='rerun the first failed m=100,n=9,k=16 GGML case only')
    parser.add_argument('--stories', type=Path, help='paired TinyStories-260K F16 smoke only')
    parser.add_argument('--loopback', action='store_true')
    parser.add_argument('--direct-usb', action='store_true')
    parser.add_argument('--suite-timeout', type=float)
    parser.add_argument('--connections', type=int)
    args = parser.parse_args(argv)
    if args.suite_timeout is None:
        args.suite_timeout = 7200 if args.stories or args.focused else 86400
    if args.focused and (args.provider_only or args.stories):
        parser.error('focused requires the operator suite')
    if args.loopback and (not args.stories or args.load or args.direct_usb):
        parser.error('loopback requires --stories and excludes --load and --direct-usb')
    if args.direct_usb:
        import usb.core
    if args.stories:
        # Registration probes the device, then the scheduler opens its owner.
        args.connections = 2
        args.skip_matmul = True
    if args.provider_only and args.skip_matmul:
        parser.error('provider-only requires test-matmul')
    if args.provider_only:
        args.connections = 1
    if args.connections is None:
        args.connections = 2 if args.skip_matmul else 3
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    out = (args.out or ROOT / 'build/fpga-ci' / f'ddr-hardware-{stamp}').resolve()
    out.mkdir(parents=True, exist_ok=False)
    record = {'schema': 'fpga-ddr-freerknpu-run-v1', 'utc': stamp,
              'image': IMAGE, 'source_tag': TAG, 'target': TARGET,
              'hardware_accessed': False, 'flash_written': False,
              'direct_usb': args.direct_usb}
    if args.direct_usb:
        record['pyusb'] = usb.__version__
    record['revision'] = subprocess.check_output(
        ['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()
    record['source_sha256'] = {name: sha(ROOT / name) for name in (
        'fpga/host/native_rpc.tcl.in', 'tools/host/native_link.py',
        'tools/host/transport.py', 'tools/host/fpga_service.py', 'tools/host/dlc10.py',
        'tools/host/fpga_ddr_run.py', 'tools/backend/fpga/provider.c',
        'tools/backend/fpga/stories.cpp')}
    record['provider_sha256'] = sha(PROVIDER / 'lib64/libfreerknpu.so')
    if args.stories:
        record['model_sha256'] = sha(args.stories)
        if record['model_sha256'] != '4cd29bbe9cb3b735750837816a43c3dd4b473dbd658e8612816f7c4d3926ac21':
            parser.error('unexpected TinyStories-260K F16 GGUF digest')
        record['driver_sha256'] = sha(LLAMA / 'bin/stories')
        record['logit_nmse_limit'] = 1e-4
        record['loopback'] = args.loopback
        (out / 'service').mkdir()
    if args.load:
        load_image(out, record)
    endpoint = out / 'service.sock'
    service_log = (out / 'service.log').open('w')
    service = subprocess.Popen(
        [sys.executable, str(ROOT / 'tools/host/fpga_service.py'),
         '--profile', 'ddr', '--endpoint', str(endpoint),
         *(['--loopback'] if args.loopback else []),
         *(['--direct-usb', '--bridge-timeout', '240'] if args.direct_usb else []),
         '--authorized', '--authorization-note',
         'User requested the plan implementation and FPGA test; replay of the '
         'audited full512 volatile-SRAM image; no program/reset/flash by the service',
         '--connections', str(args.connections), '--out', str(out / 'service')],
        cwd=ROOT, stdout=service_log, stderr=subprocess.STDOUT,
        env=dict(os.environ, PYTHONDONTWRITEBYTECODE='1'))
    record['service_pid'] = service.pid
    try:
        deadline = time.monotonic() + 240
        while not endpoint.exists():
            if service.poll() is not None:
                raise RuntimeError('service exited before binding')
            if time.monotonic() > deadline:
                raise TimeoutError('service endpoint timeout')
            time.sleep(0.2)
        record['hardware_accessed'] = not args.loopback
        env = dict(os.environ,
                   RKFPGA_ENDPOINT=str(endpoint),
                   RKFPGA_IMAGE_SHA256=IMAGE,
                   RKFPGA_SOURCE_TAG=TAG,
                   RKFPGA_TILED='1',
                   FREERKNPU_DRIVER='rknpu-fpga',
                   LD_LIBRARY_PATH=f'{PROVIDER}/lib64:{PROVIDER}/lib:{LLAMA}/bin')
        if not args.skip_matmul:
            record['test_matmul_rc'] = run_command(
                [str(PROVIDER / 'bin/test-matmul'), 'rknpu-fpga'],
                env=env, timeout=900, log=out / 'test-matmul.log')
        suite = LLAMA / 'bin/test-backend-ops'
        if args.stories:
            for backend in ('cpu', 'fpga'):
                client_env = env.copy()
                if backend == 'cpu':
                    client_env.pop('RKFPGA_ENDPOINT')
                rc = run_command([str(LLAMA / 'bin/stories'), backend, str(args.stories)],
                                 env=client_env, timeout=args.suite_timeout, log=out / f'{backend}.log')
                record[backend + '_rc'] = rc
                if rc:
                    raise RuntimeError(f'{backend} failed: {rc}')
            record['stories'] = compare_stories(out, not args.loopback)
        elif args.provider_only:
            record['provider_only'] = True
        elif suite.is_file():
            params = ['-p', r'^type_a=f16,type_b=f32,m=100,n=9,k=16,'] if args.focused else []
            record['focused'] = args.focused
            record['suite_rc'] = run_command(
                [str(suite), 'test', '-b', 'FreeRKNPU', '-o', 'MUL_MAT', *params],
                env=env, timeout=args.suite_timeout,
                log=out / 'test-backend-ops.log')
            text = (out / 'test-backend-ops.log').read_text()
            record['backend_ok'] = bool(re.search(r'Backend FreeRKNPU:.*OK', text))
            record['mul_mat_ok'] = sum(
                1 for line in text.splitlines()
                if 'MUL_MAT' in line and 'OK' in line)
        else:
            record['suite_rc'] = None
            record['suite_missing'] = str(suite)
    finally:
        if service.poll() is None and endpoint.exists():
            # Release a service that is waiting for an unused connection.
            try:
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
                    conn.settimeout(5)
                    conn.connect(str(endpoint))
                    conn.sendall(__import__('struct').pack('<III', 0x524B4647, 7, 0))
                    conn.recv(64)
            except OSError:
                pass
        try:
            service.wait(timeout=120)
        except subprocess.TimeoutExpired:
            service.terminate()
            try:
                service.wait(timeout=20)
            except subprocess.TimeoutExpired:
                service.kill()
                service.wait(timeout=5)
        service_log.close()
        record['service_exit'] = service.returncode
        record['finished_utc'] = datetime.now(timezone.utc).isoformat()
        (out / 'run.json').write_text(json.dumps(record, indent=2, sort_keys=True) + '\n')
    print(json.dumps(record, indent=2, sort_keys=True))
    ok = record['service_exit'] == 0 and (args.skip_matmul or record['test_matmul_rc'] == 0)
    if args.direct_usb and ok:
        stats = json.loads((out / 'service' / 'usb.json').read_text())
        ok = stats['closed'] and not stats['failed'] and stats['transfers'] > 0
    if not args.provider_only and not args.stories:
        ok = (ok and record['suite_rc'] == 0 and record['backend_ok']
              and record['mul_mat_ok'] >= (1 if args.focused else 86))
    return 0 if ok else 1


if __name__ == '__main__':
    raise SystemExit(main())
