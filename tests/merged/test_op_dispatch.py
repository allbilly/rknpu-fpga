"""Permanent gate: the op dispatcher must route by DESCRIPTOR, not by address.

This guards `rtl/rk_op_dispatch.sv`, the module that closes the main structural
gap of the project goal: **one task descriptor selects the engine**, instead of
the host having to write whichever engine's own 4 KiB job-control page it wants.

What the bench proves (tests/tb_op_dispatch.sv, 62 checks):
  * every defined OP routes to exactly ONE engine slot, and no other engine sees
    start_valid (never two engines started in the same clock);
  * CMD_ADDR / CMD_AMOUNT reach the selected engine VERBATIM -- no arithmetic,
    no patching (AGENTS.md: "raw final command words are the execution boundary");
  * completion is reported once, with the right tag, tasks and engine index;
  * FAIL-CLOSED refusals, each with its own code and NO engine started:
      0x01 unknown OP (including values above the ABI range)
      0x02 zero command amount
      0x03 misaligned command address
      0x05 submit while busy (SLVERR, not OKAY)
      0x06 engine refused to start
      0x07 engine error, with the engine's own code forwarded
      0x08 completion watchdog
  * nothing is silently defaulted: an unknown OP never falls through to a
    "reasonable" engine.

Two REAL defects in the dispatcher were found by this bench and are worth
remembering:
  1. `eng_start_valid` was held for the whole job instead of being a handshake.
     A well-behaved engine therefore re-latched the same start every cycle,
     restarted its work forever, and every job hit the completion watchdog with
     0x08. A start must deassert once the engine accepts it.
  2. A submit refused while busy set the sticky error but left the AXI response
     as OKAY, so the host saw success on a refused submit. A refusal must be
     SLVERR.

Both simulators are required. Nothing here touches Vivado or hardware.
"""
from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

RTL = 'rtl/rk_op_dispatch.sv'
TB = 'tests/tb_op_dispatch.sv'
TOP = 'tb_op_dispatch'
PASS_MARK = 'PASS_OP_DISPATCH'
EXPECTED_CHECKS = 62


class OpDispatchTests(unittest.TestCase):
    def _assert_result(self, out: str, label: str) -> None:
        self.assertIn(PASS_MARK, out, f'{label} did not pass:\n{out}')
        self.assertNotIn('FAIL_OP_DISPATCH', out, f'{label} reported failure')
        m = re.search(r'DISPATCH_SUMMARY checks=(\d+) failures=(\d+)', out)
        self.assertIsNotNone(m, f'{label}: no summary\n{out}')
        checks, failures = int(m.group(1)), int(m.group(2))
        self.assertEqual(failures, 0, f'{label}: {failures} failing checks\n{out}')
        self.assertEqual(checks, EXPECTED_CHECKS, f'{label}: ran {checks} checks')
        self.assertNotIn('X bits', out,
                         f'{label}: start_valid had X on a started engine')

    @unittest.skipUnless(shutil.which('iverilog') and shutil.which('vvp'),
                         'Icarus toolchain not installed')
    def test_under_icarus(self):
        with tempfile.TemporaryDirectory(prefix='od-iv-') as tmp:
            binary = Path(tmp) / 'od.vvp'
            c = subprocess.run([shutil.which('iverilog'), '-g2012', '-o',
                                str(binary), '-s', TOP, str(ROOT / RTL),
                                str(ROOT / TB)],
                               cwd=ROOT, capture_output=True, text=True, timeout=600)
            self.assertEqual(c.returncode, 0, c.stderr[-2000:])
            r = subprocess.run([shutil.which('vvp'), str(binary)], cwd=ROOT,
                               capture_output=True, text=True, timeout=900)
            self._assert_result(r.stdout + r.stderr, 'Icarus')

    @unittest.skipUnless(shutil.which('verilator'), 'Verilator not installed')
    def test_under_verilator(self):
        with tempfile.TemporaryDirectory(prefix='od-vl-') as tmp:
            obj = Path(tmp) / 'obj'
            c = subprocess.run([shutil.which('verilator'), '--binary', '--timing',
                                '--assert', '-Wno-fatal', '--timescale', '1ns/1ps',
                                '-j', '2', '--top-module', TOP, '--Mdir', str(obj),
                                '-o', 'sim', str(ROOT / RTL), str(ROOT / TB)],
                               cwd=ROOT, capture_output=True, text=True, timeout=1800)
            self.assertEqual(c.returncode, 0, c.stdout[-3000:])
            r = subprocess.run([str(obj / 'sim')], cwd=ROOT, capture_output=True,
                               text=True, timeout=900)
            self._assert_result(r.stdout + r.stderr, 'Verilator')

    def test_design_lints_clean(self):
        """The dispatcher must be lint-clean with no suppressions.

        A dispatcher decides which engine runs; a width or unused-signal defect
        there is a routing defect, so this refuses warnings rather than
        suppressing them.
        """
        if not shutil.which('verilator'):
            self.skipTest('Verilator not installed')
        r = subprocess.run([shutil.which('verilator'), '--lint-only', '-Wall',
                            str(ROOT / RTL)],
                           cwd=ROOT, capture_output=True, text=True, timeout=600)
        text = r.stdout + r.stderr
        self.assertNotIn('%Error', text, text[-2000:])
        # -Wall exits non-zero on warnings; there must be none at all.
        self.assertNotIn('%Warning', text, text[-3000:])

    def test_unknown_op_is_never_silently_defaulted(self):
        """Structural guard: the routing table must have an explicit default.

        The whole point is fail-closed routing. If someone ever removes the
        `default:` arm, an unknown OP would fall through to whatever `slot_for_op`
        happens to hold -- exactly the silent-default failure AGENTS.md forbids.
        """
        src = (ROOT / RTL).read_text()
        self.assertIn('default:', src, 'slot_for_op lost its fail-closed default')
        self.assertIn('SLOT_NONE', src,
                      'the "no engine" sentinel is gone; unknown OPs could route')
        # The descriptor must be forwarded verbatim, not recomputed.
        self.assertIn('assign eng_start_address[e*32 +: 32] = cmd_addr_q;', src,
                      'CMD_ADDR is no longer forwarded verbatim')
        self.assertIn('assign eng_start_amount[e*32 +: 32] = cmd_amount_q;', src,
                      'CMD_AMOUNT is no longer forwarded verbatim')

    def test_start_valid_is_a_handshake_not_a_level(self):
        """Structural guard for the bug that made every job time out.

        Holding start_valid for the whole job made engines re-latch and restart
        forever. It must be gated on the launch-pending handshake.
        """
        src = (ROOT / RTL).read_text()
        self.assertIn('assign eng_start_valid = launch_pending_q ?', src,
                      'eng_start_valid is not gated on the start handshake; a '
                      'level-driven start will restart a well-behaved engine '
                      'forever and time every job out')


if __name__ == '__main__':
    unittest.main()
