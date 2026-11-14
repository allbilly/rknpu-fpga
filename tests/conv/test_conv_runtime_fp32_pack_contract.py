#!/usr/bin/env python3
"""Keep FP32 output grouping independent from the convolution input pack."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tests/conv/runtime'))
import conv_runtime_model as model  # noqa: E402

CASE = 'conv_simple_fp16_1x1_c32_h8_w8_oc32'
CAPTURE = ROOT / 'build/rk3588-example-captures/conv-simple/cases' / CASE
DEVICE_CAPTURE = (ROOT / 'build/rk3588-example-captures/results/'
                  'conv-simple-20261105T215921Z/conv-simple' / CASE)
DECODER = ROOT / 'rtl/cmac/experimental/runtime/rk_conv_runtime_decode.sv'


class ConvRuntimeFp32PackContractTests(unittest.TestCase):
    def test_fp32_gate_checks_output_atom_width_not_input_pack(self) -> None:
        source = DECODER.read_text()
        self.assertIn(
            "else if (!d_fp16 && (d_kernels[1:0] != 2'b00))", source)
        self.assertNotIn(
            "!d_fp16 && (d_pack_c2 != 4'd4", source,
            'input C2 is independent of the four-lane FP32 output atom')

    def test_device_capture_is_pinned_and_host_layout_is_not_the_oracle(self) -> None:
        if not CAPTURE.is_dir():
            self.skipTest(f'workspace capture is unavailable: {CAPTURE}')
        job = json.loads((CAPTURE / 'job.json').read_text())
        manifest = json.loads((CAPTURE.parent.parent / 'manifest.json').read_text())
        row = next(item for item in manifest['cases'] if item['case'] == CASE)
        capture_path = DEVICE_CAPTURE / 'capture.json'
        device_capture = json.loads(capture_path.read_text())
        raw = (CAPTURE / 'regcmd.bin').read_bytes()
        addresses = {'input': 0x1000, 'weight': 0x2000, 'out': 0x3000}
        patched = model.relocate(
            raw, addresses, job['patches'])
        cfg = model.decode(model.unpack_words(patched))

        self.assertEqual(row['status'], 'READY')
        self.assertEqual(row['oracle']['kind'], 'device-capture')
        self.assertEqual(row['oracle']['file'], 'device_out.bin')
        self.assertEqual(device_capture['status'], 'OK')
        self.assertEqual(device_capture['submit_ret'], 0)
        self.assertEqual(device_capture['errors'], [])
        self.assertEqual(hashlib.sha256(capture_path.read_bytes()).hexdigest(),
                         row['device_capture']['capture_record_sha256'])
        self.assertEqual(row['device_capture']['source_regcmd_sha256'],
                         hashlib.sha256(raw).hexdigest())
        self.assertEqual(row['device_capture']['addresses'], addresses)
        source_words = model.unpack_words(raw)
        patched_words = model.unpack_words(patched)
        capture_patches = device_capture['patches']
        self.assertEqual([patch['regcmd_index'] for patch in capture_patches],
                         row['device_capture']['only_patched_qwords'])
        for patch in capture_patches:
            index = patch['regcmd_index']
            self.assertEqual(source_words[index], patch['before'])
            self.assertEqual(patched_words[index], patch['after'])
            self.assertEqual(addresses[patch['buffer']], patch['dma_address'])
        self.assertEqual(
            hashlib.sha256(patched).hexdigest(),
            row['device_capture']['patched_regcmd_sha256'])
        self.assertEqual(device_capture['hashes']['command_stream']['sha256'],
                         row['device_capture']['patched_regcmd_sha256'])
        self.assertEqual(device_capture['hashes']['inputs']['input']['sha256'],
                         row['hashes']['input.bin'])
        self.assertEqual(device_capture['hashes']['inputs']['weight']['sha256'],
                         row['hashes']['weight.bin'])

        output = (CAPTURE / 'device_out.bin').read_bytes()
        host = (CAPTURE / 'expected.bin').read_bytes()
        self.assertEqual(len(output), 8192)
        self.assertEqual(hashlib.sha256(output).hexdigest(),
                         row['hashes']['device_out.bin'])
        self.assertEqual(sum(a != b for a, b in zip(output, host)), 5941)
        self.assertNotEqual(output, host,
                            'the host layout must not replace the measured device BO')
        self.assertEqual(len(raw), 52 * 8)
        self.assertEqual(job['tasks'][0]['regcmd_words'], 51)
        self.assertEqual(cfg['input_channels'], 32)
        self.assertEqual(cfg['pack_c2'], 8)
        self.assertEqual(cfg['output_channels'], 32)
        self.assertEqual(cfg['kernels'], 8)
        self.assertEqual(cfg['c1_blocks'], 4)
        self.assertFalse(cfg['output_fp16'])
        self.assertEqual(cfg['input_bytes'], 4096)
        self.assertEqual(cfg['weight_bytes'], 2048)
        self.assertEqual(cfg['output_bytes'], 8192)
        self.assertEqual(cfg['surface_add'], 2048)

        # Reproduce the device-observed [c1][pixel][c2=4] placement. The
        # eight four-channel planes map to 0,1,2,3,2,3,4,5; block 2 therefore
        # overwrites block 1's aliased planes, while the final 2048 BO bytes
        # are never addressed by this captured task.
        atoms = cfg['output_height'] * cfg['output_width']

        def output_offset(channel: int, pixel: int) -> int:
            return ((channel // 16) * cfg['surface_add'] +
                    ((channel % 16) // 4) * (atoms * 16) +
                    pixel * 16 + (channel % 4) * 4)

        plane_bases = [output_offset(channel, 0) // (atoms * 16)
                       for channel in range(0, 32, 4)]
        self.assertEqual(plane_bases, [0, 1, 2, 3, 2, 3, 4, 5])
        for channel in range(8, 16):
            self.assertEqual(output_offset(channel, 0),
                             output_offset(channel + 8, 0))
        self.assertEqual(max(output_offset(channel, atoms - 1) + 4
                             for channel in range(32)), 6144)
        self.assertEqual(output[6144:], bytes(8192 - 6144))

    def test_registered_fp32_surface_walk_stays_inside_the_declared_bo(self) -> None:
        """Exhaust every accepted FP32 lane/pixel against its decoded BO span."""
        fp32_cases = []
        for case in model.CASES:
            loaded = model.load_case(case)
            cfg = loaded['config']
            if cfg['output_fp16']:
                continue
            fp32_cases.append(case)
            atoms = cfg['output_height'] * cfg['output_width']
            maximum_end = 0
            for channel in range(cfg['output_channels']):
                for pixel in range(atoms):
                    offset = ((channel // 16) * cfg['surface_add'] +
                              ((channel % 16) // 4) * atoms * 16 +
                              pixel * 16 + (channel % 4) * 4)
                    maximum_end = max(maximum_end, offset + 4)
            self.assertLessEqual(
                maximum_end, cfg['output_bytes'],
                f'{case}: SURFACE_ADD walk ends at {maximum_end}, beyond the '
                f'declared {cfg["output_bytes"]}-byte output BO')
            self.assertEqual(cfg['output_bytes'], loaded['output_bytes'])

        self.assertIn(CASE, fp32_cases)
        self.assertGreaterEqual(len(fp32_cases), 2)

    def test_fp32_writer_handshake_is_not_shortcut_by_the_layout_stage(self) -> None:
        source = (ROOT / 'rtl/cmac/experimental/runtime/'
                  'rk_conv_runtime_fp32_output.sv').read_text()
        self.assertIn('writer_valid && writer_ready', source)
        self.assertIn('writer_started_q && !writer_busy', source)
        self.assertIn('writer_ack && !fault_q', source)
        self.assertIn('writer_req_valid && !fault_q', source)
        self.assertIn('writer_rsp_ready && !fault_q', source)


if __name__ == '__main__':
    unittest.main()
