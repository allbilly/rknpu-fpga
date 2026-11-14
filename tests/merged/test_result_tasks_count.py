"""Gate: FINDING 6 — the dispatcher's task count must come from the pages, not a
constant.

The defect
  `fpga/ypcb_unified_top.sv` drove `eng_completed_tasks_bus[slot]` with the literal
  `32'd1` for all six slots, while every result-bearing page computed a real value
  and exported no port. `RESULT_TASKS` therefore always read 1, including on an
  error path where the true count is 0.

The fix
  Four single pages gained a `completed_tasks` output driven by the value they
  already computed:
    * conv      `result_q[15:8]`                  (rk_conv_runtime_page_axi.sv)
    * GEMM      held `result_tasks`               (rk_cmac_gemm_axi.sv)
    * EW / FDIV `core_completed_tasks`             (rk_ew_axi.sv)
    * ew-int    `(st_q == FINISH_OK)`              (rk_ew_int_page_axi.sv)
  The pooling band exports `dispatch_completed_tasks` from the page-specific
  corpus result. The top binds all six slots to real page result signals.

The pooling band is special because the selected page's result is exposed via
`dispatch_completed_tasks`; the top must forward that signal rather than use the
band aggregate or invent a constant.
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TOP = ROOT / 'fpga/ypcb_unified_top.sv'

# page module -> the expression that already computed the count
EXPECTED_DRIVES = {
    'rtl/cmac/experimental/runtime/rk_conv_runtime_page_axi.sv':
        "{24'd0, result_q[15:8]}",
    'rtl/cmac/rk_cmac_gemm_axi.sv': 'result_tasks',
    'rtl/rk_ew_axi.sv': 'core_completed_tasks',
    'rtl/rk_ew_int_page_axi.sv': 'core_completed_tasks',
}


def code(path: Path) -> str:
    text = path.read_text()
    text = re.sub(r'//[^\n]*', '', text)
    return re.sub(r'/\*.*?\*/', '', text, flags=re.S)


class TaskCountTests(unittest.TestCase):
    def test_each_page_exports_the_port(self):
        for rel in EXPECTED_DRIVES:
            body = code(ROOT / rel)
            self.assertRegex(
                body, r'output\s+logic\s*\[31:0\]\s*completed_tasks',
                f'{rel} does not export a 32-bit `completed_tasks`; the top '
                'would have to invent a number again')

    def test_each_port_is_driven_by_a_real_signal(self):
        for rel, expr in EXPECTED_DRIVES.items():
            body = code(ROOT / rel)
            self.assertRegex(
                body, rf'assign\s+completed_tasks\s*=\s*{re.escape(expr)}\s*;',
                f'{rel}: completed_tasks must be driven from {expr}, the page result')
            self.assertNotRegex(
                body, r'assign\s+completed_tasks\s*= 32.d1;',
                f'{rel}: the port is driven by a CONSTANT, which is the very '
                'defect this fix removes')

    def test_gemm_count_is_held_by_job_control_until_dispatch_observes_irq(self):
        control = code(ROOT / 'rtl/cmac/rk_cmac_job_control.sv')
        gemm = code(ROOT / 'rtl/cmac/rk_cmac_gemm_axi.sv')
        self.assertRegex(control,
                         r'output\s+logic\s*\[31:0\]\s*result_tasks')
        self.assertRegex(control,
                         r'result_tasks\s*<=\s*core_completed_tasks\s*;')
        self.assertRegex(gemm,
                         r'\.irq\s*,\s*\.result_tasks\s*,')
        self.assertRegex(gemm,
                         r'assign\s+completed_tasks\s*=\s*result_tasks\s*;')
        self.assertIn('output logic result_error', control)
        self.assertIn('output logic [7:0] result_code', control)
        self.assertIn('assign error = rst_n && result_error;', gemm)
        self.assertIn("assign error_code = rst_n ? result_code : 8'd0;", gemm)

    def test_top_forwards_gemm_error_status_instead_of_tying_it_off(self):
        body = code(TOP)
        self.assertIn('.error(page_error[PG_GEMM])', body)
        self.assertIn('.error_code(page_error_code[PG_GEMM*8+:8])', body)
        self.assertIn('dispatch_seq_complete_q && page_error[PG_GEMM]', body)
        self.assertIn('seq_error_code : page_error_code[PG_GEMM*8 +: 8]', body)
        no_errors = re.search(r'PAGE_NO_ERROR_LANES\s*=\s*(.*?)\s*;', body, re.S).group(1)
        self.assertNotIn('PG_GEMM', no_errors)

    def test_the_top_reads_the_pages(self):
        body = code(TOP)
        for slot, net in ((0, 'conv_completed_tasks'), (1, 'gemm_completed_tasks'),
                          (2, 'ew_completed_tasks'), (3, 'ew_int_completed_tasks'),
                          (5, 'ew_completed_tasks')):
            self.assertRegex(
                body, rf'assign eng_completed_tasks_bus\[{slot}\*32 \+: 32\]\s*=\s*'
                rf'\(dispatch_seq_failed && dispatch_seq_slot_q == 4\'d{slot}\)\s*\?\s*'
                rf'32\'d0\s*:\s*{net};',
                f'slot {slot} still does not read {net}; RESULT_TASKS would be '
                'a constant again')

    def test_no_dispatcher_slot_uses_a_constant_task_count(self):
        body = code(TOP)
        consts = re.findall(r'assign eng_completed_tasks_bus\[(\d)\*32 \+: 32\] = '
                            r'32.d1;', body)
        self.assertEqual(consts, [],
                         f'constant task-count bindings: {consts}; every engine '
                         'slot must report its real page result')

    def test_band_exports_and_top_forwards_selected_page_task_count(self):
        band = code(ROOT / 'rtl/ppu/rk_ppu_pool_band_axi.sv')
        header = band[:band.index(');')]
        self.assertRegex(header,
                         r'output\s+logic\s*\[31:0\]\s*dispatch_completed_tasks')
        self.assertRegex(
            band,
            r'assign\s+dispatch_completed_tasks\s*=\s*dispatch_page_valid_q\s*\?\s*'
            r'pg_result_tasks\[[^;]+;',
            'the band task count must come from its selected corpus page')
        self.assertIn(
            'assign eng_completed_tasks_bus[4*32 +: 32] =\n'
            '        (dispatch_seq_failed && dispatch_seq_slot_q == 4\'d4) ?\n'
            '        32\'d0 : pool_dispatch_completed_tasks;',
            code(TOP), 'unified dispatcher slot 4 must consume the real band task count')
        self.assertIn('output logic        busy', header)
        self.assertIn('output logic        irq', header)


if __name__ == '__main__':
    unittest.main()
