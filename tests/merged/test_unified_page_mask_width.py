"""Permanent gate: the rendered PAGE_MASK width must equal the RTL width.

Why this gate exists
  The emitted unified bitstream `dae6ab5bc108d75d…` had the **op-dispatch page
  compiled out**. The renderer supplied an 8-bit mask:

      synth_design ... -generic PAGE_MASK=8'b11111111

  but `fpga/ypcb_unified_top.sv` declares a **9-bit** parameter
  (`parameter logic [8:0] PAGE_MASK`, line 149), so Vivado zero-extended it:

      Parameter PAGE_MASK bound to: 9'b011111111
      (build/unified-image/unified-disp6-20261112T135030Z/stdout.log:162)

  Bit 8 is `BIT_DISPATCH`, and `decode()` gates the RKOP command page on it
  (`fpga/ypcb_unified_top.sv:385`), so every descriptor write to 0x0002_0000
  decoded as T_UNMAPPED. The image could not accept a task descriptor at all.

  Nothing failed loudly because the top's own presence check is an `initial` /
  `$fatal` self-check, which Vivado synthesis never executes. Simulation used
  the parameter DEFAULT (9'b1_1111_1111) and therefore passed. The numbers
  "PASS PAGE_MASK=111111111" in the existing receipts are nine *characters* from
  a nine-bit parameter default, not the build's value.

What this gate asserts
  1. `page_mask_bits` in the renderer profile equals the declared width of
     `PAGE_MASK` in the top source (comments stripped first).
  2. The spec's `page_mask` / `required_page_mask` strings are that width.
  3. The page table contains the op-dispatch page at bit 8, base 0x0002_0000,
     so the dispatcher identity is part of the required set.
  4. `render_text()` refuses a mismatched width (structural negative control on
     the real code path, not a copy).

Evidence: build/unified-image/PAGE_MASK_WIDTH_AUDIT.md
"""
from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TOP = ROOT / 'fpga' / 'ypcb_unified_top.sv'
SPEC = ROOT / 'fpga' / 'unified' / 'unified_sources.json'


def rtl_page_mask_bits() -> int:
    code = re.sub(r'//.*', '', TOP.read_text())
    code = re.sub(r'/\*.*?\*/', '', code, flags=re.S)
    m = re.search(r'parameter\s+logic\s*\[(\d+):0\]\s+PAGE_MASK\b', code)
    if not m:
        raise AssertionError('could not find the PAGE_MASK declaration in the top')
    return int(m.group(1)) + 1


class UnifiedPageMaskWidthTests(unittest.TestCase):
    def test_renderer_width_equals_rtl_width(self):
        from tools.merged import vivado_merged_image as vmi
        cfg = vmi.profile_cfg('unified')
        rtl = rtl_page_mask_bits()
        self.assertEqual(
            cfg['page_mask_bits'], rtl,
            f'the renderer supplies {cfg["page_mask_bits"]} mask bits but the top '
            f'declares a {rtl}-bit PAGE_MASK. Vivado zero-extends the narrower '
            'generic, so the high bit(s) are forced to 0 and any page gated on '
            'them silently decodes UNMAPPED. This is exactly how the emitted '
            'bitstream lost the op-dispatch page.')

    def test_reserved_from_covers_the_rtl_width(self):
        from tools.merged import vivado_merged_image as vmi
        cfg = vmi.profile_cfg('unified')
        self.assertGreaterEqual(
            cfg['reserved_from'], rtl_page_mask_bits(),
            'reserved_from is narrower than the RTL parameter, so bits the RTL '
            'actually decodes are treated as reserved/unchecked')

    def test_spec_mask_strings_match_the_rtl_width(self):
        spec = json.loads(SPEC.read_text())
        bits = rtl_page_mask_bits()
        for field in ('page_mask', 'required_page_mask'):
            value = spec[field]
            self.assertRegex(value, rf'^[01]{{{bits}}}$',
                             f'{field}={value!r} is not {bits} binary digits, so '
                             'the rendered generic cannot carry every bit the RTL '
                             'decodes')

    def test_dispatch_page_is_in_the_page_table_at_bit8(self):
        spec = json.loads(SPEC.read_text())
        pages = {p['name']: p for p in spec['pages']}
        self.assertIn('op_dispatch', pages,
                      'the op-dispatch command page is missing from the page table; '
                      'its mask bit cannot be validated and the REF_NAME gate '
                      'cannot check it exists')
        page = pages['op_dispatch']
        self.assertEqual(page['bit'], 8, 'BIT_DISPATCH must be 8')
        self.assertEqual(int(page['base'].replace('_', ''), 16), 0x0002_0000)
        self.assertEqual(page['ref'], 'rk_op_dispatch')
        self.assertIn('op_dispatch', spec['required_pages'],
                      'the dispatcher must be a REQUIRED page: it is the goal\'s '
                      'central requirement, not an optional extra')

    def test_required_mask_encodes_the_dispatch_bit(self):
        spec = json.loads(SPEC.read_text())
        mask = int(spec['required_page_mask'], 2)
        self.assertTrue(mask & (1 << 8),
                        'required_page_mask does not set BIT_DISPATCH, so the '
                        'dispatcher can be dropped without any gate noticing')

    def test_optional_rtl_inventory_reports_the_nine_bit_dispatch_page(self):
        src = TOP.read_text()
        self.assertIn('page_bus_slots=%0d mask_bits=9', src)
        self.assertRegex(src, r'mask\[8\]\s+op_dispatch\s+rk_op_dispatch')

    def test_renderer_refuses_a_narrow_mask(self):
        """Negative control on the REAL code path: an 8-bit profile must fail."""
        from tools.merged import vivado_merged_image as vmi
        spec = json.loads(SPEC.read_text())
        if rtl_page_mask_bits() != 9:
            self.skipTest('top is not 9 bits; the narrow case is not exercised')
        narrow = dict(spec)
        narrow['page_mask'] = '11111111'
        narrow['required_page_mask'] = '11111111'
        pages = [p for p in spec['pages'] if p['name'] != 'op_dispatch']
        narrow['pages'] = pages
        narrow['required_pages'] = sorted(p['name'] for p in pages)
        with self.assertRaises(vmi.ProfileError):
            vmi.render_text(narrow, ROOT / 'build/negctl', '0' * 64, ROOT,
                            profile='unified')


if __name__ == '__main__':
    unittest.main()
