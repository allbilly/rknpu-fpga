"""The example ledger retains every manifest entry and its evidence status."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[2]
TOOL = ROOT / 'tools/merged/build_case_ledger.py'
SPEC = importlib.util.spec_from_file_location('build_case_ledger', TOOL)
LEDGER_TOOL = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(LEDGER_TOOL)


class CaseLedgerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ledger = LEDGER_TOOL.build_ledger()
        cls.by_key = {
            (family, row['case']): row
            for family, value in cls.ledger['families'].items()
            for row in value['cases']
        }

    def test_inventory_counts_are_manifest_derived(self):
        total = 0
        statuses = {}
        for family in LEDGER_TOOL.FAMILIES:
            manifest = json.loads(
                (LEDGER_TOOL.CAPTURES / family / 'manifest.json').read_text())
            rows = manifest.get('cases', [])
            if isinstance(rows, dict):
                rows = list(rows.values())
            total += len(rows)
            for row in rows:
                status = row.get('status', 'UNSPECIFIED')
                statuses[status] = statuses.get(status, 0) + 1

        inventory = self.ledger['inventory']
        self.assertEqual(inventory['total_entries'], total)
        self.assertEqual(inventory['statuses'], statuses)
        self.assertTrue(inventory['denominator_preserved'])
        self.assertEqual(total, sum(f['entries'] for f in
                                    self.ledger['families'].values()))

    def test_blocked_and_execution_only_cases_remain_explicit(self):
        inventory = self.ledger['inventory']
        self.assertEqual(inventory['blocked_cases'], 18)
        self.assertEqual(inventory['execution_only_cases'], 8)
        for family, value in self.ledger['families'].items():
            for row in value['cases']:
                if row['status'] == 'BLOCKED':
                    self.assertEqual(row['oracle']['numeric_disposition'], 'blocked')
        fdiv = self.by_key[('fdiv-systematic', 'fdiv_class_rows_00_01')]
        self.assertEqual(fdiv['oracle']['numeric_disposition'], 'execution_only')
        self.assertEqual(fdiv['oracle']['provenance'], 'none')

    def test_case_command_buffer_and_source_evidence_are_normalized(self):
        case = self.by_key[
            ('conv-simple', 'conv_simple_fp16_5x5_c4_h8_w8_oc16')]
        self.assertEqual(case['generation']['seed'], 42)
        self.assertEqual(case['source']['example'],
                         '/home/fedora/rk3588/examples/expt/conv_simple.py')
        self.assertRegex(case['source']['sha256'], r'^[0-9a-f]{64}$')
        self.assertEqual(case['execution']['command_fields']['regcmd_words'], 51)
        self.assertEqual(
            case['execution']['command_fields']['command_stream']['qwords'], 52)
        self.assertEqual(
            case['execution']['command_fields']['command_stream']['regcmd_sha256'],
            '17818427e8966c49ce4feffee20a6df134447324c8b87b45ab6e9c7d83813fa8')
        self.assertEqual(case['execution']['relocations'], [
            {'regcmd_index': 18, 'buffer': 'input', 'kind': 'value32'},
            {'regcmd_index': 24, 'buffer': 'weight', 'kind': 'value32'},
            {'regcmd_index': 32, 'buffer': 'out', 'kind': 'value32'},
        ])
        self.assertIn('device_out.bin', case['execution']['buffers']['payload_files'])
        for name in ('input.bin', 'weight.bin', 'device_out.bin'):
            self.assertTrue(case['execution']['buffers']['payload_files'][name]
                            ['observed_matches_declared'], name)
        self.assertEqual(case['execution']['engine'], 'conv-simple CMAC path')

    def test_oracle_and_dispatcher_reconciliation_are_explicit(self):
        conv = self.by_key[
            ('conv-simple', 'conv_simple_fp16_1x1_c32_h8_w8_oc32')]
        conv_oracle = conv['oracle']['audit']
        self.assertEqual(conv_oracle['classification'],
                         'captured_device_output_oracle')
        self.assertTrue(conv_oracle['device_output_available'])
        self.assertEqual(conv_oracle['unified_sweep_reference'], 'device_out.bin')
        self.assertIn('captured device',
                      conv_oracle['unified_sweep_reference_kind'])
        self.assertTrue(conv_oracle['host_oracle_is_source_or_model'])
        self.assertEqual(conv_oracle['host_oracle_kind'],
                         'numpy_naive_valid_conv')
        self.assertEqual(conv['runner_reconciliation']['unified_dispatcher_scope'],
                         'case-in-sweep-family')

        gemm = self.by_key[('conv-gemm-vendor', 'gemm_m2_n2_k1')]
        self.assertEqual(gemm['runner_reconciliation']['unified_dispatcher_scope'],
                         'case-in-sweep-family')
        self.assertEqual(gemm['oracle']['audit']['unified_sweep_reference'],
                         'device_out.bin')

        vendor = self.by_key[
            ('conv-gemm-vendor', 'conv_grouped_3x3_c4_oc4_g2_h5w5')]
        self.assertEqual(vendor['runner_reconciliation']['coverage_status'],
                         'no-runner-mapped')
        self.assertEqual(vendor['runner_reconciliation']['fixture_status'],
                         'hash-bound-fixture')
        self.assertTrue(vendor['runner_reconciliation']['fixture_scope_note'])
        depthwise = self.by_key[
            ('conv-gemm-vendor', 'conv_depthwise_3x3_c3_oc3_h11w28_task0')]
        self.assertEqual(depthwise['runner_reconciliation']['fixture_status'],
                         'no-admitted-fixture')
        self.assertIsNone(depthwise['runner_reconciliation']['fixture_manifest'])
        fullsetup = self.by_key[
            ('conv-gemm-vendor', 'conv_py_3x3_c32_oc128_h14w14_fullsetup')]
        self.assertEqual(fullsetup['runner_reconciliation']['coverage_status'],
                         'no-runner-mapped')
        self.assertEqual(fullsetup['runner_reconciliation']['fixture_status'],
                         'no-admitted-fixture')
        fdiv = self.by_key[('fdiv-systematic', 'fdiv_class_rows_00_01')]
        self.assertEqual(fdiv['oracle']['audit']['classification'],
                         'execution_only_no_binary_oracle')
        self.assertIn('execution-only',
                      fdiv['oracle']['audit']['unified_sweep_reference_kind'])

        commands = conv['runner_reconciliation']['reproducible_command_templates']
        self.assertEqual(len(commands), 1)
        self.assertIn('--family conv-simple --case conv_simple_fp16_1x1_c32_h8_w8_oc32',
                      commands[0])
        self.assertIn('<fresh-empty-directory>', commands[0])
        fp16 = self.by_key[('conv-fp16', 'conv_3x3_valid_c4_h9_w9_oc4')]
        self.assertEqual(len(fp16['runner_reconciliation']
                             ['reproducible_command_templates']), 2)
        self.assertEqual(sum(self.ledger['inventory']
                             ['runner_reconciliation_statuses'].values()), 142)
        self.assertEqual(sum(self.ledger['inventory']
                             ['oracle_classifications'].values()), 142)

    def test_ready_vendor_convolution_fixture_and_runner_gaps_stay_visible(self):
        family = self.ledger['families']['conv-gemm-vendor']['cases']
        vendor_conv = [row for row in family
                       if not row['case'].startswith('gemm_') and
                       row['status'] == 'READY']
        self.assertEqual(len(vendor_conv), 6)
        self.assertEqual(
            sum(row['runner_reconciliation']['fixture_status'] ==
                'hash-bound-fixture' for row in vendor_conv), 3)
        self.assertEqual(
            sum(row['runner_reconciliation']['fixture_status'] ==
                'no-admitted-fixture' for row in vendor_conv), 3)
        for row in vendor_conv:
            runner = row['runner_reconciliation']
            self.assertIsNone(runner['unified_dispatcher'])
            self.assertEqual(runner['coverage_status'], 'no-runner-mapped')
            self.assertTrue(runner['fixture_scope_note'])

    def test_payload_hash_accounting_covers_observed_files(self):
        totals = {'observed': 0, 'matched': 0, 'mismatched': 0,
                  'without_declaration': 0,
                  'cross_bundle_declaration_conflicts': 0}
        for family in self.ledger['families'].values():
            for case in family['cases']:
                for record in case['file_evidence'].values():
                    if record.get('declaration_conflicts'):
                        totals['cross_bundle_declaration_conflicts'] += 1
                    for item in record['observed']:
                        totals['observed'] += 1
                        key = ('matched' if item['matches_declared'] is True else
                               'mismatched' if item['matches_declared'] is False else
                               'without_declaration')
                        totals[key] += 1
        self.assertEqual(self.ledger['inventory']['payload_file_hash_checks'], totals)
        self.assertEqual(totals['mismatched'], 0)

    def test_distinct_bundle_declarations_are_not_conflated(self):
        row = self.by_key[
            ('conv-fp16', 'conv_grouped_3x3_c4_h5_w5_oc8_g2_task0')]
        job = row['file_evidence']['job.json']
        self.assertEqual(len(job['observed']), 2)
        self.assertEqual(len(job['declaration_conflicts']), 2)
        self.assertNotEqual(job['observed'][0]['sha256'],
                            job['observed'][1]['sha256'])

    def test_ledger_keeps_unavailable_fields_as_null(self):
        row = self.by_key[('fdiv-systematic', 'fdiv_class_rows_00_01')]
        self.assertIsNone(row['generation']['seed'])
        self.assertIn('latest_result', row)
        self.assertTrue(row['latest_result'] is None or
                        isinstance(row['latest_result'], dict))
        self.assertIn('output_initial_files', row['execution']['buffers'])


if __name__ == '__main__':
    unittest.main()
