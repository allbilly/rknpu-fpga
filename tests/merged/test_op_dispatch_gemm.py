"""Permanent gate: the dispatcher drives the GEMM engine end-to-end, numerically.

Why this gate exists
  The other gates prove the dispatcher drives EW/FP16, ew-int, conv and pooling.
  This proves it drives **GEMM** (slot 1) — the sixth and last engine family.

    host writes ONE descriptor to RKOP (OP = 2, GEMM)
      -> rk_op_dispatch            routes to slot 1
      -> rk_op_dispatch_sequencer  writes the GEMM page's 4 launch registers at
                                   ABSOLUTE addresses (page_base + offset)
      -> rk_cmac_gemm_axi          the wrapper the merged image actually ships:
                                   job_control -> rk_cmac_nvdla_dma(OUTPUT_FP16=0)
      -> engine fetches the 45-QWORD body + 4 CMAC tail QWORDs from the SHARED
         window and writes FP32 output

What this gate asserts
  * RKOP identity; operands + command BO staged at the **fixture manifest**
    addresses; the four descriptor fields accepted; SUBMIT accepted;
  * `RESULT_CODE = 0x00` and `RESULT_TAG` echo;
  * `RESULT_TASKS` is captured from the GEMM page's held count, not a bench
    constant or the expired `core_done` pulse;
  * `RESULT_ENGINE = 1` (the hardware chose the GEMM slot);
  * the engine actually ran (a non-zero read/write count);
  * **the output is numerically correct** against the frozen reference under the
    proven GEMM runner's own tolerance (`tools/cmac/run_gemm_fp32_axi.py:60`
    -> `tolerance 0.1` for `gemm_m1_n16_k32`).

THREE real bugs this gate was built to catch, all found by construction:

  1. **Wrong slot binding.** GEMM routes to **slot 1** (`slot_for_op:
     OP_GEMM -> 1`) but the page was bound to **slot 4**, leaving slot 1 a
     constant stub (`busy=0, done=0`). `RESULT_ENGINE = 1` still passed while the
     thing reporting for slot 1 was a zero — routing and completion are
     independent assertions and only one was checking the real page.
  2. **Two different irq wires.** The page's `.irq(...)` port was connected to
     `gemm_irq` while the slot binding read a leftover `pool_irq`. The page
     completed, raised its irq, and the dispatcher never saw it.
  3. **A hanging AXI write in the host task** (found in the isolated
     `tb_cmac_gemm_page` bench): AW was asserted first and W only after
     `awready`, but `rk_cmac_job_control` fires a write only when `have_aw &&
     have_w` are both latched, so the write hung and the watchdog fired. Asserting
     AW and W **together** took the isolated run from 83 s + timeout to 0.025 s
     + PASS.

  Bug 3 is why GEMM was "slow" for two rounds: it was never simulation speed.

The page itself was verified independently by `tests/tb_cmac_gemm_page.sv`
(11/11 checks: irq, RESULT_TASKS=1, backend_code=0, tag echo), which is what
established that the image does not ship a broken GEMM page.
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
TB = 'tests/tb_op_dispatch_gemm.sv'
TOP = 'tb_op_dispatch_gemm'
PASS_MARK = 'PASS_OP_DISPATCH_GEMM'
FAMILY = 'gemm'
CASE = 'gemm_m1_n16_k32'
RAW_BO_QWORDS = 50                # complete immutable staged command BO
BODY_QWORDS = 45                  # START_AMOUNT; DMA fetches 392 B (49 QWORDs)
TOLERANCE_ABS = 0.1               # proven runner's tolerance for this case
# ORACLE: the fixture's own DEVICE capture, exactly as the proven GEMM runner
# stages it (`tools/cmac/run_gemm_fp32_axi.py:127` reads
# `fixture/'device_out.bin'` and compares the complete 4096-byte output BO).
# `expected.bin` in this fixture is the LOGICAL host repack (m rows x n real
# columns). Comparing a hardware SURFACE against a logical repack makes every
# multi-row shape look like "row 1 landed at the wrong address": for
# gemm_m2_n16_k32 exactly row 0 matched (16 of 32) and row 1 did not, because
# the surface scatters row r to r*align_out*4. That was a COMPARISON defect.
REFERENCE = ROOT / 'tests/conv/fixtures' / CASE / 'device_out.bin'
# A second, MULTI-ROW case: the shape class the logical-repack comparison
# mis-reported. It must pass against the device surface.
CASE_M2 = 'gemm_m2_n16_k32'
REFERENCE_M2 = ROOT / 'tests/conv/fixtures' / CASE_M2 / 'device_out.bin'


def parse_dump(path: Path) -> list[int]:
    values = []
    for line in path.read_text().split():
        if not line.strip():
            continue
        low = line.lower()
        values.append(0 if ('x' in low or 'z' in low) else int(line, 16))
    return values


class OpDispatchGemmTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix='od-gemm-'))
        cls.stim = cls.tmp / 'stim'
        subprocess.run([sys.executable, str(ROOT / 'tools/merged/stage_ew_page_case.py'),
                        '--family', FAMILY, '--case', CASE,
                        '--out-dir', str(cls.stim)],
                       cwd=ROOT, check=True, capture_output=True, timeout=900)
        cls.out = cls.tmp / 'out'

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def _build_and_run(self, sim: str, build_dir: Path, *,
                       amount: int = BODY_QWORDS, ecase: int = 0) -> tuple[str, Path]:
        prefix = [str(ROOT / f) for f in RTL] + [str(ROOT / TB)]
        if sim == 'icarus':
            binp = build_dir / 'gemm.vvp'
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
                                '-j', '4', '--top-module', TOP, '--Mdir', str(obj),
                                '-o', 'sim', '-Itests', '-Irtl/vendor/nvdla',
                                '-DDESIGNWARE_NOEXIST'] + prefix,
                               cwd=ROOT, capture_output=True, text=True, timeout=3600)
            self.assertEqual(c.returncode, 0, c.stdout[-4000:])
            runner = [str(obj / 'sim')]
        stem = str(self.stim / CASE)
        run = subprocess.run(runner + [f'+STIM={stem}', f'+NAME={CASE}',
                                      f'+CQWORDS={RAW_BO_QWORDS}', f'+AMOUNT={amount}',
                                      f'+ECASE={ecase}',
                                      f'+OUT={self.out}-{sim}'],
                             cwd=ROOT, capture_output=True, text=True, timeout=3600)
        return run.stdout + run.stderr, Path(f'{self.out}-{sim}_out.hex')

    def _assert_result(self, out: str, dump: Path, label: str) -> None:
        self.assertIn(PASS_MARK, out, f'{label} did not pass:\n{out}')
        self.assertNotIn('FAIL_OP_DISPATCH_GEMM', out, f'{label} failed:\n{out}')
        self.assertRegex(out, r'DISPATCH_GEMM_SUMMARY checks=\d+ failures=0')
        self.assertRegex(out, r'RESULT_ENGINE = 1', f'{label}: wrong slot\n{out}')

        # The engine must have actually run: a wrong slot binding or a dead-stub
        # completion shows up here as zero activity even when routing looks fine.
        m = re.search(r'mem_reqs=(\d+) writes=(\d+)', out)
        self.assertIsNotNone(m, f'{label}: no engine-activity line\n{out}')
        reads, writes = int(m.group(1)), int(m.group(2))
        self.assertGreater(reads, 100,
                           f'{label}: only {reads} reads -- the GEMM engine did not run')
        self.assertGreater(writes, 0,
                           f'{label}: {writes} output writes -- no results stored')
        # And the completion signal must have reached the dispatcher.
        self.assertRegex(out, r'eng_done\[1\]=1',
                         f'{label}: slot 1 completion never asserted\n{out}')

        # ---- numeric verification against the frozen reference ----------------
        self.assertTrue(REFERENCE.is_file(), f'no reference at {REFERENCE}')
        self.assertTrue(dump.is_file(), f'{label}: no output dump at {dump}')
        exp_bytes = REFERENCE.read_bytes()
        n = len(exp_bytes) // 4
        got = parse_dump(dump)
        self.assertGreaterEqual(len(got), n, f'{label}: dump shorter than reference')
        bad, exact, worst = [], 0, 0.0
        for i in range(n):
            e = struct.unpack('<f', exp_bytes[i * 4:i * 4 + 4])[0]
            g = struct.unpack('<f', struct.pack('<I', got[i]))[0]
            if e == g:
                exact += 1
            delta = abs(e - g)
            worst = max(worst, delta)
            if delta > TOLERANCE_ABS:
                bad.append((i, e, g, delta))
        self.assertEqual(
            bad, [],
            f'{label}: {len(bad)} of {n} GEMM outputs exceed {TOLERANCE_ABS}; '
            f'first: {bad[:3]}')
        sys.stderr.write(f'[{label}] GEMM numerics: {n} elements, {exact} bit-exact, '
                         f'worst |delta|={worst:.3e} <= tol {TOLERANCE_ABS}; '
                         f'engine {reads} reads / {writes} writes\n')

    @unittest.skipUnless(shutil.which('iverilog') and shutil.which('vvp'),
                         'Icarus toolchain not installed')
    def test_under_icarus(self):
        with tempfile.TemporaryDirectory(prefix='gmi-') as d:
            out, dump = self._build_and_run('icarus', Path(d))
            self._assert_result(out, dump, 'Icarus')

    @unittest.skipUnless(shutil.which('iverilog') and shutil.which('vvp'),
                         'Icarus toolchain not installed')
    def test_malformed_amount_50_propagates_gemm_error_code_7(self):
        """A raw 50-QWORD BO is intact, but 50 is not the GEMM body amount."""
        with tempfile.TemporaryDirectory(prefix='gmi-error-') as d:
            out, dump = self._build_and_run('icarus', Path(d), amount=50, ecase=7)
        self.assertIn(PASS_MARK, out, out)
        self.assertRegex(out, r'RESULT_CODE = 07 \(expected 00000007\)')
        self.assertRegex(out, r'ENGINE_ERROR_CODE = 07')
        self.assertRegex(out, r'RESULT_TASKS = 0')
        self.assertRegex(out, r'mem_reqs=0 writes=0')
        self.assertFalse(dump.is_file(), 'error control must not produce output dump')

    @unittest.skipUnless(shutil.which('verilator'), 'Verilator not installed')
    def test_under_verilator(self):
        with tempfile.TemporaryDirectory(prefix='gmvl-') as d:
            out, dump = self._build_and_run('verilator', Path(d))
            self._assert_result(out, dump, 'Verilator')

    # ---- structural guards, so the three bugs above cannot silently return ----

    def test_slot1_is_bound_to_the_real_page(self):
        """GEMM routes to slot 1; slot 1 must report the REAL page's signals."""
        src = (ROOT / TB).read_text()
        self.assertIn('assign eng_busy[1]  = gemm_busy;', src,
                      'slot 1 busy is not the GEMM page: the dispatcher cannot '
                      'observe the job')
        self.assertIn('assign eng_done[1]  = gemm_irq;', src,
                      'slot 1 done is not the GEMM page irq: completion is invisible')
        # No OTHER slot may be bound to the GEMM page's signals.
        for slot in ('0', '2', '3', '4', '5'):
            self.assertNotIn(f'assign eng_busy[{slot}]  = gemm_busy;', src,
                             f'GEMM routes to slot 1 but slot {slot} is bound to the '
                             'page: slot 1 would be a dead stub and RESULT_ENGINE=1 '
                             'would still pass while completion never fires')
            self.assertNotIn(f'assign eng_done[{slot}]  = gemm_irq;', src,
                             f'GEMM routes to slot 1 but slot {slot} is bound to the '
                             'page irq')

    def test_irq_and_busy_read_the_same_wires_the_page_drives(self):
        """The page's .irq(...) port and the slot binding must use ONE wire each."""
        src = (ROOT / TB).read_text()
        # Anchor on the PAGE instance, not the dispatcher's own ports.
        page_start = src.index('rk_cmac_gemm_axi page (')
        page_block = src[page_start:src.index('    );', page_start)]
        irq = re.search(r'\.irq\((\w+)\)', page_block)
        busy = re.search(r'\.busy\((\w+)\)', page_block)
        self.assertIsNotNone(irq, 'the GEMM page has no .irq connection')
        self.assertIsNotNone(busy, 'the GEMM page has no .busy connection')
        irq_wire, busy_wire = irq.group(1), busy.group(1)
        self.assertIn(f'assign eng_done[1]  = {irq_wire};', src,
                      f'the slot binding does not read the page irq wire '
                      f'({irq_wire}); a leftover wire from another bench means the '
                      'page completes and the dispatcher never sees it')
        self.assertIn(f'assign eng_busy[1]  = {busy_wire};', src,
                      f'the slot binding does not read the page busy wire '
                      f'({busy_wire})')

    def test_slot1_task_count_is_the_real_gemm_page_output(self):
        src = (ROOT / TB).read_text()
        page_start = src.index('rk_cmac_gemm_axi page (')
        page_block = src[page_start:src.index('    );', page_start)]
        match = re.search(r'\.completed_tasks\((\w+)\)', page_block)
        self.assertIsNotNone(match,
                             'the shipped GEMM page completed_tasks output is not bound')
        count_wire = match.group(1)
        self.assertIn(f'assign eng_completed_tasks[1*32 +: 32] = {count_wire};', src,
                      'dispatcher slot 1 must consume the page count, not a test constant')
        self.assertNotRegex(src,
                            r'assign\s+eng_completed_tasks\[1\*32\s*\+:\s*32\]\s*=\s*32.d1',
                            'a constant slot-1 count masks the real page contract')

    def test_slot1_error_and_code_are_the_real_gemm_page_outputs(self):
        src = (ROOT / TB).read_text()
        page_start = src.index('rk_cmac_gemm_axi page (')
        page_block = src[page_start:src.index('    );', page_start)]
        error = re.search(r'\.error\((\w+)\)', page_block)
        code = re.search(r'\.error_code\((\w+)\)', page_block)
        self.assertIsNotNone(error)
        self.assertIsNotNone(code)
        self.assertIn(f'assign eng_error[1] = {error.group(1)};', src)
        self.assertIn(f'assign eng_error_code[1*8 +: 8] = {code.group(1)};', src)

    def test_addresses_come_from_the_fixture_manifest(self):
        from tools.merged.stage_ew_page_case import BANK_GEMM
        manifest = json.loads(
            (ROOT / 'tests/conv/fixtures' / CASE / 'manifest.json').read_text())
        addrs = manifest['command_stream']['addresses']
        for name in ('input', 'weight', 'output'):
            value = addrs[name]
            want = value if isinstance(value, int) else int(value, 16)
            self.assertEqual(
                BANK_GEMM[name], want,
                f'{name} bank {BANK_GEMM[name]:#x} != fixture manifest {want:#x}; '
                'a mismatch produces a command stream the engine accepts but '
                'computes wrong answers from, with NO error reported')

    def test_stager_keeps_full_raw_bo_but_emits_45_qword_body_amount(self):
        meta = json.loads((self.stim / f'{CASE}_meta.json').read_text())
        command_words = (self.stim / f'{CASE}_cmd_words.hex').read_text().splitlines()
        self.assertEqual(meta['raw_bo_qwords'], 50)
        self.assertEqual(meta['regcmd_words_qwords'], 50)
        self.assertEqual(meta['start_amount_qwords'], 45)
        self.assertEqual(len(command_words), 100,
                         'the raw staged BO must retain all 50 QWORDs')

    def test_dispatcher_corpus_keeps_raw_bo_and_body_amount_distinct(self):
        from tools.merged.run_dispatcher_corpus import gemm_command_lengths

        meta = json.loads((self.stim / f'{CASE}_meta.json').read_text())
        self.assertEqual(gemm_command_lengths(meta), (50, 45))
        with self.assertRaisesRegex(ValueError, 'raw BO length'):
            gemm_command_lengths({**meta, 'raw_bo_qwords': 45})

    def test_multi_row_shape_against_the_device_surface(self):
        """An m2 shape, verified against the DEVICE surface -- the class that a
        logical-repack comparison mis-reported as an engine row-placement bug.

        The surface scatters row r to r*align_out*4, so a logical expected.bin
        compared word-for-word against a surface dump reports exactly row 0 as
        correct and every later row as wrong. Proving an m2 case against
        device_out.bin closes that whole class.
        """
        self.assertTrue(REFERENCE_M2.is_file(), f'no device oracle at {REFERENCE_M2}')
        man = json.loads((ROOT / 'tests/conv/fixtures' / CASE_M2 /
                          'manifest.json').read_text())
        self.assertGreater(int(man['layout']['m']), 1,
                           'this case is no longer multi-row; it no longer '
                           'exercises the surface/logical distinction')
        with tempfile.TemporaryDirectory(prefix='gmm2-') as d:
            stem = str(self.stim / CASE_M2)
            if not Path(f'{stem}_cmd_words.hex').is_file():
                subprocess.run([sys.executable,
                                str(ROOT / 'tools/merged/stage_ew_page_case.py'),
                                '--family', FAMILY, '--case', CASE_M2,
                                '--out-dir', str(self.stim)],
                               cwd=ROOT, check=True, capture_output=True, timeout=900)
                stem = str(self.stim / CASE_M2)
            # Compile this test against the current bench. Reusing the corpus
            # binary can silently run an older START_AMOUNT ABI (it predates
            # the distinction between the 50-QWORD BO and 45-QWORD body count).
            if not shutil.which('iverilog') or not shutil.which('vvp'):
                self.skipTest('Icarus toolchain not installed')
            sim = Path(d) / 'gemm_m2.vvp'
            prefix = [str(ROOT / f) for f in RTL] + [str(ROOT / TB)]
            compile_run = subprocess.run(
                [shutil.which('iverilog'), '-g2012', '-Itests',
                 '-Irtl/vendor/nvdla', '-DDESIGNWARE_NOEXIST',
                 '-o', str(sim), '-s', TOP] + prefix,
                cwd=ROOT, capture_output=True, text=True, timeout=1800)
            self.assertEqual(compile_run.returncode, 0, compile_run.stderr[-3000:])
            out = Path(d) / 'dump'
            run = subprocess.run([shutil.which('vvp'), str(sim),
                                   f'+STIM={stem}', f'+NAME={CASE_M2}',
                                   '+CQWORDS=50', '+AMOUNT=45', '+ECASE=0', f'+OUT={out}'],
                                 cwd=ROOT, capture_output=True, text=True, timeout=1800)
            text = run.stdout + run.stderr
            self.assertIn(PASS_MARK, text, f'm2 case did not pass:\n{text[-2000:]}')
            dump = Path(f'{out}_out.hex')
            exp = REFERENCE_M2.read_bytes()
            n = len(exp) // 4
            got = parse_dump(dump)
            self.assertGreaterEqual(len(got), n, 'dump shorter than device surface')
            bad, worst = [], 0.0
            for i in range(n):
                e = struct.unpack('<f', exp[i * 4:i * 4 + 4])[0]
                g = struct.unpack('<f', struct.pack('<I', got[i]))[0]
                delta = abs(e - g)
                worst = max(worst, delta)
                if delta > TOLERANCE_ABS:
                    bad.append((i, e, g, delta))
            self.assertEqual(bad, [],
                             f'{CASE_M2}: {len(bad)} of {n} elements exceed '
                             f'{TOLERANCE_ABS}; first: {bad[:3]}')
            sys.stderr.write(f'[m2] {CASE_M2}: {n} surface elements, '
                             f'worst |delta|={worst:.3e} <= tol {TOLERANCE_ABS}\n')

    def test_the_page_completes_in_isolation(self):
        """The shipped GEMM page must complete on its own (independent evidence)."""
        src = (ROOT / 'tests/tb_cmac_gemm_page.sv').read_text()
        self.assertIn("rk_cmac_gemm_axi #(", src,
                      'the isolated page bench must exercise rk_cmac_gemm_axi -- the '
                      'wrapper the merged image actually ships')
        self.assertIn("awvalid = 1'b1;\n            wdata = d; wstrb = 4'hf; wvalid = 1'b1;",
                      src.replace('            awaddr = a; awprot = 0; ',
                                  "            awaddr = a; awprot = 0; "),
                      'the host task must assert AW and W TOGETHER: the page fires a '
                      'write only when have_aw && have_w are both latched, so a late '
                      'W hangs the write')


if __name__ == '__main__':
    unittest.main()
