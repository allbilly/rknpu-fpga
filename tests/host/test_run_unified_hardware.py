"""Offline contract gates for the unified-image hardware suite.

These checks bind the runner's addresses and RKOP register offsets to the RTL
that implements them, and prove the image gate fails closed. They touch no
hardware, lease, socket or Vivado process.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from tools.host import run_unified_hardware as runner  # noqa: E402

TOP = ROOT / 'fpga/ypcb_unified_top.sv'
RKOP = ROOT / 'rtl/rk_op_dispatch.sv'


class UnifiedHardwareSourceContract(unittest.TestCase):
    def test_page_bases_match_the_top(self):
        text = TOP.read_text()
        for literal in ('0x0001_0000', '0x0001_1000', '0x0002_0000',
                        '0x0002_3000', '0x0002_4000', '0x0004_0000',
                        '0x1000_0000', '0x1100_0000'):
            self.assertIn(literal, text, literal)
        self.assertEqual(runner.PAGE_RKCV, 0x0001_0000)
        self.assertEqual(runner.PAGE_RKCM, 0x0001_1000)
        self.assertEqual(runner.PAGE_RKOP, 0x0002_0000)
        self.assertEqual(runner.PAGE_RKEW, 0x0002_3000)
        self.assertEqual(runner.PAGE_RKEI, 0x0002_4000)
        self.assertEqual(runner.BAND_BASE, 0x0004_0000)
        self.assertEqual(runner.BAND_LAST_PAGE, 0x0005_2000)
        self.assertEqual(runner.EW_AP_BANK_A, 0x1000_1000)
        self.assertEqual(runner.EW_AP_BANK_B, 0x1002_0000)
        self.assertEqual(runner.EW_AP_BANK_D, 0x1004_0000)
        self.assertEqual(runner.EWI_AP_BANK_A, 0x1100_1000)
        self.assertEqual(runner.EWI_AP_BANK_B, 0x1100_2000)
        self.assertEqual(runner.EWI_AP_BANK_D, 0x1100_3000)
        self.assertEqual(runner.EWI_AP_BANK_C, 0x1100_4000)

    def test_rkop_offsets_match_the_rtl(self):
        text = RKOP.read_text()
        pairs = {
            runner.RKOP_COMMAND: "32'h0c",
            runner.RKOP_OP: "32'h10",
            runner.RKOP_CMD_ADDR: "32'h14",
            runner.RKOP_CMD_AMOUNT: "32'h18",
            runner.RKOP_TAG: "32'h1c",
            runner.RKOP_STATUS: "32'h08",
            runner.RKOP_RES_TAG: "32'h20",
            runner.RKOP_RES_TASKS: "32'h24",
            runner.RKOP_RES_CODE: "32'h28",
            runner.RKOP_RES_ENGINE: "32'h2c",
            runner.RKOP_ENG_CODE: "32'h30",
            runner.RKOP_PAGE_INDEX: "32'h34",
        }
        for offset, literal in pairs.items():
            self.assertIn(literal, text, literal)
            self.assertEqual(offset, int(literal.split("'h")[1], 16))
        self.assertIn("32'h524b4f50", text)
        self.assertEqual(runner.ID_RKOP, 0x524B4F50)

    def test_page_identity_values(self):
        self.assertEqual(runner.ID_RKCV, 0x524B4356)
        self.assertEqual(runner.ID_RKCM, 0x524B434D)
        self.assertEqual(runner.ID_RKEW, 0x524B4557)
        self.assertEqual(runner.ID_RKEI, 0x524B4549)
        self.assertIn('524b4356', (ROOT / 'rtl/cmac/experimental/runtime/'
                                   'rk_conv_runtime_page_axi.sv').read_text().lower())
        self.assertIn('524b4549', (ROOT / 'rtl/rk_ew_int_page_axi.sv').read_text().lower())

    def test_image_gate_refuses_unknown_sha(self):
        with self.assertRaises(ValueError):
            runner.find_unified_image('0' * 64)


class FakeRkop:
    """Minimal RKOP page model for the driver's completion/result semantics."""

    def __init__(self, *, tasks=0):
        self.regs = {}
        self.tasks = tasks

    def read_word(self, address):
        return self.regs.get(address, 0)

    def write_word(self, address, value):
        self.regs[address] = value
        if address == runner.PAGE_RKOP + runner.RKOP_COMMAND and value == 1:
            self.regs[runner.PAGE_RKOP + runner.RKOP_STATUS] = runner.ST_DONE
            self.regs[runner.PAGE_RKOP + runner.RKOP_RES_CODE] = 0
            self.regs[runner.PAGE_RKOP + runner.RKOP_RES_TAG] = \
                self.regs.get(runner.PAGE_RKOP + runner.RKOP_TAG, 0)
            self.regs[runner.PAGE_RKOP + runner.RKOP_RES_TASKS] = self.tasks
            self.regs[runner.PAGE_RKOP + runner.RKOP_RES_ENGINE] = 2


