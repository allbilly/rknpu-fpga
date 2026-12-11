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
