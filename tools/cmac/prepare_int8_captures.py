#!/usr/bin/env python3
"""Copy and hash-check the two captured RK3588 INT8 conv-simple cases.

This reads the main workspace capture artifacts read-only.  It never opens a
device, submits a job, programs the FPGA or edits the source tree.  The copied
bytes are build inputs, not committed evidence.
"""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from evidence import ROOT, timestamp

CASES = {
    'simple_conv_int8_5x5_c8_h8_w8_oc32': (
        'conv-simple-20261105T215921Z',
        ('input.bin', 'weight.bin', 'bias.bin', 'expected.bin'),
    ),
    'simple_conv_int8_depthwise_3x3_c64_h8_w8_oc64_g64': (
        'conv-simple-20261105T215921Z',
        ('input.bin', 'weight.bin', 'bias.bin', 'expected.bin'),
    ),
}


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--source', type=Path,
               default=Path('/home/fedora/rknpu-fpga/build/rk3588-example-captures'))
p.add_argument('--out', type=Path,
               default=ROOT / 'build/rknpu-int8-cmac/captures')
a = p.parse_args()
source = a.source.resolve()
out = a.out.resolve()
out.mkdir(parents=True, exist_ok=False)

manifest = json.loads((source / 'conv-simple/manifest.json').read_text())
records = {c['case']: c for c in manifest['cases']}
provenance = {
    'status': 'PASS_INT8_CAPTURE_COPY',
    'created_utc': timestamp(),
    'source_root': str(source),
    'source_manifest_sha256': sha256(source / 'conv-simple/manifest.json'),
    'cases': {},
    'scope': ('Captured RK3588 Rocket conv-simple INT8 outputs; copied read-only. '
              'No board access, FPGA execution, or oracle substitution.'),
}
for case, (run, files) in CASES.items():
    rec = records.get(case)
    if rec is None or rec.get('status') != 'READY':
        raise SystemExit(f'{case}: missing READY manifest record')
    case_src = source / 'conv-simple/cases' / case
    run_src = source / 'results' / run / 'conv-simple' / case
    if not run_src.is_dir():
        raise SystemExit(f'{case}: missing result directory {run_src}')
    dest = out / case
    dest.mkdir()

    hashes = {}
    for name in files:
        src = case_src / name
        expected = rec['hashes'].get(name)
        if expected is None:
            raise SystemExit(f'{case}: manifest has no hash for {name}')
        actual = sha256(src)
        if actual != expected:
            raise SystemExit(f'{case}/{name}: hash {actual} != manifest {expected}')
        shutil.copy2(src, dest / name)
        hashes[name] = actual

    for name in ('out.bin', 'capture.json'):
        src = run_src / name
        if not src.is_file():
            raise SystemExit(f'{case}: missing captured {name}')
        shutil.copy2(src, dest / name)
        hashes[name] = sha256(src)

    capture = json.loads((dest / 'capture.json').read_text())
    if capture.get('status') != 'OK' or capture.get('submit_ret') != 0:
        raise SystemExit(f'{case}: capture was not a successful submit')
    if capture.get('errors') or capture.get('cleanup_errors'):
        raise SystemExit(f'{case}: capture reported errors')
    output_records = [b for b in capture.get('buffers', []) if b.get('name') == 'out']
    if len(output_records) != 1 or output_records[0].get('output_sha256') != hashes['out.bin']:
        raise SystemExit(f'{case}: capture output hash does not match out.bin')
    provenance['cases'][case] = dict(
        source_case_dir=str(case_src),
        source_result_dir=str(run_src),
        hashes=hashes,
        capture=capture,
        manifest=dict(
            shape=rec['shape'],
            dtype=rec['dtype'],
            layout=rec['layout'],
            oracle=rec['oracle'],
            expected_bytes=rec['oracle'].get('expected_bytes'),
            output_buffer_bytes=rec['layout'].get('output_buffer_bytes'),
        ),
    )

(out / 'provenance.json').write_text(json.dumps(provenance, indent=2) + '\n')
print('PASS INT8 capture copy', len(provenance['cases']), 'cases', out)
