"""CMAC numerical references extracted from the generators and donor oracle.

The exact FP16 product oracle is synthetic/reference semantics: finite pairs
produce the exact FP32-encoded product, and NaN is canonicalized. It is not a
claim of verified RK3588 exceptional-value behavior or accumulation order.
The dyadic accumulator reference remains in ``tools/cmac/cacc_reference.py``
because existing evidence fingerprints pin that path; it is registered through
``model/oracle.py`` rather than duplicated here.
"""
from __future__ import annotations

import math
import struct

CANONICAL_NAN_FP32 = 0x7fc00000


def fp16_product_bits(a: int, b: int) -> int:
    """Return the exact FP32 encoding of an FP16 pair product."""
    if not (0 <= a <= 0xFFFF and 0 <= b <= 0xFFFF):
        raise ValueError('operands must be 16-bit FP16 encodings')
    x = struct.unpack('<e', struct.pack('<H', a))[0]
    y = struct.unpack('<e', struct.pack('<H', b))[0]
    z = x * y
    if math.isnan(z):
        return CANONICAL_NAN_FP32
    packed = struct.pack('<f', z)
    bits = struct.unpack('<I', packed)[0]
    if math.isfinite(z) and struct.unpack('<f', packed)[0] != z:
        raise ValueError('finite FP16 product is not exactly representable as FP32')
    return bits
