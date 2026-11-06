#!/usr/bin/env python3
"""Turn the captured INT8 conv-simple operands into C32/K8 array vectors.

The captured BO bytes use the source packing with byte zero point 0x80.  This
tool reconstructs the logical unsigned operand values (the post-zero-point
values used by the captured host oracle), verifies the host oracle and the
device +1-LSB observation, then emits exact integer dot-product vectors.

It does not model CNA packing, CACC, DPU conversion or command decode.  The
array under test starts at the signed-INT8 operand boundary.
"""
import argparse
import hashlib
import json
from pathlib import Path
import struct
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from evidence import ROOT, fingerprint, timestamp

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--captures', type=Path,
               default=ROOT / 'build/rknpu-int8-cmac/captures')
p.add_argument('--out', type=Path,
               default=ROOT / 'build/rknpu-int8-cmac/captured')
p.add_argument('--channels', type=int, default=32)
p.add_argument('--kernels', type=int, default=8)
p.add_argument('--tag-width', type=int, default=35)
a = p.parse_args()
C, K, TAG = a.channels, a.kernels, a.tag_width
if C != 32 or K != 8:
    raise SystemExit('the captured corpus is prepared for the C32/K8 profile')
cap = a.captures.resolve()
out = a.out.resolve()
out.mkdir(parents=True, exist_ok=False)

CASE_5X5 = 'simple_conv_int8_5x5_c8_h8_w8_oc32'
CASE_DW = 'simple_conv_int8_depthwise_3x3_c64_h8_w8_oc64_g64'


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def u8(path: Path) -> bytes:
    return path.read_bytes()


def i32(path: Path) -> tuple[int, ...]:
    raw = path.read_bytes()
    if len(raw) % 4:
        raise SystemExit(f'{path}: not a whole number of int32 values')
    return struct.unpack(f'<{len(raw)//4}i', raw)


def logical(byte: int) -> int:
    return (byte + 0x80) & 0xFF


def s8(value: int) -> int:
    value &= 0xFF
    return value - 256 if value >= 128 else value


def clip_u8(value: int) -> int:
    return max(0, min(255, value))


def raw_output(logical_value: int) -> int:
    return (logical_value - 0x80) & 0xFF


def pack_bytes(values: list[int]) -> int:
    word = 0
    for i, value in enumerate(values):
        word |= (value & 0xFF) << (8 * i)
    return word


def dot(data: list[int], weight: list[int]) -> int:
    return sum(s8(d) * s8(w) for d, w in zip(data, weight))


MAX_FRAMES = 8192
frames = []


def add_frame(data: list[int], weight: list[list[int]], tag: int, expected: list[int]):
    # Copy because callers reuse buffers and the RTL vectors must be immutable.
    frames.append((list(data), [list(w) for w in weight], tag, list(expected)))


# ---------------------------------------------------------------- 5x5, C8 K32
c5 = cap / CASE_5X5
in5 = u8(c5 / 'input.bin')
w5 = u8(c5 / 'weight.bin')
b5 = i32(c5 / 'bias.bin')
exp5 = u8(c5 / 'expected.bin')
out5 = u8(c5 / 'out.bin')

u5 = [[[0] * 8 for _ in range(8)] for _ in range(8)]
for x in range(8):
    for y in range(8):
        for ic in range(8):
            u5[x][y][ic] = logical(in5[(x * 8 + y) * 16 + ic])

w5v = [[[[0] * 8 for _ in range(5)] for _ in range(5)] for _ in range(32)]
n = 0
for x in range(5):
    for y in range(5):
        for oc in range(32):
            for ic in range(16):
                if ic < 8:
                    w5v[oc][x][y][ic] = logical(w5[n])
                n += 1
if n != 12800:
    raise SystemExit(f'{CASE_5X5}: weight prefix {n} != 12800')

bias5 = [0] * 32
for oc in range(32):
    sw = sum(w5v[oc][kx][ky][ic] for kx in range(5) for ky in range(5) for ic in range(8))
    bias5[oc] = b5[oc] - 128 * sw


def acc5(x: int, y: int, oc: int) -> int:
    return bias5[oc] + sum(
        u5[x + kx][y + ky][ic] * w5v[oc][kx][ky][ic]
        for ky in range(5) for kx in range(5) for ic in range(8))


