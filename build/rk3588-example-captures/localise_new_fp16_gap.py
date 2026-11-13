"""Localise the new-case oracle gap: exactly WHICH region matches.

Three new FP16 conv cases were authored from the donor's own code and captured
on the RK3588. One agrees perfectly; two agree on exactly `2304` of `9216` and
`2303` of `18432` halfwords. `2304 = 12*12*16` — one 16-channel plane of the
12x12 output. That is a LAYOUT boundary, not an arithmetic error, so before
concluding anything I checked:

  * are the matching halfwords the FIRST 2304 (a prefix), or scattered?
  * is the whole expected/device pair equal after a reshuffle?
  * do the values that disagree differ by magnitude (wrong operand) or by
    position (wrong place)?

Position/magnitude is the distinction that separates a packing bug in MY
authoring from an engine defect, and it decides what to fix.
"""
import struct
from pathlib import Path

ROOT = Path('/home/a/rknpu-fpga')
NEW = ROOT / 'build/rk3588-example-captures/new-conv-fp16-20261113T071114Z'
CASES = {'conv_simple_fp16_3x3_c32_h14_w14_oc64': (12, 12, 64),
         'conv_simple_fp16_3x3_c32_h14_w14_oc128': (12, 12, 128),
         'conv_simple_fp16_3x3_c16_h18_w18_oc16': (16, 16, 16)}


def f16(u):
    return struct.unpack('<e', struct.pack('<H', u))[0]


def main() -> int:
    for case, (h, w, oc) in CASES.items():
        a = (NEW / 'cases' / case / 'expected.bin').read_bytes()
        b = (NEW / 'captured' / case / 'out.bin').read_bytes()
        ea = [struct.unpack('<H', a[i:i + 2])[0] for i in range(0, len(a), 2)]
        eb = [struct.unpack('<H', b[i:i + 2])[0] for i in range(0, len(b), 2)]
        n = min(len(ea), len(eb))
        print(f'== {case}  expected {h}x{w}x{oc} = {h*w*oc} halfwords')
        exact = [i for i in range(n) if ea[i] == eb[i]]
        print(f'   exact {len(exact)}/{n}')
        plane = 16 * w * h
        print(f'   one 16-channel plane = {plane} halfwords; '
              f'exact covers {len(exact) / plane:.2f} planes')
        # Is the exact set a PREFIX?
        prefix = all(i < len(exact) for i in exact)
        print(f'   exact indices form a contiguous prefix: {prefix}')
        if not prefix:
            print(f'   first non-exact index {next(i for i in range(n) if ea[i] != eb[i])}')
        # Magnitude vs position: compare the SETS of values.
        same_values = sorted(ea[:n]) == sorted(eb[:n])
        print(f'   the two halves hold the SAME multiset of values: {same_values}')
        # If multiset matches, the content is right and only the ORDER differs.
        if same_values:
            # Look for the permutation: is device[i] == expected[i] for some
            # documented reordering? Try the naive "planes swapped" check.
            print('     -> values agree, so this is a LAYOUT/ORDER difference, '
                  'not an arithmetic one')
        else:
            missing = set(sorted(ea[:n])) - set(sorted(eb[:n]))
            print(f'     -> value multisets DIFFER ({len(missing)} expected values '
                  'absent from the device output): arithmetic or operand difference')
            for i in (0, plane, 2 * plane):
                if i < n:
                    print(f'     idx {i}: expected {f16(ea[i]):.4f} '
                          f'device {f16(eb[i]):.4f}')
        print()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
