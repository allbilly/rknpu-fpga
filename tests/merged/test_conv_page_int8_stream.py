"""Gate: the conv page must accept the 70-word INT8 stream and fetch it whole.

Why this gate exists
  The INT8 captures are 70-QWORD streams (50-word canonical CNA body + 17 spliced
  registers + 2-word preamble + 1 padding word; measured in
  build/unified-image/int8_stream_alignment.json). `MAX_CMDS = 54` refused them
  at the submit gate, and the fetch index was 6 bits, which wraps at 64 and
  silently truncates the tail.

What it proves
  1. A 70-QWORD amount is ACCEPTED. Before the widening it produced result code
     6 (amount/address refusal) with zero fetch beats.
  2. All 70 QWORDs are fetched: >= 280 halfword beats (4 per QWORD).
  3. A deliberately synthetic (non-legal) stream is refused by the DECODER
     (code 01), not by the amount gate -- i.e. the gate change did not make the
     page permissive, only wide enough.

This is the stream side only. Decoder INT8 support (in-order body alignment) is
a separate, later step; this gate must stay green through it.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

TB = 'tests/tb_conv_page_amount.sv'
TOP = 'tb_conv_page_amount'
PAGE = ROOT / 'rtl/cmac/experimental/runtime/rk_conv_runtime_page_axi.sv'
AMOUNT = 70


def sources() -> list[str]:
    return json.loads((ROOT / 'fpga/unified/unified_sources.json').read_text())['sources']


def code(path: Path) -> str:
    text = path.read_text()
    text = re.sub(r'//[^\n]*', '', text)
    return re.sub(r'/\*.*?\*/', '', text, flags=re.S)


class ConvAmountTests(unittest.TestCase):
    # ---- structural: the width really changed ---------------------------
    def test_max_cmds_covers_the_int8_family(self):
        body = code(PAGE)
        m = re.search(r'MAX_CMDS\s*=\s*(\d+);', body)
        self.assertIsNotNone(m, 'MAX_CMDS is no longer a literal')
        self.assertGreaterEqual(
            int(m.group(1)), AMOUNT,
            f'MAX_CMDS = {m.group(1)} < {AMOUNT}: the INT8 captures would be '
            'refused at the submit gate before any datapath question is asked')

    def test_stream_indices_are_wide_enough(self):
        body = code(PAGE)
        m = re.search(r'logic\s*\[(\d+):0\]\s+fetch_idx, stream_idx, last_index_q;',
                      body)
        self.assertIsNotNone(m, 'the stream index declaration changed shape')
        width = int(m.group(1)) + 1
        self.assertGreater(width, 6,
                           f'{width}-bit stream indices wrap at {1 << width}; '
                           f'{AMOUNT} QWORDs needs at least 7 bits, and a 6-bit '
                           'index silently corrupted the tail of long streams')
        self.assertGreaterEqual(1 << width, AMOUNT)

    def test_the_int8_layout_is_a_generated_map_not_a_guess(self):
        """The alignment must come from the captures, and both must agree."""
        align = ROOT / 'build/unified-image/int8_stream_alignment.json'
        gen = ROOT / 'build/unified-image/gen_int8_body_map.py'
        self.assertTrue(align.is_file(), 'the measured alignment is missing')
        self.assertTrue(gen.is_file(), 'the map generator is missing')
        recs = json.loads(align.read_text())
        self.assertEqual(len(recs), 2)
        layouts = [(r['mapping'],
                    [(i['stream_index'], i['tag']) for i in r['inserts']])
                   for r in recs]
        self.assertEqual(layouts[0], layouts[1],
                         'the two INT8 captures do not share one stream layout; '
                         'a single family map would be wrong for one of them')
        for r in recs:
            self.assertEqual(r['consumed'] + len(r['trailing']), r['qwords'],
                             f"{r['case']}: the alignment does not account for "
                             'every word')

    # ---- behavioural: the page really accepts and fetches -----------------
    def _run(self, amount: int, page_override: Path | None = None) -> str:
        prefix = [str(ROOT / s) for s in sources()]
        if page_override is not None:
            prefix = [p for p in prefix if 'rk_conv_runtime_page_axi' not in p]
            prefix.append(str(page_override))
        with tempfile.TemporaryDirectory(prefix='amt-') as d:
            obj = Path(d) / 'obj'
            argv = [shutil.which('verilator'), '--binary', '--timing', '-Wno-fatal',
                    '--timescale', '1ns/1ps', '-j', '2', '--top-module', TOP,
                    '--Mdir', str(obj), '-o', 'sim', '-DDESIGNWARE_NOEXIST',
                    '-Itests', '-Irtl/vendor/nvdla',
                    str(ROOT / 'tests/merged/merged_primitive_stubs.sv'),
                    *prefix, str(ROOT / TB)]
            built = subprocess.run(argv, cwd=ROOT, capture_output=True, text=True,
                                   timeout=3600)
            self.assertEqual(built.returncode, 0, built.stdout[-3000:])
            ran = subprocess.run([str(obj / 'sim'), f'+AMOUNT={amount}'],
                                 cwd=ROOT, capture_output=True, text=True,
                                 timeout=900)
            return ran.stdout + ran.stderr

    @unittest.skipUnless(shutil.which('verilator'), 'Verilator not installed')
    def test_seventy_words_are_accepted_and_fetched(self):
        out = self._run(AMOUNT)
        self.assertIn('PASS_CONV_PAGE_AMOUNT', out, out[-2000:])
        self.assertNotIn('FAIL_CONV_PAGE_AMOUNT', out)
        m = re.search(r'page fetched (\d+) halfword beats', out)
        self.assertIsNotNone(m, f'no fetch-beat line\n{out[-1500:]}')
        self.assertGreaterEqual(int(m.group(1)), AMOUNT * 4,
                                f"only {m.group(1)} beats for {AMOUNT} QWORDs: the "
                                'tail was truncated or the index wrapped')
        self.assertRegex(out, r'code 01, not the amount gate',
                         'the synthetic stream was refused by something other than '
                         'the decoder, so this test would not prove the gate '
                         'widening')

    @unittest.skipUnless(shutil.which('verilator'), 'Verilator not installed')
    def test_the_old_limit_still_refuses(self):
        """Negative control: with MAX_CMDS back at 54 the stream must be refused.

        Without this, the acceptance test could pass for an unrelated reason.
        """
        old = ROOT / 'build/negctl/conv_page_54.sv'
        old.parent.mkdir(parents=True, exist_ok=True)
        text = PAGE.read_text().replace(
            'localparam int unsigned MAX_CMDS    = 70;',
            'localparam int unsigned MAX_CMDS    = 54;')
        self.assertNotEqual(text, PAGE.read_text(),
                            'the page no longer contains the widened constant')
        old.write_text(text)
        out = self._run(AMOUNT, page_override=old)
        self.assertNotIn('PASS_CONV_PAGE_AMOUNT', out,
                         'a 70-QWORD stream was ACCEPTED with MAX_CMDS=54, so the '
                         'widening is not what made it work')
        self.assertRegex(out, r'FAIL_CONV_PAGE_AMOUNT|fetch',
                         out[-1200:])


if __name__ == '__main__':
    unittest.main()
