"""End-to-end host test for the supervised service's staging/admission path.

Runs the real C provider against `fpga_service.py --loopback`, which validates
every stream with the RTL-derived contract and evaluates the packed GEMM in a
host window. No board, lease or cable is touched.
"""
from __future__ import annotations

import json
import os
import socket
import struct
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from tests.ci.test_fpga_provider import IMAGE, TAG, build  # noqa: E402
from tools.host.fpga_ddr_run import compare_stories  # noqa: E402


class StoriesReceiptTests(unittest.TestCase):
    def test_two_phase_comparison_rejects_bad_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            (out / 'service').mkdir()
            receipt = out / 'service/submissions.json'
            jobs = [dict(hardware_accessed=True, tag=i+1, amount=45, ack=True,
                         shape={'rows': 1 if i >= 63 else 5}, buffers={'weight': i % 63},
                         result=dict(status=0x714, tag=i+1, tasks=1)) for i in range(126)]
            names = [f'blk.{layer}.{name}.weight' for layer in range(5)
                     for name in ('attn_q', 'attn_k', 'attn_v', 'attn_output',
                                  'ffn_gate', 'ffn_up', 'ffn_down')] + ['output.weight']
            lines = []
            for phase in (0, 1):
                lines.append(f'LOGITS {phase} {1 if phase else 5} 0 1' + ' 0'*511)
                lines.extend(f'MUL_MAT {phase} op {name} CPU' for name in names)
            cpu = '\n'.join(lines)
            (out / 'cpu.log').write_text(cpu)
            mixed = cpu.replace(' CPU', ' FreeRKNPU')
            log = out / 'fpga.log'
            log.write_text(mixed)
            receipt.write_text(json.dumps({'submissions': jobs}))
            self.assertEqual(len(compare_stories(out, True)), 2)
            for broken in (cpu, mixed.replace('1 0 0', '2 0 0', 1),
                           mixed.replace('attn_q', 'attn_k', 1)):
                log.write_text(broken)
                with self.assertRaises(ValueError):
                    compare_stories(out, True)
            log.write_text(mixed)
            for change in ({'ack': False}, {'hardware_accessed': False}, {'tag': 2}):
                receipt.write_text(json.dumps({'submissions': jobs[:-1] + [jobs[-1] | change]}))
                with self.assertRaises(ValueError):
                    compare_stories(out, True)

MAGIC = 0x524B4647
HELLO, ALLOC, WRITE, READ, SUBMIT, FREE, CLOSE = range(1, 8)


def call(conn: socket.socket, op: int, payload: bytes) -> bytes:
    conn.sendall(struct.pack('<III', MAGIC, op, len(payload)) + payload)
    magic, rop, length = struct.unpack('<III', conn.recv(12))
    assert (magic, rop) == (MAGIC, op)
    data = b''
    while len(data) < length:
        data += conn.recv(length - len(data))
    return data