class UnifiedHardwareCorpusContract(unittest.TestCase):
    def test_corpus_lists_match_the_ready_manifests(self):
        import json
        gemm = json.loads((ROOT / 'build/rk3588-example-captures/conv-gemm-vendor/'
                           'manifest.json').read_text())
        gemm_cases = {row['case'] for row in gemm['cases']
                      if row['case'].startswith('gemm_')}
        self.assertEqual(set(runner.CORPUS_GEMM_CASES), gemm_cases)
        ewint = json.loads((ROOT / 'build/rk3588-example-captures/ew-int/'
                            'manifest.json').read_text())
        ready = {row['case'] for row in ewint['cases']
                 if row.get('status') == 'READY'}
        self.assertEqual(set(runner.CORPUS_EWINT_CASES), ready)
        for case in runner.CORPUS_GEMM_CASES:
            self.assertIn(case, runner.corpus.GEMM_TOL)
        conv = json.loads((ROOT / 'build/rk3588-example-captures/conv-simple/'
                           'manifest.json').read_text())
        conv_fp16_ready = {row['case'] for row in conv['cases']
                           if row.get('status') == 'READY' and
                           row['case'].startswith('conv_simple_fp16')}
        self.assertEqual(set(runner.CONV_CORPUS_CASES), conv_fp16_ready)
        conv_int8_ready = {row['case'] for row in conv['cases']
                           if row.get('status') == 'READY' and
                           row['case'].startswith('simple_conv_int8')}
        self.assertEqual(set(runner.CONV_INT8_CASES), conv_int8_ready)
        self.assertEqual(runner.CONV_INT8_COMMAND & 0x7, 0)
        self.assertLessEqual(runner.CONV_INT8_COMMAND + 140 * 4, 0x10000)
        pool = json.loads((ROOT / 'build/rk3588-example-captures/pooling/'
                           'manifest.json').read_text())
        pool_ready = sorted(pool['ready_cases'])
        self.assertEqual(list(runner.POOL_CORPUS_CASES), pool_ready)
        self.assertEqual(len(runner.POOL_CORPUS_CASES), 19)
        self.assertEqual(runner.POOL_CORPUS_CASE, pool_ready[0])


class UnifiedHardwareSubmitContract(unittest.TestCase):
    def test_task_count_is_checked_only_where_the_bench_checks_it(self):
        fake = FakeRkop(tasks=0)
        suite = runner.Suite(fake, '/tmp', '/tmp')
        # EW/FDIV/ew-int report zero tasks in the SV bench; they must pass.
        suite.submit(4, 0x1100_4000, 18, 0xD15C_0004, 2, 'ewint_like',
                     expect_tasks=None)
        with self.assertRaises(ValueError):
            suite.submit(0, 0x9000, 52, 0xC04C_0011, 2, 'conv_like')
        fake.tasks = 1
        suite.submit(0, 0x9000, 52, 0xC04C_0011, 2, 'conv_like')


if __name__ == '__main__':
    unittest.main()
