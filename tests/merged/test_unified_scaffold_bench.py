"""Icarus run of the FINAL-GOAL unified-image scaffold bench.

Compiles `tests/tb_ypcb_unified_top.sv` with the simulation-only primitive stubs
and the `unified` profile's source list, then runs the mailbox->AXI scaffolding
checks for each downstream-error hole index (a SLVERR quarantines the reviewed
bridge by design, so one error transaction is exercised per session).

This is the sibling of `test_merged_scaffold_bench.py` (Image A). It exists
because the unified image is the project's deliverable and, until this bench,
had a bitstream but NO functional evidence at all: nothing had ever driven the
merged address decode through the real mailbox transport.

What it proves is deliberately narrow: every page of the unified map answers its
identity, the shared 64 KiB window round-trips, the sparse aperture REAL banks
round-trip, page writes do not alias, and the deliberate holes (especially
Image B's OLD pooling-band range 0x0002_0000) fail closed with SLVERR instead of
silently aliasing the relocated pages. It is NOT a family replay: no engine job
is executed here.

No Vivado, no synthesis, no hardware. Skipped when Icarus is unavailable.
"""
from __future__ import annotations

import shutil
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
    def run_bench(self, hole: int) -> str:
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
            ran = subprocess.run([shutil.which('vvp'), str(binary)], cwd=ROOT,
                                 capture_output=True, text=True, timeout=1800)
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
                ran = subprocess.run([shutil.which('vvp'), str(binary)], cwd=ROOT,
                                     capture_output=True, text=True, timeout=1800)
                output = ran.stdout + ran.stderr
            self.assertEqual(ran.returncode, 0, output[-3000:])
            self.assertIn(PASS_MARK, output)
            self.assertIn(f'hole={hole}', output)
            return output

    def test_each_slverr_hole_and_unified_page_reach(self):
        """Every hole index must pass, and each must reach all six probed pages."""
        for hole in range(HOLE_COUNT):
            with self.subTest(hole=hole):
                output = self.run_bench(hole)
                # SIX page identities are probed in every run: the four control
                # pages (conv, GEMM, EW, ew-int) plus pooling band page 0 and
                # page 18. A regression that maps a page away, or that re-breaks
                # the band's page-relative address normalisation, turns this into
                # a FATAL inside the bench.
                self.assertIn(f'pages={EXPECTED_PAGES}', output)
                self.assertIn('checks=', output)


if __name__ == '__main__':
    unittest.main()
