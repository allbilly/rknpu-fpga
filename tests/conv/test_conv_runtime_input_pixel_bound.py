#!/usr/bin/env python3
"""Pin the runtime-conv input-store limit to the captured 18x18 case."""
from __future__ import annotations

import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tests/conv/runtime'))
import conv_runtime_model as model  # noqa: E402

CASE = 'conv_simple_fp16_3x3_c16_h18_w18_oc16'
DECODE = ROOT / 'rtl/cmac/experimental/runtime/rk_conv_runtime_decode.sv'
FRONT = ROOT / 'rtl/cmac/experimental/runtime/rk_conv_runtime_front.sv'


def set_register(words: list[int], target: int, offset: int, value: int) -> None:
    matches = [i for i, word in enumerate(words)
               if (word >> 48) == target and (word & 0xffff) == offset]
    if len(matches) != 1:
        raise AssertionError(f'expected one {target:04x}:{offset:04x}, got {matches}')
    i = matches[0]
    words[i] = (words[i] & ~(0xffffffff << 16)) | (value << 16)


class ConvRuntimeInputPixelBoundTests(unittest.TestCase):
    def test_captured_324_pixel_case_decodes_and_matches_device_bo(self) -> None:
        loaded = model.load_case(CASE)
        config = loaded['config']
        self.assertEqual(config['input_height'] * config['input_width'], 324)
        self.assertEqual(model.MAX_INPUT_PIXELS, 324)
        self.assertEqual(config['input_bytes'], loaded['input_bytes'])
        self.assertEqual(config['weight_bytes'], loaded['weight_bytes'])
        self.assertEqual(config['output_bytes'], loaded['output_bytes'])
        self.assertEqual(loaded['expected'], loaded['device'])
        self.assertEqual(model.check_case(loaded), [])

        manifest = json.loads((loaded['fixture'] / 'manifest.json').read_text())
        self.assertEqual(manifest['status'], 'READY')
        self.assertIn('DEVICE-CAPTURED', manifest['description'])

    def test_consistent_325_pixel_geometry_is_still_refused(self) -> None:
        loaded = model.load_case(CASE)
        words = model.unpack_words(loaded['commands'])

        # Construct a valid 13x25, stride-1, 3x3 geometry (325 input pixels).
        # Update every field checked before the input-store bound so the test
        # reaches that guard rather than failing a redundant geometry check.
        set_register(words, model.T_CNA, 0x1020, (25 << 16) | 13)
        set_register(words, model.T_CNA, 0x1028, 23)
        set_register(words, model.T_CNA, 0x102c, 11 * 23)
        set_register(words, model.T_CNA, 0x1084, (25 << 16) | 13)
        set_register(words, model.T_CORE, 0x3014, (10 << 16) | 22)
        set_register(words, model.T_DPU, 0x4030, 22)
        set_register(words, model.T_DPU, 0x4034, 10)
        set_register(words, model.T_DPU, 0x405c, (10 << 16) | 22)

        with self.assertRaises(model.DecodeError) as caught:
            model.decode(words)
        self.assertEqual(caught.exception.code, 2)
        self.assertIn('input geometry exceeds the engine store',
                      caught.exception.message)

    def test_rtl_model_and_physical_store_depth_stay_in_lockstep(self) -> None:
        decoder = DECODE.read_text()
        front = FRONT.read_text()
        self.assertIn('MAX_INPUT_PIXELS = 324;', decoder)
        self.assertIn('MAX_INPUT_PIXELS = 324;', front)
        self.assertIn('d_pixels > 32\'(MAX_INPUT_PIXELS)', decoder)
        self.assertIn('input_store [0:MAX_INPUT_PIXELS*32-1]', front)
        self.assertIn('.ADDR_W(15), .DEPTH(MAX_INPUT_PIXELS*32)', front)
        self.assertLessEqual(324 * 32, 1 << 15,
                             'the current input-word address width cannot index '
                             'the admitted maximum store')


if __name__ == '__main__':
    unittest.main()
