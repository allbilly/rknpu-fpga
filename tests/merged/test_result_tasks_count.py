"""Gate: FINDING 6 — the dispatcher's task count must come from the pages, not a
constant.

The defect
  `fpga/ypcb_unified_top.sv` drove `eng_completed_tasks_bus[slot]` with the literal
  `32'd1` for all six slots, while every result-bearing page computed a real value
  and exported no port. `RESULT_TASKS` therefore always read 1, including on an
  error path where the true count is 0.

The fix
  Four pages gained a `completed_tasks` output driven by the value they already
  computed:
    * conv      `result_q[15:8]`                  (rk_conv_runtime_page_axi.sv)
    * GEMM      `core_done && !core_error`        (rk_cmac_gemm_axi.sv)
    * EW / FDIV `core_completed_tasks`             (rk_ew_axi.sv)
    * ew-int    `(st_q == FINISH_OK)`              (rk_ew_int_page_axi.sv)
  The top now binds five of six slots to those nets.

The documented exception
  The pooling BAND exports no result data whatsoever (busy+irq only,
  rtl/ppu/rk_ppu_pool_band_axi.sv:68-69), so slot 4 keeps a constant. That is
  recorded in the top inline and asserted here so a future reader cannot mistake
  it for an oversight — and so that if the band ever grows a count, this gate
  fails and forces the binding to be revisited.
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TOP = ROOT / 'fpga/ypcb_unified_top.sv'

# page module -> the expression that already computed the count
EXPECTED_DRIVES = {
    'rtl/cmac/experimental/runtime/rk_conv_runtime_page_axi.sv': 'result_q[15:8]',
    'rtl/cmac/rk_cmac_gemm_axi.sv': 'core_completed_tasks',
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
                body, r'assign\s+completed_tasks\s*=',
                f'{rel}: the new port is declared but never driven')
            self.assertIn(expr, body,
                          f'{rel}: the count is not derived from {expr}, which is '
                          'the value the page already computed')
            self.assertNotRegex(
                body, r'assign\s+completed_tasks\s*= 32.d1;',
                f'{rel}: the port is driven by a CONSTANT, which is the very '
                'defect this fix removes')

    def test_the_top_reads_the_pages(self):
        body = code(TOP)
        for slot, net in ((0, 'conv_completed_tasks'), (1, 'gemm_completed_tasks'),
                          (2, 'ew_completed_tasks'), (3, 'ew_int_completed_tasks'),
                          (5, 'ew_completed_tasks')):
            self.assertRegex(
                body, rf'assign eng_completed_tasks_bus\[{slot}\*32 \+: 32\] = {net};',
                f'slot {slot} still does not read {net}; RESULT_TASKS would be '
                'a constant again')

    def test_only_the_band_slot_may_stay_constant(self):
        body = code(TOP)
        consts = re.findall(r'assign eng_completed_tasks_bus\[(\d)\*32 \+: 32\] = '
                            r'32.d1;', body)
        self.assertEqual(consts, ['4'],
                         f'constant task-count bindings: {consts}. Only slot 4 '
                         '(the pooling band) may be constant, because the band '
                         'exports no result data. Any other constant means a page '
                         'count was dropped.')

    def test_the_band_really_has_nothing_to_report(self):
        """If the band ever gains a count, the exception above must be revisited."""
        band = code(ROOT / 'rtl/ppu/rk_ppu_pool_band_axi.sv')
        header = band[:band.index(');')]
        self.assertNotIn('completed_tasks', header,
                         'the pooling band now exports a task count: bind slot 4 to '
                         'it and delete the documented exception')
        self.assertIn('output logic        busy', header)
        self.assertIn('output logic        irq', header)


if __name__ == '__main__':
    unittest.main()
