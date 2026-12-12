"""Permanent gate: the dispatcher drives the POOLING engine end-to-end, numerically.

Why this gate exists
  The other three gates prove the dispatcher drives EW/FP16, ew-int and conv.
  This proves it drives **pooling** (slot 4) — the fourth family, and the one
  whose page is a BAND of 19 consecutive 4 KiB windows rather than a single page.

  The chain:

    host writes ONE descriptor to RKOP (OP = 1, pool)
      -> rk_op_dispatch            routes to slot 4
      -> rk_op_dispatch_sequencer  writes the band page's 4 launch registers at
                                   ABSOLUTE addresses (page_base + offset);
                                   the band NORMALISES the child to page-relative
                                   offsets itself, so no [11:0] slice is needed
      -> rk_ppu_pool_band_axi      selects the corpus page from the ADDRESS
                                   (page 0 = first READY case in sorted order)
      -> rk_ppu_pool_corpus_dma    fetches the command stream from the SHARED
                                   window and runs the captured pooling leaf

What this gate asserts
  * RKOP identity; operands + command BO staged at the PROVEN runner's addresses
    (`CMD 0x0`, `IN 0x1000`, `OUT 0x2000`); the four descriptor fields accepted;
    SUBMIT accepted;
  * `RESULT_CODE = 0x00` and `RESULT_TAG` echo;
  * `RESULT_ENGINE = 4` (the hardware chose the pooling slot);
  * **the engine actually RAN**: a non-zero memory-transaction count, and the
    value lanes are correct against the fixture's own comparison rules --
    the declared FP16 value lanes within the fixture's `atol`, and the tail
    (`out_init` region) byte-exact.

TWO REAL BUGS this gate exists to prevent, both found by construction:

  1. **A fabricated completion signal.** `eng_done[4]` was originally synthesised
     from a start pulse plus `!busy`, so the dispatcher reported `RESULT_CODE=0`
     and "done" while the pooling engine had **never run** (`mem_reqs = 0`). That
     is the silent-wrongness failure mode: the status word looked perfect and the
     output was all zeros. The bench now uses the band's REAL completion,
     `irq = |pg_irq`, which a page raises when it publishes a result.
  2. **A circular `memory_ready`.** The band's readiness was gated on its own
     `busy`, but the child's `can_submit` requires `memory_ready` and `busy` only
     rises after a successful start — so the page could never accept a submit.
     The unified top gates it on the HOST bridge and the other engines' busy, and
     NEVER on the band itself (`fpga/ypcb_unified_top.sv:715-716`). The bench
     matches the top exactly.

The address map is taken from `tools/ppu/run_pool_corpus.py:47-49` and is verified
structurally below rather than trusted.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

RTL = json.loads((ROOT / 'fpga/unified/unified_sources.json').read_text())['sources']
TB = 'tests/tb_op_dispatch_pool.sv'
TOP = 'tb_op_dispatch_pool'
PASS_MARK = 'PASS_OP_DISPATCH_POOL'
FAMILY = 'pooling'
CASE = 'fp16_avg_global_k3x5_valid_c8_h3w5'
CQWORDS = 28
# The pooling band selects its corpus page FROM THE ADDRESS, so the bench must be
# told which READY-case page to launch. This case is index 0 in sorted READY order.
PAGE = 0


def f16(word: int) -> float:
    return struct.unpack('<e', struct.pack('<H', word))[0]


def parse_dump(path: Path) -> list[int]:
    values = []
    for line in path.read_text().split():
        if not line.strip():
            continue
        low = line.lower()
        values.append(0 if ('x' in low or 'z' in low) else int(line, 16))
    return values


class OpDispatchPoolTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix='od-pool-'))
        cls.stim = cls.tmp / 'stim'
        subprocess.run([sys.executable, str(ROOT / 'tools/merged/stage_ew_page_case.py'),
                        '--family', FAMILY, '--case', CASE,
                        '--out-dir', str(cls.stim)],
                       cwd=ROOT, check=True, capture_output=True, timeout=900)
        cls.out = cls.tmp / 'out'
        cls.fixture = ROOT / 'tests/ppu_pooling/fixtures' / CASE

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def _build_and_run(self, sim: str, build_dir: Path, *, amount: int | None = None,
                       ecase: int = 0, expected_engine_code: int = 0,
                       expected_tasks: int = 1) -> tuple[str, Path]:
        prefix = [str(ROOT / f) for f in RTL] + [str(ROOT / TB)]
        if sim == 'icarus':
            binp = build_dir / 'pool.vvp'
            c = subprocess.run([shutil.which('iverilog'), '-g2012', '-Itests',
                                '-Irtl/vendor/nvdla', '-DDESIGNWARE_NOEXIST',
                                '-o', str(binp), '-s', TOP] + prefix,
                               cwd=ROOT, capture_output=True, text=True, timeout=1800)
            self.assertEqual(c.returncode, 0, c.stderr[-2500:])
            runner = [shutil.which('vvp'), str(binp)]
        else:
            obj = build_dir / 'obj'
            c = subprocess.run([shutil.which('verilator'), '--binary', '--timing',
                                '--assert', '-Wno-fatal', '--timescale', '1ns/1ps',
                                '-j', '2', '--top-module', TOP, '--Mdir', str(obj),
                                '-o', 'sim', '-Itests', '-Irtl/vendor/nvdla',
                                '-DDESIGNWARE_NOEXIST'] + prefix,
                               cwd=ROOT, capture_output=True, text=True, timeout=3600)
            self.assertEqual(c.returncode, 0, c.stdout[-4000:])
            runner = [str(obj / 'sim')]
        stem = str(self.stim / CASE)
        args = [f'+STIM={stem}', f'+NAME={CASE}', f'+CQWORDS={CQWORDS}',
                f'+ECASE={ecase}', f'+EXPECTED_ENGINE_CODE={expected_engine_code}',
                f'+EXPECTED_TASKS={expected_tasks}', f'+PAGE={PAGE}',
                f'+OUT={self.out}-{sim}']
        if amount is not None:
            args.append(f'+AMOUNT={amount}')
        run = subprocess.run(runner + args,
                             cwd=ROOT, capture_output=True, text=True, timeout=3600)
        return run.stdout + run.stderr, Path(f'{self.out}-{sim}_out.hex')

    def _assert_result(self, out: str, dump: Path, label: str) -> None:
        self.assertIn(PASS_MARK, out, f'{label} did not pass:\n{out}')
        self.assertNotIn('FAIL_OP_DISPATCH_POOL', out, f'{label} failed:\n{out}')
        self.assertRegex(out, r'DISPATCH_POOL_SUMMARY checks=\d+ failures=0')
        self.assertRegex(out, r'RESULT_ENGINE = 4', f'{label}: wrong slot\n{out}')
        # The band selects its corpus page BY ADDRESS. If the bench ever launches at
        # the band base regardless of the case, every non-page-0 case silently runs
        # page 0's engine -- which is how pooling once looked like 19 engine
        # failures. Assert the reported page and base.
        self.assertRegex(out, rf'page={PAGE} base=0004',
                         f'{label}: the bench did not launch the requested page '
                         f'{PAGE}\n{out}')

        # ---- THE ENGINE MUST HAVE ACTUALLY RUN --------------------------------
        # This is the assertion that catches a fabricated completion signal:
        # without it a bench can report a perfect status word while nothing ran.
        m = re.search(r'mem_reqs=(\d+) writes=(\d+)', out)
        self.assertIsNotNone(m, f'{label}: no engine-activity line\n{out}')
        reqs, writes = int(m.group(1)), int(m.group(2))
        self.assertGreater(reqs, 100,
                           f'{label}: only {reqs} memory transactions -- the '
                           f'pooling engine did not run\n{out}')
        self.assertGreater(writes, 0,
                           f'{label}: {writes} output writes -- no results stored\n{out}')
        m2 = re.search(r'band_aw_writes=(\d+) bresp_errors=(\d+)', out)
        self.assertIsNotNone(m2, f'{label}: no launch-write line\n{out}')
        # FIVE writes since 2026-11-13: the sequencer acknowledges the previous
        # result (COMMAND=2 at 0x0c) before arming the next job (FINDING 7).
        # A count alone cannot distinguish "ack added" from "a write lost", so
        # assert the ORDER as well.
        self.assertEqual(int(m2.group(1)), 5,
                         f'{label}: {m2.group(1)} of 5 launch writes landed '
                         '(ack + addr + amount + tag + launch)')
        self.assertEqual(int(m2.group(2)), 0, f'{label}: launch got a bresp error')
        # Step 0's refusal is the DOCUMENTED benign acknowledge refusal (fresh
        # page: nothing to acknowledge). It must be visible and must not be
        # confused with a launch failure.
        m2b = re.search(r'ack_nony=(\d+)', out)
        self.assertIsNotNone(m2b, f'{label}: no ack-refusal count\n{out}')
        self.assertLessEqual(int(m2b.group(1)), 1,
                             f'{label}: {m2b.group(1)} refused acknowledges, expected '
                             'at most one (the fresh-page case)')
        seq = re.findall(r'SEQWR\[(\d)\] addr=(\w{8}) data=(\w{8})', out)
        self.assertEqual(len(seq), 5, f'{label}: expected 5 write receipts, '
                                      f'got {len(seq)}\n{out}')
        addr_of = {0: '0000000c', 1: '00000010', 2: '00000014', 3: '00000018',
                   4: '0000000c'}
        for idx, addr, data in seq:
            i = int(idx)
            base = int(addr, 16)
            rel = f'{base & 0xFFF:08x}'
            self.assertEqual(rel, addr_of[i],
                             f'{label}: write {i} hit 0x{rel}, expected register '
                             f'0x{addr_of[i]} -- the acknowledge pre-step must come '
                             f'first, then addr/amount/tag, then launch')
            if i == 0:
                self.assertEqual(data, '00000002',
                                 f'{label}: step 0 must be COMMAND=2 (acknowledge), '
                                 f'got data=0x{data}')
            if i == 4:
                self.assertEqual(data, '00000001',
                                 f'{label}: step 4 must be COMMAND=1 (submit), '
                                 f'got data=0x{data}')

        # ---- numeric correctness per the fixture's own comparison rules ------
        man = json.loads((self.fixture / 'manifest.json').read_text())
        tail = int(man['comparison']['tail_start'])
        lanes = int(man['comparison']['logical_value_lanes_fp16'])
        atol = 0.0625          # manifest: "using source atol=0.0625"
        expected = (self.fixture / 'expected.bin').read_bytes()
        init = (self.fixture / 'out_init.bin').read_bytes()
        got = parse_dump(dump)
        gb = b''.join(struct.pack('<I', w) for w in got)[:len(expected)]
        self.assertEqual(len(gb), len(expected),
                         f'{label}: dump shorter than the reference buffer')

        bad = []
        for i in range(0, lanes * 2, 2):
            e, g = f16(struct.unpack('<H', expected[i:i + 2])[0]), \
                   f16(struct.unpack('<H', gb[i:i + 2])[0])
            if abs(e - g) > atol:
                bad.append((i, e, g, abs(e - g)))
        self.assertEqual(bad, [],
                         f'{label}: {len(bad)}/{lanes} value lanes exceed atol '
                         f'{atol}; first: {bad[:3]}')
        # Bytes beyond the value region must match out_init exactly (they were
        # preloaded and must not be disturbed).
        self.assertEqual(gb[tail:], init[tail:],
                         f'{label}: the out_init tail was modified')
        sys.stderr.write(f'[{label}] pooling numerics: {lanes}/{lanes} lanes within '
                         f'atol {atol}, tail byte-exact, engine ran {reqs} '
                         f'memory transactions\n')

    @unittest.skipUnless(shutil.which('iverilog') and shutil.which('vvp'),
                         'Icarus toolchain not installed')
    def test_under_icarus(self):
        with tempfile.TemporaryDirectory(prefix='pli-') as d:
            out, dump = self._build_and_run('icarus', Path(d))
            self._assert_result(out, dump, 'Icarus')

    @unittest.skipUnless(shutil.which('verilator'), 'Verilator not installed')
    def test_under_verilator(self):
        with tempfile.TemporaryDirectory(prefix='plvl-') as d:
            out, dump = self._build_and_run('verilator', Path(d))
            self._assert_result(out, dump, 'Verilator')

    @unittest.skipUnless(shutil.which('verilator'), 'Verilator not installed')
    def test_selected_page_error_reaches_dispatch_result(self):
        """A malformed amount must not become a clean completion from band IRQ."""
        with tempfile.TemporaryDirectory(prefix='plerr-') as d:
            out, _ = self._build_and_run(
                'verilator', Path(d), amount=CQWORDS + 1, ecase=7,
                expected_engine_code=1, expected_tasks=0)
        self.assertIn(PASS_MARK, out, out[-3000:])
        self.assertIn('RESULT_CODE = 07 (expected 07)', out)
        self.assertIn('RESULT_TASKS = 0 expected=0', out)
        self.assertIn('ENGINE_ERROR_CODE = 01 expected=01', out)
        self.assertIn('writes=0', out)

    # ---- structural guards ------------------------------------------------

    def test_engine_completion_is_not_fabricated(self):
        src = (ROOT / TB).read_text()
        self.assertIn('assign eng_done[4]  = pool_dispatch_irq;', src,
                      'slot 4 must use the selected page result, not a sibling '
                      'page aggregate IRQ')
        self.assertIn('assign eng_error[4] = pool_dispatch_error;', src)
        self.assertNotIn('pool_done_q', src,
                         'the fabricated pool_done_q completion signal is back')

    def test_status_selector_is_independent_of_host_aw_traffic(self):
        band = (ROOT / 'rtl/ppu/rk_ppu_pool_band_axi.sv').read_text()
        src = (ROOT / TB).read_text()
        self.assertIn('input  logic        dispatch_start_valid', band)
        self.assertIn('input  logic [31:0] dispatch_page_index', band)
        self.assertIn('if (dispatch_start_valid)', band)
        self.assertIn('dispatch_page_q <= IDX_BITS\'(dispatch_page_index);', band)
        self.assertNotIn('pg_irq[aw_page_q]', band)
        self.assertNotIn('pg_result_error[aw_page_q]', band)
        self.assertIn('.dispatch_start_valid(eng_start_valid[4])', src)
        self.assertIn('.dispatch_page_index(disp_job_page_index)', src)
        self.assertIn('.job_page_index(disp_job_page_index)', src)
        self.assertIn('wire [31:0] page_base = POOL_BAND + (disp_job_page_index << 12);', src)
        self.assertIn("pg_write(32'h34, 32'(page_idx), ok);", src)
        self.assertIn('host AW traffic moved the AXI transaction selector to a sibling', src)
        self.assertIn('sibling host AW traffic cannot redirect RKOP completion/error/task status', src)

    def test_memory_ready_is_not_circular(self):
        src = (ROOT / TB).read_text()
        self.assertNotIn('.memory_ready(rst_n && !pool_busy)', src,
                         'the band memory_ready is gated on its OWN busy again, '
                         'which is circular: can_submit needs memory_ready and '
                         'busy only rises after a successful start')
        self.assertRegex(
            src, r'\.memory_ready\(rst_n && !h_bridge_busy\)',
            'the band memory_ready must match the unified top, which gates on the '
            'HOST bridge and the other engines and never on the band itself')

    def test_addresses_come_from_the_proven_runner(self):
        from tools.merged.stage_ew_page_case import BANK_POOL
        src = (ROOT / 'tools/ppu/run_pool_corpus.py').read_text()
        m_in = re.search(r'^IN_BASE\s*=\s*(0x[0-9A-Fa-f_]+)', src, re.M)
        m_out = re.search(r'^OUT_BASE\s*=\s*(0x[0-9A-Fa-f_]+)', src, re.M)
        self.assertIsNotNone(m_in, 'IN_BASE not found in the proven runner')
        self.assertIsNotNone(m_out, 'OUT_BASE not found in the proven runner')
        self.assertEqual(BANK_POOL['in'], int(m_in.group(1).replace('_', ''), 16),
                         'pooling IN base differs from the proven runner')
        self.assertEqual(BANK_POOL['out'], int(m_out.group(1).replace('_', ''), 16),
                         'pooling OUT base differs from the proven runner')


if __name__ == '__main__':
    unittest.main()
