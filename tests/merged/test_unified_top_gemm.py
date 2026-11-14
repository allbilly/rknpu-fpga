"""Contract tests for the unified-top GEMM surface plus canary comparator."""
from __future__ import annotations

import struct
import tempfile
import unittest
import json
from pathlib import Path

from tools.merged.run_unified_top_gemm import (
    CANARY,
    compare_surface_and_canary,
)

ROOT = Path(__file__).resolve().parents[2]
CASE = ROOT / 'tests/conv/fixtures/gemm_m2_n2_k1'
FIXTURE = json.loads((CASE / 'manifest.json').read_text())
CAPTURE_MANIFEST = json.loads((ROOT / 'build/rk3588-example-captures/conv-gemm-vendor/manifest.json').read_text())
CAPTURE_CASE = next(row for row in CAPTURE_MANIFEST['cases']
                    if row['case'] == 'gemm_m2_n2_k1')
OUTPUT_BYTES = int(FIXTURE['output']['bytes'])
SURFACE_BYTES = int(FIXTURE['layout']['output_bytes'])


class UnifiedTopGemmComparatorTests(unittest.TestCase):
    def test_gemm_dispatch_exports_the_latched_result_count(self):
        control = (ROOT / 'rtl/cmac/rk_cmac_job_control.sv').read_text()
        page = (ROOT / 'rtl/cmac/rk_cmac_gemm_axi.sv').read_text()
        top = (ROOT / 'fpga/ypcb_unified_top.sv').read_text()
        self.assertIn('output logic [31:0] result_tasks', control)
        self.assertIn('output logic result_error', control)
        self.assertIn('output logic [7:0] result_code', control)
        self.assertIn('result_tasks <= core_completed_tasks', control)
        self.assertIn('.irq, .result_tasks,', page)
        self.assertIn('assign completed_tasks = result_tasks;', page)
        self.assertIn('assign error = rst_n && result_error;', page)
        self.assertIn("assign error_code = rst_n ? result_code : 8'd0;", page)
        self.assertIn('.error(page_error[PG_GEMM])', top)
        self.assertIn('.error_code(page_error_code[PG_GEMM*8+:8])', top)
        self.assertIn('dispatch_seq_failed && dispatch_seq_slot_q == 4\'d1', top)
        self.assertIn('32\'d0 : gemm_completed_tasks;', top)
        self.assertIn('dispatch_seq_complete_q && page_error[PG_GEMM]', top)
        # The previous live pulse was sampled only after the result-valid IRQ.
        self.assertNotIn('assign completed_tasks = core_completed_tasks;', page)

    def test_capture_manifest_separates_bo_extent_from_surface_extent(self):
        self.assertEqual(CAPTURE_CASE['sizes']['output_buffer_bytes'], OUTPUT_BYTES)
        self.assertEqual(CAPTURE_CASE['gemm_layout']['output_bytes'], SURFACE_BYTES)
        runner = (ROOT / 'tools/merged/run_unified_top_gemm.py').read_text()
        self.assertIn("capture_case['sizes']['output_buffer_bytes']", runner)
        self.assertNotIn("capture_case['gemm_layout']['output_buffer_bytes']", runner)

    def test_host_timeout_covers_measured_unified_top_mailbox_runtime(self):
        runner = (ROOT / 'tools/merged/run_unified_top_gemm.py').read_text()
        self.assertIn("default=14400", runner)
        self.assertIn("2729 s on this Icarus host", runner)

    @classmethod
    def setUpClass(cls) -> None:
        cls.reference = (CASE / 'device_out.bin').read_bytes()
        if len(cls.reference) != OUTPUT_BYTES:
            raise AssertionError(f'expected complete {OUTPUT_BYTES}-byte device BO')
        if int(FIXTURE['comparison']['compared_bytes']) != SURFACE_BYTES:
            raise AssertionError('fixture surface extent differs from its pinned comparison span')

    def dump(self, words: list[int], path: Path) -> None:
        path.write_text(''.join(f'{word:08x}\n' for word in words))

    def baseline_words(self) -> list[int]:
        words = list(struct.unpack('<1024I', self.reference))
        for index in range(SURFACE_BYTES // 4, OUTPUT_BYTES // 4):
            words[index] = CANARY
        return words

    def compare(self, words: list[int]) -> tuple[bool, str, dict]:
        with tempfile.TemporaryDirectory(prefix='unified-gemm-compare-') as tmp:
            path = Path(tmp) / 'dump.hex'
            self.dump(words, path)
            return compare_surface_and_canary(
                path, ref=self.reference, surface_bytes=SURFACE_BYTES,
                output_bytes=OUTPUT_BYTES, tolerance=0.0)

    def test_complete_bo_surface_and_canary_pass(self):
        ok, message, record = self.compare(self.baseline_words())
        self.assertTrue(ok, message)
        self.assertEqual(record['device_surface_bytes'], SURFACE_BYTES)
        self.assertEqual(record['tail_bytes'], OUTPUT_BYTES - SURFACE_BYTES)
        self.assertEqual(record['tail_canary_failures'], 0)

    def test_gemm_body_amount_is_distinct_from_complete_raw_bo_qwords(self):
        stager = (ROOT / 'tools/merged/stage_ew_page_case.py').read_text()
        runner = (ROOT / 'tools/merged/run_unified_top_gemm.py').read_text()
        bench = (ROOT / 'tests/tb_ypcb_unified_gemm.sv').read_text()
        self.assertIn("'raw_bo_qwords': raw_bo_qwords", stager)
        self.assertIn('amount_qwords = 45', stager)
        self.assertIn("raw_bo_qwords = int(meta['raw_bo_qwords'])", runner)
        self.assertIn("start_amount_qwords = int(meta['start_amount_qwords'])", runner)
        self.assertIn("32'(start_amount_qwords)", bench)

    def test_device_surface_mismatch_fails(self):
        words = self.baseline_words()
        words[0] ^= 1
        ok, message, record = self.compare(words)
        self.assertFalse(ok, message)
        self.assertEqual(record['device_surface_failures'], 1)

    def test_exact_surface_rejects_signed_zero_representation_mismatch(self):
        words = self.baseline_words()
        zero_word = next(
            index for index, value in enumerate(words[:SURFACE_BYTES // 4])
            if value == 0)
        words[zero_word] = 0x80000000  # -0.0 is numerically equal, not bit-exact.
        ok, message, record = self.compare(words)
        self.assertFalse(ok, message)
        self.assertEqual(record['device_surface_failures'], 1)
        self.assertEqual(record['device_surface_compare_mode'], 'bit-exact')

    def test_untouched_tail_mismatch_fails(self):
        words = self.baseline_words()
        words[-1] ^= 1
        ok, message, record = self.compare(words)
        self.assertFalse(ok, message)
        self.assertEqual(record['tail_canary_failures'], 1)

    def test_unknown_byte_in_complete_dump_fails(self):
        words = self.baseline_words()
        with tempfile.TemporaryDirectory(prefix='unified-gemm-unknown-') as tmp:
            path = Path(tmp) / 'dump.hex'
            self.dump(words, path)
            lines = path.read_text().splitlines()
            lines[-1] = 'xxxxxxxx'
            path.write_text('\n'.join(lines) + '\n')
            ok, message, record = compare_surface_and_canary(
                path, ref=self.reference, surface_bytes=SURFACE_BYTES,
                output_bytes=OUTPUT_BYTES, tolerance=0.0)
        self.assertFalse(ok, message)
        self.assertEqual(record['tail_canary_failures'], 4)

    def test_unknown_byte_in_exact_device_surface_fails(self):
        words = self.baseline_words()
        with tempfile.TemporaryDirectory(prefix='unified-gemm-surface-unknown-') as tmp:
            path = Path(tmp) / 'dump.hex'
            self.dump(words, path)
            lines = path.read_text().splitlines()
            lines[0] = 'xxxxxxxx'
            path.write_text('\n'.join(lines) + '\n')
            ok, message, record = compare_surface_and_canary(
                path, ref=self.reference, surface_bytes=SURFACE_BYTES,
                output_bytes=OUTPUT_BYTES, tolerance=0.0)
        self.assertFalse(ok, message)
        self.assertEqual(record['device_surface_failures'], 1)


if __name__ == '__main__':
    unittest.main()
