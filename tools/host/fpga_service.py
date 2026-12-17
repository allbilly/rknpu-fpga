#!/usr/bin/env python3
"""Supervised board service for the FPGA FreeRKNPU provider.

This is the only process that owns the cable, the lease and the loaded image.
It speaks the `tools/backend/fpga/protocol.h` socket protocol, validates every
submitted GEMM stream with `ci/llama/stream_contract.py`, maps provider BOs
into the accepted image's 64 KiB window, and drives the same RKOP GEMM page
the verified unified runner uses.

Modes:
  --loopback   execute the stream in a host-side window with an independent
               Python evaluator. No board, lease or cable; hardware_accessed
               is false and the log says so.
  --check      verify the image receipt, tag, target and lease paths, then
               exit without connecting.
  default      requires --authorized and an item-specific --authorization-note;
               acquires the shared lease, starts the owned bridge, attaches the
               mailbox and serves until CLOSE. It never programs, resets or
               flashes the FPGA.

The real path reuses `run_jtag_dual_hardware` and `run_unified_hardware`; the
loopback path exists so staging, admission and the wire protocol are testable
offline. Exit: 0 clean, 1 failure, 2 usage.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import socket
import struct
import sys
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from ci.llama import stream_contract  # noqa: E402

MAGIC = 0x524B4647
PROTOCOL = 1
HELLO, ALLOC, WRITE, READ, SUBMIT, FREE, CLOSE = range(1, 8)
APERTURE = 64 * 1024
WINDOW_START = 0x1000
DEFAULT_IMAGE = '0aaa72a17b64c25e421e4b0f3574667fc621037ea5cf7e971a690e8fbb6a8562'

# Must match fpga/ypcb_unified_top.sv and tools/host/run_unified_hardware.py.
PAGE_RKOP = 0x0002_0000
RKOP_COMMAND = 0x0C
RKOP_OP = 0x10
RKOP_CMD_ADDR = 0x14
RKOP_CMD_AMOUNT = 0x18
RKOP_TAG = 0x1C
RKOP_PAGE_INDEX = 0x34
RKOP_STATUS = 0x08
RKOP_RES_TAG = 0x20
RKOP_RES_TASKS = 0x24
RKOP_RES_CODE = 0x28
ST_DONE = 1 << 5
ST_ERROR = 1 << 6


def _words(data: bytes) -> list[int]:
    if len(data) % 8:
        raise ValueError('command bytes are not a whole number of QWORDs')
    return list(struct.unpack(f'<{len(data) // 8}Q', data))


def _evaluate(words: list[int], memory: bytearray) -> dict:
    report = stream_contract.analyze(words, 'fp32')
    if not report['ok']:
        raise ValueError(f"stream rejected: {report['violations'][:2]}")
    shape = report['shape']
    rows, ai, ao = shape['rows'], shape['input_channels'], shape['output_channels']
    bases = report['buffers']['base']
    activation = list(struct.unpack(f'<{rows * ai}H', bytes(
        memory[bases['input']:bases['input'] + rows * ai * 2])))
    packed = list(struct.unpack(f'<{ao * ai}H', bytes(
        memory[bases['weight']:bases['weight'] + ao * ai * 2])))
    weight = [[0.0] * ai for _ in range(ao)]
    kb_count = ai // 32
    for nb in range(ao // 16):
        for kb in range(kb_count):
            for kernel in range(16):
                for ch in range(32):
                    index = ((nb * kb_count + kb) * 16 + kernel) * 32 + ch
                    weight[nb * 16 + kernel][kb * 32 + ch] = struct.unpack(
                        '<e', struct.pack('<H', packed[index]))[0]
    result = []
    for row in range(rows):
        for n in range(ao):
            total = 0.0
            for ch in range(ai):
                total += struct.unpack('<e', struct.pack('<H', activation[row * ai + ch]))[0] * weight[n][ch]
            result.append(total)
    memory[bases['output']:bases['output'] + rows * ao * 4] = struct.pack(
        f'<{rows * ao}f', *result)
    return report


class LoopbackBoard:
    hardware_accessed = False

    def __init__(self) -> None:
        self.memory = bytearray(APERTURE)

    def read(self, address: int, size: int) -> bytes:
        return bytes(self.memory[address:address + size])

    def write(self, address: int, data: bytes) -> None:
        self.memory[address:address + len(data)] = data

    def submit(self, command_address: int, amount: int, tag: int) -> dict:
        raw = self.read(command_address, (amount + 4) * 8)
        report = _evaluate(_words(raw), self.memory)
        return {'tag': tag, 'tasks': 1, 'shape': report['shape']}


def verify_pages(session) -> dict:
    """Verify the unified page identities before the first write.

    MailboxSession refuses writes until this has happened. The verified
    unified runner does the same in `Suite.identities()`; the service must
    not skip it.
    """
    from tools.host import run_unified_hardware as runner
    checks = (
        ('conv', runner.PAGE_RKCV, runner.ID_RKCV),
        ('gemm', runner.PAGE_RKCM, runner.ID_RKCM),
        ('ew', runner.PAGE_RKEW, runner.ID_RKEW),
        ('ew_int', runner.PAGE_RKEI, runner.ID_RKEI),
        ('rkop', runner.PAGE_RKOP, runner.ID_RKOP),
        ('pool_page0', runner.BAND_BASE, runner.BAND_ID_BASE),
        ('pool_page18', runner.BAND_LAST_PAGE, runner.BAND_ID_BASE + 18),
    )
    seen = {}
    for name, base, ident in checks:
        value = session.read_word(base)
        if value != ident:
            raise RuntimeError(f'page identity {name}: {value:08x} != {ident:08x}')
        seen[name] = f'{value:08x}'
    session._verified = True
    return seen


class MailboxBoard:
    hardware_accessed = True

    def __init__(self, session) -> None:
        self.session = session

    def read(self, address: int, size: int) -> bytes:
        start = address & ~63
        end = (address + size + 63) & ~63
        block = b''.join(self.session.read_block(offset) for offset in range(start, end, 64))
        return block[address - start:address - start + size]

    def write(self, address: int, data: bytes) -> None:
        start = address & ~63
        end = (address + len(data) + 63) & ~63
        block = bytearray(self.read(start, end - start))
        block[address - start:address - start + len(data)] = data
        for offset in range(0, len(block), 64):
            self.session.write_block(start + offset, bytes(block[offset:offset + 64]))

    def submit(self, command_address: int, amount: int, tag: int) -> dict:
        from tools.host import run_unified_hardware as runner
        self.session.write_word(PAGE_RKOP + RKOP_COMMAND, 2)
        self.session.write_word(PAGE_RKOP + RKOP_OP, 2)
        self.session.write_word(PAGE_RKOP + RKOP_CMD_ADDR, command_address)
        self.session.write_word(PAGE_RKOP + RKOP_CMD_AMOUNT, amount)
        self.session.write_word(PAGE_RKOP + RKOP_TAG, tag)
        self.session.write_word(PAGE_RKOP + RKOP_PAGE_INDEX, 0)
        self.session.write_word(PAGE_RKOP + RKOP_COMMAND, 1)
        deadline = __import__('time').monotonic() + 30.0
        while True:
            status = self.session.read_word(PAGE_RKOP + RKOP_STATUS)
            if status & (ST_DONE | ST_ERROR):
                break
            if __import__('time').monotonic() >= deadline:
                raise TimeoutError('GEMM completion timeout')
            __import__('time').sleep(0.002)
        result = {
            'tag': self.session.read_word(PAGE_RKOP + RKOP_RES_TAG),
            'tasks': self.session.read_word(PAGE_RKOP + RKOP_RES_TASKS),
            'error': self.session.read_word(PAGE_RKOP + RKOP_RES_CODE),
            'status': status,
        }
        if not status & ST_DONE or status & ST_ERROR or result['error']:
            raise RuntimeError(f'GEMM failed: {result}')
        if result['tag'] != tag or result['tasks'] != 1:
            raise RuntimeError(f'GEMM completion mismatch: {result}')
        return result


class FullDdrBoard:
    """DDR-backed board for the full-DDR RKCD/RKAD image.

    The transport must expose mem_read/mem_write, select_profile('cmac'),
    submit(), poll_result() and ack_success(). It is constructed from an
    already-audited raw link; this class adds no programming or reset.
    """
    hardware_accessed = True

    def __init__(self, transport) -> None:
        self.transport = transport

    def read(self, address: int, size: int) -> bytes:
        return self.transport.mem_read(address, size)

    def write(self, address: int, data: bytes) -> None:
        self.transport.mem_write(address, data)

    def submit(self, command_address: int, amount: int, tag: int) -> dict:
        self.transport.select_profile('cmac')
        self.transport.submit(command_address, amount, tag)
        result = self.transport.poll_result(timeout=30)
        if (not result.status & 4 or result.status & (2 | 8 | 32 | 64) or
                result.tag != tag or result.completed_tasks != 1 or
                result.error_code):
            raise RuntimeError(f'full-DDR result rejected: {result}')
        self.transport.ack_success()
        return {'tag': tag, 'tasks': 1, 'status': result.status}


class Service:
    def __init__(self, board, *, image: str, tag: str, log: Path,
                 aperture: int = APERTURE, base: int = WINDOW_START,
                 limit: int | None = None) -> None:
        self.board = board
        self.image = image
        self.tag = tag
        self.log = log
        self.aperture = aperture
        self.base = base
        self.limit = APERTURE if limit is None else limit
        self.next_handle = 1
        self.next_address = base
        self.buffers: dict[int, dict] = {}
        self.submissions: list[dict] = []
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text('')

    def alloc(self, size: int, align: int) -> tuple[int, int, int]:
        if not size or size > self.aperture:
            return -22, 0, 0
        align = max(16, align)
        address = (self.next_address + align - 1) & ~(align - 1)
        if address + size > self.limit:
            return -28, 0, 0
        handle = self.next_handle
        self.next_handle += 1
        self.next_address = address + size
        self.buffers[handle] = {'address': address, 'size': size}
        return 0, handle, address

    def submit(self, handle: int, offset: int, amount: int, tag: int) -> tuple[int, int, int]:
        entry = self.buffers.get(handle)
        if entry is None or amount != 45:
            return -22, 0, 0
        if offset + (amount + 4) * 8 > entry['size']:
            return -22, 0, 0
        try:
            raw = self.board.read(entry['address'] + offset, (amount + 4) * 8)
            words = _words(raw)
            report = stream_contract.analyze(words, 'fp32')
            if not report['ok']:
                return -22, 0, 0
            result = self.board.submit(entry['address'] + offset, amount, tag)
        except (ValueError, RuntimeError, TimeoutError) as error:
            self._log({'tag': tag, 'status': 'FAIL', 'error': str(error)})
            return -5, 0, 0
        record = {
            'utc': datetime.now(timezone.utc).isoformat(),
            'hardware_accessed': bool(self.board.hardware_accessed),
            'tag': tag, 'amount': amount,
            'words_sha256': hashlib.sha256(raw).hexdigest(),
            'shape': report['shape'],
            'buffers': report['buffers']['base'],
            'result': result,
        }
        self._log(record)
        return 0, result.get('tag', tag), result.get('tasks', 1)

    def _log(self, record: dict) -> None:
        self.submissions.append(record)
        self.log.write_text(json.dumps({'submissions': self.submissions}, indent=2) + '\n')


def _send(conn: socket.socket, op: int, payload: bytes) -> None:
    conn.sendall(struct.pack('<III', MAGIC, op, len(payload)) + payload)


def _recv(conn: socket.socket, size: int) -> bytes:
    data = b''
    while len(data) < size:
        chunk = conn.recv(size - len(data))
        if not chunk:
            raise EOFError
        data += chunk
    return data


def serve(endpoint: Path, service: Service) -> None:
    if endpoint.exists():
        endpoint.unlink()
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    server.bind(str(endpoint))
    server.listen(1)
    try:
        conn, _ = server.accept()
        with conn:
            while True:
                magic, op, length = struct.unpack('<III', _recv(conn, 12))
                if magic != MAGIC or length > 1 << 20:
                    _send(conn, op, struct.pack('<i', -71))
                    return
                payload = _recv(conn, length)
                if op == HELLO:
                    version, image, tag = struct.unpack('<I32sI', payload)
                    ok = version == PROTOCOL and image.hex() == service.image and \
                        f'{tag:08x}' == service.tag
                    _send(conn, op, struct.pack('<iIIIIIII', 0 if ok else -13, PROTOCOL,
                                               service.aperture, service.aperture,
                                               2047, 16383, 4096, 1))
                    if not ok:
                        return
                elif op == ALLOC:
                    size, align = struct.unpack('<II', payload)
                    _send(conn, op, struct.pack('<iII', *service.alloc(size, align)))
                elif op in (WRITE, READ):
                    handle, offset, size = struct.unpack('<III', payload[:12])
                    entry = service.buffers.get(handle)
                    if entry is None or offset + size > entry['size']:
                        _send(conn, op, struct.pack('<i', -22))
                        continue
                    address = entry['address'] + offset
                    if op == WRITE:
                        service.board.write(address, payload[12:12 + size])
                        _send(conn, op, struct.pack('<i', 0))
                    else:
                        _send(conn, op, struct.pack('<i', 0) + service.board.read(address, size))
                elif op == SUBMIT:
                    handle, offset, amount, tag, _timeout = struct.unpack('<IIIII', payload)
                    status, rtag, tasks = service.submit(handle, offset, amount, tag)
                    _send(conn, op, struct.pack('<iIII', status, rtag, tasks, 0))
                elif op == FREE:
                    handle, = struct.unpack('<I', payload)
                    _send(conn, op, struct.pack('<i', 0 if service.buffers.pop(handle, None) else -22))
                elif op == CLOSE:
                    _send(conn, op, b'')
                    return
                else:
                    _send(conn, op, struct.pack('<i', -95))
                    return
    finally:
        server.close()
        endpoint.unlink(missing_ok=True)


def check(args) -> int:
    from tools.host import run_jtag_dual_hardware as hw
    from tools.host import run_unified_hardware as runner
    image = runner.find_unified_image(args.image)
    if image.get('source_tag') != args.source_tag:
        raise ValueError(f"source tag {args.source_tag} != {image.get('source_tag')}")
    hw.validate_lease(args.lease)
    hw.parse_target(args.target)
    print(json.dumps({'status': 'PASS_SERVICE_CHECK', 'hardware_accessed': False,
                      'image': image.get('bitstream_sha256'),
                      'source_tag': args.source_tag, 'target': args.target,
                      'lease': args.lease}, indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--endpoint', type=Path, required=True)
    parser.add_argument('--image', default=DEFAULT_IMAGE)
    parser.add_argument('--source-tag', default='a64e2a27')
    parser.add_argument('--out', type=Path, default=ROOT / 'build/fpga-service')
    parser.add_argument('--loopback', action='store_true')
    parser.add_argument('--check', action='store_true')
    parser.add_argument('--authorized', action='store_true')
    parser.add_argument('--authorization-note')
    parser.add_argument('--target', default='localhost:3125/xilinx_tcf/Xilinx/80802026a77a01')
    parser.add_argument('--lease', default='/home/fedora/ypcb/build/hardware-locks/ypcb-jtag.lock')
    parser.add_argument('--bridge-port', type=int, default=3741)
    parser.add_argument('--bridge-timeout', type=float, default=120.0)
    args = parser.parse_args(argv)
    if args.check:
        try:
            return check(args)
        except Exception as error:
            print(f'FAIL_SERVICE_CHECK: {type(error).__name__}: {error}', file=sys.stderr)
            return 1
    if args.loopback:
        board = LoopbackBoard()
        service = Service(board, image=args.image, tag=args.source_tag,
                          log=args.out / 'loopback.json')
        serve(args.endpoint, service)
        return 0
    if not args.authorized or not args.authorization_note:
        print('refusing hardware access without --authorized and '
              '--authorization-note', file=sys.stderr)
        return 2
    from tools.host import run_jtag_dual_hardware as hw
    from tools.host import run_unified_hardware as runner
    image = runner.find_unified_image(args.image)
    if image.get('source_tag') != args.source_tag:
        print('source tag does not match the image receipt', file=sys.stderr)
        return 1
    target = hw.parse_target(args.target)
    fd = hw.acquire_lease(args.lease)
    context = session = None
    try:
        namespace = SimpleNamespace(bridge_port=args.bridge_port,
                                    bridge_timeout=args.bridge_timeout)
        context = hw.run_bridge_hardware(namespace, target, image,
                                         {'present': True,
                                          'expected_usr_access': args.source_tag},
                                         args.out)
        session = hw.MailboxSession(context['link'])
        session.attach()
        identities = verify_pages(session)
        (args.out / 'identities.json').write_text(
            json.dumps(identities, indent=2, sort_keys=True) + '\n')
        service = Service(MailboxBoard(session), image=args.image,
                          tag=args.source_tag, log=args.out / 'submissions.json')
        serve(args.endpoint, service)
        return 0
    finally:
        if context is not None:
            hw.close_bridge_hardware(context, session)
        hw.release_lease(fd, args.lease)


if __name__ == '__main__':
    raise SystemExit(main())
