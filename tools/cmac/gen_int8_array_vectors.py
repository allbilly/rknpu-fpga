#!/usr/bin/env python3
"""Generate directed signed-INT8 array vectors and an independent bit-exact model.

The model is ordinary Python integer arithmetic, not the RTL and not an RK
oracle.  It creates C x K dot products for the standalone arithmetic array.
No numpy dependency is needed.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import random
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from evidence import ROOT, fingerprint, timestamp

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--channels', type=int, default=32)
p.add_argument('--kernels', type=int, default=8)
p.add_argument('--tag-width', type=int, default=35)
p.add_argument('--seed', type=int, default=0x3588_1A08)
p.add_argument('--out', type=Path)
a = p.parse_args()
C, K, TAG = a.channels, a.kernels, a.tag_width
if C < 1 or K < 1 or TAG < 1:
    raise SystemExit('channels, kernels and tag width must be positive')
if a.out is None:
    a.out = ROOT / 'build/rknpu-int8-cmac' / f'c{C}k{K}' / 'directed'
out = a.out.resolve()
out.mkdir(parents=True, exist_ok=False)

rng = random.Random(a.seed)


def s8(x: int) -> int:
    x &= 0xFF
    return x - 256 if x >= 128 else x


def pack_bytes(values: list[int]) -> int:
    word = 0
    for i, value in enumerate(values):
        word |= (value & 0xFF) << (8 * i)
    return word


def pack_mask(values: list[int]) -> int:
    word = 0
    for i, value in enumerate(values):
        word |= (1 if value else 0) << i
    return word


def dot(data: list[int], weight: list[int], dm: list[int], wm: list[int]) -> int:
    return sum(s8(d) * s8(w) for d, w, md, mw in zip(data, weight, dm, wm) if md and mw)


MAX_FRAMES = 8192
frames = []


def add(category: str, data: list[int], weights: list[list[int]],
        dm: list[int] | None = None, wm: list[list[int]] | None = None):
    if dm is None:
        dm = [1] * C
    if wm is None:
        wm = [[1] * C for _ in range(K)]
    assert len(data) == C and len(dm) == C
    assert len(weights) == K and len(wm) == K
    expected = [dot(data, weights[k], dm, wm[k]) for k in range(K)]
    # Copy every mutable list: callers reuse buffers between add() calls.
    frames.append((category, list(data), [list(w) for w in weights],
                   list(dm), [list(w) for w in wm], list(expected)))


add('zero', [0] * C, [[0] * C for _ in range(K)])
add('all_positive_max', [0x7F] * C, [[0x7F] * C for _ in range(K)])
add('all_negative_min', [0x80] * C, [[0x80] * C for _ in range(K)])
add('min_times_max', [0x80] * C, [[0x7F] * C for _ in range(K)])
add('minus_one_times_one', [0xFF] * C, [[0x01] * C for _ in range(K)])
add('alternating', [0x55 if i % 2 == 0 else 0xAA for i in range(C)],
    [[0xAA if i % 2 == 0 else 0x55 for i in range(C)] for _ in range(K)])

for lane in range(C):
    data = [0] * C
    data[lane] = 0x01
    add('one_hot_positive', data, [[0x01 if i == lane else 0 for i in range(C)] for _ in range(K)])
    data[lane] = 0x80
    add('one_hot_negative', data, [[0x7F if i == lane else 0 for i in range(C)] for _ in range(K)])

for _ in range(128):
    data = [rng.randrange(256) for _ in range(C)]
    weights = [[rng.randrange(256) for _ in range(C)] for _ in range(K)]
    add('random_full_signed', data, weights)

for _ in range(128):
    data = [s8(rng.randrange(-8, 8)) & 0xFF for _ in range(C)]
    weights = [[s8(rng.randrange(-8, 8)) & 0xFF for _ in range(C)] for _ in range(K)]
    add('random_small', data, weights)

for _ in range(64):
    data = [rng.randrange(256) if rng.random() < 0.25 else 0 for _ in range(C)]
    weights = [[rng.randrange(256) if rng.random() < 0.25 else 0 for _ in range(C)]
               for _ in range(K)]
    add('sparse', data, weights)

for _ in range(64):
    data = [rng.randrange(256) for _ in range(C)]
    weights = [[rng.randrange(256) for _ in range(C)] for _ in range(K)]
    dm = [rng.getrandbits(1) for _ in range(C)]
    wm = [[rng.getrandbits(1) for _ in range(C)] for _ in range(K)]
    add('random_masks', data, weights, dm, wm)

add('all_masked', [0x80] * C, [[0x7F] * C for _ in range(K)], [0] * C,
    [[0] * C for _ in range(K)])
for k in range(K):
    dm = [1] * C
    wm = [[1] * C for _ in range(K)]
    wm[k] = [0] * C
    add('one_kernel_masked', [0x80] * C, [[0x7F] * C for _ in range(K)], dm, wm)


def hex_width(bits: int) -> int:
    return (bits + 3) // 4


def write_vec(name: str, values: list[int], bits: int, pad: int = 0):
    padded = list(values) + [0] * pad
    width = hex_width(bits)
    (out / name).write_text(''.join(f'{v & ((1 << bits) - 1):0{width}x}\n' for v in padded))


if len(frames) > MAX_FRAMES:
    raise SystemExit(f'{len(frames)} frames exceed MAX_FRAMES={MAX_FRAMES}')
write_vec('count.mem', [len(frames)], 32)
write_vec('data.mem', [pack_bytes(x[1]) for x in frames], C * 8, MAX_FRAMES - len(frames))
write_vec('weight.mem', [pack_bytes([b for w in x[2] for b in w]) for x in frames],
          K * C * 8, MAX_FRAMES - len(frames))
write_vec('data_mask.mem', [pack_mask(x[3]) for x in frames], C, MAX_FRAMES - len(frames))
write_vec('weight_mask.mem', [pack_mask([b for w in x[4] for b in w]) for x in frames],
          K * C, MAX_FRAMES - len(frames))
write_vec('tag.mem', [(0x1000 + i) & ((1 << TAG) - 1) for i in range(len(frames))],
          TAG, MAX_FRAMES - len(frames))
write_vec('expected.mem', [v for x in frames for v in x[5]], 32,
          (MAX_FRAMES - len(frames)) * K)

report = dict(
    status='PASS_INT8_ARRAY_VECTOR_GENERATION',
    created_utc=timestamp(),
    channels=C,
    kernels=K,
    tag_width=TAG,
    frames=len(frames),
    outputs=sum(len(x[5]) for x in frames),
    seed=hex(a.seed),
    categories=dict(Counter(x[0] for x in frames)),
    source=fingerprint([Path(__file__).resolve()]),
    artifacts=fingerprint([out / n for n in (
        'count.mem', 'data.mem', 'weight.mem', 'data_mask.mem',
        'weight_mask.mem', 'tag.mem', 'expected.mem')]),
    scope=('Directed native arithmetic stimuli only. The model is independent '
           'Python integer arithmetic; no RK silicon, command stream or FPGA result.'),
)
(out / 'report.json').write_text(json.dumps(report, indent=2) + '\n')
print(report['status'], f'C={C}', f'K={K}', f'frames={len(frames)}', f'outputs={report["outputs"]}')
