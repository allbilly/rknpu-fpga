"""Build/install gate for the FPGA freerknpu package and test-matmul binary.

This is the package the llama.cpp adapter consumes. The test installs it,
starts the loopback service and runs the installed `test-matmul rknpu-fpga`,
so a broken CMake export or binary name fails before CI wiring.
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


class Package(unittest.TestCase):
    def test_package_installs_and_runs_through_loopback(self):
        header = FREERKNPU / 'include/freerknpu.h'
        if not header.is_file():
            self.skipTest(f'missing {header}')
        with tempfile.TemporaryDirectory(dir='/tmp/opencode') as tmp:
            root = Path(tmp)
            build, prefix = root / 'build', root / 'install'
            subprocess.run(['cmake', '-S', str(FPGA), '-B', str(build),
                            f'-DCMAKE_INSTALL_PREFIX={prefix}',
                            f'-DFREERKNPU_HEADER={header}'],
                           check=True, capture_output=True, text=True)
            subprocess.run(['cmake', '--build', str(build), '-j4'],
                           check=True, capture_output=True, text=True)
            subprocess.run(['cmake', '--install', str(build)],
                           check=True, capture_output=True, text=True)
            self.assertTrue((prefix / 'bin/test-matmul').is_file())
            version = next((prefix / 'lib').glob('cmake/freerknpu/freerknpuConfigVersion.cmake'),
                           None) or next((prefix / 'lib64').glob(
                               'cmake/freerknpu/freerknpuConfigVersion.cmake'), None)
            self.assertIsNotNone(version)
            self.assertIn('PACKAGE_VERSION "0.2.1"', version.read_text())
            self.assertIn('PACKAGE_VERSION_EXACT', version.read_text())

            endpoint = root / 'service.sock'
            service = subprocess.Popen(
                [sys.executable, str(ROOT / 'tools/host/fpga_service.py'),
                 '--loopback', '--endpoint', str(endpoint), '--image', IMAGE,
                 '--source-tag', TAG, '--out', str(root / 'out')],
                cwd=ROOT, env=dict(os.environ, PYTHONDONTWRITEBYTECODE='1'),
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            try:
                for _ in range(300):
                    if endpoint.exists():
                        break
                    if service.poll() is not None:
                        self.fail(service.stderr.read())
                    time.sleep(0.01)
                env = dict(os.environ, RKFPGA_ENDPOINT=str(endpoint),
                           RKFPGA_IMAGE_SHA256=IMAGE, RKFPGA_SOURCE_TAG=TAG,
                           LD_LIBRARY_PATH=f'{prefix}/lib:{prefix}/lib64')
                run = subprocess.run([str(prefix / 'bin/test-matmul'), 'rknpu-fpga'],
                                     env=env, capture_output=True, text=True,
                                     timeout=30)
                self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
                self.assertIn('RESULT: PASS', run.stdout)
            finally:
                service.communicate(timeout=10)
            log = json.loads((root / 'out/loopback.json').read_text())
            self.assertEqual(len(log['submissions']), 5)
            self.assertTrue(all(not item['hardware_accessed']
                                for item in log['submissions']))


if __name__ == '__main__':
    unittest.main()
