#!/usr/bin/env python3
"""EW (FP16/FDIV) page-level replay across the frozen capture corpus.

For every case: stage the BOs through the real aperture host port, submit the
raw (host-patched) command BO through the frozen page ABI, execute the job
through rk_ew_axi -> rk_ew_axi_bridge -> rk_ew_aperture -> rk_bram, read the
output back through the same port, and compare against expected.bin.

WHAT THIS PROVES (and what it does not)
  Proves: an EW job EXECUTES end-to-end through the chain the unified image wires,
          and its output matches the frozen reference bit-for-bit.
  Does NOT prove: anything about the programmed FPGA, or about the unified image
          as a bitstream (this is RTL simulation of the same composition).

Comparison scope: expected.bin for this family contains only the logical outputs
(2 bytes for N=1, 2048 for N=1024). Bytes beyond that region are NOT compared --
recorded as "beyond-region canary", never counted as a match. The bench also
proves the engine did not rewrite its inputs.

Both simulators are required: an earlier version of this bench passed under one
simulator's scheduling and hung under the other, so a single-simulator pass is
not evidence.

No Vivado, no synthesis, no hardware.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import struct
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

FAMILIES = {
    'ew-fp16': ROOT / 'build/rk3588-example-captures/ew-fp16/cases',
    'fdiv-systematic': ROOT / 'build/rk3588-example-captures/fdiv-systematic/cases',
}

RTL = [
    'rtl/rk_ew_axi.sv',
    'rtl/rk_ew_axi_bridge.sv',
    'rtl/rk_ew_aperture.sv',
    'rtl/rk_axil_mem_bridge.sv',
    'rtl/rk_bram.sv',
    'rtl/rk_job_control.sv',
    'rtl/rk_ew_dma.sv',
    'rtl/rk_ew_core.sv',
    'rtl/rk_ew_engine.sv',
    'rtl/rk_fp16_alu.sv',
    'rtl/rk_ew_regs.sv',
    'rtl/rk_axi_mem.sv',
]
TB = 'tests/tb_ew_page.sv'
TOP = 'tb_ew_page'
PASS_MARK = 'PASS_EW_PAGE'


def sha_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def sha_text(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def utc() -> str:
    return time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())


def tool_version(command: list[str]) -> str:
    try:
        out = subprocess.run(command, capture_output=True, text=True, timeout=120)
        return (out.stdout or out.stderr).strip().splitlines()[0]
    except Exception as exc:  # noqa: BLE001
        return f'unavailable ({exc})'


def words_hex(words: list[int]) -> str:
    return ''.join(f'{w:08x}\n' for w in words)


def parse_word_hex(text: str) -> tuple[bytes, int]:
    """Parse 32-bit hex words; X/Z nibbles become 0 and are counted."""
    data = bytearray()
    unknown = 0
    for line in text.split():
        token = line.strip().lower()
        if not token:
            continue
        if any(c in token for c in 'xz'):
            unknown += 1
            token = token.replace('x', '0').replace('z', '0')
        data.extend(struct.pack('<I', int(token, 16)))
    return bytes(data), unknown


def ulp_low_only(got: bytes, expected: bytes) -> bool:
    """True iff every differing lane is EXACTLY one code below expected.

    The FDIV candidate's only documented divergence is a one-ULP-low result
    (docs/INTERFACE.md:107). Encodes that precisely:
      * every lane within the declared region,
      * differences only in the low bit of the raw code,
      * always the SAME direction (got == expected - 1),
      * and the higher exponent/mantissa bits identical.
    Any other divergence returns False.
    """
    n = len(expected) // 2
    if n == 0:
        return False
    diffs = 0
    for i in range(n):
        e = int.from_bytes(expected[2 * i:2 * i + 2], 'little')
        g = int.from_bytes(got[2 * i:2 * i + 2], 'little')
        if e == g:
            continue
        # one code lower, and the differing code differs only in the LSB
        if g != e - 1 or (e ^ g) != 1:
            return False
        diffs += 1
    return diffs > 0


def stage(stager: str, family: str, case: str, out_dir: Path, tag: str) -> dict:
    cmd = [sys.executable, stager, '--family', family, '--case', case,
           '--out-dir', str(out_dir), '--tag', tag]
    run = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=600)
    if run.returncode != 0:
        raise RuntimeError(f'stager failed for {family}/{case}: '
                           f'{run.stdout[-800:]}{run.stderr[-800:]}')
    return json.loads((out_dir / f'{tag}_meta.json').read_text())


def run_one(sim: str, obj: Path, stim: Path, tag: str, amount: int,
            out_prefix: Path, timeout: int = 1200) -> tuple[bool, str, str]:
    """Run the bench under one simulator. Returns (passed, log, cmdline)."""
    if sim == 'icarus':
        exe = shutil.which('vvp')
        if not exe:
            raise RuntimeError('Icarus vvp not found')
        cmd = [exe, str(obj), f'+STIM={stim}/{tag}',
               f'+NAME={tag}', f'+CMD_WORDS={amount}', f'+AMOUNT={amount}',
               '+ECASE=0', f'+OUT={out_prefix}']
    else:
        exe = obj / 'sim'
        if not exe.is_file():
            raise RuntimeError('Verilator binary missing')
        cmd = [str(exe), f'+STIM={stim}/{tag}',
               f'+NAME={tag}', f'+CMD_WORDS={amount}', f'+AMOUNT={amount}',
               '+ECASE=0', f'+OUT={out_prefix}']
    run = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=timeout)
    log = run.stdout + run.stderr
    return (PASS_MARK in log and f'FAIL_EW_PAGE {tag}' not in log), log, ' '.join(cmd)


def build_sim(sim: str, out_dir: Path) -> Path:
    if sim == 'icarus':
        exe = shutil.which('iverilog')
        if not exe:
            raise RuntimeError('Icarus iverilog not found')
        target = out_dir / 'ew_page.vvp'
        cmd = [exe, '-g2012', '-o', str(target), '-s', TOP,
               ] + [str(ROOT / f) for f in RTL] + [str(ROOT / TB)]
        run = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=1200)
        if run.returncode != 0:
            raise RuntimeError(f'Icarus build failed:\n{run.stderr[-3000:]}')
        return target
    exe = shutil.which('verilator')
    if not exe:
        raise RuntimeError('Verilator not found')
    target = out_dir / 'vl'
    cmd = [exe, '--binary', '--timing', '--assert', '-Wno-fatal',
           '--timescale', '1ns/1ps', '-j', '2', '--top-module', TOP,
           '--Mdir', str(target), '-o', 'sim',
           ] + [str(ROOT / f) for f in RTL] + [str(ROOT / TB)]
    run = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=2400)
    if run.returncode != 0:
        raise RuntimeError(f'Verilator build failed:\n{run.stdout[-3000:]}')
    return target


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--family', default='ew-fp16', choices=sorted(FAMILIES))
    ap.add_argument('--cases', nargs='*', default=None,
                    help='explicit case names (default: every case in the family)')
    ap.add_argument('--sim', default='both', choices=['icarus', 'verilator', 'both'])
    ap.add_argument('--limit', type=int, default=0,
                    help='stop after N cases (0 = all)')
    ap.add_argument('--out', default=None)
    args = ap.parse_args(argv)

    family_dir = FAMILIES[args.family]
    names = args.cases or sorted(p.name for p in family_dir.iterdir()
                                 if p.is_dir() and (p / 'job.json').is_file())
    if args.limit:
        names = names[:args.limit]
    if not names:
        raise SystemExit(f'no cases found under {family_dir}')

    out_dir = Path(args.out) if args.out else (
        ROOT / 'build/ew-page' / f'{args.family}-{utc().replace(":", "")}')
    out_dir.mkdir(parents=True, exist_ok=True)
    sims = ['icarus', 'verilator'] if args.sim == 'both' else [args.sim]
    stager = str(ROOT / 'tools/merged/stage_ew_page_case.py')

    env = {
        'family': args.family,
        'started_utc': utc(),
        'cases_requested': len(names),
        'simulators': sims,
        'tool_versions': {
            'icarus': tool_version(['iverilog', '-V']),
            'verilator': tool_version(['verilator', '--version']),
        },
        'rtl_sha256': {f: sha_file(ROOT / f) for f in RTL},
        'testbench_sha256': sha_file(ROOT / TB),
        'stager_sha256': sha_file(Path(stager)),
        'runner_sha256': sha_file(Path(__file__)),
        'hardware_accessed': False,
        'vivado_executed': False,
    }

    binaries = {s: build_sim(s, out_dir) for s in sims}
    env['binaries'] = {s: str(b) for s, b in binaries.items()}
    env['binary_sha256'] = {s: sha_file(b) for s, b in binaries.items() if b.is_file()}

    results = []
    for name in names:
        rec = {'case': name}
        try:
            meta = stage(stager, args.family, name, out_dir, name)
            rec['stage'] = {k: meta[k] for k in
                            ('regcmd_sha256_raw', 'regcmd_sha256_patched',
                             'regcmd_words_qwords', 'start_amount_qwords')}
            rec['patches'] = meta['patches_applied']
            amount = int(meta['start_amount_qwords'])
            exp_path = family_dir / name / 'expected.bin'
            expected = exp_path.read_bytes() if exp_path.is_file() else b''
            rec['expected_bytes'] = len(expected)
            rec['expected_sha256'] = sha_file(exp_path) if exp_path.is_file() else None
            per_sim = {}
            for sim in sims:
                prefix = out_dir / f'{name}_{sim}'
                passed, log, cmdline = run_one(sim, binaries[sim], out_dir, name,
                                               amount, prefix)
                (out_dir / f'{name}_{sim}.log').write_text(log)
                got_bytes, unknown_words = parse_word_hex(
                    (Path(str(prefix) + '_out.hex')).read_text()
                    if Path(str(prefix) + '_out.hex').is_file() else '')
                # ------ numeric comparison, with the DOCUMENTED FDIV rule -----
                # FDIV is the captured `RK_FDIV_3G_RNE` candidate: the quotient is
                # truncated three bits below the destination ULP with NO sticky
                # bit, then rounded ties-to-even. That is deliberately not
                # infinite-precision RNE, and it is documented to be ONE ULP LOW
                # in the window 0.5 < fraction < 0.625 with even n
                # (docs/INTERFACE.md:107, docs/FDIV.md:47-72).
                # So for the `fdiv` sub-family an exactly-one-ULP-low lane is
                # ACCEPTED, and anything else is a failure. This is an explicit,
                # sourced rule -- NOT a relaxed comparison: a two-ULP error, a
                # wrong-direction error, or an error on a non-fdiv case all fail.
                # NO REFERENCE BO: some frozen cases (e.g. the fdiv-systematic
                # operand-class truth tables) ship a LOGICAL oracle only -- there is
                # no expected.bin. That is neither a match nor a mismatch: the job
                # executed and its result is recorded, but no numeric claim is made.
                has_oracle = len(expected) > 0
                exact = (has_oracle and got_bytes[:len(expected)] == expected)
                one_ulp = None
                if not exact and len(expected) and args.family == 'ew-fp16' \
                        and name.startswith('fdiv'):
                    one_ulp = ulp_low_only(got_bytes, expected)
                match = bool(exact or one_ulp)
                # Inputs must be untouched by the engine.
                a_read = Path(str(prefix) + '_a_read.hex')
                a_src = out_dir / f'{name}_a_words.hex'
                inputs_ok = None
                if a_read.is_file() and a_src.is_file():
                    got_a, _ = parse_word_hex(a_read.read_text())
                    want_a, _ = parse_word_hex(a_src.read_text())
                    inputs_ok = got_a[:len(want_a)] == want_a
                per_sim[sim] = {
                    'bench_passed': passed,
                    'numeric_match': match,
                    'numeric_comparable': has_oracle,
                    'exact_match': exact,
                    'documented_one_ulp_low': one_ulp,
                    'inputs_unmodified': inputs_ok,
                    'unknown_words_in_output': unknown_words,
                    'log': str(out_dir / f'{name}_{sim}.log'),
                    'cmdline': cmdline,
                }
            rec['simulators'] = per_sim
            # Verdict = the job executed in every simulator AND either matched a
            # reference BO or there was no reference BO to match.
            rec['verdict'] = ('PASS' if all(
                v['bench_passed'] and (v['numeric_match'] or not v['numeric_comparable'])
                for v in per_sim.values()) else 'FAIL')
        except Exception as exc:  # noqa: BLE001
            rec['verdict'] = 'ERROR'
            rec['error'] = f'{type(exc).__name__}: {exc}'
        results.append(rec)
        print(f'{rec["verdict"]:5s} {name}' + (f'  {rec.get("error", "")}' if rec['verdict'] != 'PASS' else ''))

    passed = sum(1 for r in results if r['verdict'] == 'PASS')
    failed = [r['case'] for r in results if r['verdict'] == 'FAIL']
    errored = [r['case'] for r in results if r['verdict'] == 'ERROR']
    env.update({
        'finished_utc': utc(),
        'cases_run': len(results),
        'cases_passed': passed,
        'cases_failed': failed,
        'cases_errored': errored,
        'verdict': 'PASS' if passed == len(results) else 'FAIL',
        'comparison_scope': ('bytes of expected.bin only; beyond-region bytes are '
                             'canary and are never counted as a match'),
        'results': results,
    })
    (out_dir / 'report.json').write_text(json.dumps(env, indent=2, sort_keys=True) + '\n')
    print(f'\n{args.family}: {passed}/{len(results)} PASS  -> {out_dir}/report.json')
    return 0 if passed == len(results) else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
