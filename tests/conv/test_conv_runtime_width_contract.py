#!/usr/bin/env python3
"""Keep runtime-conv front, stage and arithmetic lane widths in lockstep."""
from __future__ import annotations

from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[2]


class ConvRuntimeWidthContractTests(unittest.TestCase):
    def test_core_propagates_atomic_geometry_to_front_and_datapath(self) -> None:
        source = (ROOT / 'rtl/cmac/experimental/runtime/'
                  'rk_conv_runtime_core.sv').read_text()
        self.assertIn(
            'rk_conv_runtime_front #(.ATOMIC_C(ATOMIC_C), .ATOMIC_K(ATOMIC_K)) front (',
            source,
            'the front must use the same elaboration geometry as the staged and '
            'arithmetic buses; default C16 silently truncates C32 jobs')
        self.assertIn(
            'rk_runtime_frame_stage #(.ATOMIC_C(ATOMIC_C), .ATOMIC_K(ATOMIC_K)) stage (',
            source)
        self.assertIn(
            'rk_runtime_cacc_fp16_array #(.ATOMIC_C(ATOMIC_C), .ATOMIC_K(ATOMIC_K)',
            source)

    def test_unified_page_selects_c32_k16(self) -> None:
        source = (ROOT / 'rtl/cmac/experimental/runtime/'
                  'rk_conv_runtime_page_axi.sv').read_text()
        self.assertIn(
            'rk_conv_runtime_core #(.ATOMIC_C(32), .ATOMIC_K(16)) core (',
            source)


if __name__ == '__main__':
    unittest.main()
