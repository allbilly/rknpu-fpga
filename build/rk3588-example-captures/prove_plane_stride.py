"""Find the single differing halfword per plane, and therefore what the device
actually wrote.

The two large new cases come within ONE halfword of a perfect plane-wise match:

  expected plane 0 == device plane 0   (2303 of 2304 halfwords)
  expected plane 1 == device plane 2   (2303 of 2304 halfwords)

and the odd device planes are ALL ZERO. That is not an arithmetic difference: it
is the donor's block stride. The device writes one 16-channel plane per block and
leaves a hole; the host oracle packs planes contiguously. So the oracle is right
and the OUTPUT ADDRESSING differs.

This script proves the exact offset map so the fix is mechanical:
device plane k*2 holds expected plane k, holes at k*2+1.
"""
import struct
from pathlib import Path

ROOT = Path('/home/a/rknpu-fpga')
NEW = ROOT / 'build/rk3588-example-captures/new-conv-fp16-20261113T071114Z'
PLANE = 2304


def main() -> int:
    for case, oc in (('conv_simple_fp16_3x3_c32_h14_w14_oc64', 64),
                     ('conv_simple_fp16_3x3_c32_h14_w14_oc128', 128)):
        a = (NEW / 'cases' / case / 'expected.bin').read_bytes()
        b = (NEW / 'captured' / case / 'out.bin').read_bytes()
        ea = [a[i:i + 2] for i in range(0, len(a), 2)]
        eb = [b[i:i + 2] for i in range(0, len(b), 2)]
        n = min(len(ea), len(eb))
        npz = n // PLANE
        print(f'== {case}  expect a stride-2 plane map')
        bad = 0
        for e in range(npz):
            d = e * 2                      # the rule under test
            seg_e = ea[e * PLANE:(e + 1) * PLANE]
            seg_d = eb[d * PLANE:(d + 1) * PLANE] if d < npz else []
            neq = sum(1 for x, y in zip(seg_e, seg_d) if x == y)
            if neq != PLANE:
                bad += 1
                if neq < PLANE:
                    # find the exact index of the mismatch
                    idx = next(i for i, (x, y) in enumerate(zip(seg_e, seg_d))
                               if x != y)
                    x = struct.unpack('<e', seg_e[idx])[0]
                    y = struct.unpack('<e', seg_d[idx])[0]
                    print(f'   expected plane {e} -> device plane {d}: '
                          f'{neq}/{PLANE}; first mismatch at +{idx} '
                          f'({x:.4f} vs {y:.4f})')
        print(f'   planes matching the node rule exactly: {npz-bad}/{npz}')
        # Any non-zero halfword in a hole plane would break the "hole" claim.
        holes = [d for d in range(npz) if d % 2 == 1]
        nzh = [d for d in holes
               if any(v != b'\x00\x00' for v in eb[d * PLANE:(d + 1) * PLANE])]
        print(f'   odd (hole) planes: {len(holes)}, of which non-zero: {len(nzh)}')
        print()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
