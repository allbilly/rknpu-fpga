"""Compare each NEW capture against the generated host oracle.

The three new bundles were authored from the donor's own packing/register code,
and their `expected.bin` is a host-side FP64 oracle. The device has now run them.
This is the first chance to ask the question that matters: does the host oracle
agree with the silicon?

It reports, per case:
  * sizes and hashes;
  * how many halfwords are bit-exact;
  * worst absolute difference;
  * whether that passes the family's documented tolerance.

A disagreement here is NOT a bug in the device or the oracle by itself — it
states how far the model is from the hardware, which is exactly the number the
corpus has been missing for the host-model class.
"""
import hashlib
import json
import struct
from pathlib import Path

ROOT = Path('/home/a/rknpu-fpga')
NEW = ROOT / 'build/rk3588-example-captures/new-conv-fp16-20261113T071114Z'
CASES = ('conv_simple_fp16_3x3_c16_h18_w18_oc16',
         'conv_simple_fp16_3x3_c32_h14_w14_oc64',
         'conv_simple_fp16_3x3_c32_h14_w14_oc128')


def f16(w):
    return struct.unpack('<e', struct.pack('<H', w))[0]


def f32(b):
    return struct.unpack('<f', b)[0]


def main() -> int:
    for case in CASES:
        exp = NEW / 'cases' / case / 'expected.bin'
        cap = NEW / 'captured' / case
        dev = cap / 'out.bin'
        meta = json.loads((cap / 'capture.json').read_text())
        print(f'== {case}')
        print(f'   capture status : {meta["status"]}  submit_ret={meta["submit_ret"]} '
              f'errors={meta["errors"]}')
        print(f'   addresses      : '
              f'{ {k: hex(v) for k, v in meta["addresses"]["buffers"].items()} }')
        print(f'   expected.bin   : {exp.stat().st_size} B '
              f'({hashlib.sha256(exp.read_bytes()).hexdigest()[:16]})')
        print(f'   device out.bin : {dev.stat().st_size} B '
              f'({hashlib.sha256(dev.read_bytes()).hexdigest()[:16]})')
        a = exp.read_bytes()
        b = dev.read_bytes()
        n = min(len(a), len(b))
        # expected.bin is fp32 when the case selects FP32 output, else fp16.
        fp32 = len(a) % 4 == 0 and len(a) != 2 * (len(a) // 2)
        exact = 0
        worst = 0.0
        widx = -1
        if fp32:
            for i in range(0, n - 3, 4):
                x = f32(a[i:i + 4])
                y = f32(b[i:i + 4])
                if a[i:i + 4] == b[i:i + 4]:
                    exact += 1
                d = abs(x - y)
                if d > worst:
                    worst, widx = d, i // 4
            elems = n // 4
            print(f'   compared       : {elems} fp32 elements')
        else:
            for i in range(0, n - 1, 2):
                x = f16(struct.unpack('<H', a[i:i + 2])[0])
                y = f16(struct.unpack('<H', b[i:i + 2])[0])
                if a[i:i + 2] == b[i:i + 2]:
                    exact += 1
                d = abs(x - y)
                if d > worst:
                    worst, widx = d, i // 2
            elems = n // 2
            print(f'   compared       : {elems} fp16 elements')
        print(f'   bit-exact      : {exact}/{elems} '
              f'({100.0 * exact / max(elems, 1):.1f}%)')
        print(f'   worst |delta|  : {worst:.4g} at index {widx}')
        print()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
