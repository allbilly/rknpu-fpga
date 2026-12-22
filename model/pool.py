"""PPU pooling oracles, independent of the RTL.

Integer reductions model only captured semantics: a 2x2 stride-2 window over
channel-major pixels, integer max/min, and the captured Q16 average rule
``(sum * reciprocal) >> 17`` with truncation. The FP16 functions recompute the
three frozen standalone captures (minimum, indexed maximum and C3 tail) with
the same finite-input refusals as the replay scripts. None of these functions
is a general RK PPU specification, and none defines NaN, signed-zero, padding
or tied-index policy beyond the captured cases.
"""
from __future__ import annotations

import struct

BO_BYTES = 4096


def signed8(value: int) -> int:
    if not 0 <= value <= 0xFF:
        raise ValueError('not an int8 byte')
    return value - 256 if value > 127 else value


def reduce_2x2_stride2(values: list[int], channels: int, op: str) -> list[int]:
    """Reduce four channel-major pixels with max or min; one output pixel."""
    if op not in ('max', 'min'):
        raise ValueError("op must be 'max' or 'min'")
    if channels <= 0 or len(values) != 4 * channels:
        raise ValueError('expected four pixels of `channels` values')
    result = list(values[:channels])
    for pixel in range(1, 4):
        for channel in range(channels):
            candidate = values[pixel * channels + channel]
            if op == 'max':
                result[channel] = max(result[channel], candidate)
            else:
                result[channel] = min(result[channel], candidate)
    return result


def average_q16(values: list[int], channels: int, reciprocal: int,
                fractional_bits: int = 17) -> list[int]:
    """Captured integer mean: truncating ``(sum * reciprocal) >> 17``.

    The reciprocal comes from the case register dump, never a hard-coded
    constant, and the result is the raw signed mean (callers mask to a byte).
    """
    if channels <= 0 or len(values) != 4 * channels:
        raise ValueError('expected four pixels of `channels` values')
    if not 0 <= reciprocal <= 0xFFFF:
        raise ValueError('reciprocal must be a captured 16-bit field')
    if fractional_bits < 0:
        raise ValueError('fractional_bits must be nonnegative')
    result = []
    for channel in range(channels):
        total = sum(values[pixel * channels + channel] for pixel in range(4))
        result.append((total * reciprocal) >> fractional_bits)
    return result


def fp16_min_2x2s1_c8_h4w4(input_bo: bytes) -> bytes:
    """Captured C8 2x2 stride-1 FP16 minimum: finite captured-data contract."""
    if len(input_bo) != BO_BYTES:
        raise ValueError('input BO must be exactly 4096 bytes')
    words = [int.from_bytes(input_bo[i:i + 2], 'little')
             for i in range(0, 256, 2)]
    if any(((word >> 10) & 0x1f) == 0x1f for word in words):
        raise ValueError('non-finite input is outside the captured numerical contract')
    if 0x8000 in words:
        raise ValueError('negative zero is outside the captured numerical contract')
    values = struct.unpack('<128e', input_bo[:256])
    outputs = []
    for y in range(3):
        for x in range(3):
            for channel in range(8):
                window = [values[(y + dy) * 32 + (x + dx) * 8 + channel]
                          for dy in range(2) for dx in range(2)]
                outputs.append(min(window))
    return struct.pack('<72e', *outputs)


def fp16_max_index_2x2s2_c8_h2w2(input_bo: bytes) -> tuple[bytes, bytes]:
    """Captured C8 2x2 stride-2 indexed FP16 maximum and argmax positions."""
    if len(input_bo) != BO_BYTES:
        raise ValueError('input BO must be exactly 4096 bytes')
    words = [int.from_bytes(input_bo[i:i + 2], 'little')
             for i in range(0, 64, 2)]
    if any(((word >> 10) & 0x1f) == 0x1f for word in words):
        raise ValueError('non-finite input is outside the captured contract')
    if any(word == 0x8000 for word in words):
        raise ValueError('negative zero is outside the captured contract')
    values = struct.unpack('<32e', input_bo[:64])
    winners = []
    positions = []
    for channel in range(8):
        window = [values[position * 8 + channel] for position in range(4)]
        maximum = max(window)
        if sum(value == maximum for value in window) != 1:
            raise ValueError('captured candidate requires a unique maximum per channel')
        winner = window.index(maximum)  # first row-major argmax
        row, column = divmod(winner, 2)
        winners.append(maximum)
        positions.append((row << 3) | column)
    return struct.pack('<8e', *winners), struct.pack('<8H', *positions)


def fp16_max_2x2s2_c3_tail_h2w2(input_bo: bytes) -> bytes:
    """Captured C3 2x2 stride-2 FP16 maximum plus the pinned five-lane tail."""
    if len(input_bo) != BO_BYTES:
        raise ValueError('input BO must be exactly 4096 bytes')
    words = [int.from_bytes(input_bo[i:i + 2], 'little')
             for i in range(0, 64, 2)]
    if any(((word >> 10) & 0x1f) == 0x1f for word in words):
        raise ValueError('non-finite input is outside the captured contract')
    if any(word in (0x0000, 0x8000) for word in words):
        raise ValueError('zero values are outside this exact C3 input contract')
    values = struct.unpack('<32e', input_bo[:64])
    logical = []
    for position in range(4):
        atom = values[position * 8:(position + 1) * 8]
        logical.append(atom[:3])
        if any(value != -99.0 for value in atom[3:]):
            raise ValueError(f'physical input tail at position {position} is not all -99')
    maxima = [max(logical[position][channel] for position in range(4))
              for channel in range(3)]
    output_atom = maxima + [-99.0] * 5
    return struct.pack('<8e', *output_atom)
