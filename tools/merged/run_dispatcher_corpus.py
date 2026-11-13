#!/usr/bin/env python3
"""Sweep the WHOLE frozen corpus through ONE descriptor path, per family.

Why this exists
  The per-family gates (`tests/merged/test_op_dispatch_*.py`) each prove ONE
  representative case through the dispatcher. The FINAL GOAL requires the **whole
  corpus** against the one image, so this runner walks every READY case of every
  family and compares each output against its frozen reference.

What it does, per family
  1. build the dispatcher bench ONCE (Verilator -- seconds, not minutes);
  2. for each case: stage the fixture, run, and compare the output against the
     family's reference under the family's own documented tolerance.

Tolerances are NOT invented here -- they come from the proven runners:
  * conv-simple   : tolerance_abs = 0.001  (tools/conv/run_conv_simple_axi.py:65)
  * gemm          : tolerance per case     (tools/cmac/run_gemm_fp32_axi.py:59-62)
  * pooling       : atol 0.0625 for the declared value lanes, tail byte-exact
                    (tests/ppu_pooling/fixtures/<case>/manifest.json comparison)
  * ew-fp16       : exact, except the documented one-ULP-low FDIV rule
                    (docs/INTERFACE.md:107, docs/FDIV.md:47-72)
  * ew-int        : exact for the declared lanes
  * fdiv-systematic: no binary oracle (numeric_comparable: false) -- presence and
                    completion only, reported honestly as such.

Usage
  python3 tools/merged/run_dispatcher_corpus.py --family conv-simple
  python3 tools/merged/run_dispatcher_corpus.py --all
"""
from __future__ import annotations

import argparse
import json
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

CAPTURES = ROOT / 'build/rk3588-example-captures'
OUT = ROOT / 'build/dispatcher-corpus'

# family -> (bench, top module, capture dir, plusargs builder)
FAMILIES = {
    'conv-simple': dict(
        tb='tests/tb_op_dispatch_conv.sv', top='tb_op_dispatch_conv',
        extra=lambda q: [f'+CQWORDS={q}'],
        ref_kind='fp32', tol=0.001,
    ),
    'gemm': dict(
        tb='tests/tb_op_dispatch_gemm.sv', top='tb_op_dispatch_gemm',
        extra=lambda q: [f'+CQWORDS={q}'],
        ref_kind='fp32', tol=None,          # per-case below
    ),
    'pooling': dict(
        tb='tests/tb_op_dispatch_pool.sv', top='tb_op_dispatch_pool',
        # Pooling pages are selected by ADDRESS inside the band, so the sweep must
        # tell the bench which corpus page to launch: +PAGE=<ready-case index>.
        extra=lambda q: [f'+CQWORDS={q}'],
        ref_kind='pool', tol=0.0625, needs_page=True,
    ),
    'ew-int': dict(
        tb='tests/tb_op_dispatch_ewint.sv', top='tb_op_dispatch_ewint',
        extra=lambda q: [],
        ref_kind='fp16_exact', tol=0.0,
    ),
}

GEMM_TOL = {
    'gemm_m2_n2_k1': 0.0, 'gemm_m1_n16_k32': 0.1,
    'gemm_m2_n16_k32': 0.1, 'gemm_m4_n32_k64': 0.1,
}


def _sources() -> list[str]:
    return json.loads((ROOT / 'fpga/unified/unified_sources.json').read_text())['sources']


def build(family: str, outdir: Path) -> Path:
    """Build the family's bench ONCE with Verilator."""
    spec = FAMILIES[family]
    obj = outdir / f'obj-{family}'
    cmd = [str(Path('verilator').resolve()) if False else 'verilator',
           '--binary', '--timing', '--assert', '-Wno-fatal', '--timescale', '1ns/1ps',
           '-j', '4', '--top-module', spec['top'], '--Mdir', str(obj), '-o', 'sim',
           '-Itests', '-Irtl/vendor/nvdla', '-DDESIGNWARE_NOEXIST']
    cmd += [str(ROOT / s) for s in _sources()]
    cmd.append(str(ROOT / spec['tb']))
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=3600)
    if r.returncode != 0:
        raise SystemExit(f'{family}: bench build failed\n{r.stdout[-3000:]}')
    return obj / 'sim'


