"""Icarus run of the FINAL-GOAL unified-image scaffold bench.

Compiles `tests/tb_ypcb_unified_top.sv` with the simulation-only primitive stubs
and the `unified` profile's source list, then runs the mailbox->AXI scaffolding
checks for each downstream-error hole index (a SLVERR quarantines the reviewed
bridge by design, so one error transaction is exercised per session).

This is the sibling of `test_merged_scaffold_bench.py` (Image A). It exercises
the unified address map over the real mailbox transport and adds one narrow
RKOP-to-EW ADD smoke plus optional FDIV and ew-int descriptor/rearm smokes; it
does not replace the operation-family corpus.

What it proves is deliberately narrow: engine pages answer their identities,
RKOP accepts descriptor register access, the shared 64 KiB window and sparse
aperture REAL banks round-trip, page writes do not alias, and deliberate holes
(including 0x0002_1000..0x0002_2FFF after RKOP at 0x0002_0000) fail closed with
SLVERR instead of aliasing. The bench submits one tiny EW ADD job through RKOP,
then checks that an engine error and a subsequent page-write refusal are both
reported through RKOP.
With `FDIV_CMD_FILE`, it then ACKs/rearms and submits FDIV op 5 through slot 5
to the same EW page, checking eight exact 0.125 outputs. With the `EWINT_*`
fixture files it ACKs/rearms again and submits one masked INT16 ADD job through
slot 3. These bounded smokes are not a six-family corpus replay.

No Vivado, no synthesis, no hardware. Skipped when Icarus is unavailable.
"""
from __future__ import annotations

import os
import shutil
from concurrent.futures import ThreadPoolExecutor
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from tools.merged import vivado_merged_image as tool  # noqa: E402

BENCH = 'tests/tb_ypcb_unified_top.sv'
STUBS = 'tests/merged/merged_primitive_stubs.sv'
PASS_MARK = 'PASS YPCB_UNIFIED_SCAFFOLD'
SEQ_FAILURE_MARK = 'PASS YPCB_UNIFIED_SEQ_FAILURE result_code=07 engine_code=11 slot=2'
GUARD_LOG = ROOT / 'build/verif/host_guard/guard.log'

# Seven deliberate holes are exercised. The pooling-band identity probes are ON
# by default as of 2026-11-12: `page_offset()` in rtl/ppu/rk_ppu_pool_band_axi.sv
# made the band register-accessible, so the bench now reaches SIX pages (four
# control pages + band page 0 + band page 18) instead of four. The band-level
# proof for that fix, with a pre-fix negative control, is in `build/pool-band-fix/`.
# Simulating a pre-fix band tree is still possible with
# `+define+SKIP_BAND_IDENTITY`.
HOLE_COUNT = 7
EXPECTED_PAGES = 6


def run_vvp(argv, directory):
    # One 640-bit scan costs over 5,300 system clocks. A full run can
    # exceed 30 minutes even when every mailbox transaction succeeds.
    with (directory / 'vvp.log').open('w+') as log:
        with subprocess.Popen([*argv, '+SCAFFOLD_PROGRESS'], cwd=ROOT,
                              stdout=log, stderr=subprocess.STDOUT) as proc:
            completed = 0
            try:
                for _ in range(24):  # 12-hour hard bound per simulation
                    try:
                        proc.wait(timeout=1800)
                        break
                    except subprocess.TimeoutExpired:
                        output = (directory / 'vvp.log').read_text()
                        frames = output.count('UNIFIED completed frame=')
                        if frames == completed:
                            raise TimeoutError('No mailbox progress in 30 minutes:\n'
                                               + output[-1000:]) from None
                        completed = frames
                else:
                    raise TimeoutError(f'12-hour limit after {completed} frames')
            finally:
                if proc.poll() is None:
                    proc.kill()
            log.seek(0)
            return subprocess.CompletedProcess(argv, proc.returncode, log.read(), '')


def guard_killed_vvp() -> bool:
    """True when the thermal guard has recently killed a vvp/iverilog process."""
    if not GUARD_LOG.is_file():
        return False
    tail = GUARD_LOG.read_text(errors='ignore').splitlines()[-200:]
    return any('GUARD_KILL' in line and ('vvp' in line or 'iverilog' in line)
               for line in tail)


@unittest.skipUnless(shutil.which('iverilog') and shutil.which('vvp'),
                     'Icarus Verilog toolchain not installed')
