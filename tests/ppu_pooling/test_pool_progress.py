"""Exercise the real page-15 command gate, stalled leaves and registered acks."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from tools.ppu.run_pool_corpus import ROOT, fixture_inputs, byte_hex


@unittest.skipUnless(shutil.which('iverilog') and shutil.which('vvp'), 'needs Icarus')
class PoolProgress(unittest.TestCase):
    def test_progress_and_handshakes(self):
        fixture = fixture_inputs('int8_avg_q16_k3x3_valid_c16_h3w3')
        rtl = ROOT / 'rtl/ppu'
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            (work / 'cmd.hex').write_text(byte_hex(fixture['patched'], 256))
            subprocess.run([
                'iverilog', '-g2012', '-s', 'tb_pool_progress', '-o', 'sim',
                ROOT / 'tests/tb_pool_progress.sv', rtl / 'rk_ppu_pool_corpus_axi.sv',
                rtl / 'rk_ppu_pool_corpus_case.sv', rtl / 'rk_ppu_pool_i8_avg.sv',
                rtl / 'rk_ppu_pool_avg_q16_i8_c16_k3x3.sv',
                rtl / 'rk_ppu_pool_max_k1s1_i8_c32.sv',
            ], cwd=work, check=True, timeout=30)
            subprocess.run(['vvp', 'sim'], cwd=work, check=True, timeout=30)