def stage(family: str, case: str, outdir: Path) -> Path:
    r = subprocess.run([sys.executable, str(ROOT / 'tools/merged/stage_ew_page_case.py'),
                        '--family', family, '--case', case, '--out-dir', str(outdir)],
                       cwd=ROOT, capture_output=True, text=True, timeout=900)
    if r.returncode != 0:
        raise SystemExit(f'{family}/{case}: staging failed\n{r.stdout}{r.stderr}')
    return outdir / case


def pool_page_index(case: str) -> int:
    """The corpus page index of a pooling case (sorted READY order)."""
    man = json.loads((CAPTURES / 'pooling/manifest.json').read_text())
    ready = sorted(man.get('ready_cases') or [])
    return ready.index(case) if case in ready else -1


def case_inventory(family: str, capdir: Path) -> dict[str, dict]:
    """Return case metadata from the authored corpus inventory when available.

    In particular, conv-simple's manifest distinguishes runnable READY captures
    from BLOCKED shape proposals. Walking every directory/catalog entry treated
    absent blocked bundles as dispatcher failures, obscuring real engine results.
    BLOCKED records remain visible as skips; READY and device-refused records are
    still exercised and retain their original pass/fail meaning.
    """
    if family == 'conv-simple':
        manifest = json.loads((capdir.parent / 'manifest.json').read_text())
        return {row['case']: row for row in manifest.get('cases', [])}
    return {p.name: {'case': p.name, 'status': 'READY'}
            for p in capdir.iterdir() if p.is_dir()}


def conv_buffer_bases(case: str) -> dict[str, int]:
    """Return the capture-bound input/weight/output placement for a conv case.

    Frozen fixtures live under tests/conv/fixtures; newly authored donor captures
    live under build/rk3588-example-captures/conv-simple/cases. Their recorded
    command_stream.addresses are authoritative. Stage operands at those same
    addresses patched into the raw command words; do not relocate implicitly.
    """
    manifests = (ROOT / 'tests/conv/fixtures' / case / 'manifest.json',
                 CAPTURES / 'conv-simple/cases' / case / 'manifest.json')
    for man_path in manifests:
        if not man_path.is_file():
            continue
        addrs = json.loads(man_path.read_text()).get(
            'command_stream', {}).get('addresses') or {}
        if addrs:
            result = {'input': 0x1000, 'weight': 0x2000, 'out': 0x3000}
            for name in result:
                value = addrs.get(name, result[name])
                result[name] = int(value) if isinstance(value, int) else int(value, 16)
            return result
    return {'input': 0x1000, 'weight': 0x2000, 'out': 0x3000}


def run_case(sim: Path, family: str, stem: Path, dump: Path) -> str:
    qwords = 0
    meta = stem.parent / f'{stem.name}_meta.json'
    if meta.is_file():
        qwords = json.loads(meta.read_text()).get('regcmd_words_qwords', 0)
    # GEMM submits the BODY count (45); the DMA appends the 4 tail QWORDs itself.
    if family == 'gemm':
        qwords = 45
    args = [f'+STIM={stem}', f'+NAME={stem.name}', '+ECASE=0', f'+OUT={dump}']
    if FAMILIES[family].get('needs_page'):
        idx = pool_page_index(stem.name)
        if idx < 0:
            return ('SKIP_NOT_READY')
        args.append(f'+PAGE={idx}')
    if family == 'conv-simple':
        bases = conv_buffer_bases(stem.name)
        args += [f'+INBASE={bases["input"]:x}',
                 f'+WTBASE={bases["weight"]:x}',
                 f'+OUTBASE={bases["out"]:x}']
    # NOTE: the bench appends "_out.hex" to +OUT.
    args += FAMILIES[family]['extra'](qwords)
    r = subprocess.run([str(sim)] + args, cwd=ROOT, capture_output=True, text=True,
                       timeout=1800)
    return r.stdout + r.stderr


def _f32(w: int) -> float:
    return struct.unpack('<f', struct.pack('<I', w))[0]


def _f16(w: int) -> float:
    return struct.unpack('<e', struct.pack('<H', w))[0]


