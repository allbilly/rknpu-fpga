"""Permanent structural gate: no dispatcher slot may be bound to a DEAD page lane.

Why this gate exists
  The per-family gates (`test_op_dispatch_*.py`) each prove that a *bench* wires
  a slot to the real page. The deliverable top (`fpga/ypcb_unified_top.sv`) is
  a DIFFERENT composition, and it had the same defect class twice, undetected:

    eng_done_bus[1] = page_done[PG_GEMM]    <- GEMM has no one-cycle done port
    eng_done_bus[4] = page_done[PG_BAND]    <- pooling band has no done port

  `PAGE_NO_DONE_LANES` includes `rk_cmac_gemm_axi` and
  `rk_ppu_pool_band_axi`, which do not export a separate `done` port. GEMM now
  exports real latched error/code status; the band still exports only `busy` +
  `irq`. The tie-off genvar block assigns `page_done[pg] = 1'b0` for those pages.
  Binding a slot's completion
  to a tied lane makes `eng_done[slot]` the **constant 0**, so the dispatcher
  can never observe completion and every job for that op ends in JOB_TIMEOUT
  (`RESULT_CODE = 0x08`) even though the engine ran to completion and wrote
  correct data.

  This is the same failure family as the four dead-stub bugs found in the
  benches: a status word that looks structurally plausible while nothing
  arrives. It is worse in the top, because the top is the deliverable.

What this gate asserts (structural, no simulation, seconds)
  1. Every `assign eng_done_bus[n] = page_<wire>[PG_<page>];` binding reads a
     lane that is actually DRIVEN, i.e. the page is NOT in
     `PAGE_NO_DONE_LANES` when the wire is `page_done`.
  2. Every page whose module exports only `busy`/`irq` is bound through
     `page_irq`, which is the real completion signal of that page
     (`rk_cmac_job_control.sv:54` `irq = result_valid`;
     `rk_ppu_pool_band_axi.sv:174` `irq = |pg_irq`).
  3. The tie-off list matches what the page modules actually export, so a page
     added with real `done`/`error` ports cannot stay silently tied.
  4. `eng_busy_bus` is likewise not bound to a tied lane.

Nothing here claims RTL behaviour beyond the wiring; numerical proof lives in
the per-family gates and the corpus sweep.
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TOP = ROOT / 'fpga/ypcb_unified_top.sv'

# page id -> the page module whose PORTS the top's wiring must match
PAGE_MODULE = {
    'PG_GEMM': 'rtl/cmac/rk_cmac_gemm_axi.sv',
    'PG_BAND': 'rtl/ppu/rk_ppu_pool_band_axi.sv',
    'PG_EW': 'rtl/rk_ew_axi.sv',
}


def top_source() -> str:
    return TOP.read_text()


def tied_pages(src: str, lane: str = 'DONE') -> set[str]:
    block = re.search(r'PAGE_NO_' + lane + r'_LANES\s*=\s*(.*?)\s*;', src, re.S).group(1)
    # Token-wise, NOT substring-wise: `PG_EWINT` is a prefix of
    # `PG_EWINT_APERTURE`, so a naive `in` test misclassifies it.
    return set(re.findall(r'PG_[A-Z0-9_]+', block))


def page_outputs(path: Path) -> set[str]:
    """Ports of the page module that are `output logic`."""
    text = path.read_text()
    mod = re.search(r'module\s+[\w-]+\s*(?:#\(.*?\)\s*)?\(.*?\);', text, re.S)
    ports = mod.group(0) if mod else text
    names = {'busy', 'irq', 'done', 'error', 'error_code'}
    return {n for n in names
            if re.search(r'output\s+logic\s*(?:\[[^\]]*\]\s*)?' + n + r'\b', ports)}


class UnifiedDispatchLaneTests(unittest.TestCase):
    def setUp(self):
        self.src = top_source()
        self.tied_done = tied_pages(self.src, 'DONE')
        self.tied_error = tied_pages(self.src, 'ERROR')

    def test_no_slot_completion_reads_a_tied_lane(self):
        """The defect itself: eng_done must never read a hard-tied page lane."""
        bad = []
        for m in re.finditer(
                r'assign eng_done_bus\[(\d)\]\s*=\s*page_(done|irq)\[(PG_[A-Z0-9_]+)\];',
                self.src):
            slot, wire, page = m.group(1), m.group(2), m.group(3)
            if wire == 'done' and page in self.tied_done:
                bad.append((slot, page))
        self.assertEqual(
            bad, [],
            f'{len(bad)} dispatcher slot(s) read a lane that PAGE_NO_DONE_LANES '
            f'hardsets to 1\'b0: {bad}. eng_done becomes the constant 0, so the '
            'dispatcher can never observe completion and every job for that op '
            'ends in JOB_TIMEOUT (RESULT_CODE=0x08) after the engine has already '
            'written correct data. Bind the page\'s real `irq` instead.')

    def test_every_slot_has_a_completion_binding(self):
        slots = set(re.findall(r'assign eng_done_bus\[(\d)\]', self.src))
        self.assertEqual(slots, {'0', '1', '2', '3', '4', '5'},
                         f'dispatcher slots bound: {sorted(slots)} -- all six '
                         'engine slots must have a completion source, or a job '
                         'routed there can only ever time out')

    def test_busy_lanes_are_driven_by_the_page(self):
        """A slot's busy lane must come from the page's real `busy` output.

        NOTE the distinction that caught my first version of this test: the
        tie-off genvar only zeros `page_done`/`page_error`/`page_error_code`
        (`PAGE_NO_DONE_LANES` / `PAGE_NO_ERROR_LANES`). `page_busy` is a different
        array and IS driven by every page instance through its `.busy(...)` connection, so a page
        being in the tie-off list says nothing about its busy lane. The check is
        therefore "is this lane connected to some page's .busy port", not "is
        the page in the list".
        """
        overridden = set(re.findall(
            r'assign page_busy\[(PG_[A-Z0-9_]+)\] =', self.src))
        bad, undriven = [], []
        for m in re.finditer(
                r'assign eng_busy_bus\[(\d)\]\s*=\s*page_busy\[(PG_[A-Z0-9_]+)\];',
                self.src):
            slot, page = m.group(1), m.group(2)
            if page in overridden:
                # An override is fine when it forwards a REAL page signal
                # (`assign page_busy[PG_EWINT] = ew_int_page_busy;`); it is a
                # defect when it substitutes a constant.
                ov = re.search(
                    r'assign page_busy\[' + page + r'\] = (.+?);', self.src).group(1)
                if re.fullmatch(r"\s*1'?b\d+\s*", ov):
                    bad.append((slot, page, ov.strip()))
            elif not re.search(
                    r'\.(?:busy|page_busy)\(page_busy\[' + page + r'\]\)', self.src):
                # Pages name this port differently (`busy` on the CMAC/EW/band
                # pages, `page_busy` on the conv and ew-int pages), so accept
                # either -- but it must be an OUTPUT-CARRYING connection to this
                # exact lane, not an absence.
                undriven.append((slot, page))
        # PG_EW is the one documented exception: the top ties it to 0 on purpose
        # (the EW job-active signal is routed to the aperture's ownership input
        # instead, and folding it into any_engine_busy would gate host transport
        # for the whole job -- uncharacterised). It is allowed ONLY if the page
        # really does export busy and the override is documented in the source.
        # PG_EW's AGGREGATE lane is still deliberately tied to 0 (documented at
        # the EW page instance: folding it into any_engine_busy would gate host
        # transport for every EW job, uncharacterised). But FINDING 4 showed that
        # tie silently disabled the dispatcher's busy-refusal on slots 2 and 5, so
        # those two slots must NOT read the tied lane -- they must read the page's
        # real `ew_page_busy`. This is asserted below; the tie itself stays allowed.
        allowed = {('2', 'PG_EW', "1'b0"), ('5', 'PG_EW', "1'b0")}
        unexpected = [b for b in bad if b not in allowed]
        self.assertEqual(
            unexpected, [],
            f'slots whose busy lane is a constant instead of the page signal: '
            f'{unexpected}. The dispatcher would believe the engine idle.')
        self.assertEqual(
            undriven, [],
            f'slots whose busy lane is not connected to any page .busy port: '
            f'{undriven}. An undriven busy was a real bug once (ROUND25).')
        for slot, page, _ in allowed:
            self.assertIn(
                f'assign page_busy[{page}] = 1\'b0;', self.src,
                f'slot {slot} relies on the documented {page} busy tie, but the '
                'tie is gone: re-audit the EW busy decision rather than leaving '
                'this test vacuous')

    def test_tie_off_list_matches_the_module_ports(self):
        """A page that DOES export done/error must not be in the tie-off list."""
        wrong = []
        for page, rel in PAGE_MODULE.items():
            outs = page_outputs(ROOT / rel)
            if 'done' in outs and page in self.tied_done:
                wrong.append((page, 'done', rel, sorted(outs)))
            if 'error' in outs and page in self.tied_error:
                wrong.append((page, 'error', rel, sorted(outs)))
        self.assertEqual(
            wrong, [],
            f'page status lanes tied to 0 even though the module exports them: {wrong}. '
            'A dispatcher slot bound through such a lane would read a constant.')

    def test_gemm_error_and_code_lanes_are_real(self):
        gemm = page_outputs(ROOT / PAGE_MODULE['PG_GEMM'])
        self.assertIn('error', gemm)
        self.assertIn('error_code', gemm)
        self.assertNotIn('PG_GEMM', self.tied_error)
        self.assertIn('.error(page_error[PG_GEMM])', self.src)
        self.assertIn('.error_code(page_error_code[PG_GEMM*8+:8])', self.src)
        self.assertIn('dispatch_seq_complete_q && page_error[PG_GEMM]', self.src)
        self.assertIn('dispatch_seq_failed && dispatch_seq_slot_q == 4\'d1', self.src)

    def test_irq_is_the_page_completion_signal(self):
        """For busy+irq-only pages the slot must use `irq`, and irq must exist."""
        for page, rel in PAGE_MODULE.items():
            outs = page_outputs(ROOT / rel)
            self.assertIn('irq', outs, f'{page}: module {rel} exports no irq, so '
                                        'it has no completion signal at all')
            self.assertNotIn('done', outs,
                             f'{page}: {rel} now exports `done`; the tie-off list '
                             'and the slot binding must be revisited (this test '
                             'fails so the change cannot be silent)')

    def test_ew_and_fdiv_slots_read_the_real_page_busy(self):
        """FINDING 4: slots 2 and 5 must read the page's busy, not the tied lane.

        `page_busy[PG_EW]` is `assign 1'b0`, so `eng_busy_bus[2]`/`[5]` were the
        constant 0 and `rk_op_dispatch.sv:289` could never refuse a second SUBMIT
        on the EW or FDIV slot. The page DOES export busy (rtl/rk_ew_axi.sv:34)
        and the top routes it to `ew_page_busy`.
        """
        for slot in ('2', '5'):
            self.assertIn(
                f'assign eng_busy_bus[{slot}]  = ew_page_busy;', self.src,
                f'FINDING 4 regressed: slot {slot} does not read the EW page\'s '
                'real busy output, so the dispatcher cannot refuse a second job '
                'while an EW/FDIV job is running')
        self.assertIn('.busy(ew_page_busy)', self.src,
                      'the rk_ew_axi instance no longer drives ew_page_busy')

    def test_sequencer_failure_path_is_consumed(self):
        """FINDING 3: a refused launch must not look like a stall."""
        self.assertIn(
            'wire seq_launch_failed = seq_error && (|seq_error_code);', self.src,
            'the sequencer error path is unread again: a launch whose registers '
            'the page refused is then indistinguishable from a launched-but-'
            'stalled job, and both surface as JOB_TIMEOUT 0x08')
        self.assertIn('seq_launch_failed', self.src[self.src.index(
            'wire any_engine_error'):self.src.index('wire any_engine_error') + 200],
            'seq_launch_failed is computed but not folded into the fault '
            'aggregate, so nothing observes it')

    def test_gemm_and_band_bind_through_irq_specifically(self):
        """Name the two pages whose dead lane was found, so a regression is
        unmistakable rather than merely a count."""
        self.assertIn('dispatch_seq_complete_q && page_irq[PG_GEMM]', self.src,
                      'GEMM slot 1 must bind its real page IRQ')
        self.assertIn('dispatch_seq_complete_q && pool_dispatch_irq', self.src,
                      'pool slot 4 must bind the selected page IRQ, not the band '
                      'aggregate or a sibling page result')

    def test_sequencer_status_is_visible_only_for_the_active_descriptor(self):
        self.assertIn('wire        dispatch_seq_failed = seq_done && seq_error;', self.src)
        self.assertIn('dispatch_seq_complete_q <= 1\'b0;', self.src)
        self.assertIn('dispatch_seq_complete_q <= 1\'b1;', self.src)
        for slot in range(6):
            self.assertIn(
                f'dispatch_seq_failed && dispatch_seq_slot_q == 4\'d{slot}',
                self.src,
                f'sequencer failure is not routed to selected slot {slot}')
        self.assertIn('seq_error_code : page_error_code', self.src)


if __name__ == '__main__':
    unittest.main()
