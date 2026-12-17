#!/usr/bin/env python3
"""Reference encoder for the accepted image's compact CMAC GEMM body.

`tests/backend_cmac_captures.json` holds 49-QWORD raw streams emitted by the
pinned production backend (`078eee94d8f1912bb63ce786c250d2c24984844a`).
`tests/conv/fixtures/gemm_*` hold four physically executed streams for the
same accepted image. This module derives the parameterised writer from those
source-bound outputs and reproduces every stream byte-for-byte.

Rows are the GEMM M (activation rows), input channels are K padded up to 32,
and output channels are N padded up to 32. The caller must place A and W in
the padded row-major layout; this module never repacks tensors or performs
arithmetic. It is the encoder only: hardware admission and execution are
separate gates.

The accepted image requires exactly 45 body QWORDs plus the fixed 4-QWORD PC
tail (`rtl/cmac/rk_cmac_nvdla_dma.sv`). Use `stream_contract.analyze` on the
result before letting any transport see it.
"""
from __future__ import annotations

from dataclasses import dataclass

BODY_QWORDS = 45
# (target, register) key -> body index, in the RTL's index order. Kept in
# lockstep with rk_cmac_profile.sv by tests/ci/test_compact_writer.py.
KEYS = (
    (0x1001, 0x4004), (0x0201, 0x100C), (0x0201, 0x1010), (0x0201, 0x1014),
    (0x0201, 0x1020), (0x0201, 0x1024), (0x0201, 0x1028), (0x0201, 0x102C),
    (0x0201, 0x1030), (0x0201, 0x1034), (0x0201, 0x1038), (0x0201, 0x1040),
    (0x0201, 0x1044), (0x0201, 0x104C), (0x0201, 0x1050), (0x0201, 0x1054),
    (0x0201, 0x1058), (0x0201, 0x105C), (0x0201, 0x1070), (0x0201, 0x1078),
    (0x0201, 0x107C), (0x0201, 0x1080), (0x0201, 0x1084), (0x0201, 0x1088),
    (0x0201, 0x1110), (0x0801, 0x3010), (0x0801, 0x3014), (0x0801, 0x3018),
    (0x0801, 0x3030), (0x1001, 0x400C), (0x1001, 0x4010), (0x1001, 0x4020),
    (0x1001, 0x4024), (0x1001, 0x4030), (0x1001, 0x4034), (0x1001, 0x4038),
    (0x1001, 0x403C), (0x1001, 0x4040), (0x1001, 0x4050), (0x1001, 0x4058),
    (0x1001, 0x405C), (0x1001, 0x4060), (0x1001, 0x4070), (0x1001, 0x4084),
    (0x1001, 0x40C0),
)
GRAINS = {32: 1024, 64: 512, 96: 342, 128: 256, 160: 206, 192: 172,
          224: 148, 256: 128, 288: 114, 320: 104, 352: 94, 384: 86}
TAIL = ((0x0001, 0x0000, 0), (0x0101, 0x0014, 0),
        (0x0041, 0x0000, 0), (0x0081, 0x0008, 0xD))


class UnsupportedGeometry(ValueError):
    pass


@dataclass(frozen=True)
class Geometry:
    rows: int
    input_channels: int
    output_channels: int


def align32(value: int) -> int:
    return (value + 31) & ~31


def geometry(m: int, n: int, k: int) -> Geometry:
    if not (1 <= m <= 2047 and 1 <= n and 1 <= k):
        raise UnsupportedGeometry('m must be 1..2047 and n, k must be positive')
    ai, ao = align32(k), align32(n)
    if ai < ao:
        raise UnsupportedGeometry('the compact profile requires K_padded >= N_padded')
    if ai > 4096 or ao > 16383:
        raise UnsupportedGeometry('channel count exceeds the compact profile')
    if m != 1 and ai > 384:
        raise UnsupportedGeometry('multi-row tasks require K_padded <= 384')
    if m * ai * 2 > 327680 or ao * ai * 2 > 360448:
        raise UnsupportedGeometry('operand exceeds the compact profile limits')
    banks = (m * ai * 2 + 32767) >> 15
    if banks > 12:
        raise UnsupportedGeometry('input needs more than 12 CBUF banks')
    return Geometry(m, ai, ao)


def _value(index: int, g: Geometry, output: str) -> int:
    if output not in ('fp16', 'fp32'):
        raise ValueError("output must be 'fp16' or 'fp32'")
    fp16 = output == 'fp16'
    rows, ai, ao = g.rows, g.input_channels, g.output_channels
    weight_bytes = ao * ai * 2
    banks = (rows * ai * 2 + 32767) >> 15
    notch = ((13 if ao > 416 else ao >> 5) << 3) - 1
    values = {
        0: 0xE, 1: 0x2000_0120, 2: GRAINS.get(ai, 80) << 4, 3: 9,
        4: (1 << 16) | rows, 5: ((ai - 1) << 16) | ai, 6: 1, 7: rows,
        8: weight_bytes, 9: ai * 2, 10: 0x1_0100_00 | ao,
        11: ((12 - banks) << 4) | banks, 12: ai >> 5, 13: 11,
        14: 0x10000, 15: 0x10000, 16: 0x10000, 17: 0x10000,
        19: 0xF000F, 20: 52 if ai > 416 else ai >> 3, 21: 0,
        22: (1 << 16) | rows, 23: ai,
        25: 0x201, 26: (rows - 1) << 16, 27: ao - 1, 28: 0, 29: 0x1E4,
        30: ((2 if fp16 else 5) << 29) | (2 << 26) | 2,
        32: 16, 33: 0, 34: rows - 1,
        35: (notch << 16) | notch,
        36: ((ao - 1) << 16) | (ao - 1), 37: 0x53,
        38: ((1 if fp16 else 3) << 8) | ((1 if fp16 else 3) << 5) |
            ((1 if fp16 else 3) << 2) | 2,
        39: ao - 1, 40: (rows - 1) << 16, 41: 0x53, 42: 0x383,
        43: 0x1_0001 if fp16 else 0, 44: 0x40,
    }
    return values[index]


def encode(m: int, n: int, k: int, input_address: int, weight_address: int,
           output_address: int, output: str = 'fp32') -> list[int]:
    """Return 45 body + 4 tail QWORDs; addresses are byte addresses."""
    g = geometry(m, n, k)
    for name, address in (('input', input_address), ('weight', weight_address),
                          ('output', output_address)):
        if address < 0 or address > 0xFFFF_FFFF or address & 0xF:
            raise ValueError(f'{name} address must be a 16-byte-aligned uint32')
    addresses = {18: input_address, 24: weight_address, 31: output_address}
    words = []
    for index, (target, register) in enumerate(KEYS):
        value = addresses[index] if index in addresses else _value(index, g, output)
        words.append((target << 48) | (value << 16) | register)
    for target, register, value in TAIL:
        words.append((target << 48) | (value << 16) | register)
    if len(words) != BODY_QWORDS + 4:
        raise AssertionError('encoder produced the wrong QWORD count')
    return words


def bytes_of(words: list[int]) -> bytes:
    return b''.join(word.to_bytes(8, 'little') for word in words)