class UnifiedScaffoldBenchTests(unittest.TestCase):
    def run_bench(self, hole: int, extra_args: tuple[str, ...] = ()) -> str:
        spec = tool.load_spec(profile='unified')
        sources = [str(ROOT / name) for name in spec['sources']]
        with tempfile.TemporaryDirectory(prefix='unified-bench-') as tmp:
            tmp = Path(tmp)
            binary = tmp / f'unified_{hole}.vvp'
            compile_argv = [shutil.which('iverilog'), '-g2012', '-Itests',
                            '-Irtl/vendor/nvdla', '-DDESIGNWARE_NOEXIST',
                            f'-Ptb_ypcb_unified_top.HOLE_INDEX={hole}',
                            '-o', str(binary), '-s', 'tb_ypcb_unified_top',
                            str(ROOT / STUBS)] + sources + [str(ROOT / BENCH)]
            compiled = subprocess.run(compile_argv, cwd=ROOT, capture_output=True,
                                      text=True, timeout=180)
            self.assertEqual(compiled.returncode, 0,
                             f'compile failed:\n{compiled.stdout}\n{compiled.stderr}')
            run_argv = [shutil.which('vvp'), str(binary), *extra_args]
            ran = run_vvp(run_argv, tmp)
            output = ran.stdout + ran.stderr
            # A heat-soaked host guard SIGKILLs CPU-active processes, which looks
            # exactly like a silent zero-output exit (rc=0, no stdout). Retry the
            # SAME binary a few times and report the guard kill honestly if every
            # attempt is cut short.
            attempts = 0
            while True:
                if output.count(PASS_MARK) or 'FATAL:' in output or 'ERROR :' in output:
                    break
                attempts += 1
                if attempts >= 3:
                    killed = guard_killed_vvp()
                    self.assertNotIn(
                        '', output,
                        f'unified bench produced no output for hole {hole} '
                        f'after {attempts} attempts (guard kill seen: {killed}); '
                        'treat as BLOCKED-BY-HOST-THERMAL, not a design failure')
                    self.assertTrue(killed,
                                    f'hole {hole}: no output but no guard kill recorded; '
                                    'investigate the bench')
                    raise unittest.SkipTest(
                        f'BLOCKED-BY-HOST-THERMAL: the host guard killed the unified '
                        f'bench (hole {hole}) on {attempts} attempts; rerun in a cool window')
                ran = run_vvp(run_argv, tmp)
                output = ran.stdout + ran.stderr
            self.assertEqual(ran.returncode, 0, output[-3000:])
            self.assertIn(PASS_MARK, output)
            self.assertIn(SEQ_FAILURE_MARK, output,
                          'the actual unified top did not report the sequencer '
                          'page-write refusal through RKOP')
            self.assertIn(f'hole={hole}', output)
            return output

    def test_each_slverr_hole_and_unified_page_reach(self):
        """Every hole index must pass, and each must reach all six probed pages."""
        workers = min(HOLE_COUNT, int(os.getenv('UNIFIED_HOLE_JOBS', '1')))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            runs = [pool.submit(self.run_bench, hole) for hole in range(HOLE_COUNT)]
            for hole, run in enumerate(runs):
                with self.subTest(hole=hole):
                    self.check_pages(run.result())

    def check_pages(self, output):
        # Four control pages and pooling band pages 0 and 18.
        self.assertIn(f'pages={EXPECTED_PAGES}', output)
        self.assertIn('checks=', output)

    def test_fdiv_and_ewint_descriptors_rearm_on_the_real_unified_top(self):
        """Dispatch EW FP16, FDIV and ew-int jobs through one real top."""
        with tempfile.TemporaryDirectory(prefix='unified-fdiv-stage-') as temp:
            stage_dir = Path(temp)
            staged = subprocess.run(
                [sys.executable,
                 str(ROOT / 'tools/merged/stage_ew_page_case.py'),
                 '--family', 'ew-fp16', '--case', 'fdiv_p1_n8',
                 '--out-dir', str(stage_dir)],
                cwd=ROOT, capture_output=True, text=True, timeout=600)
            self.assertEqual(staged.returncode, 0,
                             staged.stdout + staged.stderr)
            fdiv_cmd = stage_dir / 'fdiv_p1_n8_cmd_words.hex'
            self.assertTrue(fdiv_cmd.is_file())

            ewint_case = 'int16_add_c8_w1'
            staged = subprocess.run(
                [sys.executable,
                 str(ROOT / 'tools/merged/stage_ew_page_case.py'),
                 '--family', 'ew-int', '--case', ewint_case,
                 '--out-dir', str(stage_dir)],
                cwd=ROOT, capture_output=True, text=True, timeout=600)
            self.assertEqual(staged.returncode, 0,
                             staged.stdout + staged.stderr)

            # Stage the pinned source oracle and byte mask as 32-bit words for
            # the testbench comparator; no arithmetic or layout conversion is
            # performed. Only the first output cache line is read by this
            # bounded top-level smoke, while the dispatcher corpus separately
            # checks the full 4096-byte masked BO.
            capture = (ROOT / 'build/rk3588-example-captures/ew-int/cases' /
                       ewint_case)
            expected = (capture / 'expected.bin').read_bytes()
            mask = (capture / 'expected.mask.bin').read_bytes()
            self.assertEqual(len(expected), 4096)
            self.assertEqual(len(mask), 4096)

            def write_words(data: bytes, path: Path) -> None:
                if len(data) % 4:
                    raise ValueError(f'{path.name}: input is not whole 32-bit words')
                path.write_text(''.join(
                    f'{int.from_bytes(data[i:i + 4], "little"):08x}\n'
                    for i in range(0, len(data), 4)))

            expected_file = stage_dir / 'ewint_expected_words.hex'
            mask_file = stage_dir / 'ewint_mask_words.hex'
            write_words(expected[:64], expected_file)
            write_words(mask[:64], mask_file)

            output = self.run_bench(0, (
                f'+FDIV_CMD_FILE={fdiv_cmd}',
                f'+EWINT_CMD_FILE={stage_dir / (ewint_case + "_cmd_words.hex")}',
                f'+EWINT_A_FILE={stage_dir / (ewint_case + "_a_words.hex")}',
                f'+EWINT_B_FILE={stage_dir / (ewint_case + "_b_words.hex")}',
                f'+EWINT_EXPECTED_FILE={expected_file}',
                f'+EWINT_MASK_FILE={mask_file}',
            ))
            self.assertIn('PASS YPCB_UNIFIED_FDIV_REARM op=5 slot=5', output)
            self.assertIn('PASS YPCB_UNIFIED_EWINT_DISPATCH op=4 slot=3', output)
            self.assertIn(PASS_MARK, output)


if __name__ == '__main__':
    unittest.main()
