"""Static contract checks for the unified same-instance mixed-family replay."""
from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BENCH = (ROOT / 'tests/tb_ypcb_unified_top.sv').read_text()
RUNNER = (ROOT / 'tools/merged/run_unified_top_mixed.py').read_text()
POOL_RUNNER = (ROOT / 'tools/merged/run_unified_top_pool.py').read_text()


class UnifiedTopMixedContractTests(unittest.TestCase):
    def test_one_top_runs_the_raw_family_sequence_and_rearms_each_job(self):
        self.assertIn('ypcb_unified_top #(.LED_ACTIVE_LOW(1\'b0)) dut', BENCH)
        self.assertIn('after EW ADD ->', BENCH)
        self.assertIn('FDIV -> ew-int have already completed', BENCH)
        for call in (
            "mix_submit(32'd0, MIX_CONV_COMMAND, 32'd52",
            "mix_submit(32'd1, MIX_POOL_COMMAND, 32'd28",
            "mix_submit(32'd2, MIX_GEMM_COMMAND, 32'd45",
        ):
            self.assertIn(call, BENCH)
        self.assertIn("int(metas['gemm']['raw_bo_qwords']) == 50", RUNNER)
        self.assertIn("int(metas['gemm']['start_amount_qwords']) == 45", RUNNER)
        ack = BENCH.index('write_word(PAGE_RKOP + 32\'h0c, 32\'d2);',
                          BENCH.index('task automatic mix_submit'))
        descriptor_write = BENCH.index('write_word(PAGE_RKOP + 32\'h10, op);', ack)
        self.assertLess(ack, descriptor_write)

    def test_mixed_smoke_uses_page_zero_and_the_rkop_selector_is_wired(self):
        # The mixed simulation smoke still runs pool page 0; the hardware corpus
        # exercises all 19 READY pages through the same RKOP PAGE_INDEX selector.
        self.assertIn('fp16_avg_global_k3x5_valid_c8_h3w5', RUNNER)
        self.assertIn('pool_table.corpus_cases()[0] != POOL_CASE', RUNNER)
        top = (ROOT / 'fpga/ypcb_unified_top.sv').read_text()
        op = (ROOT / 'rtl/rk_op_dispatch.sv').read_text()
        self.assertIn("R_PAGE_INDEX = 32'h34", op)
        self.assertIn('output logic [31:0] job_page_index', op)
        self.assertIn('.job_page_index(disp_job_page_index)', top)
        self.assertIn('.dispatch_page_index(disp_job_page_index)', top)
        self.assertIn('disp_job_page_index << 12', top)
        self.assertNotIn('POOL_DISPATCH_PAGE_INDEX', top)
        self.assertIn('MIX_POOL_COMMAND = 32\'h0000_0000', BENCH)
        self.assertIn('MIX_POOL_INPUT  = 32\'h0000_1000', BENCH)
        self.assertIn('MIX_POOL_OUTPUT = 32\'h0000_2000', BENCH)
        self.assertIn('mixed fixed pool page 0', BENCH)
        self.assertIn('does not claim coverage of the other 18 band pages', RUNNER)
        self.assertNotIn('MIX_POOL_PAGE=', RUNNER)

    def test_pool_runner_wall_allowance_reflects_full_bo_mailbox_cost(self):
        self.assertIn('default=14400', POOL_RUNNER)
        self.assertIn('1800 s attempt timed out without a simulator fatal', POOL_RUNNER)

    def test_mixed_watchdog_covers_measured_multi_family_mailbox_runtime(self):
        self.assertIn('#400_000_000', BENCH)
        self.assertIn('mixed_progress, checks, $time', BENCH)
        self.assertIn("default=28800", RUNNER)
        self.assertIn('3,816.565 s', BENCH)

    def test_complete_outputs_and_gemm_canary_are_compared(self):
        for family in ('conv_output', 'pool_output', 'gemm_output'):
            self.assertIn(f"'{'conv' if family.startswith('conv') else 'pool' if family.startswith('pool') else 'gemm'}': out /", RUNNER)
        self.assertIn('dump_mix_output(mix_conv_output_file, MIX_CONV_OUTPUT, 4096)', BENCH)
        self.assertIn('dump_mix_output(mix_pool_output_file, MIX_POOL_OUTPUT, 4096)', BENCH)
        self.assertIn('dump_mix_output(mix_gemm_output_file, MIX_GEMM_OUTPUT, 4096)', BENCH)
        self.assertIn("corpus.compare('conv-simple', CONV_CASE, dumps['conv'])", RUNNER)
        self.assertIn("corpus.compare('pooling', POOL_CASE, dumps['pool'])", RUNNER)
        self.assertIn('compare_surface_and_canary(', RUNNER)
        self.assertIn("fill_mix_canary(MIX_GEMM_OUTPUT, 32'hA5C3_5A3C)", BENCH)
        self.assertIn('MIX_GEMM_REPEAT_OUTPUT', BENCH)
        self.assertIn("32'h6E11_0C12", BENCH)
        self.assertIn('PASS YPCB_UNIFIED_MIX_REPEAT op=2 slot=1', BENCH)
        self.assertIn("'gemm_repeat': out / 'gemm_repeat_output.hex'", RUNNER)
        self.assertIn("int(gemm_manifest['comparison']['compared_bytes']) == 256", RUNNER)
        self.assertIn("gemm_capture_case['sizes']['output_buffer_bytes']", RUNNER)
        self.assertNotIn("gemm_capture_case['gemm_layout']['output_buffer_bytes']", RUNNER)
        for address in ('MIX_CONV_INPUT  = 32\'h0000_1000',
                        'MIX_CONV_WEIGHT = 32\'h0000_2000',
                        'MIX_CONV_OUTPUT = 32\'h0000_3000',
                        'MIX_CONV_COMMAND = 32\'h0000_9000',
                        'MIX_GEMM_INPUT  = 32\'h0000_1000',
                        'MIX_GEMM_WEIGHT = 32\'h0000_2000',
                        'MIX_GEMM_OUTPUT = 32\'h0000_3000',
                        'MIX_GEMM_COMMAND = 32\'h0000_0000'):
            self.assertIn(address, BENCH)

    def test_runner_binds_unified_synthesis_sources_and_raw_staging(self):
        self.assertIn("image.load_spec(profile='unified')", RUNNER)
        self.assertIn("'-s', 'tb_ypcb_unified_top'", RUNNER)
        self.assertIn("'--family', family", RUNNER)
        self.assertIn('declared staging relocations', RUNNER)
        self.assertIn("'hardware_accessed': False", RUNNER)

    def test_descriptor_tag_and_page_fault_status_reach_rkop(self):
        top = (ROOT / 'fpga/ypcb_unified_top.sv').read_text()
        dispatch = (ROOT / 'rtl/rk_op_dispatch.sv').read_text()
        ew = (ROOT / 'rtl/rk_ew_axi.sv').read_text()
        pool = (ROOT / 'rtl/ppu/rk_ppu_pool_band_axi.sv').read_text()
        self.assertIn('output logic [31:0]              eng_start_tag', dispatch)
        self.assertIn('assign eng_start_tag = tag_q;', dispatch)
        self.assertIn('.eng_start_tag(eng_start_tag)', top)
        self.assertIn('.desc_tag(eng_start_tag)', top)
        self.assertIn('.error(ew_page_error), .error_code(ew_page_error_code)', top)
        self.assertIn('dispatch_seq_complete_q && page_error[PG_EW]', top)
        self.assertIn('dispatch_irq(pool_dispatch_irq)', top)
        self.assertIn('.dispatch_start_valid(eng_start_valid[4])', top)
        self.assertIn('if (dispatch_start_valid)', pool)
        self.assertIn('assign dispatch_irq = dispatch_page_valid_q ? pg_irq[dispatch_page_q] : 1\'b0;', pool)
        self.assertIn('assign dispatch_error = dispatch_page_valid_q ?', pool)
        self.assertIn('pg_result_error[dispatch_page_q]', pool)
        self.assertNotIn('pg_irq[aw_page_q]', pool)
        self.assertNotIn('pg_result_error[aw_page_q]', pool)
        self.assertIn('page_result_error = rst_n && result_valid && result_error',
                      (ROOT / 'rtl/ppu/rk_ppu_pool_corpus_axi.sv').read_text())
        self.assertIn('dispatch_seq_complete_q && page_error[PG_BAND]', top)
        self.assertIn('dispatch_seq_failed && dispatch_seq_slot_q == 4\'d4', top)
        self.assertIn('32\'d0 : pool_dispatch_completed_tasks;', top)


if __name__ == '__main__':
    unittest.main()
