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
import os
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
    run = subprocess.run(argv, env=env, capture_output=True, text=True,
                         timeout=timeout)
    log.write_text(run.stdout + run.stderr)
    return run.returncode


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path)
    parser.add_argument('--load', action='store_true',
                        help='load the reviewed full512 bitstream first')
    parser.add_argument('--skip-matmul', action='store_true')
    parser.add_argument('--suite-timeout', type=float, default=7200.0)
    parser.add_argument('--connections', type=int, default=2)
    args = parser.parse_args(argv)
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    out = (args.out or ROOT / 'build/fpga-ci' / f'ddr-hardware-{stamp}').resolve()
    out.mkdir(parents=True, exist_ok=True)
    record = {'schema': 'fpga-ddr-freerknpu-run-v1', 'utc': stamp,
              'image': IMAGE, 'source_tag': TAG, 'target': TARGET,
              'hardware_accessed': False, 'flash_written': False}
    if args.load:
        load_image(out, record)
    endpoint = out / 'service.sock'
    service_log = (out / 'service.log').open('w')
    service = subprocess.Popen(
        [sys.executable, str(ROOT / 'tools/host/fpga_service.py'),
         '--profile', 'ddr', '--endpoint', str(endpoint),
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
        record['hardware_accessed'] = True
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
        if suite.is_file():
            record['suite_rc'] = run_command(
                [str(suite), 'test', '-b', 'FreeRKNPU', '-o', 'MUL_MAT'],
                env=env, timeout=args.suite_timeout,
                log=out / 'test-backend-ops.log')
            text = (out / 'test-backend-ops.log').read_text()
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
    return 0 if record.get('service_exit') == 0 else 1


if __name__ == '__main__':
    raise SystemExit(main())
