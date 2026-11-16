#!/usr/bin/env python3
"""Donor-vs-device-stream comparison for the depthwise split-task vendor cases.

Reconstructs, from the pinned donor source alone, the 52-QWORD command stream
the vendor job submits for one task of the depthwise double submit, and
compares it word by word against the device-executed stream reconstructed from
the frozen vendor bundle plus the device capture's recorded DMA addresses. It
also checks the device-captured weight/input buffer prefixes against the
donor's seed-42 packed tensors, which pins the depthwise-spatial weight layout
(``_pack_dw_spatial_major``) and the non-NHWC c2=8 input packing the device
consumed.

The case pair ``conv_depthwise_3x3_c3_oc3_h11w28_task0/_task1`` stays in
``VENDOR_NEGATIVE_BUNDLES``: ``decode()`` rejects the stream with code 2
(``CNA CVT_CON0 is not the captured packing-family mode`` -- the donor emits
CVT_CON0=0x01, CVT_BYPASS only, which is outside the conv_simple family's
captured packing-family set) and the RTL decoder rejects it with the same
code. This tool pins the exact pattern that rejection refers to, so a future
extension (after an oracle-verified re-capture) has a stream-verified donor
evidence chain.

Chain (all inputs verbatim; nothing is re-derived):
  1. Donor /home/a/rk3588/examples/conv_legacy.py, pinned: its SHA-256 must
     equal the vendor family manifest's ``source_example_sha256``. Imported
     side-effect-free exactly as in compare_legacy_vendor_donor.py (module-
     level device statements at lines 198-205 skipped). ``make_conv2d_regs(
     batch=1, in_c=3, in_h=11, in_w=28, out_c=3, kh=3, kw=3, in_dma, wt_dma,
     out_dma, groups=3, out_fp16=True)`` (shape taken from the manifest's
     ``source_shape_parameters``) reproduces the donor's non-PC-chain direct
     submit path at lines 797-805, which passes exactly these arguments: the
     single tile (0, in_h) from ``_conv_tiles`` (is_spatial -> no PC chain),
     the three buffer DMA addresses, ``groups=3`` and
     ``out_fp16=hw_out_fp16``; line 655 forces ``hw_out_fp16`` true (is_spatial
     and p["is_depthwise"]). It returns the 47 register QWORDs. The three DMA
     address words carry the raw dma address in bits [47:16] (donor lines
     525/535/553).
  2. The terminal single-task PC tail (PC_BASE 0, PC_REGISTER_AMOUNTS 0,
     VERSION 0, OPERATION_ENABLE (6<<1)|1 = 0x0d) plus the documented zero
     parity pad word (vendor descriptor ``parity_pad_qwords: 1``) -> 52 QWORDs
     total. The source submits the task twice: ``_direct_submit_repeat``
     (lines 437-445) returns 2 for depthwise spatial, so the 832-byte
     two-task evidence regcmd is the 52-word stream repeated; the tool checks
     that task0+task1 is byte-identical to it and that the two split halves
     are byte-identical to each other.
  3. Device-executed stream = bundle ``regcmd.bin`` (canonical pre-patch
     stream) + the job's value32 patches (QWORD bits [47:16] replaced by the
     32-bit dma address at regcmd_index 18/24/32) with the addresses from the
     frozen device capture (input 4096, weight 12288, output 16384).
     Reconstructing it must reproduce the device capture's recorded
     ``hashes.command_stream.sha256`` exactly.
  4. (1)+(2) is compared against (3) word by word.
  5. Data plane: the donor's seed-42 tensors (line 657) built exactly as
     ``run_conv2d`` does (input first, then weight), the depthwise
     ``weight_full`` diagonal expansion (lines 668-671), packed as
     ``pack_conv_weights_for_shape`` -> ``_pack_dw_spatial_major`` (lines
     319-327, [blocks][kh][kw][c2_out=8] -> 144 B) and
     ``_pack_conv_input_fp16`` (lines 341-350, non-NHWC c2=8 -> 4928 B) are
     compared against the leading bytes of the bundle's ``weight.bin`` and
     ``input.bin``.

Usage:
    python3 tools/conv/compare_depthwise_vendor_donor.py [--case CASE]
                                                         [--donor PATH]

Exit codes: 0 all words and data prefixes match; 1 a mismatch; 2
missing/invalid inputs.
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
DONOR_CANDIDATES = (Path('/home/a/rk3588/examples/conv_legacy.py'),)
DEFAULT_CASE = 'conv_depthwise_3x3_c3_oc3_h11w28_task0'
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
    ns = {'__name__': 'cl', '__file__': str(path)}
    body = ast.parse(path.read_text()).body
    # The pinned donor opens the device card and maps the five DMA buffers at
    # module level (lines 198-205). Skip exactly those assignments; every
    # other top-level statement (imports, constants, ctypes structures, the
    # reg class, function definitions) is pure and exec'd verbatim.
    device_targets = {'fd', 'task_map', 'regcmd_map', 'input_map',
                      'weight_map', 'output_map', 'npu_tasks', 'npu_regcmd'}
    skipped = []
    for node in body:
        if isinstance(node, ast.Assign):
            names = []
            for target in node.targets:
                if isinstance(target, ast.Name):
                    names.append(target.id)
                elif isinstance(target, ast.Tuple):
                    names.extend(e.id for e in target.elts
                                 if isinstance(e, ast.Name))
            if any(name in device_targets for name in names):
                skipped.append(node.lineno)
                continue
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
            skipped.append(node.lineno)
            continue
        exec(compile(ast.Module(body=[node], type_ignores=[]),
                     str(path), 'exec'), ns)
    if skipped != [198, 199, 200, 201, 202, 203, 204, 205]:
        raise ValueError(
            f'donor module-level device statements at lines {skipped}; '
            'expected exactly [198..205] (os.open + mem_allocate + casts)')
    for name in ('reg', 'E', 'make_conv2d_regs', '_conv_params',
                 'pack_conv_weights_for_shape', '_pack_conv_input_fp16'):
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
    cl = load_donor(donor_path, entry['source_example_sha256'])
    reg, E = cl['reg'], cl['E']

    shape = entry['source_shape_parameters']
    bundle_dir = BUNDLES / args.case
    job = json.loads((bundle_dir / 'job.json').read_text())
    device_dir = find_device_dir(args.case)
    capture = json.loads((device_dir / 'capture.json').read_text())
    addrs = capture['addresses']['buffers']
    for buffer_name in ('input', 'weight', 'output'):
        if buffer_name not in addrs:
            raise ValueError(f'device capture lacks buffer {buffer_name}')

    # --- 0. split-pair invariants ------------------------------------------
    base = args.case.rsplit('_task0', 1)[0]
    sibling_dir = BUNDLES / (base + '_task1')
    evidence_dir = BUNDLES / base / 'evidence'
    t0 = (bundle_dir / 'regcmd.bin').read_bytes()
    t1 = (sibling_dir / 'regcmd.bin').read_bytes()
    ev = (evidence_dir / 'regcmd.bin').read_bytes()
    ev_job = json.loads((evidence_dir / 'job.json').read_text())
    ok = True
    print(f'case                          : {args.case}')
    print(f'pair byte-identical           : '
          f'{t0 == t1} (both sha256 {sha(bundle_dir / "regcmd.bin")[:16]}...)')
    ok = ok and t0 == t1
    print(f'task0+task1 == evidence       : {ev == t0 + t1} '
          f'(evidence {len(ev)} B, two-task descriptors '
          f'{[t["regcmd_offset_words"] for t in ev_job["tasks"]]}-'
          f'{[t["regcmd_offset_words"] + t["regcmd_words"] for t in ev_job["tasks"]]} words)')
    ok = ok and ev == t0 + t1
    print()

    # --- 1. donor stream ----------------------------------------------------
    # run_conv2d direct path (donor lines 797-805): single tile (0, in_h)
    # (is_spatial -> no PC chain, _conv_tiles), out_fp16=hw_out_fp16=True
    # (line 655). No out_width_stride_override, no full_data_bank on this
    # path: the p["out_width_stride"]/data_bank defaults apply.
    regs = cl['make_conv2d_regs'](
        shape['batch'], shape['in_c'], shape['in_h'], shape['in_w'],
        shape['out_c'], shape['kh'], shape['kw'],
        addrs['input'], addrs['weight'], addrs['output'],
        groups=shape['groups'], out_fp16=True)
    # Terminal single-task tail (enable_npu_units, next_offset is None) and
    # the documented zero parity pad word.
    tail = [
        E(reg.PC_REG, reg.PC_BASE_ADDRESS, 0),
        E(reg.PC_REG, reg.PC_REGISTER_AMOUNTS, 0),
        E(reg.VERSION, 0, 0),
        E(reg.PC, reg.OPERATION_ENABLE, (6 << 1) | 1),
    ]
    donor = list(regs) + tail + [E(0, 0, 0)]
    if len(regs) != 47 or len(donor) != 52:
        raise ValueError(f'donor stream is {len(regs)}+{len(donor) - 47} '
                         f'QWORDs, not 47+5=52')
    print(f'donor                         : {donor_path}')
    print(f'donor sha256                  : {sha(donor_path)} (== pinned)')

    # --- 2. device-executed stream ------------------------------------------
    bundle = t0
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
    print(f'reconstructed device stream   : {recon}')
    print(f'recorded device capture hash  : {recorded}')
    if recon != recorded:
        print('FATAL: reconstruction does not match the device capture record')
        return 2
    print('device-stream reconstruction  : MATCH')
    print()

    # --- 3. word-by-word ------------------------------------------------------
    addr_names = {getattr(reg, n): n for n in dir(reg)
                  if n.isupper() and n not in ('RDMA', 'PC', 'PC_REG',
                                                'VERSION')}
    targets = {reg.RDMA: 'RDMA', reg.PC: 'PC', reg.PC_REG: 'PC_REG',
               reg.VERSION: 'VERSION', reg.DPU: 'DPU', reg.CNA: 'CNA'}
    dev_words = list(struct.unpack(f'<{len(dev_stream) // 8}Q', dev_stream))
    ok = ok and len(dev_words) == 52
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

    # --- 4. data plane: donor seed-42 packed tensors vs bundle buffers -------
    np = cl['np']
    np.random.seed(42)
    input_nchw = np.random.uniform(
        -2, 2, (shape['batch'], shape['in_c'], shape['in_h'], shape['in_w'])
    ).astype(np.float16)
    weight_nchw = np.random.uniform(
        -2, 2, (shape['out_c'], shape['weight_in_c'], shape['kh'],
                shape['kw'])
    ).astype(np.float16)
    # run_conv2d depthwise branch (donor lines 668-671): diagonal kernel
    # expansion, one 3x3 kernel per output channel.
    weight_full = np.zeros((shape['out_c'], shape['in_c'], shape['kh'],
                           shape['kw']), dtype=np.float16)
    for oc in range(shape['out_c']):
        weight_full[oc, oc] = weight_nchw[oc, 0]
    p = cl['_conv_params'](shape['batch'], shape['in_c'], shape['in_h'],
                          shape['in_w'], shape['out_c'], shape['kh'],
                          shape['kw'], shape['groups'])
    wt_flat = cl['pack_conv_weights_for_shape'](
        weight_full, shape['out_c'], shape['in_c'], shape['kh'],
        shape['kw'], p['align_c'], shape['groups'])
    # Single tile (0, in_h): the per-batch 3-D tile is input_nchw[0] exactly.
    in_flat = cl['_pack_conv_input_fp16'](input_nchw[0], p).view(np.uint16)
    donor_weight_bytes = (shape['kh'] * shape['kw'] * p['align_c']
                          * 2)  # is_depthwise: per-kernel == total
    if wt_flat.nbytes != donor_weight_bytes:
        raise ValueError(f'donor weight pack is {wt_flat.nbytes} B, not '
                         f'{donor_weight_bytes} (kh*kw*align_c*2)')

    for fname, flat, nbytes in (
            ('weight.bin', wt_flat, wt_flat.nbytes),
            ('input.bin', in_flat, in_flat.nbytes)):
        blob = (bundle_dir / fname).read_bytes()
        if sha(bundle_dir / fname) != entry['hashes'][fname]:
            raise ValueError(f'bundle {fname} does not match the '
                             f'manifest hash')
        prefix = flat.tobytes()
        match = blob[:nbytes] == prefix
        ok = ok and match
        tail_zero = blob[nbytes:] == b'\x00' * len(blob[nbytes:])
        print(f'{fname:<10} donor prefix {nbytes} B '
              f'{"MATCH" if match else "MISMATCH"}'
              f' (bundle tail {len(blob) - nbytes} B '
              f'{"all zero" if tail_zero else "NOT all zero"})')
    print()

    if ok:
        print('RESULT: ALL 52 QWORDS AND DATA PREFIXES MATCH '
              '(donor == device-executed stream and buffers)')
        return 0
    print('RESULT: MISMATCHES PRESENT')
    return 1


if __name__ == '__main__':
    sys.exit(main())
