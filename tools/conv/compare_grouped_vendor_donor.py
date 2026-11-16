#!/usr/bin/env python3
"""Donor-vs-device-stream comparison for conv_grouped_3x3_c4_oc4_g2_h5w5.

Reconstructs, from the pinned donor source alone, the 52-QWORD command stream
the vendor job submits, and compares it word by word against the
device-executed stream reconstructed from the frozen vendor bundle plus the
device capture's recorded DMA addresses.

Chain (all inputs verbatim; nothing is re-derived):
  1. Donor /home/a/rk3588/examples/conv_gemm.py, pinned: its SHA-256 must
     equal the vendor family manifest's ``source_example_sha256``. Imported
     side-effect-free: every top-level statement is exec'd except the single
     module-level device call ``open_npu_context()`` (donor line 205, the
     only module-level call in the file; the main flow sits under the
     ``__main__`` guard at line 1183). ``make_conv2d_regs(batch=1, in_c=4,
     in_h=5, in_w=5, out_c=4, kh=3, kw=3, in_dma, wt_dma, out_dma, groups=2)``
     (shape taken from the manifest's ``source_shape_parameters``) returns the
     47 register QWORDs. The three DMA address words carry the raw dma
     address in bits [47:16] (donor lines 523/533/551).
  2. The terminal single-task PC tail from ``enable_npu_units`` with
     ``next_offset is None`` (donor lines 748-755: PC_BASE 0,
     PC_REGISTER_AMOUNTS 0, VERSION 0, ENABLE (6<<1)|1 = 0x0d) plus the
     documented zero parity pad word (vendor descriptor
     ``parity_pad_qwords: 1``) -> 52 QWORDs total.
  3. Device-executed stream = bundle ``regcmd.bin`` (canonical pre-patch
     stream; the three DMA words hold placeholder ``dma<<16``) + the job's
     value32 patches (``rocket_run.py`` semantics: QWORD bits [47:16]
     replaced by the 32-bit dma address) with the addresses from the frozen
     device capture. Reconstructing it must reproduce the device capture's
     recorded ``hashes.command_stream.sha256`` exactly.
  4. (1)+(2) is compared against (3) word by word. A nonzero exit code means
     the donor no longer reproduces the captured stream.

Usage:
    python3 tools/conv/compare_grouped_vendor_donor.py [--case CASE]
                                                       [--donor PATH]

Exit codes: 0 all words match; 1 word mismatch; 2 missing/invalid inputs.
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BUNDLES = ROOT / 'build/rk3588-example-captures/conv-gemm-vendor/cases'
RESULTS = ROOT / 'build/rk3588-example-captures/results'
FAMILY_MANIFEST = (ROOT / 'build/rk3588-example-captures/'
                  'conv-gemm-vendor/manifest.json')
FIXTURES = ROOT / 'tests/conv/fixtures'
DONOR_CANDIDATES = (Path('/home/a/rk3588/examples/conv_gemm.py'),)
DEFAULT_CASE = 'conv_grouped_3x3_c4_oc4_g2_h5w5'
U64 = 0xFFFFFFFFFFFFFFFF
VALUE32_MASK = 0x0000FFFFFFFF0000  # rocket_run.py PATCH_MASKS['value32']


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_donor(path: Path, pinned_sha: str):
    """Side-effect-free verbatim import of the pinned donor source."""
    actual = sha(path)
    if actual != pinned_sha:
        raise ValueError(
            f'donor {path} sha256 {actual} != pinned {pinned_sha}')
    ns = {'__name__': 'cg', '__file__': str(path)}
    body = ast.parse(path.read_text()).body
    skipped = []
    for node in body:
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
            # Line 205: open_npu_context() - the file's only module-level
            # call; it would open /dev/dri/card1. Skip it, nothing else.
            skipped.append(node.lineno)
            continue
        exec(compile(ast.Module(body=[node], type_ignores=[]),
                     str(path), 'exec'), ns)
    if skipped != [205]:
        raise ValueError(
            f'donor module-level call statements at lines {skipped}; '
            'expected exactly [205] (the pinned open_npu_context() call)')
    for name in ('reg', 'E', 'make_conv2d_regs'):
        if name not in ns:
            raise ValueError(f'donor no longer defines {name}')
    return ns


def find_device_dir(case: str) -> Path:
    dirs = []
    for candidate in sorted(RESULTS.glob('conv-gemm-vendor-*')):
        directory = candidate / 'conv-gemm-vendor' / case
        if (directory / 'capture.json').is_file():
            dirs.append(directory)
    if len(dirs) != 1:
        raise ValueError(f'expected exactly one device capture for {case}, '
                         f'found {len(dirs)}')
    return dirs[0]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__.splitlines()[0])
    parser.add_argument('--case', default=DEFAULT_CASE)
    parser.add_argument('--donor', type=Path, default=None)
    args = parser.parse_args(argv)

    manifest = json.loads(FAMILY_MANIFEST.read_text())
    entry = next((c for c in manifest['cases'] if c['case'] == args.case),
                 None)
    if entry is None:
        raise ValueError(f'case {args.case} not in the family manifest')
    if entry.get('status') != 'READY':
        raise ValueError(f'case status is {entry.get("status")}, not READY')

    donor_path = args.donor
    if donor_path is None:
        donor_path = next((p for p in DONOR_CANDIDATES if p.is_file()), None)
        if donor_path is None:
            donor_path = Path(entry['source_example'])
    cg = load_donor(donor_path, entry['source_example_sha256'])
    reg, E = cg['reg'], cg['E']

    # --- 1. donor stream ----------------------------------------------------
    shape = entry['source_shape_parameters']
    bundle_dir = BUNDLES / args.case
    job = json.loads((bundle_dir / 'job.json').read_text())
    device_dir = find_device_dir(args.case)
    capture = json.loads((device_dir / 'capture.json').read_text())
    addrs = capture['addresses']['buffers']
    for buffer_name in ('input', 'weight', 'output'):
        if buffer_name not in addrs:
            raise ValueError(f'device capture lacks buffer {buffer_name}')

    regs = cg['make_conv2d_regs'](
        shape['batch'], shape['in_c'], shape['in_h'], shape['in_w'],
        shape['out_c'], shape['kh'], shape['kw'],
        addrs['input'], addrs['weight'], addrs['output'],
        groups=shape['groups'])
    # Terminal single-task tail (enable_npu_units, next_offset is None) and
    # the documented zero parity pad word.
    tail = [
        E(reg.PC_REG, reg.PC_BASE_ADDRESS, 0),
        E(reg.PC_REG, reg.PC_REGISTER_AMOUNTS, 0),
        E(reg.VERSION, 0, 0),
        E(reg.PC, reg.OPERATION_ENABLE, (6 << 1) | 1),
    ]
    donor = list(regs) + tail + [E(0, 0, 0)]
    if len(donor) != 52:
        raise ValueError(f'donor stream is {len(donor)} QWORDs, not 52')

    # --- 2. device-executed stream ------------------------------------------
    bundle = (bundle_dir / 'regcmd.bin').read_bytes()
    if sha(bundle_dir / 'regcmd.bin') != entry['hashes']['regcmd.bin']:
        raise ValueError('bundle regcmd.bin does not match the manifest hash')
    data = bytearray(bundle)
    for p in job['patches']:
        if p['kind'] != 'value32':
            raise ValueError(f'unsupported patch kind {p["kind"]}')
        i, dma = p['regcmd_index'], addrs[p['buffer']]
        qword, = struct.unpack_from('<Q', data, i * 8)
        qword = (qword & ~VALUE32_MASK & U64) | ((dma & 0xFFFFFFFF) << 16)
        struct.pack_into('<Q', data, i * 8, qword)
    dev_stream = bytes(data)
    recorded = capture['hashes']['command_stream']['sha256']
    recon = hashlib.sha256(dev_stream).hexdigest()
    print(f'case                          : {args.case}')
    print(f'donor                         : {donor_path}')
    print(f'donor sha256                  : {sha(donor_path)} (== pinned)')
    print(f'reconstructed device stream   : {recon}')
    print(f'recorded device capture hash  : {recorded}')
    if recon != recorded:
        print('FATAL: reconstruction does not match the device capture record')
        return 2
    print('device-stream reconstruction  : MATCH')

    fixture_regcmd = FIXTURES / args.case / 'regcmd.bin'
    if fixture_regcmd.is_file():
        print(f'fixture regcmd == bundle    : '
              f'{fixture_regcmd.read_bytes() == bundle} '
              f'(fixture sha256 {sha(fixture_regcmd)[:16]}...)')
    print()

    # --- 3. word-by-word ------------------------------------------------------
    addr_names = {getattr(reg, n): n for n in dir(reg)
                  if n.isupper() and n not in ('RDMA', 'PC', 'PC_REG',
                                                'VERSION')}
    targets = {reg.RDMA: 'RDMA', reg.PC: 'PC', reg.PC_REG: 'PC_REG',
               reg.VERSION: 'VERSION', reg.DPU: 'DPU', reg.CNA: 'CNA'}
    dev_words = list(struct.unpack(f'<{len(dev_stream) // 8}Q', dev_stream))
    ok = len(dev_words) == 52
    for i, (d, c) in enumerate(zip(donor, dev_words)):
        dt, dv, da = d >> 48, (d >> 16) & 0xFFFFFFFF, d & 0xFFFF
        match = d == c
        ok = ok and match
        # Mark the documented relocation seams by index from the job itself.
        note = ('  [value32 seam]'
                if any(p['regcmd_index'] == i for p in job['patches'])
                else '')
        name = addr_names.get(da, f'0x{da:04x}')
        print(f'w{i:02d} {targets.get(dt, dt):>5} 0x{da:04x} {name:<20} '
              f'donor=0x{dv:08x} device=0x{c >> 16 & 0xFFFFFFFF:08x} '
              f'{"OK" if match else "MISMATCH"}{note}')
    print()
    if ok:
        print('RESULT: ALL 52 QWORDS MATCH (donor == device-executed stream)')
        return 0
    print('RESULT: MISMATCHES PRESENT')
    return 1


if __name__ == '__main__':
    sys.exit(main())