def start(tmp: Path, *, ddr=False) -> tuple[subprocess.Popen, Path, Path]:
    endpoint = tmp / 'service.sock'
    out = tmp / 'service'
    proc = subprocess.Popen(
        [sys.executable, str(ROOT / 'tools/host/fpga_service.py'),
         '--loopback', '--endpoint', str(endpoint), '--out', str(out),
         *(['--profile', 'ddr'] if ddr else ['--image', IMAGE, '--source-tag', TAG])],
        cwd=ROOT, env=dict(os.environ, PYTHONDONTWRITEBYTECODE='1'),
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    for _ in range(300):
        if endpoint.exists():
            return proc, endpoint, out / 'loopback.json'
        if proc.poll() is not None:
            raise AssertionError(proc.stderr.read())
        time.sleep(0.01)
    proc.kill()
    raise AssertionError('service did not bind')


def check_ch1(case, conn):
    """Probe a full-size BO via the provider wire ABI and run an edge-to-edge GEMM."""
    from ci.llama.compact_writer import encode, bytes_of
    from tools.host.fpga_service import ACK, DDR_IMAGE, DDR_TAG
    capacity = 1 << 31
    hello = struct.pack('<I32sI', 1, bytes.fromhex(DDR_IMAGE), int(DDR_TAG, 16))
    reply = struct.unpack('<iIIIIIII', call(conn, HELLO, hello))
    case.assertEqual(reply, (0, 1, capacity, capacity, 512, 0xffffffff, 4096, 3))

    def alloc(size):
        return struct.unpack('<iII', call(conn, ALLOC, struct.pack('<II', size, 64)))

    case.assertEqual(alloc(capacity + 1)[0], -22)
    status, handle, base = alloc(capacity)
    case.assertEqual((status, base), (0, 0))
    case.assertEqual(alloc(64)[0], -28)

    def region(offset, size):
        return struct.pack('<III', handle, offset, size)

    def write(offset, data):
        case.assertEqual(call(conn, WRITE, region(offset, len(data)) + data), bytes(4))

    def read(offset, size):
        data = call(conn, READ, region(offset, size))
        case.assertEqual(data[:4], bytes(4))
        return data[4:]

    for offset, size in ((capacity-63, 64), (capacity, 1), (0, (1 << 20)+1)):
        case.assertEqual(call(conn, READ, region(offset, size)), struct.pack('<i', -22))
    case.assertEqual(call(conn, WRITE, region(capacity-63, 64) + bytes(64)), struct.pack('<i', -22))
    cmd, weights, output = 1 << 30, 1 << 29, capacity-128
    activation = struct.pack('<32e', *(i/8-2 for i in range(32)))
    identity = struct.pack('<1024e', *(float(i % 33 == 0) for i in range(1024)))
    write(0, activation)
    write(weights, identity)
    write(output, b'\x55'*128)
    case.assertEqual(read(output, 128), b'\x55'*128)
    for dest in (capacity-64, output):
        words = encode(1, 32, 32, 0, weights, dest, 'fp16')
        write(cmd, bytes_of(words).ljust(448, b'\0'))
        submit = call(conn, SUBMIT, struct.pack('<IIIII', handle, cmd, 45, 1, 6000))
        if dest != output:
            case.assertEqual(struct.unpack('<iIII', submit)[0], -22)
    case.assertEqual(struct.unpack('<iIII', submit)[:3], (0, 1, 1))
    raw = read(output, 128)
    case.assertEqual(raw[:32] + raw[64:96], activation)
    case.assertEqual(call(conn, ACK, struct.pack('<I', 1)), bytes(4))
    case.assertEqual(read(0, 64), activation)
    case.assertEqual(read(weights, 2048), identity)
    case.assertEqual(call(conn, FREE, struct.pack('<I', handle)), bytes(4))
    case.assertEqual(call(conn, CLOSE, b''), b'')


class ServiceEndToEnd(unittest.TestCase):
    def test_full_ch1(self):
        proc, endpoint, log = start(self.tmp, ddr=True)
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
                conn.connect(str(endpoint))
                check_ch1(self, conn)
        finally:
            proc.communicate(timeout=10)
        self.assertEqual(proc.returncode, 0)
        jobs = json.loads(log.read_text())['submissions']
        self.assertEqual(len(jobs), 1)
        self.assertTrue(jobs[0]['ack'])

    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory(dir='/tmp/opencode')
        self.tmp = Path(self.tmpdir.name)
        self.lib, self.client = build(self.tmp)

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_provider_through_service_passes_and_is_marked_non_hardware(self):
        proc, endpoint, log = start(self.tmp)
        try:
            env = dict(os.environ, RKFPGA_ENDPOINT=str(endpoint),
                       RKFPGA_IMAGE_SHA256=IMAGE, RKFPGA_SOURCE_TAG=TAG,
                       LD_LIBRARY_PATH=str(self.tmp))
            run = subprocess.run([str(self.client)], env=env, capture_output=True,
                                 text=True, timeout=30)
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            self.assertIn('RESULT: PASS', run.stdout)
        finally:
            proc.communicate(timeout=10)
        data = json.loads(log.read_text())
        self.assertEqual(len(data['submissions']), 5)
        self.assertTrue(all(not item['hardware_accessed'] for item in data['submissions']))
        self.assertTrue(all(item['amount'] == 45 for item in data['submissions']))

    def test_service_rejects_foreign_amount_and_unadmitted_words(self):
        proc, endpoint, _log = start(self.tmp)
        try:
            conn = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            conn.connect(str(endpoint))
            hello = struct.pack('<I32sI', 1, bytes.fromhex(IMAGE), int(TAG, 16))
            reply = call(conn, HELLO, hello)
            self.assertEqual(struct.unpack('<i', reply[:4])[0], 0)
            status, handle, address = struct.unpack('<iII', call(
                conn, ALLOC, struct.pack('<II', 4096, 16)))
            self.assertEqual(status, 0)
            self.assertEqual(address & 15, 0)
            # 112 QWORDs with amount 108: the image requires 45+4.
            status, _, _, _ = struct.unpack('<iIII', call(
                conn, SUBMIT, struct.pack('<IIIII', handle, 0, 108, 7, 6000)))
            self.assertNotEqual(status, 0)
            # A correctly sized but zero-filled body is not admitted.
            call(conn, WRITE, struct.pack('<III', handle, 0, 49 * 8) + bytes(49 * 8))
            status, _, _, _ = struct.unpack('<iIII', call(
                conn, SUBMIT, struct.pack('<IIIII', handle, 0, 45, 8, 6000)))
            self.assertNotEqual(status, 0)
            call(conn, CLOSE, b'')
            conn.close()
        finally:
            proc.communicate(timeout=10)

    def test_verify_pages_unlocks_writes(self):
        from tools.host import fpga_service
        from tools.host import run_unified_hardware as runner

        class Guarded:
            def __init__(self):
                self.reads = {
                    runner.PAGE_RKCV: runner.ID_RKCV,
                    runner.PAGE_RKCM: runner.ID_RKCM,
                    runner.PAGE_RKEW: runner.ID_RKEW,
                    runner.PAGE_RKEI: runner.ID_RKEI,
                    runner.PAGE_RKOP: runner.ID_RKOP,
                    runner.BAND_BASE: runner.BAND_ID_BASE,
                    runner.BAND_LAST_PAGE: runner.BAND_ID_BASE + 18,
                }
                self._verified = False
                self.writes = []

            def read_word(self, address):
                return self.reads[address]

            def write_word(self, address, value):
                if not self._verified:
                    raise RuntimeError('Page identity must be verified before writes')
                self.writes.append((address, value))

        session = Guarded()
        with self.assertRaises(RuntimeError):
            session.write_word(0, 0)
        identities = fpga_service.verify_pages(session)
        self.assertEqual(len(identities), 7)
        session.write_word(0, 1)
        self.assertEqual(session.writes, [(0, 1)])

        bad = Guarded()
        bad.reads[runner.PAGE_RKCM] = 0
        with self.assertRaises(RuntimeError):
            fpga_service.verify_pages(bad)

    def test_allocator_refuses_overflow(self):
        proc, endpoint, _log = start(self.tmp)
        try:
            conn = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            conn.connect(str(endpoint))
            call(conn, HELLO, struct.pack('<I32sI', 1, bytes.fromhex(IMAGE), int(TAG, 16)))
            status, _, _ = struct.unpack('<iII', call(
                conn, ALLOC, struct.pack('<II', 65537, 16)))
            self.assertLess(status, 0)
            call(conn, CLOSE, b'')
            conn.close()
        finally:
            proc.communicate(timeout=10)


if __name__ == '__main__':
    unittest.main()
