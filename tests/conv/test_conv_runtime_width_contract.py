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

    def test_unified_page_selects_c32_k8(self) -> None:
        # The unified page keeps the C32 input-reduction width (the READY C32
        # corpus case needs IC=32) but right-sizes K to 8. K16 was measured to
        # miss K480 (post-synth 411,522 Slice LUTs vs 298,600 available,
        # UTLZ-1) because the cmac array cost scales with C*K: C32/K16 = 512
        # products. K8 keeps C32 while halving the products to 256 (the same
        # product count as the C16/K16 build that routed at 238,309 LUTs), and
        # it is numerically lossless: both output stages consume exactly
        # cacc_values[255:0] (8 CACC groups) and the CACC K-lanes are
        # independent, so lanes 8-15 were computed then discarded. K in {8,16}
        # is the geometry the frozen donor legalises
        # (rk_cmac_array_datapath.sv:39).
        source = (ROOT / 'rtl/cmac/experimental/runtime/'
                  'rk_conv_runtime_page_axi.sv').read_text()
        self.assertIn(
            'rk_conv_runtime_core #(.ATOMIC_C(32), .ATOMIC_K(8)) core (',
            source)


if __name__ == '__main__':
    unittest.main()
