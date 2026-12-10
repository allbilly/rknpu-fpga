"""Permanent gate: the dispatcher drives the CONV engine end-to-end, numerically.

Why this gate exists
  `test_op_dispatch_integration` proves the dispatcher drives EW/FP16.
  `test_op_dispatch_ewint` proves it drives ew-int.
  This proves it drives **conv** — the largest engine, and the third family.

  The chain is the same descriptor ABI, routing module and sequencer as the other
  two gates, which is the point: one command processor, three engines.

    host writes ONE descriptor to RKOP (OP = 0, conv)
      -> rk_op_dispatch            routes to slot 0
      -> rk_op_dispatch_sequencer  writes the conv page's 4 launch registers at
                                   ABSOLUTE addresses (page_base + offset)
      -> rk_conv_runtime_page_axi  fetches a 52-QWORD command stream from the
                                   SHARED 64 KiB window over its serialized
                                   16-bit port, arbitrated against host staging
      -> conv engine runs and writes FP32 output to the out buffer

What this gate asserts
  * RKOP identity; descriptor fields accepted; SUBMIT accepted;
  * `RESULT_CODE = 0x00` and `RESULT_TAG` echo;
  * `RESULT_ENGINE = 0` (the hardware chose slot 0);
  * the engine reports **no fault**: `err=0 code=00 wviol=0 fault=0 decerr=0`
    (asserted on the page's probe string);
  * **the output is numerically correct**: every FP32 element is compared against
    the frozen `expected.bin` under the SAME tolerance the proven conv-simple
    runner uses (`tolerance_abs = 0.001`,
    `tools/conv/run_conv_simple_axi.py:65`).

Three real bugs this gate was built to catch, all found by construction:

  1. **The command BO's padding QWORD must be delivered.** Truncating the file to
     its declared `regcmd_words` (51) hangs the decoder "in STREAM at
     word_index_q=51 with busy=1 forever" (`rk_conv_runtime_page_axi.sv:352-373`).
     The submitted amount is therefore the full 52 QWORDs.
  2. **The buffer addresses must come from the fixture manifest.** They are
     `input 0x1000`, `weight 0x2000`, `out 0x3000`
     (`tests/conv/fixtures/<case>/manifest.json` -> `command_stream.addresses`),
     patched at QWORDs 18/24/32. A guessed layout (input 0x0000, weight 0x1000)
     produced a stream differing from the proven runner in exactly those two
     address words and made the engine compute wrong answers **while reporting no
     error at all** — silent wrongness, the worst failure mode. The staged stream
     is verified QWORD-for-QWORD against the proven runner's own
     `fixture-hex/commands.hex` output.
  3. **The operands must actually be staged.** Without them the front reads X and
     correctly refuses (`response_data_bad` inside `ifndef SYNTHESIS` -> code 6).
     That refusal is correct engine behaviour; the defect was the bench.

Numerics: conv output is FP32 for this case (`output_fp16: False` in the proven
reports), so comparison is done on 32-bit floats, not halfwords.
"""
from __future__ import annotations

import json
import math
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
TB = 'tests/tb_op_dispatch_conv.sv'
TOP = 'tb_op_dispatch_conv'
PASS_MARK = 'PASS_OP_DISPATCH_CONV'
FAMILY = 'conv-simple'
CASE = 'conv_simple_fp16_1x1_c4_h8_w8_oc16'
CQWORDS = 52                  # full BO, including the padding QWORD
TOLERANCE_ABS = 0.001         # the proven runner's tolerance
REFERENCE = ROOT / 'build/rk3588-example-captures' / FAMILY / 'cases' / CASE / 'expected.bin'


def f32(word: int) -> float:
    return struct.unpack('<f', struct.pack('<I', word))[0]


def parse_dump(path: Path) -> list[int]:
    """Parse the output dump, coercing unwritten words.

    The dump covers the whole 8 KiB out buffer, but the reference only defines the
    4 KiB prefix. Words beyond the written region read back as X, which is CORRECT
    (they were never written) -- so they are coerced to 0 here and never compared,
    because `_assert_result` only compares the reference-length prefix. Coercing
    is therefore not a weakening: an X inside the reference region would still
    produce a mismatch, because the reference value there is a real number.
    """
    values = []
    for line in path.read_text().split():
        if not line.strip():
            continue
        low = line.lower()
        if 'x' in low or 'z' in low:
            values.append(0)
        else:
            values.append(int(line, 16))
    return values


class OpDispatchConvTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix='od-conv-'))
        cls.stim = cls.tmp / 'stim'
        subprocess.run([sys.executable, str(ROOT / 'tools/merged/stage_ew_page_case.py'),
                        '--family', FAMILY, '--case', CASE,
                        '--out-dir', str(cls.stim)],
                       cwd=ROOT, check=True, capture_output=True, timeout=900)
        cls.out = cls.tmp / 'out'

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def _build_and_run(self, sim: str, build_dir: Path, *, rearm: bool = False) -> tuple[str, Path]:
        prefix = [str(ROOT / f) for f in RTL] + [str(ROOT / TB)]
        if sim == 'icarus':
            binp = build_dir / 'conv.vvp'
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
        extra = ['+REARM=1'] if rearm else []
        run = subprocess.run(runner + [f'+STIM={stem}', f'+NAME={CASE}',
                                       f'+CQWORDS={CQWORDS}', '+ECASE=0',
                                       f'+OUT={self.out}-{sim}'] + extra,
                             cwd=ROOT, capture_output=True, text=True, timeout=3600)
        return run.stdout + run.stderr, Path(f'{self.out}-{sim}_out.hex')

    def _assert_result(self, out: str, dump: Path, label: str) -> None:
        self.assertIn(PASS_MARK, out, f'{label} did not pass:\n{out}')
        self.assertNotIn('FAIL_OP_DISPATCH_CONV', out, f'{label} failed:\n{out}')
        self.assertRegex(out, r'DISPATCH_CONV_SUMMARY checks=\d+ failures=0')
        # The engine must have reported a completely clean run.
        self.assertRegex(out, r'CORE err=0 code=00 .*fault=0 .*decerr=0',
                         f'{label}: engine not clean\n{out}')
        self.assertRegex(out, r'RESULT_ENGINE = 0', f'{label}: wrong slot\n{out}')

        # ---- numeric verification against the frozen reference ----------------
        self.assertTrue(REFERENCE.is_file(), f'no reference at {REFERENCE}')
        self.assertTrue(dump.is_file(), f'{label}: no output dump at {dump}')
        exp_bytes = REFERENCE.read_bytes()
        expected = [struct.unpack('<I', exp_bytes[i:i + 4])[0]
                    for i in range(0, len(exp_bytes), 4)]
        got = parse_dump(dump)
        self.assertGreaterEqual(len(got), len(expected),
                                f'{label}: dump shorter than reference')
        bad, exact, worst = [], 0, 0.0
        for i, ew in enumerate(expected):
            if got[i] == ew:
                exact += 1
            delta = abs(f32(ew) - f32(got[i]))
            worst = max(worst, delta)
            if delta > TOLERANCE_ABS:
                bad.append((i, f32(ew), f32(got[i]), delta))
        self.assertEqual(
            bad, [],
            f'{label}: {len(bad)} of {len(expected)} conv outputs exceed '
            f'{TOLERANCE_ABS}; first: {bad[:3]}')
        self.assertGreaterEqual(
            exact, int(0.9 * len(expected)),
            f'{label}: only {exact}/{len(expected)} bit-exact (expected >= 90%)')
        sys.stderr.write(
            f'[{label}] conv numerics: {exact}/{len(expected)} bit-exact, '
            f'worst |delta|={worst:.3e} <= tol {TOLERANCE_ABS}\n')

    @unittest.skipUnless(shutil.which('iverilog') and shutil.which('vvp'),
                         'Icarus toolchain not installed')
    def test_under_icarus(self):
        with tempfile.TemporaryDirectory(prefix='cvi-') as d:
            out, dump = self._build_and_run('icarus', Path(d))
            self._assert_result(out, dump, 'Icarus')

    @unittest.skipUnless(shutil.which('verilator'), 'Verilator not installed')
    def test_under_verilator(self):
        with tempfile.TemporaryDirectory(prefix='cvvl-') as d:
            out, dump = self._build_and_run('verilator', Path(d))
            self._assert_result(out, dump, 'Verilator')

    @unittest.skipUnless(shutil.which('verilator'), 'Verilator not installed')
    def test_rearm_under_verilator(self):
        """A second descriptor on the same live conv page must complete."""
        with tempfile.TemporaryDirectory(prefix='cvrr-') as d:
            out, dump = self._build_and_run('verilator', Path(d), rearm=True)
            self.assertIn('PASS_CONV_REARM', out, out[-4000:])
            self.assertIn(PASS_MARK, out, out[-4000:])
            self.assertNotIn('FAIL_OP_DISPATCH_CONV', out, out[-4000:])
            self.assertRegex(out, r'REARM settled done=1 err=0')
            self._assert_result(out, dump, 'Verilator rearm')

    # ---- structural guards, so the three bugs above cannot silently return ----

    def test_padding_qword_is_delivered(self):
        src = (ROOT / TB).read_text()
        self.assertIn('if (cmd_qwords == 0) cmd_qwords = c_n / 2;', src,
                      'the bench no longer takes the declared QWORD count from '
                      '+CQWORDS; it may fall back to a truncated amount, which '
                      'hangs the conv decoder')
        self.assertNotIn("tasks_words_qword = tasks_words_qword[:declared]",
                         (ROOT / 'tools/merged/stage_ew_page_case.py').read_text(),
                         'the stager truncates the BO again: the conv page needs '
                         'the trailing padding QWORD delivered')

    def test_buffer_addresses_come_from_the_manifest(self):
        sys.path.insert(0, str(ROOT))
        from tools.merged.stage_ew_page_case import BANK_CONV, conv_bank_map
        manifest = json.loads(
            (ROOT / 'tests/conv/fixtures' / CASE / 'manifest.json').read_text())
        addrs = manifest['command_stream']['addresses']
        case_dir = ROOT / 'build/rk3588-example-captures' / FAMILY / 'cases' / CASE
        # The stager must take the placement from the MANIFEST, not from the
        # hardcoded defaults. A hardcoded out=0x3000 staged the output ON TOP OF
        # the weight BO for the two captures whose weights run past 0x3000
        # (3x3_c16 ends 0x4400, 5x5_c4 ends 0x3900), corrupting operands mid-run.
        bank = conv_bank_map(case_dir)
        for name, value in addrs.items():
            manifest_addr = value if isinstance(value, int) else int(value, 16)
            key = {'input': 'input', 'a': 'input', 'weight': 'weight', 'b': 'weight',
                   'out': 'out', 'output': 'out', 'd': 'out', 'dst': 'out'}[name]
            self.assertEqual(
                bank[key], manifest_addr,
                f'{name} bank {bank[key]:#x} != fixture manifest '
                f'{manifest_addr:#x}; a mismatch produces a command stream '
                'the engine accepts but computes wrong answers from, with NO '
                'error reported')
        # And the defaults must NOT be silently used for a case whose manifest
        # disagrees with them -- that is the defect being guarded.
        self.assertNotEqual(
            BANK_CONV['out'],
            conv_bank_map(ROOT / 'build/rk3588-example-captures' / FAMILY /
                          'cases' / 'conv_simple_fp16_3x3_c16_h8_w8_oc32')['out'],
            'the hardcoded out=0x3000 still wins over a manifest that places the '
            'output at 0x5000 -- this is how the output got staged on top of the '
            'weight BO')

    def test_no_two_buffers_overlap(self):
        """Staging collision is silent wrongness: refuse it structurally."""
        src = (ROOT / 'tools/merged/stage_ew_page_case.py').read_text()
        self.assertIn('placement collision', src,
                      'the stager no longer refuses overlapping BO placement')
        # For the case that actually collided, prove the guard fires.
        sys.path.insert(0, str(ROOT))
        from tools.merged.stage_ew_page_case import conv_bank_map
        collided = ROOT / 'build/rk3588-example-captures' / FAMILY / 'cases' / \
            'conv_simple_fp16_3x3_c16_h8_w8_oc32'
        bank = conv_bank_map(collided)
        weight_end = bank['weight'] + (ROOT / 'tests/conv/fixtures' /
                                       'conv_simple_fp16_3x3_c16_h8_w8_oc32' /
                                       'weight.bin').stat().st_size
        self.assertGreater(weight_end, 0x3000,
                           'this case no longer exercises the collision')
        self.assertGreaterEqual(bank['out'], weight_end,
                                'the manifest placement must keep the output BO '
                                'above the weight BO')

    def test_staged_stream_matches_the_proven_runner(self):
        """The staged BO must be QWORD-identical to the proven runner's output."""
        proven_dirs = sorted((ROOT / 'build/conv-axi').glob('iverilog-*'))
        self.assertTrue(proven_dirs, 'no proven conv-axi run to compare against')
        cmd_hex = self.stim / f'{CASE}_cmd_words.hex'
        self.assertTrue(cmd_hex.is_file(), 'stager did not emit a command BO')
        mine_w = [int(l, 16) for l in cmd_hex.read_text().split() if l.strip()]
        mine = [mine_w[2 * i] | (mine_w[2 * i + 1] << 32)
                for i in range(len(mine_w) // 2)]
        matched = False
        for d in proven_dirs:
            f = d / 'mode-0' / 'fixture-hex' / 'commands.hex'
            if not f.is_file():
                continue
            hw = [int(l, 16) for l in f.read_text().split()]
            proven = [hw[4 * i] | (hw[4 * i + 1] << 16)
                      | (hw[4 * i + 2] << 32) | (hw[4 * i + 3] << 48)
                      for i in range(len(hw) // 4)]
            self.assertEqual(len(mine), len(proven),
                             f'staged {len(mine)} QWORDs vs proven {len(proven)}')
            diff = [i for i in range(len(proven)) if proven[i] != mine[i]]
            self.assertEqual(
                diff, [],
                f'staged command stream differs from the proven runner at QWORDs '
                f'{diff}; proven {proven[diff[0]]:#018x} vs staged {mine[diff[0]]:#018x}'
                if diff else '')
            matched = True
            break
        self.assertTrue(matched, 'no proven commands.hex found to compare against')


if __name__ == '__main__':
    unittest.main()
