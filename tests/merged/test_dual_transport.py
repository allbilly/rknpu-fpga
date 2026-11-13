"""Dual-transport (JTAG + PCIe) bench, run under BOTH simulators.

Compiles `build/pcie-image/tb_dual_transport.sv` against the two new transport
modules and runs it under Icarus AND Verilator. The point of running both is that
an earlier version of this bench passed in Icarus and hung in Verilator because it
consumed AXI handshakes in the same time step it sampled them -- a scheduling
race, not a design fault. A bench that passes in only one simulator is not
evidence, so this test refuses to call it a pass unless BOTH agree.

What it proves is narrow and deliberate: two masters on unrelated clocks
(xdma_aclk 250 MHz, sys_clk 50 MHz) can share ONE AXI4-Lite register map through
`rk_axil_cdc` + `rk_axil_dual_transport`, each can read back what the other wrote,
and contention resolves without corrupting either party. It does NOT prove a
PCIe link, BAR enumeration, link training or DMA -- there is no XDMA here, only a
behavioural AXI4-Lite master standing in for it.

No Vivado, no synthesis, no hardware. Skipped when the simulators are absent.
"""
from __future__ import annotations

import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

BENCH = 'build/pcie-image/tb_dual_transport.sv'
SOURCES = ('rtl/rk_axil_cdc.sv', 'rtl/rk_axil_dual_transport.sv')
TOP = 'tb_dual_transport'
PASS_MARK = 'PASS_DUAL_TRANSPORT_BENCH'
EXPECTED_CHECKS = 13
EXPECTED_FAILURES = 0


def _versions() -> dict:
    """Record the exact simulator versions the receipts are bound to."""
    out = {}
    for tool, flag in (('iverilog', '-V'), ('verilator', '--version')):
        path = shutil.which(tool)
        if path is None:
            out[tool] = None
            continue
        try:
            text = subprocess.run([path, flag], capture_output=True, text=True,
                                  timeout=60).stdout
        except Exception:
            text = ''
        out[tool] = text.strip().splitlines()[0] if text.strip() else path
    return out


class DualTransportBenchTests(unittest.TestCase):
    """Both simulators must agree; one alone is not a pass."""

    def assert_result(self, output: str, label: str) -> None:
        self.assertIn(PASS_MARK, output, f'{label} did not report a pass:\n{output}')
        match = re.search(r'BENCH_SUMMARY checks=(\d+) failures=(\d+)', output)
        self.assertIsNotNone(match, f'{label} printed no summary:\n{output}')
        checks, failures = int(match.group(1)), int(match.group(2))
        self.assertEqual(failures, EXPECTED_FAILURES,
                         f'{label}: {failures} failing checks\n{output}')
        self.assertEqual(checks, EXPECTED_CHECKS,
                         f'{label}: ran {checks} checks, expected {EXPECTED_CHECKS}')

    @unittest.skipUnless(shutil.which('iverilog') and shutil.which('vvp'),
                         'Icarus Verilog toolchain not installed')
    def test_dual_transport_under_icarus(self):
        with tempfile.TemporaryDirectory(prefix='dual-transport-iv-') as tmp:
            binary = Path(tmp) / 'bench.vvp'
            compiled = subprocess.run(
                [shutil.which('iverilog'), '-g2012', '-o', str(binary),
                 '-s', TOP] + [str(ROOT / src) for src in SOURCES] + [str(ROOT / BENCH)],
                cwd=ROOT, capture_output=True, text=True, timeout=180)
            self.assertEqual(compiled.returncode, 0,
                             f'Icarus compile failed:\n{compiled.stdout}\n{compiled.stderr}')
            ran = subprocess.run([shutil.which('vvp'), str(binary)], cwd=ROOT,
                                 capture_output=True, text=True, timeout=600)
            self.assertEqual(ran.returncode, 0, ran.stdout[-3000:] + ran.stderr[-2000:])
            self.assert_result(ran.stdout + ran.stderr, 'Icarus')

    @unittest.skipUnless(shutil.which('verilator'), 'Verilator not installed')
    def test_dual_transport_under_verilator(self):
        with tempfile.TemporaryDirectory(prefix='dual-transport-vl-') as tmp:
            obj = Path(tmp) / 'obj'
            # -Wno-fatal: the bench model itself is deliberately simple and trips
            # style warnings; the DESIGN modules lint clean separately (asserted
            # by test_transport_modules_lint_clean below).
            compiled = subprocess.run(
                [shutil.which('verilator'), '--binary', '--timing', '--assert',
                 '-Wall', '-Wno-fatal', '--timescale', '1ns/1ps', '-j', '2',
                 '--top-module', TOP, '--Mdir', str(obj), '-o', 'sim',
                 ] + [str(ROOT / src) for src in SOURCES] + [str(ROOT / BENCH)],
                cwd=ROOT, capture_output=True, text=True, timeout=900)
            self.assertEqual(compiled.returncode, 0,
                             f'Verilator build failed:\n{compiled.stdout[-3000:]}\n'
                             f'{compiled.stderr[-2000:]}')
            ran = subprocess.run([str(obj / 'sim')], cwd=ROOT, capture_output=True,
                                 text=True, timeout=600)
            self.assertEqual(ran.returncode, 0, ran.stdout[-3000:] + ran.stderr[-2000:])
            self.assert_result(ran.stdout + ran.stderr, 'Verilator')

    @unittest.skipUnless(shutil.which('verilator'), 'Verilator not installed')
    def test_transport_modules_lint_clean(self):
        """The DESIGN modules must lint with zero warnings, unsuppressed.

        The bench is exempt (its simple slave model trips style rules); the RTL
        that would go into a bitstream is not.
        """
        for src in SOURCES:
            linted = subprocess.run(
                [shutil.which('verilator'), '--lint-only', '-Wall', str(ROOT / src)],
                cwd=ROOT, capture_output=True, text=True, timeout=300)
            self.assertEqual(linted.returncode, 0,
                             f'{src} linted with diagnostics:\n{linted.stdout}{linted.stderr}')
            self.assertNotIn('%Warning', linted.stdout + linted.stderr,
                             f'{src} produced warnings:\n{linted.stdout}')


if __name__ == '__main__':
    unittest.main()
