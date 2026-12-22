"""The oracle facade must stay bound to its RTL mirrors and captured lanes."""
from __future__ import annotations

import glob
import json
from pathlib import Path
import struct
import unittest

from model import half, oracle, profile, sim

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / 'verification/qualification/manifest.json'
FDIV_LANES = ROOT / 'tests/fdiv_capture_vectors.json'


class OracleRegistryTests(unittest.TestCase):
    def test_registry_names_are_unique_and_resolvable(self):
        names = [entry['name'] for entry in oracle.describe()]
        self.assertEqual(len(names), len(set(names)))
        for name in names:
            self.assertEqual(oracle.resolve(name).name, name)
        with self.assertRaises(KeyError) as caught:
            oracle.resolve('fp16.invented')
        self.assertIn('available:', str(caught.exception))

    def test_every_declared_rtl_mirror_exists_and_is_claimed(self):
        manifest = json.loads(MANIFEST.read_text())
        patterns = [pattern for family in manifest['families']
                    for pattern in family['rtl']]
        owned = {Path(path).relative_to(ROOT)
                 for pattern in patterns
                 for path in glob.glob(str(ROOT / pattern), recursive=True)}
        for entry in oracle.describe():
            for path in entry['rtl']:
                self.assertTrue((ROOT / path).is_file(), path)
                self.assertIn(Path(path), owned, f'{path} is not in the qualification matrix')

    def test_fp16_registry_reproduces_every_captured_fdiv_lane(self):
        lanes = json.loads(FDIV_LANES.read_text())['lanes']
        self.assertTrue(lanes)
        for lane in lanes:
            self.assertEqual(oracle.evaluate('fp16.fdiv', lane['a'], lane['b']),
                             lane['y'], lane)


class EmulatorOracleTests(unittest.TestCase):
    A, B, DST = 0x10000, 0x11000, 0x12000
    PAIRS = (
        (0x3c00, 0x4000),  # 1 + 2
        (0xbc00, 0x4000),  # -1 + 2
        (0x0000, 0x8000),  # +0 + -0
        (0x7bff, 0x7bff),  # finite overflow -> infinity
        (0x0001, 0x0001),  # subnormal + subnormal
        (0x7c00, 0xfc00),  # infinity + -infinity -> canonical NaN
        (0x3c00, 0xbc00),  # exact cancellation
        (0x8001, 0x0001),  # negative subnormal + positive subnormal
    )

    def regions(self):
        a = struct.pack('<8H', *(pair[0] for pair in self.PAIRS))
        b = struct.pack('<8H', *(pair[1] for pair in self.PAIRS))
        return {self.A: a, self.B: b, self.DST: bytes(16)}

    def test_ew_emulation_matches_the_fp16_oracle(self):
        raw = profile.make_commands('ADD', 8, self.A, self.B, self.DST)
        result = oracle.evaluate('ew.emulate', raw, self.regions())
        self.assertIsNone(result['error'])
        self.assertEqual(result['completed'], 1)
        self.assertEqual(result['transactions'], 24)
        expected = struct.pack('<8H', *(half.alu(a, b, 'ADD') for a, b in self.PAIRS))
        self.assertEqual(result['regions'][self.DST], expected)

    def test_ew_fault_is_sticky_until_the_emulator_is_recreated(self):
        raw = profile.make_commands('ADD', 8, self.A, self.B, self.DST)
        words = bytearray(raw)
        for index in range(0, len(words), 8):
            word, = struct.unpack_from('<Q', words, index)
            if profile.decode(word)[:2] == (profile.DPU, 0x4070):
                struct.pack_into('<Q', words, index,
                                 profile.encode(profile.DPU, 0x4070, 0xdead))
                break
        else:
            self.fail('EW_CFG word not found')
        memory = sim.Memory()
        for base, data in self.regions().items():
            memory.map(base, bytearray(data))
        emulator = sim.RKEmulator(memory)
        with self.assertRaises(profile.ProfileError) as first:
            emulator.submit(bytes(words))
        self.assertEqual(first.exception.code, 2)
        # A later valid stream is refused with the same latched fault.
        with self.assertRaises(profile.ProfileError) as second:
            emulator.submit(raw)
        self.assertIs(second.exception, first.exception)

    def test_int_emulator_refuses_an_incomplete_stream(self):
        result = oracle.evaluate('int.emulate', b'', {})
        self.assertEqual(result['completed'], 0)
        self.assertIsNotNone(result['error'])
        self.assertEqual(result['error']['code'], 3)

    def test_masked_compare_ignores_unasserted_bytes(self):
        actual, expected = b'\x01\x02', b'\x01\x03'
        self.assertTrue(oracle.evaluate('ew.masked_compare', actual, expected,
                                        b'\xff\x00')['exact'])
        mismatched = oracle.evaluate('ew.masked_compare', actual, expected, b'\xff\xff')
        self.assertFalse(mismatched['exact'])
        self.assertEqual(mismatched['mismatches'][0]['byte'], 1)


class CapturedOracleTests(unittest.TestCase):
    PPU = ROOT / 'tests/ppu_pooling/fixtures'

    def test_fp16_ppu_registry_reproduces_frozen_fixtures(self):
        fixture = self.PPU / 'fp16_min_k2s1_valid_c8_h4w4'
        produced = oracle.evaluate('ppu.fp16_min_capture', (fixture / 'in.bin').read_bytes())
        self.assertEqual(produced, (fixture / 'expected.bin').read_bytes()[:144])

        fixture = self.PPU / 'fp16_max_k2s2_index_c8_h2w2'
        values, indices = oracle.evaluate('ppu.fp16_max_index_capture',
                                          (fixture / 'in.bin').read_bytes())
        expected = (fixture / 'expected.bin').read_bytes()
        self.assertEqual(values, expected[:16])
        self.assertEqual(indices, expected[32:48])

        fixture = self.PPU / 'fp16_max_k2s2_c3_tail_h2w2'
        produced = oracle.evaluate('ppu.fp16_max_c3_tail_capture',
                                   (fixture / 'in.bin').read_bytes())
        self.assertEqual(produced, (fixture / 'expected.bin').read_bytes()[:16])

    def test_cmac_product_reference_is_exact_and_canonicalizes_nan(self):
        self.assertEqual(oracle.evaluate('cmac.fp16_product', 0x3c00, 0x4000), 0x40000000)
        self.assertEqual(oracle.evaluate('cmac.fp16_product', 0xbc00, 0x4000), 0xc0000000)
        self.assertEqual(oracle.evaluate('cmac.fp16_product', 0x0000, 0x8000), 0x80000000)
        self.assertEqual(oracle.evaluate('cmac.fp16_product', 0x7c00, 0x0000), 0x7fc00000)

    def test_conv_simple_registry_reproduces_a_frozen_fixture(self):
        fixture = ROOT / 'tests/conv/fixtures/conv_simple_fp16_3x3_c4_h8_w8_oc16'
        produced = oracle.evaluate(
            'conv.simple_oracle', fixture.name,
            (fixture / 'input.bin').read_bytes(),
            (fixture / 'weight.bin').read_bytes(),
            (fixture / 'expected.bin').read_bytes())
        self.assertEqual(produced, (fixture / 'expected.bin').read_bytes())


if __name__ == '__main__':
    unittest.main()
