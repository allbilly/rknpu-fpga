"""Conv fixture numerical oracles, independent of the RTL.

These functions recompute the frozen capture outputs from packed operand bytes.
They cover only the fixed profiles documented by the capture manifests; they do
not implement general convolution, padding, bias/requant or special-value
policy. The vendor conv "host oracle repack" is intentionally recorded as an
agreement check, not an independent recomputation.
"""
from __future__ import annotations

import struct

from model.half import from_bits, to_bits

SIMPLE_LAYOUTS = {
    'conv_simple_fp16_1x1_c4_h8_w8_oc16': dict(
        in_c=4, kh=1, kw=1, align_c=8, c2_in=4, c2_out=4, fp16_output=False),
    'conv_simple_fp16_3x3_c4_h8_w8_oc16': dict(
        in_c=4, kh=3, kw=3, align_c=8, c2_in=4, c2_out=8, fp16_output=True),
    'conv_simple_fp16_5x5_c4_h8_w8_oc16': dict(
        in_c=4, kh=5, kw=5, align_c=8, c2_in=4, c2_out=8, fp16_output=True),
    'conv_simple_fp16_3x3_c16_h8_w8_oc32': dict(
        in_c=16, kh=3, kw=3, align_c=16, c2_in=8, c2_out=8, fp16_output=True),
    'conv_simple_fp16_1x1_c32_h8_w8_oc32': dict(
        in_c=32, kh=1, kw=1, align_c=32, c2_in=8, c2_out=4, fp16_output=False),
}
IN_H = IN_W = 8


def simple_oracle(case: str, input_bytes: bytes, weight_bytes: bytes,
                  expected_bytes: bytes) -> bytes:
    """Recompute the captured conv-simple output BO from packed operands."""
    if case not in SIMPLE_LAYOUTS:
        raise ValueError(f'{case}: no documented packing layout in this freezer')
    facts = SIMPLE_LAYOUTS[case]
    in_c, kh, kw = facts['in_c'], facts['kh'], facts['kw']
    align_c, c2_in, c2_out = facts['align_c'], facts['c2_in'], facts['c2_out']
    if len(input_bytes) % 2 or len(weight_bytes) % 2:
        raise ValueError(f'{case}: operand BUFs are not whole FP16 elements')
    x = [from_bits(v) for v in struct.unpack(f'<{len(input_bytes)//2}H', input_bytes)]
    w = [from_bits(v) for v in struct.unpack(f'<{len(weight_bytes)//2}H', weight_bytes)]
    bpe = 2 if facts['fp16_output'] else 4
    out_h, out_w = IN_H - kh + 1, IN_W - kw + 1
    stride = ((out_h * out_w + 3) // 4) * 4
    out_c = len(expected_bytes) // (stride * bpe)
    if out_c < 1 or out_c * stride * bpe != len(expected_bytes):
        raise ValueError(f'{case}: expected.bin does not match the atom geometry')

    def pixel(y: int, xpos: int) -> list[float]:
        if in_c <= c2_in:  # NHWC: [H][width_stride][c2]
            base = (y * IN_W + xpos) * c2_in
            return [x[base + c] for c in range(in_c)]
        return [x[(((c // c2_in) * IN_H + y) * IN_W + xpos) * c2_in + (c % c2_in)]
                for c in range(in_c)]

    def weight_index(oc: int, ky: int, kx: int, c: int) -> int:
        return (((oc // 16) * (kh * kw) + ky * kw + kx) * 16 + (oc % 16)) * align_c + c

    planes = []
    for oc in range(out_c):
        plane = []
        for y in range(out_h):
            for xpos in range(out_w):
                acc = 0.0
                for ky in range(kh):
                    for kx in range(kw):
                        px = pixel(y + ky, xpos + kx)
                        for c in range(in_c):
                            acc += px[c] * w[weight_index(oc, ky, kx, c)]
                plane.append(acc)
        planes.append(plane)

    packed = []
    for c1 in range(out_c // c2_out):
        for position in range(stride):
            for c2 in range(c2_out):
                value = planes[c1 * c2_out + c2][position] if position < out_h * out_w else 0.0
                if facts['fp16_output']:
                    packed.append(to_bits(value))
                else:
                    packed.extend(struct.pack('<f', value))
    if facts['fp16_output']:
        return b''.join(struct.pack('<H', v) for v in packed)
    return bytes(packed)


def gemm_surface(row: dict, input_bytes: bytes,
                 weight_bytes: bytes) -> tuple[list[float], int]:
    """Recompute the vendor FP16 GEMM surface from packed operands."""
    layout = row['gemm_layout']
    m, n, k = layout['m'], layout['n'], layout['k']
    align_in, align_out = layout['align_in'], layout['align_out']
    inputs = struct.unpack(f'<{len(input_bytes)//2}H', input_bytes)
    w = struct.unpack(f'<{len(weight_bytes)//2}H', weight_bytes)
    k_chunks = align_in // 32

    def weight_index(oc: int, kk: int) -> int:
        return (((oc // 16) * k_chunks + (kk // 32)) * 16 + (oc % 16)) * 32 + (kk % 32)

    values = []
    for row_index in range(m):
        x = [from_bits(inputs[row_index * align_in + i]) for i in range(k)]
        for oc in range(align_out):
            acc = 0.0
            for kk in range(k):
                acc += x[kk] * from_bits(w[weight_index(oc, kk)])
            values.append(acc)
    return values, align_out


def host_oracle_repack(case: str, row: dict,
                       expected_bytes: bytes) -> tuple[bytes, dict]:
    """Repack a logical NCHW host oracle into the captured device surface."""
    layout = row['conv_layout']
    shape = row['oracle']['shape']
    out_c, out_h, out_w = shape[1], shape[2], shape[3]
    stride = layout['out_width_stride']
    c2 = layout['unpack_c2']
    logical = struct.unpack(f'<{len(expected_bytes)//2}H', expected_bytes)
    if len(logical) != out_c * out_h * out_w:
        raise ValueError(f'{case}: expected.bin is not the stated NCHW tensor')
    hardware = layout['hardware_output_elements']
    if layout['grouped_spatial']:
        plane_stride = hardware // ((out_c + c2 - 1) // c2)
        packed = [0] * hardware
        for p1 in range((out_c + c2 - 1) // c2):
            base = p1 * plane_stride
            for p in range(out_h * out_w):
                for cc in range(c2):
                    ch = p1 * c2 + cc
                    if ch < out_c:
                        packed[base + p * c2 + cc] = logical[ch * out_h * out_w + p]
    else:
        packed = []
        for p1 in range((out_c + c2 - 1) // c2):
            for p in range(stride):
                for cc in range(c2):
                    ch = p1 * c2 + cc
                    packed.append(logical[ch * out_h * out_w + p]
                                  if (ch < out_c and p < out_h * out_w) else 0)
    return (b''.join(struct.pack('<H', v) for v in packed),
            {'kind': 'conv_host_oracle_repack', 'values': len(packed),
             'c2': c2, 'stride': stride,
             'provenance': 'logical NCHW host oracle repacked, not recomputed from operands'})


def vendor_oracle(case: str, row: dict, input_bytes: bytes,
                  weight_bytes: bytes, expected_bytes: bytes) -> tuple[bytes, dict]:
    """Recompute (GEMM) or self-check-repack (conv) a vendor fixture."""
    if 'gemm_layout' in row:
        values, width = gemm_surface(row, input_bytes, weight_bytes)
        packed = b''.join(struct.pack('<f', v) for v in values)
        return packed, {'kind': 'gemm', 'values': len(values), 'width': width}
    return host_oracle_repack(case, row, expected_bytes)
