#!/usr/bin/env python3
"""Keep FP32 output grouping independent from the convolution input pack."""
from __future__ import annotations

import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tests/conv/runtime'))
import conv_runtime_model as model  # noqa: E402

CASE = 'conv_simple_fp16_1x1_c32_h8_w8_oc32'
CAPTURE = ROOT / 'build/rk3588-example-captures/conv-simple/cases' / CASE
DECODER = ROOT / 'rtl/cmac/experimental/runtime/rk_conv_runtime_decode.sv'


class ConvRuntimeFp32PackContractTests(unittest.TestCase):
    def test_fp32_gate_checks_output_atom_width_not_input_pack(self) -> None:
        source = DECODER.read_text()
        self.assertIn(
            "else if (!d_fp16 && (d_kernels[1:0] != 2'b00))", source)
        self.assertNotIn(
            "!d_fp16 && (d_pack_c2 != 4'd4", source,
            'input C2 is independent of the four-lane FP32 output atom')

    def test_source_capture_is_a_host_only_c32_fp32_candidate(self) -> None:
        if not CAPTURE.is_dir():
            self.skipTest(f'workspace capture is unavailable: {CAPTURE}')
        job = json.loads((CAPTURE / 'job.json').read_text())
        manifest = json.loads((CAPTURE.parent.parent / 'manifest.json').read_text())
        row = next(item for item in manifest['cases'] if item['case'] == CASE)
        raw = (CAPTURE / 'regcmd.bin').read_bytes()
        patched = model.relocate(
            raw, {'input': 0x1000, 'weight': 0x2000, 'out': 0x3000},
            job['patches'])
        cfg = model.decode(model.unpack_words(patched))

        self.assertEqual(row['status'], 'READY')
        self.assertFalse((CAPTURE / 'device_out.bin').exists())
        self.assertEqual(row['oracle']['dtype'], 'float32')
        self.assertEqual(row['oracle']['tolerance'], {'atol': 0.1, 'rtol': 1e-05})
        self.assertEqual(len(raw), 52 * 8)
        self.assertEqual(job['tasks'][0]['regcmd_words'], 51)
        self.assertEqual(cfg['input_channels'], 32)
        self.assertEqual(cfg['pack_c2'], 8)
        self.assertEqual(cfg['output_channels'], 32)
        self.assertEqual(cfg['kernels'], 8)
        self.assertEqual(cfg['c1_blocks'], 4)
        self.assertFalse(cfg['output_fp16'])
        self.assertEqual(cfg['input_bytes'], 4096)
        self.assertEqual(cfg['weight_bytes'], 2048)
        self.assertEqual(cfg['output_bytes'], 8192)


if __name__ == '__main__':
    unittest.main()
