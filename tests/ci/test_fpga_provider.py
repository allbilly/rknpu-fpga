"""End-to-end host test for the FPGA provider and the fake board service.

Builds the provider as a FreeRKNPU-compatible shared library, starts the fake
service on a private Unix socket and runs real `freerknpu_matmul` calls. A
pass proves the packing, 45-word encoder, transport and output extraction
agree with an independent Python evaluator. It is not a hardware result.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FPGA = ROOT / 'tools/backend/fpga'
FREERKNPU = Path(os.environ.get('FREERKNPU_SRC', '/home/fedora/freerknpu'))
IMAGE = '0aaa72a17b64c25e421e4b0f3574667fc621037ea5cf7e971a690e8fbb6a8562'
TAG = 'a64e2a27'


def build(tmp: Path) -> tuple[Path, Path]:
    include = FREERKNPU / 'include'
    if not (include / 'freerknpu.h').is_file():
        raise unittest.SkipTest(f'missing FreeRKNPU headers: {include}')
    lib = tmp / 'libfreerknpu.so'
    subprocess.run(['cc', '-std=gnu11', '-O2', '-Wall', '-Wextra', '-Werror',
                    '-shared', '-fPIC', '-I', str(include), '-I', str(FPGA),
                    str(FPGA / 'provider.c'), '-o', str(lib), '-lpthread'],
                   check=True, capture_output=True, text=True)
    client = tmp / 'test_client'
    subprocess.run(['cc', '-std=gnu11', '-O2', '-Wall', '-Wextra', '-Werror',
                    '-I', str(include), str(FPGA / 'test_client.c'),
                    '-o', str(client), '-L', str(tmp), '-lfreerknpu',
                    f'-Wl,-rpath,{tmp}'],
                   check=True, capture_output=True, text=True)
    return lib, client


def start_service(tmp: Path, image: str = IMAGE,
                  tag: str = TAG,
                  profile: str = 'compact') -> tuple[subprocess.Popen, Path, Path]:
    endpoint = tmp / 'board.sock'
    log = tmp / 'board.json'
    env = dict(os.environ, PYTHONPATH=str(ROOT), PYTHONDONTWRITEBYTECODE='1')
    proc = subprocess.Popen(
        [sys.executable, str(FPGA / 'fake_board.py'), '--endpoint', str(endpoint),
         '--image', image, '--tag', tag, '--profile', profile, '--log', str(log)],
        cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    for _ in range(200):
        if endpoint.exists():
            break
        if proc.poll() is not None:
            raise AssertionError(proc.stderr.read())
        time.sleep(0.01)
    else:
        proc.kill()
        raise AssertionError('fake service did not bind')
    return proc, endpoint, log


class ProviderEndToEnd(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory(dir='/tmp/opencode')
        self.tmp = Path(self.tmpdir.name)
        self.lib, self.client = build(self.tmp)

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_real_matmul_calls_pass_the_fake_board(self):
        proc, endpoint, log = start_service(self.tmp)
        try:
            env = dict(os.environ, RKFPGA_ENDPOINT=str(endpoint),
                       RKFPGA_IMAGE_SHA256=IMAGE, RKFPGA_SOURCE_TAG=TAG,
                       LD_LIBRARY_PATH=str(self.tmp))
            run = subprocess.run([str(self.client)], env=env, capture_output=True,
                                 text=True, timeout=30)
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            self.assertIn('RESULT: PASS', run.stdout)
            for name in ('m1_n16_k32', 'm1_n16_k32_changed_input',
                         'm2_n32_k64', 'prepared_first', 'prepared_reuse'):
                self.assertIn(f'{name}: PASS', run.stdout)
            self.assertIn('compact_rejects_n_below_k: PASS', run.stdout)
        finally:
            proc.communicate(timeout=10)
        data = json.loads(log.read_text())
        self.assertEqual(len(data['submissions']), 5)
        for record in data['submissions']:
            self.assertEqual(record['amount'], 45)
            self.assertEqual(record['body_qwords'], 45)
            self.assertEqual(record['words'][-1], '00810000000d0008')
        self.assertEqual(data['submissions'][0]['shape'],
                         {'rows': 1, 'input_channels': 32, 'output_channels': 32})
        self.assertEqual(data['submissions'][2]['shape'],
                         {'rows': 2, 'input_channels': 64, 'output_channels': 32})
        # The C encoder must be byte-identical to the Python reference, not
        # merely contract-shaped.
        from ci.llama.compact_writer import encode
        record = data['submissions'][0]
        bases = record['bases']
        expected = encode(1, 16, 32, bases['input'], bases['weight'],
                          bases['output'], 'fp32')
        self.assertEqual(record['words'], [f'{word:016x}' for word in expected])
        # The second call uses changed activations but the same identity
        # weights; a cached/replayed output would keep the first result.
        self.assertNotEqual(data['submissions'][0]['output'],
                            data['submissions'][1]['output'])

    def check_cache(self, profile):
        proc, endpoint, log = start_service(self.tmp, profile=profile)
        try:
            env = dict(os.environ, RKFPGA_ENDPOINT=str(endpoint),
                       RKFPGA_IMAGE_SHA256=IMAGE, RKFPGA_SOURCE_TAG=TAG,
                       RKFPGA_CACHE_STRESS='1', LD_LIBRARY_PATH=str(self.tmp))
            subprocess.run([str(self.client)], env=env, check=True, timeout=120)
        finally:
            proc.communicate(timeout=10)
        jobs = json.loads(log.read_text())['submissions']
        self.assertEqual(jobs[4]['output'], [-x for x in jobs[0]['output']])
        return [job['weight_upload'] for job in jobs]

    def test_resident_tiles_evict_before_workspace_exhaustion(self):
        self.assertEqual(self.check_cache('ddr-small'), list(range(5)))

    def test_ch1_keeps_tiles_beyond_old_window(self):
        self.assertEqual(self.check_cache('ddr'), [0, 1, 2, 3, 0])

    def test_tiled_ddr_profile_passes_large_shapes(self):
        ddr_image = 'd627b7155c4a4ad6b948424fbd28240a666ea6071bfe8c5d5b19f7da051b0031'
        ddr_tag = '5e99f881'
        proc, endpoint, log = start_service(
            self.tmp, image=ddr_image, tag=ddr_tag, profile='ddr')
        try:
            env = dict(os.environ, RKFPGA_ENDPOINT=str(endpoint),
                       RKFPGA_IMAGE_SHA256=ddr_image, RKFPGA_SOURCE_TAG=ddr_tag,
                       RKFPGA_TILED='1', LD_LIBRARY_PATH=str(self.tmp))
            run = subprocess.run([str(self.client)], env=env, capture_output=True,
                                 text=True, timeout=120)
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            self.assertIn('RESULT: PASS', run.stdout)
            for name in ('signed_fraction', 'm1_n32_k4096', 'm2_n96_k64_split_n',
                         'm512_n32_k64', 'm1_n37_k33_padded',
                         'prepared_n80_k64', 'prepared_n80_k64_reuse'):
                self.assertIn(f'{name}: PASS', run.stdout)
        finally:
            proc.communicate(timeout=10)
        data = json.loads(log.read_text())
        self.assertGreaterEqual(len(data['submissions']), 12)
        self.assertTrue(all(item['amount'] == 45 for item in data['submissions']))
        self.assertTrue(all(item.get('ack') for item in data['submissions']))
        first, tail, reused, reused_tail = data['submissions'][-4:]
        self.assertNotEqual(first['weight_upload'], tail['weight_upload'])
        for old, new in ((first, reused), (tail, reused_tail)):
            self.assertEqual(old['weight_upload'], new['weight_upload'])
        self.assertNotEqual(first['output'], reused['output'])
        # The identity matrix has only zero rows beyond K=64.
        self.assertEqual(tail['output'], reused_tail['output'])
        from ci.llama.compact_writer import encode
        # Every task must match the Python encoder for its own shape.
        for record in data['submissions']:
            bases = record['bases']
            shape = record['shape']
            expected = encode(shape['rows'], shape['output_channels'],
                              shape['input_channels'], bases['input'],
                              bases['weight'], bases['output'], 'fp16')
            self.assertEqual(record['words'], [f'{word:016x}' for word in expected])
        self.assertIn('input_channels": 4096', log.read_text())

    def test_wrong_image_tag_fails_before_submission(self):
        proc, endpoint, log = start_service(self.tmp, tag='deadbeef')
        try:
            env = dict(os.environ, RKFPGA_ENDPOINT=str(endpoint),
                       RKFPGA_IMAGE_SHA256=IMAGE, RKFPGA_SOURCE_TAG=TAG,
                       LD_LIBRARY_PATH=str(self.tmp))
            run = subprocess.run([str(self.client)], env=env,
                                 capture_output=True, text=True, timeout=10)
            self.assertNotEqual(run.returncode, 0)
            self.assertIn('open:', run.stderr)
        finally:
            proc.communicate(timeout=10)
        self.assertFalse(log.exists())

    def test_missing_endpoint_fails_closed(self):
        env = dict(os.environ, RKFPGA_ENDPOINT=str(self.tmp / 'absent.sock'),
                   RKFPGA_IMAGE_SHA256=IMAGE, RKFPGA_SOURCE_TAG=TAG,
                   LD_LIBRARY_PATH=str(self.tmp))
        run = subprocess.run([str(self.client)], env=env, capture_output=True,
                             text=True, timeout=10)
        self.assertNotEqual(run.returncode, 0)
        self.assertIn('open:', run.stderr)


if __name__ == '__main__':
    unittest.main()
