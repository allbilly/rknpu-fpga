"""Byte-exact gates for the compact FPGA GEMM writer.

The reference is not a copy of the writer: it is the set of 49-QWORD streams
the pinned production backend emitted and the four streams the accepted image
already executed. Any drift in one field fails here, before hardware.
"""
from __future__ import annotations

import json
import re
import struct
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from ci.llama import compact_writer as cw  # noqa: E402
from ci.llama import stream_contract as sc  # noqa: E402


def capture_cases():
    for case in json.loads((ROOT / 'tests/backend_cmac_captures.json').read_text())['cases']:
        m = int(re.search(r'm=(\d+)', case['compiled_cmac']).group(1))
        n = int(re.search(r'n=(\d+)', case['compiled_cmac']).group(1))
        k = int(re.search(r'k=(\d+)', case['compiled_cmac']).group(1))
        words = [int(word, 16) for word in case['raw_words']]
        yield case['name'], m, n, k, words, 'fp16'


def fixture_cases():
    for name in ('gemm_m1_n16_k32', 'gemm_m2_n2_k1',
                 'gemm_m2_n16_k32', 'gemm_m4_n32_k64'):
        raw = (ROOT / 'tests/conv/fixtures' / name / 'regcmd.bin').read_bytes()
        words = list(struct.unpack('<50Q', raw))[:49]
        _, m, n, k = name.split('_')
        yield name, int(m[1:]), int(n[1:]), int(k[1:]), words, 'fp32'


class WriterMatchesProduction(unittest.TestCase):
    def test_key_table_is_the_rtl_index_order(self):
        profile = sc.Profile()
        for index, (target, register) in enumerate(cw.KEYS):
            self.assertEqual(profile.body[(target << 16) | register][0], index,
                             f'index {index}')

    def test_every_production_stream_is_reproduced_byte_for_byte(self):
        cases = list(capture_cases()) + list(fixture_cases())
        self.assertEqual(len(cases), 11)
        for name, m, n, k, words, output in cases:
            with self.subTest(case=name):
                addresses = {i: (words[i] >> 16) & 0xFFFF_FFFF for i in (18, 24, 31)}
                got = cw.encode(m, n, k, addresses[18], addresses[24],
                                addresses[31], output)
                self.assertEqual(got, words)
                self.assertTrue(sc.analyze(got, output)['ok'])
                self.assertEqual(cw.bytes_of(got), cw.bytes_of(words))

    def test_fp16_and_fp32_differ_only_in_the_three_output_registers(self):
        fp16 = cw.encode(2, 16, 32, 0x1000, 0x2000, 0x3000, 'fp16')
        fp32 = cw.encode(2, 16, 32, 0x1000, 0x2000, 0x3000, 'fp32')
        differing = {i for i, (a, b) in enumerate(zip(fp16, fp32)) if a != b}
        self.assertEqual(differing, {30, 38, 43})


class GeometryRejectsBeforeHardware(unittest.TestCase):
    def test_rejections(self):
        cases = {
            'k-below-n': (1, 64, 32),
            'wide-multi-row': (2, 32, 512),
            'zero-m': (0, 32, 32),
            'input-bytes': (2047, 32, 384),
            'channels-too-large': (1, 32, 4096 + 32),
        }
        for name, (m, n, k) in cases.items():
            with self.subTest(case=name):
                with self.assertRaises(cw.UnsupportedGeometry):
                    cw.geometry(m, n, k)

    def test_addresses_must_be_aligned_uint32(self):
        for bad in (-1, 1, 0x1_0000_0000):
            with self.assertRaises(ValueError):
                cw.encode(1, 16, 32, bad, 0x2000, 0x3000)

    def test_padding_is_explicit(self):
        self.assertEqual(cw.geometry(8, 1, 7), cw.Geometry(8, 32, 32))
        self.assertEqual(cw.geometry(2, 17, 65), cw.Geometry(2, 96, 32))


if __name__ == '__main__':
    unittest.main()
