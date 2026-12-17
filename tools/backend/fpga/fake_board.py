#!/usr/bin/env python3
"""Fake board service for the FPGA provider's host test.

It implements the same wire protocol as the supervised service but evaluates
the packed GEMM in Python instead of touching a cable. The evaluation reads
the exact bytes the provider staged, so a packing, encoding or extraction
error changes the numeric result. It is not a hardware substitute.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import mmap
import os
from pathlib import Path
import socket
import struct
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from ci.llama import stream_contract  # noqa: E402

MAGIC = 0x524B4647
PROTOCOL = 1
HELLO, ALLOC, WRITE, READ, SUBMIT, FREE, CLOSE, ACK = range(1, 9)
APERTURE = 64 * 1024
DDR_APERTURE = 1 << 31
DDR_BASE = 0


def recv_full(conn: socket.socket, size: int) -> bytes:
    data = b''
    while len(data) < size:
        chunk = conn.recv(size - len(data))
        if not chunk:
            raise EOFError('client closed')
        data += chunk
    return data


def send_msg(conn: socket.socket, op: int, payload: bytes) -> None:
    conn.sendall(struct.pack('<III', MAGIC, op, len(payload)) + payload)


class Board:
    def __init__(self, image: str, tag: str, log: Path,
                 profile: str = 'compact') -> None:
        self.image = image
        self.tag = tag
        self.log = log
        self.ddr = profile in ('ddr', 'ddr-small')
        if profile != 'compact' and not self.ddr:
            raise ValueError('unknown board profile')
        self.aperture = DDR_APERTURE if self.ddr else APERTURE
        if profile == 'ddr-small':
            self.aperture = 1 << 20  # force cache pressure in the eviction test
        self.base = DDR_BASE if self.ddr else 0x1000
        self.flags = 3 if self.ddr else 0
        self.output = 'fp16' if self.ddr else 'fp32'
        self.next_handle = 1
        self.free = [(self.base, self.base + self.aperture)]
        self.buffers: dict[int, dict] = {}
        self.submissions: list[dict] = []

    def alloc(self, size: int, align: int) -> tuple[int, int]:
        if not size or size > self.aperture:
            return -22, 0, 0
        align = max(16, align)
        for index, (start, end) in enumerate(self.free):
            address = (start + align - 1) & ~(align - 1)
            if address + size > end:
                continue
            self.free.pop(index)
            if start < address:
                self.free.insert(index, (start, address))
                index += 1
            if address + size < end:
                self.free.insert(index, (address + size, end))
            handle = self.next_handle
            self.next_handle += 1
            data = mmap.mmap(-1, size) if size > 1 << 20 else bytearray(size)
            self.buffers[handle] = {'address': address, 'data': data}
            return 0, handle, address
        return -28, 0, 0

    def release(self, handle: int) -> bool:
        entry = self.buffers.pop(handle, None)
        if entry is None:
            return False
        self.free.append((entry['address'], entry['address'] + len(entry['data'])))
        self.free.sort()
        merged: list[tuple[int, int]] = []
        for start, end in self.free:
            if merged and start <= merged[-1][1]:
                merged[-1] = (merged[-1][0], max(merged[-1][1], end))
            else:
                merged.append((start, end))
        self.free = merged
        return True

    def buffer(self, handle: int) -> dict | None:
        return self.buffers.get(handle)

    def submit(self, handle: int, offset: int, amount: int, tag: int) -> tuple[int, int, int]:
        entry = self.buffer(handle)
        if entry is None:
            return -22, 0, 0
        start = offset
        end = start + (amount + 4) * 8
        if end > len(entry['data']):
            return -22, 0, 0
        words = list(struct.unpack(f'<{amount + 4}Q', bytes(entry['data'][start:end])))
        if amount != 45:
            return -22, 0, 0
        report = stream_contract.analyze(words, self.output)
        if not report['ok']:
            return -22, 0, 0
        shape = report['shape']
        rows, ai, ao = shape['rows'], shape['input_channels'], shape['output_channels']
        bases = report['buffers']['base']
        by_address = {item['address']: h for h, item in self.buffers.items()}
        try:
            input_bo = self.buffers[by_address[bases['input']]]
            weight_bo = self.buffers[by_address[bases['weight']]]
            output_bo = self.buffers[by_address[bases['output']]]
        except KeyError:
            return -22, 0, 0
        if len(input_bo['data']) < rows * ai * 2:
            return -22, 0, 0
        if len(weight_bo['data']) < ao * ai * 2:
            return -22, 0, 0
        if len(output_bo['data']) < rows * ao * 4:
            return -22, 0, 0
        activation = struct.unpack(f'<{rows * ai}H', bytes(input_bo['data'][:rows * ai * 2]))
        packed = struct.unpack(f'<{ao * ai}H', bytes(weight_bo['data'][:ao * ai * 2]))
        weight = [[0.0] * ai for _ in range(ao)]
        kb_count = ai // 32
        for nb in range(ao // 16):
            for kb in range(kb_count):
                for kernel in range(16):
                    for ch in range(32):
                        index = ((nb * kb_count + kb) * 16 + kernel) * 32 + ch
                        value = packed[index]
                        weight[nb * 16 + kernel][kb * 32 + ch] = struct.unpack('<e', struct.pack('<H', value))[0]
        result = []
        for row in range(rows):
            for n in range(ao):
                total = 0.0
                for ch in range(ai):
                    value = activation[row * ai + ch]
                    total += struct.unpack('<e', struct.pack('<H', value))[0] * weight[n][ch]
                result.append(total)
        if self.ddr:
            image = bytearray(rows * ao * 4)
            for row in range(rows):
                for n in range(ao):
                    offset = row * ao * 4 + (n >> 4) * 64 + (n & 15) * 2
                    struct.pack_into('<e', image, offset, result[row * ao + n])
            output_bo['data'][:len(image)] = image
        else:
            output_bo['data'][:rows * ao * 4] = struct.pack(f'<{rows * ao}f', *result)
        record = {
            'tag': tag,
            'amount': amount,
            'body_qwords': len(words) - 4,
            'words_sha256': hashlib.sha256(b''.join(w.to_bytes(8, 'little') for w in words)).hexdigest(),
            'shape': shape,
            'bases': bases,
            'weight_upload': weight_bo['upload'],
            'words': [f'{word:016x}' for word in words],
            'output': [round(value, 6) for value in result],
            'ack': False,
        }
        self.submissions.append(record)
        self.log.write_text(json.dumps({'submissions': self.submissions}, indent=2) + '\n')
        return 0, tag, 1


def serve(endpoint: Path, board: Board) -> None:
    if endpoint.exists():
        endpoint.unlink()
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    server.bind(str(endpoint))
    server.listen(1)
    try:
        conn, _ = server.accept()
        with conn:
            while True:
                header = recv_full(conn, 12)
                magic, op, length = struct.unpack('<III', header)
                if magic != MAGIC or length > 1 << 20:
                    send_msg(conn, op, struct.pack('<i', -71))
                    return
                payload = recv_full(conn, length)
                if op == HELLO:
                    version, image, tag = struct.unpack('<I32sI', payload)
                    status = 0
                    if version != PROTOCOL or image.hex() != board.image or f'{tag:08x}' != board.tag:
                        status = -13
                    send_msg(conn, op, struct.pack('<iIIIIIII', status, PROTOCOL,
                                                   board.aperture, board.aperture,
                                                   512, 0xFFFFFFFF, 4096, board.flags))
                    if status:
                        return
                elif op == ALLOC:
                    size, align = struct.unpack('<II', payload)
                    status, handle, address = board.alloc(size, align)
                    send_msg(conn, op, struct.pack('<iII', status, handle, address))
                elif op in (WRITE, READ):
                    handle, offset, size = struct.unpack('<III', payload[:12])
                    entry = board.buffer(handle)
                    if entry is None or offset + size > len(entry['data']):
                        send_msg(conn, op, struct.pack('<i', -22))
                        continue
                    if op == WRITE:
                        entry['upload'] = len(board.submissions)
                        entry['data'][offset:offset + size] = payload[12:12 + size]
                        send_msg(conn, op, struct.pack('<i', 0))
                    else:
                        send_msg(conn, op, struct.pack('<i', 0) + bytes(entry['data'][offset:offset + size]))
                elif op == SUBMIT:
                    handle, offset, amount, tag, _timeout = struct.unpack('<IIIII', payload)
                    status, rtag, tasks = board.submit(handle, offset, amount, tag)
                    send_msg(conn, op, struct.pack('<iIII', status, rtag, tasks, 0))
                elif op == ACK:
                    tag, = struct.unpack('<I', payload)
                    for record in reversed(board.submissions):
                        if record['tag'] == tag:
                            record['ack'] = True
                            break
                    board.log.write_text(json.dumps({'submissions': board.submissions},
                                                    indent=2) + '\n')
                    send_msg(conn, op, struct.pack('<i', 0))
                elif op == FREE:
                    handle, = struct.unpack('<I', payload)
                    if not board.release(handle):
                        send_msg(conn, op, struct.pack('<i', -22))
                    else:
                        send_msg(conn, op, struct.pack('<i', 0))
                elif op == CLOSE:
                    send_msg(conn, op, b'')
                    return
                else:
                    send_msg(conn, op, struct.pack('<i', -95))
                    return
    finally:
        server.close()
        endpoint.unlink(missing_ok=True)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('--endpoint', type=Path, required=True)
    parser.add_argument('--image', required=True)
    parser.add_argument('--tag', required=True)
    parser.add_argument('--profile', choices=('compact', 'ddr', 'ddr-small'), default='compact')
    parser.add_argument('--log', type=Path, required=True)
    args = parser.parse_args()
    serve(args.endpoint, Board(args.image, args.tag, args.log, args.profile))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
