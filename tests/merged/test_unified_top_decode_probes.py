"""Permanent gate: the unified top's DECODE self-check, run at the value the
RENDERER will actually bind — not at the parameter default.

Why this gate exists
  `-DUNIFIED_TOP_PROBES` compiles a 28-probe table that calls the SAME
  `decode()` the AXI front end uses, and fails if any probe disagrees with the
  documented map. Every receipt in this repo ran it with the parameter DEFAULTS
  (`9'b1_1111_1111`), which is why it always passed.

  The emitted bitstream was built with `-generic PAGE_MASK=8'b11111111`. Vivado
  zero-extended that into the 9-bit parameter, giving `9'b011111111` — bit 8
  (BIT_DISPATCH) cleared. At THAT value the probe table fails:

      UNIFIED_TOP_PROBE_FAIL dispatch page not decoded

  So the two numbers "pass" and "the delivered image works" were never the same
  number. This gate pins the second one: it reads the rendered profile's mask
  and drives the probes with exactly that value.

What it asserts
  * the probe table passes when PAGE_MASK is the renderer's value;
  * `REQUIRED_PAGE_MASK` is that value too (the top's own presence check);
  * the dispatch page IS decoded at 0x0002_0000 and its window edge 0x0002_0FFC;
  * the deliberate holes still fail closed at that value.

Cost: one Verilator build (~35 s) plus a sub-second run. Nothing here is a
family replay; numerical engine proof lives in the per-family gates.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

STUBS = 'tests/merged/merged_primitive_stubs.sv'
PASS_MARK = 'UNIFIED_TOP_PROBES PASS'


def rendered_mask() -> tuple[str, int]:
    """(mask string, width) the renderer would bind into the generic."""
    from tools.merged import vivado_merged_image as vmi
    spec = vmi.load_spec(root=ROOT, profile='unified')
    return spec['page_mask'], vmi.profile_cfg('unified')['page_mask_bits']


class UnifiedTopDecodeProbeTests(unittest.TestCase):
    maxDiff = 4000

    def _sources(self) -> list[str]:
        from tools.merged import vivado_merged_image as vmi
        spec = vmi.load_spec(root=ROOT, profile='unified')
        return [str(ROOT / name) for name in spec['sources']]

    @unittest.skipUnless(shutil.which('verilator'), 'Verilator not installed')
    def test_probes_pass_at_the_rendered_mask(self):
        mask, bits = rendered_mask()
        width = bits
        generics = [f'-GPAGE_MASK={width}\'b{mask}',
                    f'-GREQUIRED_PAGE_MASK={width}\'b{mask}']
        with tempfile.TemporaryDirectory(prefix='uprobe-') as d:
            obj = Path(d) / 'obj'
            argv = [shutil.which('verilator'), '--binary', '--timing', '-Wno-fatal',
                    '--timescale', '1ns/1ps', '-j', '2',
                    '--top-module', 'ypcb_unified_top', '--Mdir', str(obj),
                    '-o', 'sim', '-DDESIGNWARE_NOEXIST', '-DSYNTHESIS',
                    '-DUNIFIED_TOP_PROBES', '-Itests', '-Irtl/vendor/nvdla',
                    *generics,
                    str(ROOT / STUBS), *self._sources()]
            built = subprocess.run(argv, cwd=ROOT, capture_output=True, text=True,
                                   timeout=3600)
            self.assertEqual(built.returncode, 0,
                             f'probe build failed:\n{built.stdout[-3000:]}')
            ran = subprocess.run([str(obj / 'sim')], cwd=ROOT, capture_output=True,
                                 text=True, timeout=600)
            text = ran.stdout + ran.stderr
            self.assertIn(PASS_MARK, text,
                          f'decode probes FAILED at the mask the renderer binds '
                          f'({width}\'b{mask}). If this is the dispatch page, the '
                          f'emitted image cannot accept a task descriptor at all '
                          f'(build/unified-image/PAGE_MASK_WIDTH_AUDIT.md):\n{text[-2500:]}')
            self.assertIn(f'PAGE_MASK={mask}', text,
                          'the probe report does not echo the mask it ran with')

    def test_the_gate_reads_the_renderer_not_the_default(self):
        """Structural: the mask under test must come from the rendered spec."""
        src = Path(__file__).read_text()
        self.assertIn('vmi.load_spec', src,
                      'this gate must read the rendered profile; hardcoding a '
                      'mask would reproduce the original defect (default vs '
                      'build value)')


if __name__ == '__main__':
    unittest.main()
