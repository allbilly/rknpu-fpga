"""Keep unsupported INT8 conv bias cases fail-closed until their RTL exists."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
CAPTURE = ROOT / 'build/rk3588-example-captures/conv-simple'
MANIFEST = CAPTURE / 'manifest.json'
CASES = (
    'simple_conv_int8_5x5_c8_h8_w8_oc32',
    'simple_conv_int8_depthwise_3x3_c64_h8_w8_oc64_g64',
)
EXPECTED_SOURCE_SHA = (
    '40e5c935b57c568d67bfcf44dcba327116e7bde6aa9ee5b22bb2c7bf958ebfd6'
)


def capture_manifest() -> dict:
    if not MANIFEST.is_file():
        raise unittest.SkipTest(f'local capture manifest unavailable: {MANIFEST}')
    return json.loads(MANIFEST.read_text())


def oss_tool(name: str) -> str | None:
    return shutil.which(name) or (
        f'/home/a/tools/oss-cad-suite/bin/{name}'
        if Path(f'/home/a/tools/oss-cad-suite/bin/{name}').is_file()
        else None
    )


class Int8ConvStagingContractTests(unittest.TestCase):
    def case_record(self, name: str) -> dict:
        manifest = capture_manifest()
        return next(record for record in manifest['cases']
                    if record['case'] == name)

    def test_manifest_pins_the_donor_source(self):
        manifest = capture_manifest()
        source = next(
            entry for entry in manifest['source_examples']
            if entry['path'].endswith('/kernel_6_18/simple_conv.py')
        )
        self.assertEqual(source['sha256'], EXPECTED_SOURCE_SHA)
        local = Path('/home/a/rk3588/examples/kernel_6_18/simple_conv.py')
        if local.is_file():
            self.assertEqual(hashlib.sha256(local.read_bytes()).hexdigest(),
                             EXPECTED_SOURCE_SHA)

    def test_ready_case_records_pin_bias_stream_and_host_oracle_only(self):
        expected = {
            CASES[0]: (69, 70, 128, 512, 1024),
            CASES[1]: (69, 70, 256, 2304, 4608),
        }
        for name in CASES:
            with self.subTest(case=name):
                record = self.case_record(name)
                words, fetched, bias_bytes, oracle_bytes, output_bytes = expected[name]
                self.assertEqual(record['status'], 'READY')
                self.assertEqual(record['regcmd_words'], words)
                self.assertEqual(record['regcmd_fetch_words'], fetched)
                buffers = {entry['name']: entry for entry in record['buffers']}
                self.assertEqual(buffers['bias']['size'], bias_bytes)
                self.assertEqual(buffers['bias']['input'], 'bias.bin')
                self.assertEqual(buffers['out']['size'], output_bytes)
                self.assertEqual(
                    record['patches'],
                    [
                        {'regcmd_index': 20, 'buffer': 'input', 'kind': 'value32'},
                        {'regcmd_index': 26, 'buffer': 'weight', 'kind': 'value32'},
                        {'regcmd_index': 36, 'buffer': 'out', 'kind': 'value32'},
                        {'regcmd_index': 61, 'buffer': 'bias', 'kind': 'value32'},
                    ],
                )
                self.assertEqual(record['oracle']['expected_bytes'], oracle_bytes)
                self.assertEqual(record['oracle']['dtype'], 'uint8')
                self.assertIn('Host-side donor CPU oracle only',
                              record['oracle']['warning'])
                case_dir = CAPTURE / 'cases' / name
                self.assertTrue((case_dir / 'bias.bin').is_file())
                self.assertFalse((case_dir / 'device_out.bin').exists())

    def test_stager_refuses_bias_instead_of_guessing_an_address(self):
        capture_manifest()
        stage = ROOT / 'tools/merged/stage_ew_page_case.py'
        with tempfile.TemporaryDirectory(
                prefix='int8-bias-stage-', dir='/tmp/opencode') as tmp:
            for name in CASES:
                with self.subTest(case=name):
                    result = subprocess.run(
                        [
                            sys.executable, str(stage),
                            '--family', 'conv-simple', '--case', name,
                            '--out-dir', str(Path(tmp) / name),
                        ],
                        cwd=ROOT, text=True, capture_output=True,
                        check=False, timeout=30,
                    )
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn(
                        "buffer 'bias' has no aperture bank mapping; "
                        "refusing to place it somewhere arbitrary",
                        result.stdout + result.stderr,
                    )

    def test_runtime_decoder_rejects_the_captured_int8_prefix(self):
        capture_manifest()
        iverilog, vvp = oss_tool('iverilog'), oss_tool('vvp')
        if not iverilog or not vvp:
            self.skipTest('Icarus Verilog unavailable')

        decoder = ROOT / 'rtl/cmac/experimental/runtime/rk_conv_runtime_decode.sv'
        bench = ROOT / 'tests/conv/runtime/tb_runtime_decode_unit.sv'
        with tempfile.TemporaryDirectory(
                prefix='int8-decode-reject-', dir='/tmp/opencode') as tmp:
            tmpdir = Path(tmp)
            binary = tmpdir / 'decoder.vvp'
            compile_result = subprocess.run(
                [iverilog, '-g2012', '-s', 'tb_runtime_decode_unit',
                 '-o', str(binary), str(decoder), str(bench)],
                cwd=ROOT, text=True, capture_output=True,
                check=False, timeout=60,
            )
            self.assertEqual(
                compile_result.returncode, 0,
                compile_result.stdout + compile_result.stderr,
            )

            for name in CASES:
                with self.subTest(case=name):
                    raw = (CAPTURE / 'cases' / name / 'regcmd.bin').read_bytes()
                    words = struct.unpack('<2Q', raw[:16])
                    fixture = tmpdir / name
                    fixture.mkdir()
                    # The decoder fails at QWORD 1. Fill its 54-word readmemh
                    # array to avoid a truncated-file warning; those later words
                    # are never presented to the DUT.
                    qwords = list(words) + [0] * (54 - len(words))
                    (fixture / 'commands.hex').write_text(
                        ''.join(f'{word:016x}\n' for word in qwords)
                    )
                    run = subprocess.run(
                        [vvp, str(binary), f'+FIXTURE={fixture}', '+NUM_CMD=2'],
                        cwd=ROOT, text=True, capture_output=True,
                        check=False, timeout=30,
                    )
                    text = run.stdout + run.stderr
                    self.assertEqual(run.returncode, 0, text)
                    self.assertIn('DECODE_ERROR code=2 word_index=1', text)
                    self.assertNotIn('DECODE_OK', text)


if __name__ == '__main__':
    unittest.main()
