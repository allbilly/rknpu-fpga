"""Fail-closed contract for the two READY INT8 conv-simple captures.

The captures carry a bias BO and a QWORD-61 bias pointer to RDMA 0x2001:0x5020.
The current stager has no bias bank and the conv decoder supports only the
52/54-QWORD families. These tests bind that gap; they do not claim support.
"""
from __future__ import annotations

import json
import pathlib
import struct
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

CASES = (
    'simple_conv_int8_5x5_c8_h8_w8_oc32',
    'simple_conv_int8_depthwise_3x3_c64_h8_w8_oc64_g64',
)
EXPECTED = {
    'simple_conv_int8_5x5_c8_h8_w8_oc32': {
        'input': 2048, 'weight': 51200, 'bias': 128, 'out': 1024,
    },
    'simple_conv_int8_depthwise_3x3_c64_h8_w8_oc64_g64': {
        'input': 8192, 'weight': 1152, 'bias': 256, 'out': 4608,
    },
}
PATCHES = (
    (20, 'input', 0x0201, 0x1070),
    (26, 'weight', 0x0201, 0x1110),
    (36, 'out', 0x1001, 0x4020),
    (61, 'bias', 0x2001, 0x5020),
)


def case_dir(case: str) -> pathlib.Path:
    return (ROOT / 'build/rk3588-example-captures/conv-simple/cases' / case)


def qword(raw: bytes, index: int) -> int:
    return struct.unpack_from('<Q', raw, index * 8)[0]


