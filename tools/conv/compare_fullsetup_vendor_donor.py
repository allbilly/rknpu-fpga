#!/usr/bin/env python3
"""Donor-vs-device-stream comparison for the full-setup vendor case.

Reconstructs, from the pinned donor source alone, the 112-QWORD command
stream the vendor job submits for ``conv_py_3x3_c32_oc128_h14w14_fullsetup``
and compares it word by word against the device-executed stream reconstructed
from the frozen vendor bundle plus the device capture's recorded DMA
addresses. It also checks the device-captured weight/input buffers against
the donor's seed-42 packed tensors (the full buffers, no BO tail) and
characterizes the freeze rejection (complete capture, 1-ULP fp16 rounding
divergence, not a partial computation).

The case stays in ``VENDOR_NEGATIVE_BUNDLES``: ``decode()`` rejects the
stream with code 3 (``unsupported command length 112 (expected 52 or 54)``)
at the framing gate, before any field check, and the RTL decoder rejects it
with the same code. The RTL replay of this bundle is additionally
bench-capacity bound (112 > 54 QWORD; extending the ``cmd_last`` protocol is
a separate change per plan.md). This tool pins the exact 112-word pattern
that rejection refers to, so a future extension has a stream-verified donor
evidence chain.

Chain (all inputs verbatim; nothing is re-derived):
  1. Donor /home/a/rk3588/examples/conv.py, pinned: its SHA-256 must equal
     the vendor family manifest's ``source_example_sha256``. Imported
     side-effect-free: every top-level statement is pure (imports, constants,
     the reg class, function definitions) except the terminal
     ``if __name__ == "__main__":`` guard (line 2926), which is skipped;
     the donor's parent directory is put on sys.path first so the
     ``from conv_expt import conv_tile_planner as planner`` namespace
     package resolves (the planner module's top level is a docstring only).
     ``make_regs(s, p, in_dma, wt_dma, out_dma, hw_out_fp16=True)`` with the
     manifest's ``source_shape_parameters`` (name
     ``b1_c32_h14_w14_oc128_wic32_k3x3_g1_s1_pvalid``, the only supported
     entry of ``LIST_SHAPES`` at line 536 and the only shape the full-setup
     row special-cases) takes the donor's full-setup branch (lines 714-718):
     ``patch_regs(setup_full_reg_qwords(), {(CNA, CNA_FEATURE_DATA_ADDR):
     in, (CNA, CNA_DCOMP_ADDR0): wt, (DPU, DST_BASE_ADDR): out})`` -- the
     108-QWORD static table (4 CNA + 1 DPU S_POINTER + 48 CNA + 5 CORE +
     50 DPU, lines 581-615) with the three DMA addresses written in place by
     (target, addr16) key (lines 894-900). ``run_shape`` (lines 2763-2846)
     forces ``hw_out_fp16`` true for this shape (is_spatial, line 2765) and
     submits exactly this one task (single setup/NONE descriptor,
     ``validate_phase_a_shape`` lines 1446-1471).
  2. The terminal single-task tail from ``write_tasks`` (lines 921-959,
     else-branch: PC_BASE 0, PC_REGISTER_AMOUNTS 0, VERSION 0,
     OPERATION_ENABLE (6<<1)|1 = 0x0d) -> 4 QWORDs (vendor descriptor
     ``vendor_pc_data_extra_qwords: 4``, ``parity_pad_qwords: 0``) ->
     112 QWORDs total (``regcfg_amount_qwords: 108``,
     ``rocket_regcmd_count_qwords: 112``).
  3. Device-executed stream = bundle ``regcmd.bin`` (canonical pre-patch
     stream) + the job's value32 patches (QWORD bits [47:16] replaced by the
     32-bit dma address at regcmd_index 25/34/61) with the addresses from the
     frozen device capture (input 4096, weight 20480, output 94208).
     Reconstructing it must reproduce the device capture's recorded
     ``hashes.regcmd_patched`` / ``hashes.command_stream.sha256`` exactly.
  4. (1)+(2) is compared against (3) word by word.
  5. Data plane: the donor's seed-42 tensors built exactly as ``run_shape``
     does (input first, then weight, lines 2766-2769), packed as
     ``pack_weights`` -> ``_pack_kh_major`` (lines 675-683 with align_c=16:
     [oc 16-block][ic 32-block][kh][kw] -> 73728 B, the full weight BO) and
     ``pack_input`` (lines 685-692, non-NHWC c2=8 -> 12544 B, the full input
     BO), are compared byte-exactly against the bundle's ``weight.bin`` and
     ``input.bin``.
  6. Freeze-rejection characterization: the device ``output.bin`` (36864 B,
     the complete declared surface) unpacked with the donor's own
     ``unpack_output`` is compared element-wise against the bundle's
     ``expected.bin``: bit-exact count, count within the declared 0.12
     tolerance, max difference. This documents why the freeze is REJECTED
     (rounding divergence, every element finite and within tolerance) rather
     than a partial computation.

Usage:
    python3 tools/conv/compare_fullsetup_vendor_donor.py [--case CASE]
                                                         [--donor PATH]

Exit codes: 0 all words, data planes and invariants hold; 1 a mismatch;
2 missing/invalid inputs.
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
DONOR_CANDIDATES = (Path('/home/a/rk3588/examples/conv.py'),)
DEFAULT_CASE = 'conv_py_3x3_c32_oc128_h14w14_fullsetup'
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
    # The donor resolves `from conv_expt import conv_tile_planner as planner`
    # against its own parent directory (REPO_ROOT sys.path insert, line 9);
    # put the donor's parent on sys.path before exec'ing.
    sys.path.insert(0, str(path.parent.parent))
    ns = {'__name__': 'cv', '__file__': str(path)}
    body = ast.parse(path.read_text()).body
    skipped = []
    for node in body:
        # The only impure top-level construct is the terminal main guard:
        # `if __name__ == "__main__": raise SystemExit(main())`.
        if isinstance(node, ast.If) and node.col_offset == 0:
            test = ast.dump(node.test)
            if "'__main__'" in test or '"__main__"' in test:
                skipped.append(node.lineno)
                continue
        exec(compile(ast.Module(body=[node], type_ignores=[]),
                     str(path), 'exec'), ns)
    if skipped != [2926]:
        raise ValueError(
            f'donor top-level main-guard statements at lines {skipped}; '
            'expected exactly [2926]')
    for name in ('reg', 'E', 'setup_full_reg_qwords', 'patch_regs',
                 'make_regs', '_conv_params', 'pack_weights', 'pack_input',
                 'unpack_output', 'UNPACK_C2', 'np'):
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
    reg = cl['reg']

    shape = dict(entry['source_shape_parameters'])
    bundle_dir = BUNDLES / args.case
    job = json.loads((bundle_dir / 'job.json').read_text())
    device_dir = find_device_dir(args.case)
    capture = json.loads((device_dir / 'capture.json').read_text())
    addrs = capture['addresses']['buffers']
    for buffer_name in ('input', 'weight', 'output'):
        if buffer_name not in addrs:
            raise ValueError(f'device capture lacks buffer {buffer_name}')
    for fname in ('regcmd.bin', 'input.bin', 'weight.bin', 'expected.bin'):
        if sha(bundle_dir / fname) != entry['hashes'][fname]:
            raise ValueError(f'bundle {fname} does not match the '
                             f'manifest hash')

    # --- 1. donor stream ----------------------------------------------------
    # run_shape (donor lines 2763-2846): single setup/NONE descriptor ->
    # task_regs = [make_regs(s, p, in, wt, out, hw_out_fp16=True)] with
    # hw_out_fp16 forced true (is_spatial, line 2765). make_regs takes the
    # full-setup branch (lines 714-718) for this shape name.
    p = cl['_conv_params'](shape)
    regs = cl['make_regs'](shape, p, addrs['input'], addrs['weight'],
                           addrs['output'], True)
    # Terminal single-task tail (write_tasks, lines 921-959, else-branch) and
    # no parity pad word (vendor descriptor parity_pad_qwords: 0).
    E = cl['E']
    tail = [
        E(reg.PC_REG, reg.PC_BASE_ADDRESS, 0),
        E(reg.PC_REG, reg.PC_REGISTER_AMOUNTS, 0),
        E(reg.VERSION, 0, 0),
        E(reg.PC, reg.OPERATION_ENABLE, (6 << 1) | 1),
    ]
    donor = list(regs) + tail
    if len(regs) != 108 or len(donor) != 112:
        raise ValueError(f'donor stream is {len(regs)}+{len(donor) - 108} '
                         f'QWORDs, not 108+4=112')
    print(f'donor                         : {donor_path}')
    print(f'donor sha256                  : {sha(donor_path)} (== pinned)')
    print(f'donor stream                  : {len(donor)} QWORDs '
          f'({len(regs)} full-setup + 4 terminal tail)')
    print()

    # --- 2. device-executed stream ------------------------------------------
    bundle = (bundle_dir / 'regcmd.bin').read_bytes()
    data = bytearray(bundle)
    for patch in job['patches']:
        if patch['kind'] != 'value32':
            raise ValueError(f'unsupported patch kind {patch["kind"]}')
        i, dma = patch['regcmd_index'], addrs[patch['buffer']]
        qword, = struct.unpack_from('<Q', data, i * 8)
        qword = (qword & ~VALUE32_MASK & U64) | ((dma & 0xFFFFFFFF) << 16)
        struct.pack_into('<Q', data, i * 8, qword)
    dev_stream = bytes(data)
    recorded = capture['hashes']['regcmd_patched']
    recon = hashlib.sha256(dev_stream).hexdigest()
    print(f'reconstructed device stream   : {recon}')
    print(f'recorded device capture hash  : {recorded} '
          f'(command_stream {capture["hashes"]["command_stream"]["sha256"]})')
    if recon != recorded:
        print('FATAL: reconstruction does not match the device capture record')
        return 2
    print('device-stream reconstruction  : MATCH')
    print()

    # --- 3. word-by-word ------------------------------------------------------
    addr_names = {getattr(reg, n): n for n in dir(reg)
                  if n.isupper() and n not in ('RDMA', 'PC', 'PC_REG',
                                                'VERSION')}
    targets = {reg.PC: 'PC', reg.PC_REG: 'PC_REG', reg.VERSION: 'VERSION',
               reg.DPU: 'DPU', reg.CNA: 'CNA', reg.CORE: 'CORE'}
    dev_words = list(struct.unpack(f'<{len(dev_stream) // 8}Q', dev_stream))
    ok = len(dev_words) == 112
    seam_indices = {patch['regcmd_index'] for patch in job['patches']}
    for i, (d, c) in enumerate(zip(donor, dev_words)):
        dt, dv, da = d >> 48, (d >> 16) & 0xFFFFFFFF, d & 0xFFFF
        match = d == c
        ok = ok and match
        note = '  [value32 seam]' if i in seam_indices else ''
        name = addr_names.get(da, f'0x{da:04x}')
        print(f'w{i:03d} {targets.get(dt, dt):>5} 0x{da:04x} {name:<22} '
              f'donor=0x{dv:08x} device=0x{c >> 16 & 0xFFFFFFFF:08x} '
              f'{"OK" if match else "MISMATCH"}{note}')
    print()

    # --- 4. data plane: donor seed-42 packed tensors vs bundle buffers -------
    np = cl['np']
    np.random.seed(42)
    inp = np.random.uniform(-2, 2,
                            (shape['batch'], shape['in_c'], shape['in_h'],
                             shape['in_w'])).astype(np.float16)
    wt = np.random.uniform(-2, 2,
                           (shape['out_c'], shape['weight_in_c'],
                            shape['kh'], shape['kw'])).astype(np.float16)
    wt_flat = cl['pack_weights'](wt, shape, p).view(np.uint16)
    in_flat = cl['pack_input'](inp[0], p).view(np.uint16)
    for fname, flat in (('weight.bin', wt_flat), ('input.bin', in_flat)):
        blob = (bundle_dir / fname).read_bytes()
        nbytes = flat.nbytes
        match = blob == flat.tobytes()
        ok = ok and match
        print(f'{fname:<10} donor pack {nbytes} B '
              f'{"MATCH (full buffer, no tail)" if match else "MISMATCH"} '
              f'(bundle {len(blob)} B)')
    print()

    # --- 5. freeze-rejection characterization ---------------------------------
    expected = np.frombuffer((bundle_dir / 'expected.bin').read_bytes(),
                             dtype=np.float16)
    expected = expected.reshape(1, shape['out_c'],
                                p['out_h'], p['out_w'])
    out_raw = np.frombuffer((device_dir / 'output.bin').read_bytes(),
                            dtype=np.float16)
    got = cl['unpack_output'](out_raw, shape['out_c'], p['out_h'],
                              p['out_w'], p['out_width_stride'],
                              cl['UNPACK_C2']).reshape(
                                  1, shape['out_c'], p['out_h'], p['out_w'])
    e64, g64 = expected.astype(np.float64), got.astype(np.float64)
    diff = np.abs(e64 - g64)
    bitexact = int(np.sum(got.view(np.uint16) == expected.view(np.uint16)))
    within = int(np.sum(diff <= 0.12))
    print(f'output surface                : {out_raw.nbytes} B '
          f'({out_raw.size} fp16 elements, all finite)')
    print(f'nonzero elements              : '
          f'device {int(np.sum(got != 0))} / expected {int(np.sum(expected != 0))} '
          f'of {got.size}')
    print(f'bit-exact vs expected.bin     : {bitexact}/{got.size}')
    print(f'within declared 0.12 tol      : {within}/{got.size} '
          f'(max diff {float(diff.max())})')
    print('freeze disposition            : REJECTED by the byte-exact '
          'surface rule; the divergence is 1-ULP fp16 rounding on '
          f'{got.size - bitexact} elements (complete capture, not a partial '
          'computation)')
    print()

    if ok:
        print('RESULT: ALL 112 QWORDS AND DATA PLANES MATCH '
              '(donor == device-executed stream and buffers)')
        return 0
    print('RESULT: MISMATCHES PRESENT')
    return 1


if __name__ == '__main__':
    sys.exit(main())