def parse_dump(p: Path) -> list[int]:
    vals = []
    for line in p.read_text().split():
        if not line.strip():
            continue
        low = line.lower()
        vals.append(0 if ('x' in low or 'z' in low) else int(line, 16))
    return vals


def compare(family: str, case: str, dump: Path) -> tuple[bool, str, dict]:
    """Compare the dump against the family's frozen reference.

    ORACLE RULE: the reference is the fixture's OWN `device_out.bin` -- the
    device capture -- exactly as the proven runners stage it
    (`tools/conv/run_conv_simple_axi.py:153` writes `device_out.bin` as
    `expected.hex`; `tools/cmac/run_gemm_fp32_axi.py:127` reads
    `fixture/'device_out.bin'` and compares the complete output BO).
    `expected.bin` in those fixtures is the LOGICAL host repack; comparing a
    hardware SURFACE against a logical repack reports a "row-placement defect"
    for every multi-row GEMM that is actually a COMPARISON defect.
    """
    spec = FAMILIES[family]
    if not dump.is_file():
        return False, 'no output dump', {}

    if family in ('conv-simple', 'gemm'):
        fx = ROOT / 'tests/conv/fixtures' / case
        if not fx.is_dir():
            fx = CAPTURES / 'conv-gemm-vendor/cases' / case
        ref = fx / 'device_out.bin'
        if not ref.is_file():
            # AUTHORED cases live in the capture bundle and carry their device BO
            # there; tests/conv/fixtures/ is only populated for frozen fixtures.
            alt = CAPTURES / 'conv-simple/cases' / case / 'device_out.bin'
            if alt.is_file():
                ref = alt
                fx = alt.parent
        if not ref.is_file():
            return False, f'NO DEVICE ORACLE for {case} (not compared)', {}
        man_p = fx / 'manifest.json'
        man = json.loads(man_p.read_text()) if man_p.is_file() else {}
        exp = ref.read_bytes()
        got = parse_dump(dump)
        gb = b''.join(struct.pack('<I', w) for w in got)[:len(exp)]
        if len(gb) < len(exp):
            return False, f'dump {len(gb)} B < reference {len(exp)} B', {}
        # Element width from the fixture's own declared output dtype.
        dtype = str(man.get('dtype', {}).get('output', ''))
        fp16 = 'float16' in dtype
        elem = 2 if fp16 else 4
        n = len(exp) // elem
        if spec['tol'] is not None:
            tol = float(spec['tol'])
        else:
            tol = float(GEMM_TOL.get(case, 0.0))
        bad, exact, worst = [], 0, 0.0
        for i in range(0, n * elem, elem):
            if fp16:
                e = _f16(struct.unpack('<H', exp[i:i + 2])[0])
                g = _f16(struct.unpack('<H', gb[i:i + 2])[0])
            else:
                e = _f32(struct.unpack('<I', exp[i:i + 4])[0])
                g = _f32(struct.unpack('<I', gb[i:i + 4])[0])
            if e == g:
                exact += 1
            d = abs(e - g)
            worst = max(worst, d)
            if d > tol:
                bad.append(i // elem)
        ok = not bad
        msg = (f'{n} {dtype or "fp32"} elements vs device capture, {exact} bit-exact, '
               f'worst |delta|={worst:.3e} <= tol {tol}, failures={len(bad)}')
        return ok, msg, dict(elements=n, exact=exact, worst=worst, tol=tol,
                             failures=len(bad), oracle='device_out.bin')

    if family == 'pooling':
        fx = ROOT / 'tests/ppu_pooling/fixtures' / case
        if not (fx / 'manifest.json').is_file():
            return False, f'NO FIXTURE for {case} (not compared)', {}
        man = json.loads((fx / 'manifest.json').read_text())
        cmp_ = man['comparison']
        # Two manifest shapes exist:
        #   A) value lanes + tail_start   (differential captures)
        #   B) logical_value_bytes only   (oracle recomputations)
        # Handle both, and never invent a tolerance that the manifest does not state.
        lanes = cmp_.get('logical_value_lanes_fp16')
        if lanes is None:
            vb = int(cmp_.get('logical_value_bytes', 0))
            lanes = vb // 2
        lanes = int(lanes)
        tol = float(cmp_.get('tolerance', spec['tol']))
        # Some fixtures ship the reference as device_out.bin (the capture itself),
        # others as expected.bin (the recomputed oracle). Prefer expected.bin.
        ref = fx / 'expected.bin'
        if not ref.is_file():
            ref = fx / 'device_out.bin'
        if not ref.is_file():
            return False, f'NO REFERENCE for {case} (not compared)', {}
        exp = ref.read_bytes()
        got = parse_dump(dump)
        gb = b''.join(struct.pack('<I', w) for w in got)
        if len(gb) < len(exp):
            return False, f'NO OUTPUT for {case} (dump {len(gb)} < {len(exp)} bytes)', {}
        bad = 0
        worst = 0.0
        for i in range(0, lanes * 2, 2):
            e = _f16(struct.unpack('<H', exp[i:i + 2])[0])
            g = _f16(struct.unpack('<H', gb[i:i + 2])[0])
            d = abs(e - g)
            worst = max(worst, d)
            if d > tol:
                bad += 1
        # The tail rule only exists in shape A. Where the manifest states it, bytes
        # beyond the value region must match out_init exactly; where it does not, the
        # fixture makes no such claim and we do not assert one.
        tail_ok = True
        tail_note = 'no tail rule'
        if 'tail_start' in cmp_ and (fx / 'out_init.bin').is_file():
            tail = int(cmp_['tail_start'])
            init = (fx / 'out_init.bin').read_bytes()
            tail_ok = gb[tail:] == init[tail:]
            tail_note = f'tail byte-exact={tail_ok}'
        ok = (bad == 0) and tail_ok
        msg = (f'{lanes} lanes, worst |delta|={worst:.4g} <= tol {tol}, '
               f'failures={bad}, {tail_note}')
        return ok, msg, dict(lanes=lanes, worst=worst, failures=bad, tail_ok=tail_ok)

    if family == 'ew-int':
        ref = CAPTURES / 'ew-int/cases' / case / 'expected.bin'
        exp = ref.read_bytes()
        nz = [i for i in range(0, len(exp), 2) if exp[i:i + 2] != b'\x00\x00']
        gb = b''.join(struct.pack('<I', w) for w in parse_dump(dump))
        bad = [i for i in nz if gb[i:i + 2] != exp[i:i + 2]]
        ok = not bad
        msg = f'{len(nz)} declared lanes, mismatches={len(bad)}'
        return ok, msg, dict(lanes=len(nz), failures=len(bad))

    return False, f'unhandled family {family}', {}


def sweep(family: str, cases: list[str] | None, keep: bool) -> dict:
    spec = FAMILIES[family]
    capdir = (CAPTURES / ('conv-gemm-vendor' if family == 'gemm' else family) / 'cases')
    if not capdir.is_dir():
        return dict(family=family, error=f'no captures at {capdir}')
    inventory = case_inventory(family, capdir)
    all_cases = sorted(inventory)
    # conv-gemm-vendor holds conv cases too; a GEMM sweep must only walk gemm_*.
    if family == 'gemm':
        all_cases = [c for c in all_cases if c.startswith('gemm_')]
    if cases:
        all_cases = [c for c in all_cases if c in cases]
    outdir = OUT / family
    outdir.mkdir(parents=True, exist_ok=True)
    sim = build(family, outdir)

    results = []
    for case in all_cases:
        row = inventory[case]
        if family == 'conv-simple' and row.get('status') == 'BLOCKED':
            results.append(dict(case=case, ok=False, completed=False,
                                result_code=None, skipped=True,
                                detail=f'BLOCKED: {row.get("blocker", "no runnable capture")}'))
            continue
        if family == 'conv-simple' and row.get('status') not in (
                'READY', 'READY_DEVICE_CAPTURED_ENGINE_REFUSED'):
            results.append(dict(case=case, ok=False, completed=False,
                                result_code=None,
                                detail=f'unsupported manifest status {row.get("status")!r}'))
            continue
        stem_dir = outdir / 'stim'
        stem_dir.mkdir(exist_ok=True)
        try:
            stem = stage(family, case, stem_dir)
        except SystemExit as e:
            results.append(dict(case=case, ok=False, detail=str(e),
                                completed=False, result_code=None))
            continue
        dump = outdir / case
        out = run_case(sim, family, stem, dump)
        if out == 'SKIP_NOT_READY':
            results.append(dict(case=case, ok=False, completed=False,
                                result_code=None,
                                detail='NOT A READY CASE (no band page; not compared)',
                                skipped=True))
            continue
        passed = f'PASS_OP_DISPATCH' in out and 'failures=0' in out
        rc = None
        import re
        m = re.search(r'RESULT_CODE = (\w+)', out)
        if m:
            rc = m.group(1)
        dump_file = Path(f'{dump}_out.hex')
        ok, msg, stats = compare(family, case, dump_file)
        if not dump_file.is_file():
            sys.stderr.write(f'{case}: bench produced no dump\n{out[-1500:]}\n')
        results.append(dict(case=case, ok=bool(ok and passed), detail=msg,
                            completed=passed, result_code=rc, **stats))
    if not keep:
        pass
    return dict(family=family, cases=len(all_cases), results=results)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--family', choices=sorted(FAMILIES))
    ap.add_argument('--all', action='store_true')
    ap.add_argument('--case', action='append', default=None)
    ap.add_argument('--keep', action='store_true')
    args = ap.parse_args()

    fams = sorted(FAMILIES) if args.all else [args.family] if args.family else []
    if not fams:
        ap.error('choose --family or --all')

    summary = []
    for fam in fams:
        print(f'\n=== {fam} ===', flush=True)
        r = sweep(fam, args.case, args.keep)
        if 'error' in r:
            print(f'  {r["error"]}')
            summary.append(r)
            continue
        n_ok = sum(1 for x in r['results'] if x['ok'])
        n_skip = sum(1 for x in r['results'] if x.get('skipped'))
        n_real = r['cases'] - n_skip
        print(f'  {n_ok}/{n_real} comparable cases PASS  ({n_skip} manifest-blocked cases skipped)')
        for x in r['results']:
            mark = 'SKIP' if x.get('skipped') else 'PASS' if x['ok'] else 'FAIL'
            print(f'    [{mark}] {x["case"]}: {x["detail"]}' +
                  (f'  (RESULT_CODE={x.get("result_code")})' if not x['ok'] else ''))
        r['passed'] = n_ok
        r['skipped'] = n_skip
        summary.append(r)

    total = sum(r.get('cases', 0) - r.get('skipped', 0)
                for r in summary if 'cases' in r)
    total_ok = sum(r.get('passed', 0) for r in summary if 'passed' in r)
    total_skip = sum(r.get('skipped', 0) for r in summary if 'skipped' in r)
    print(f'\n=== CORPUS TOTAL: {total_ok}/{total} comparable cases PASS '
          f'({total_skip} skipped) ===')

    report = OUT / 'corpus-report.json'
    report.parent.mkdir(parents=True, exist_ok=True)
    merged = {}
    if report.is_file():
        try:
            merged = json.loads(report.read_text()).get('families', {}) or {}
        except json.JSONDecodeError:
            merged = {}
    for r in summary:
        if 'cases' in r:
            merged[r['family']] = r
    all_total = sum(v.get('cases', 0) - v.get('skipped', 0) for v in merged.values())
    all_ok = sum(v.get('passed', 0) for v in merged.values())
    all_skip = sum(v.get('skipped', 0) for v in merged.values())
    doc = dict(families=merged, swept_total=all_total, swept_passed=all_ok,
               swept_skipped=all_skip,
               full_corpus_cases=114,
               not_yet_swept=sorted(set(FAMILIES) - set(merged)),
               # These families are driven by tools/merged/run_ew_page_corpus.py
               # (the proven EW page runner), not by this tool.
               driven_elsewhere=dict(ew_fp16=54, fdiv_systematic=8),)
    report.write_text(json.dumps(doc, indent=2) + '\n')
    print(f'  report: {report}')
    return 0 if total_ok == total and total > 0 else 1


if __name__ == '__main__':
    sys.exit(main())