class Int8BiasContract(unittest.TestCase):
    def test_capture_shapes_patches_and_bias_pointer(self):
        for case in CASES:
            with self.subTest(case=case):
                directory = case_dir(case)
                job = json.loads((directory / 'job.json').read_text())
                raw = (directory / 'regcmd.bin').read_bytes()
                self.assertEqual(len(raw), 70 * 8)
                task = job['tasks'][0]
                self.assertEqual(task['regcmd_words'], 69)
                buffers = {row['name']: row for row in job['buffers']}
                self.assertEqual(set(buffers), {'input', 'weight', 'bias', 'out'})
                for name, size in EXPECTED[case].items():
                    self.assertEqual(int(buffers[name]['size']), size)
                    if name != 'out':
                        self.assertEqual((directory / f'{name}.bin').stat().st_size, size)
                self.assertEqual([patch['buffer'] for patch in job['patches']],
                                 ['input', 'weight', 'out', 'bias'])
                self.assertEqual([patch['regcmd_index'] for patch in job['patches']],
                                 [20, 26, 36, 61])
                for index, buffer, target, register in PATCHES:
                    word = qword(raw, index)
                    self.assertEqual(word >> 48, target)
                    self.assertEqual(word & 0xFFFF, register)
                    self.assertEqual((word >> 16) & 0xFFFFFFFF, 0)
                self.assertEqual(qword(raw, 61) >> 48, 0x2001)
                self.assertEqual(qword(raw, 61) & 0xFFFF, 0x5020)

    def test_stager_refuses_the_bias_bank_before_emitting_meta(self):
        for case in CASES:
            with self.subTest(case=case), tempfile.TemporaryDirectory(prefix='int8-bias-') as tmp:
                result = subprocess.run(
                    [sys.executable, str(ROOT / 'tools/merged/stage_ew_page_case.py'),
                     '--family', 'conv-simple', '--case', case, '--out-dir', tmp],
                    cwd=ROOT, capture_output=True, text=True, timeout=120)
                text = result.stdout + result.stderr
                self.assertNotEqual(result.returncode, 0, text)
                self.assertIn("buffer 'bias' has no aperture bank mapping", text)
                self.assertFalse((pathlib.Path(tmp) / f'{case}_meta.json').exists())
                self.assertFalse((pathlib.Path(tmp) / f'{case}_cmd_words.hex').exists())

    def test_requant_and_bias_field_values(self):
        # Captured INT8 conversion/BS/address fields. They are not interpreted
        # by the current conv page; the values are pinned here so an RTL
        # implementation must match the capture rather than invent rounding.
        common = {
            42: (0x1001, 0x4040, 0x00020150),   # DPU_BS_CFG
            53: (0x1001, 0x4080, 0xFFFFFF80),   # OUT_CVT_OFFSET (-128)
            54: (0x1001, 0x4084, 0x00004041),   # OUT_CVT_SCALE
            55: (0x1001, 0x4088, 0x00000016),   # OUT_CVT_SHIFT (22)
            60: (0x2001, 0x501C, 0x00000002),   # RDMA_BRDMA_CFG (bias)
            61: (0x2001, 0x5020, 0x00000000),   # bias base, value32-patched
        }
        per_case = {
            'simple_conv_int8_5x5_c8_h8_w8_oc32': {
                46: (0x1001, 0x4050, 0x00000124),  # BS_OW_CFG
                56: (0x1001, 0x40C0, 0x00000200),  # SURFACE_ADD
                63: (0x2001, 0x5044, 0x00007810),  # RDMA_FEATURE_MODE_CFG
                68: (0x0081, 0x0008, 0x0000001D),  # PC_OPERATION_ENABLE
            },
            'simple_conv_int8_depthwise_3x3_c64_h8_w8_oc64_g64': {
                46: (0x1001, 0x4050, 0x0000036C),
                56: (0x1001, 0x40C0, 0x00000900),
                63: (0x2001, 0x5044, 0x00007816),
                68: (0x0081, 0x0008, 0x0000001D),
            },
        }
        for case in CASES:
            with self.subTest(case=case):
                raw = (case_dir(case) / 'regcmd.bin').read_bytes()
                expected = dict(common)
                expected.update(per_case[case])
                for index, (target, register, value) in expected.items():
                    word = qword(raw, index)
                    self.assertEqual(word >> 48, target, index)
                    self.assertEqual(word & 0xFFFF, register, index)
                    self.assertEqual((word >> 16) & 0xFFFFFFFF, value, index)

    def test_device_oracle_is_reproduced_exactly(self):
        # Donor effective arithmetic: packed_bias + sum(input_raw_signed *
        # (weight_raw+128)) == bias + sum(logical_input*logical_weight);
        # logical = round(acc/255) clipped, raw = (logical-0x80)&0xff.
        # This reproduces both device expected.bin streams byte-exactly.
        for case, shape in (
                ('simple_conv_int8_5x5_c8_h8_w8_oc32',
                 dict(in_c=8, in_h=8, in_w=8, out_c=32, kh=5, kw=5, depth=False)),
                ('simple_conv_int8_depthwise_3x3_c64_h8_w8_oc64_g64',
                 dict(in_c=64, in_h=8, in_w=8, out_c=64, kh=3, kw=3, depth=True))):
            with self.subTest(case=case):
                got = self._donor_raw(case, **shape)
                expected = (case_dir(case) / 'expected.bin').read_bytes()
                self.assertEqual(len(got), len(expected))
                mismatches = [i for i, (a, b) in enumerate(zip(got, expected)) if a != b]
                self.assertEqual(mismatches, [], f'{case}: {mismatches[:5]}')

    def _donor_raw(self, case, *, in_c, in_h, in_w, out_c, kh, kw, depth):
        directory = case_dir(case)
        inp = (directory / 'input.bin').read_bytes()
        wt = (directory / 'weight.bin').read_bytes()
        bp = (directory / 'bias.bin').read_bytes()
        rin = [[[0] * in_c for _ in range(in_h)] for _ in range(in_w)]
        n = 0
        for u in range((in_c + 15) // 16):
            for x in range(in_w):
                for y in range(in_h):
                    for c in range(16):
                        ic = c + u * 16
                        raw = inp[n]
                        n += 1
                        if ic < in_c:
                            rin[x][y][ic] = raw - 256 if raw >= 128 else raw
        if not depth:
            valid_ic = min(max(in_c, 16), 32)
            oc = ((out_c + 1) // 2) * 2
            weights = [[[[0] * in_c for _ in range(kh)] for _ in range(kw)]
                       for _ in range(out_c)]
            n = 0
            for oo in range((oc + 31) // 32):
                for x in range(kw):
                    for y in range(kh):
                        for oi in range(min(oc - oo * 32, 32)):
                            for ij in range(valid_ic):
                                raw = wt[n]
                                n += 1
                                oi2, ic2 = oo * 32 + oi, ij
                                if oi2 < out_c and ic2 < in_c:
                                    weights[oi2][x][y][ic2] = (raw + 128) & 0xFF
        else:
            weights = [[[0] * out_c for _ in range(kh)] for _ in range(kw)]
            n = 0
            for x in range(kw):
                for y in range(kh):
                    for ij in range(64):
                        raw = wt[n]
                        n += 1
                        if ij < out_c:
                            weights[x][y][ij] = (raw + 128) & 0xFF
        bias = [int.from_bytes(bp[i * 4:i * 4 + 4], 'little', signed=True)
                for i in range(out_c)]
        out_h, out_w = in_h - kh + 1, in_w - kw + 1
        logical = [[[0] * out_c for _ in range(out_w)] for _ in range(out_h)]
        for oc_idx in range(out_c):
            for oy in range(out_h):
                for ox in range(out_w):
                    acc = bias[oc_idx]
                    for ky in range(kh):
                        for kx in range(kw):
                            if depth:
                                acc += rin[ox + kx][oy + ky][oc_idx] *                                        weights[kx][ky][oc_idx]
                            else:
                                for ic in range(in_c):
                                    acc += rin[ox + kx][oy + ky][ic] *                                            weights[oc_idx][kx][ky][ic]
                    logical[oy][ox][oc_idx] = max(0, min(255, round(acc / 255.0)))
        raw = bytearray()
        for group in range((out_c + 15) // 16):
            for x in range(out_w):
                for y in range(out_h):
                    for c in range(16):
                        oc_idx = group * 16 + c
                        raw.append(((logical[y][x][oc_idx] - 128) & 0xFF)
                                   if oc_idx < out_c else 0)
        return bytes(raw)

    def test_qword_61_value32_relocation_writes_the_bias_address(self):
        from tools.merged.stage_ew_page_case import apply_patches
        for case in CASES:
            with self.subTest(case=case):
                job = json.loads((case_dir(case) / 'job.json').read_text())
                raw = (case_dir(case) / 'regcmd.bin').read_bytes()
                resolved = {'input': 0x1000, 'weight': 0x2000,
                            'out': 0x3000, 'bias': 0x4000}
                patched, record = apply_patches(raw, job, resolved)
                bias_records = [row for row in record if row['buffer'] == 'bias']
                self.assertEqual(len(bias_records), 1)
                self.assertEqual(bias_records[0]['regcmd_index'], 61)
                word = qword(patched, 61)
                self.assertEqual(word >> 48, 0x2001)
                self.assertEqual(word & 0xFFFF, 0x5020)
                self.assertEqual((word >> 16) & 0xFFFFFFFF, 0x4000)

    def test_gated_int8_bias_bank_and_qword_61(self):
        from tools.merged.stage_ew_page_case import int8_conv_bank_map
        for case in CASES:
            with self.subTest(case=case), tempfile.TemporaryDirectory(prefix='int8-bank-') as tmp:
                result = subprocess.run(
                    [sys.executable, str(ROOT / 'tools/merged/stage_ew_page_case.py'),
                     '--family', 'conv-simple', '--case', case,
                     '--out-dir', tmp, '--int8-bias'],
                    cwd=ROOT, capture_output=True, text=True, timeout=120)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                meta = json.loads((pathlib.Path(tmp) / f'{case}_meta.json').read_text())
                buffers = {row['name']: row for row in meta['buffers']}
                self.assertEqual(set(buffers), {'input', 'weight', 'bias', 'out'})
                self.assertEqual(meta['start_amount_qwords'], 70)
                self.assertEqual(meta['raw_bo_qwords'], 70)
                words = [int(x, 16) for x in
                         (pathlib.Path(tmp) / f'{case}_cmd_words.hex').read_text().split()]
                self.assertEqual(len(words), 140)
                word = words[122] | (words[123] << 32)
                bias_bank = int(buffers['bias']['bank'], 16)
                self.assertEqual(word >> 48, 0x2001)
                self.assertEqual(word & 0xFFFF, 0x5020)
                self.assertEqual((word >> 16) & 0xFFFFFFFF, bias_bank)
                self.assertTrue((pathlib.Path(tmp) / f'{case}_bias_words.hex').is_file())
                self.assertEqual(len(meta['patches_applied']), 4)
                bank = int8_conv_bank_map(
                    json.loads((case_dir(case) / 'job.json').read_text()), case_dir(case))
                self.assertGreaterEqual(bank['command'], 0x9000)
                ranges = [(int(row['bank'], 16),
                           int(row['bank'], 16) + int(row['bytes']))
                          for row in meta['buffers']]
                ranges.append((bank['command'], bank['command'] + 560))
                for i in range(len(ranges)):
                    for j in range(i + 1, len(ranges)):
                        s1, e1 = ranges[i]
                        s2, e2 = ranges[j]
                        self.assertFalse(s1 < e2 and s2 < e1)

    def test_conv_bank_map_has_no_bias_bank(self):
        from tools.merged.stage_ew_page_case import conv_bank_map
        bank = conv_bank_map(case_dir(CASES[0]))
        self.assertNotIn('bias', bank)
        for name in ('input', 'weight', 'out', 'command'):
            self.assertIn(name, bank)

    def test_decoder_rejects_the_70_word_family_and_has_no_bias_field(self):
        from tests.conv.runtime import conv_runtime_model as model
        self.assertNotIn((0x2001, 0x5020), model.FIELDS)
        for case in CASES:
            with self.subTest(case=case):
                words = model.unpack_words((case_dir(case) / 'regcmd.bin').read_bytes())
                with self.assertRaises(model.DecodeError) as caught:
                    model.decode(words)
                self.assertEqual(caught.exception.code, 3)
                self.assertIn('unsupported command length 70', caught.exception.message)


if __name__ == '__main__':
    unittest.main()