def idx5(x: int, y: int, oc: int) -> int:
    return ((oc // 16) * 4 + x) * 4 * 16 + y * 16 + (oc % 16)


host5 = {}
dev5 = {}
acc5v = {}
for oc in range(32):
    for y in range(4):
        for x in range(4):
            acc = acc5(x, y, oc)
            acc5v[(x, y, oc)] = acc
            host5[(x, y, oc)] = logical(exp5[idx5(x, y, oc)])
            dev5[(x, y, oc)] = logical(out5[idx5(x, y, oc)])
            if clip_u8(round(acc / 255)) != host5[(x, y, oc)]:
                raise SystemExit(f'{CASE_5X5}: host oracle mismatch at {x},{y},{oc}')

# 200 terms per output, split into seven C32 frames.  Kernel k is OC group*8+k.
partial5 = {}
for x in range(4):
    for y in range(4):
        for group in range(4):
            for chunk in range(7):
                data = [0] * C
                weight = [[0] * C for _ in range(K)]
                for lane in range(C):
                    t = chunk * C + lane
                    if t >= 200:
                        continue
                    ky, rem = divmod(t, 40)
                    kx, ic = divmod(rem, 8)
                    data[lane] = u5[x + kx][y + ky][ic]
                    for k in range(K):
                        oc = group * 8 + k
                        weight[k][lane] = w5v[oc][kx][ky][ic]
                expected = [dot(data, weight[k]) for k in range(K)]
                tag = 0x5000 + len(frames)
                add_frame(data, weight, tag, expected)
                for k in range(K):
                    oc = group * 8 + k
                    partial5[(x, y, oc)] = partial5.get((x, y, oc), 0) + expected[k]

for key, total in partial5.items():
    x, y, oc = key
    if total != acc5v[key] - bias5[oc]:
        raise SystemExit(f'{CASE_5X5}: chunk sum mismatch at {key}')

# -------------------------------------------------------- depthwise, C64 K64
cdw = cap / CASE_DW
indw = u8(cdw / 'input.bin')
wdw = u8(cdw / 'weight.bin')
bdw = i32(cdw / 'bias.bin')
expdw = u8(cdw / 'expected.bin')
outdw = u8(cdw / 'out.bin')

udw = [[[0] * 64 for _ in range(8)] for _ in range(8)]
for cg in range(4):
    for x in range(8):
        for y in range(8):
            for c in range(16):
                ic = cg * 16 + c
                udw[x][y][ic] = logical(indw[((cg * 8 + x) * 8 + y) * 16 + c])

wdwv = [[[[0] for _ in range(3)] for _ in range(3)] for _ in range(64)]
n = 0
for x in range(3):
    for y in range(3):
        for oc in range(64):
            wdwv[oc][x][y][0] = logical(wdw[n])
            n += 1
if n != 576:
    raise SystemExit(f'{CASE_DW}: weight prefix {n} != 576')

biasdw = [0] * 64
for oc in range(64):
    sw = sum(wdwv[oc][kx][ky][0] for kx in range(3) for ky in range(3))
    biasdw[oc] = bdw[oc] - 128 * sw


def accdw(x: int, y: int, oc: int) -> int:
    return biasdw[oc] + sum(
        udw[x + kx][y + ky][oc] * wdwv[oc][kx][ky][0]
        for ky in range(3) for kx in range(3))


def idxdw(x: int, y: int, oc: int) -> int:
    return ((oc // 16) * 6 + x) * 6 * 16 + y * 16 + (oc % 16)


hostdw = {}
devdw = {}
accdwv = {}
for oc in range(64):
    for y in range(6):
        for x in range(6):
            acc = accdw(x, y, oc)
            accdwv[(x, y, oc)] = acc
            hostdw[(x, y, oc)] = logical(expdw[idxdw(x, y, oc)])
            devdw[(x, y, oc)] = logical(outdw[idxdw(x, y, oc)])
            if clip_u8(round(acc / 255)) != hostdw[(x, y, oc)]:
                raise SystemExit(f'{CASE_DW}: host oracle mismatch at {x},{y},{oc}')

# One frame per output channel: nine real taps in lanes 0..8, kernel 0 active.
for oc in range(64):
    for y in range(6):
        for x in range(6):
            data = [0] * C
            weight = [[0] * C for _ in range(K)]
            for lane in range(9):
                ky, kx = divmod(lane, 3)
                data[lane] = udw[x + kx][y + ky][oc]
                weight[0][lane] = wdwv[oc][kx][ky][0]
            expected = [dot(data, weight[k]) for k in range(K)]
            add_frame(data, weight, 0x9000 + len(frames), expected)
            if expected[0] != accdwv[(x, y, oc)] - biasdw[oc]:
                raise SystemExit(f'{CASE_DW}: depthwise dot mismatch at {x},{y},{oc}')
            if any(v != 0 for v in expected[1:]):
                raise SystemExit(f'{CASE_DW}: inactive kernel produced nonzero output')


def analyze(host, dev, accs, case):
    diffs = []
    for key, h in host.items():
        d = dev[key]
        if d == h:
            continue
        if d != h + 1:
            raise SystemExit(f'{case}: unexpected device delta {d - h} at {key}')
        acc = accs[key]
        diffs.append(dict(
            key=list(key),
            expected=h,
            device=d,
            delta=d - h,
            accumulator=acc,
            accumulator_mod_255=acc % 255,
            add128_div255=(acc + 128) // 255,
        ))
    return dict(
        outputs=len(host),
        device_mismatches=len(diffs),
        all_device_deltas_plus_one=all(x['delta'] == 1 for x in diffs),
        mismatch_records=diffs,
    )


analysis5 = analyze(host5, dev5, acc5v, CASE_5X5)
analysisdw = analyze(hostdw, devdw, accdwv, CASE_DW)
for analysis in (analysis5, analysisdw):
    for rec in analysis['mismatch_records']:
        rec['add128_policy_matches_device'] = rec['add128_div255'] == rec['device']


def hex_width(bits: int) -> int:
    return (bits + 3) // 4


def write_vec(name: str, values: list[int], bits: int, pad: int = 0):
    padded = list(values) + [0] * pad
    width = hex_width(bits)
    (out / name).write_text(''.join(f'{v & ((1 << bits) - 1):0{width}x}\n' for v in padded))


if len(frames) > MAX_FRAMES:
    raise SystemExit(f'{len(frames)} frames exceed MAX_FRAMES={MAX_FRAMES}')
write_vec('count.mem', [len(frames)], 32)
write_vec('data.mem', [pack_bytes(x[0]) for x in frames], C * 8, MAX_FRAMES - len(frames))
write_vec('weight.mem', [pack_bytes([b for w in x[1] for b in w]) for x in frames],
          K * C * 8, MAX_FRAMES - len(frames))
write_vec('data_mask.mem', [(1 << C) - 1 for _ in frames], C, MAX_FRAMES - len(frames))
write_vec('weight_mask.mem', [(1 << (K * C)) - 1 for _ in frames], K * C,
          MAX_FRAMES - len(frames))
write_vec('tag.mem', [x[2] for x in frames], TAG, MAX_FRAMES - len(frames))
write_vec('expected.mem', [v for x in frames for v in x[3]], 32,
          (MAX_FRAMES - len(frames)) * K)

frames_5x5 = 4 * 4 * 4 * 7
frames_dw = 64 * 6 * 6
meaningful_array_outputs = frames_5x5 * K + frames_dw
report = dict(
    status='PASS_INT8_CAPTURE_VECTOR_GENERATION',
    created_utc=timestamp(),
    channels=C,
    kernels=K,
    frames=len(frames),
    outputs=len(frames) * K,
    meaningful_array_outputs=meaningful_array_outputs,
    zero_padded_array_outputs=len(frames) * K - meaningful_array_outputs,
    meaningful_outputs=len(partial5) + len(accdwv),
    capture_provenance=str((cap / 'provenance.json').relative_to(ROOT)),
    capture_provenance_sha256=sha256(cap / 'provenance.json'),
    cases={
        CASE_5X5: dict(
            shape=dict(in_c=8, in_h=8, in_w=8, out_c=32, kernel=5, groups=1),
            output_positions=len(acc5v),
            chunks_per_output=7,
            terms_per_output=200,
            **analysis5,
        ),
        CASE_DW: dict(
            shape=dict(in_c=64, in_h=8, in_w=8, out_c=64, kernel=3, groups=64),
            output_positions=len(accdwv),
            chunks_per_output=1,
            terms_per_output=9,
            **analysisdw,
        ),
    },
    source=fingerprint([
        Path(__file__).resolve(),
        ROOT / 'tools/cmac/prepare_int8_captures.py',
        cap / 'provenance.json',
    ]),
    artifacts=fingerprint([out / n for n in (
        'count.mem', 'data.mem', 'weight.mem', 'data_mask.mem',
        'weight_mask.mem', 'tag.mem', 'expected.mem')]),
    scope=('Captured RK3588 INT8 conv-simple operands and weights at the '
           'post-zero-point signed-INT8 boundary.  The array model is exact '
           'integer arithmetic; CNA packing, CACC, DPU conversion and command '
           'decode are outside this test.  No board or FPGA execution.'),
)
(out / 'report.json').write_text(json.dumps(report, indent=2) + '\n')
print(report['status'], f'frames={len(frames)}', f'outputs={report["outputs"]}',
      f'5x5_diff={analysis5["device_mismatches"]}',
      f'dw_diff={analysisdw["device_mismatches"]}')
