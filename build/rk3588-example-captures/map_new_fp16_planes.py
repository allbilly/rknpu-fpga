"""Map the plane reordering in the two large new FP16 cases.

Evidence so far: `expected` plane 0 == `device` plane 0, and
`expected` plane 1 == `device` plane 2. That is an ORDER difference, not an
arithmetic one — the same 2304-value plane appears at a different output
offset. This script finds, for every 16-channel plane of the expected output,
which device plane (if any) holds it, and reports the resulting permutation.

If a permutation exists, the oracle is right and the OUTPUT ADDRESSING differs;
which is a layout question for the engine (or for the donor's block stride),
not a broken conv.
"""
import struct
from pathlib import Path

ROOT = Path('/home/a/rknpu-fpga')
NEW = ROOT / 'build/rk3588-example-captures/new-conv-fp16-20261113T071114Z'
CASES = {'conv_simple_fp16_3x3_c32_h14_w14_oc64': 64,
         'conv_simple_fp16_3x3_c32_h14_w14_oc128': 128}
PLANE = 12 * 12 * 16          # 2304 halfwords


def main() -> int:
    for case, oc in CASES.items():
        a = (NEW / 'cases' / case / 'expected.bin').read_bytes()
        b = (NEW / 'captured' / case / 'out.bin').read_bytes()
        ea = [a[i:i + 2] for i in range(0, len(a), 2)]
        eb = [b[i:i + 2] for i in range(0, len(b), 2)]
        npl_e = len(ea) // PLANE
        npl_d = len(eb) // PLANE
        print(f'== {case}  oc={oc}  expected planes={npl_e} device planes={npl_d}')
        mapping = []
        for e in range(npl_e):
            want = ea[e * PLANE:(e + 1) * PLANE]
            hit = [dd for dd in range(npl_d)
                   if eb[dd * PLANE:(dd + 1) * PLANE] == want]
            mapping.append((e, hit))
        for e, hit in mapping:
            print(f'   expected plane {e:2d} -> device plane(s) {hit}')
        found = sum(1 for _, h in mapping if h)
        print(f'   planes locatable: {found} of {npl_e}')
        zeros = sum(1 for dd in range(npl_d)
                    if all(v == b'\x00\x00' for v in eb[dd * PLANE:(dd + 1) * PLANE]))
        print(f'   device planes that are entirely zero: {zeros} of {npl_d}')
        print()
    print('Reading: a full permutation means the VALUES are correct and only the')
    print('output plane ORDER differs. Zero planes mean the device did not write')
    print('there at all (a bounding/stride question, not arithmetic).')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
