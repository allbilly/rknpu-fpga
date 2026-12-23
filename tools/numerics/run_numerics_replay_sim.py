#!/usr/bin/env python3
"""Pre-bitstream protocol gate: replay the differential corpus through the
numerics-replay image top under Verilator.

Extracts per-family hex memories from the corpus written by
`tools/qualification/differential.py generate`, compiles
fpga/ypcb_numerics_replay_top.sv with tests/tb_ypcb_numerics_replay.sv and
drives the same register-map protocol the USER2 JTAG mailbox exposes to the
host (tools/host/run_numerics_replay_hardware.py):

  * ID binding on every line before any write;
  * explicit SLVERR for unmapped addresses on both write and read;
  * FP16 ALU / product: A, B, GO(op), poll STATUS, read RESULT;
  * pool engines: sixteen IN words (four atoms), GO, poll STATUS,
    RES0..RES3.

Every result is compared against the corpus oracle-expected words; the pool
expectations are packed with the harness int8_atom convention so RES0..RES3
compare word for word. The runner additionally recomputes every family's
expectation from the registered model oracles and requires the corpus to agree,
so the gate cannot drift from the oracles.

This is the simulation gate that proves the register map and the GO/STATUS/
RESULT handshake are faithful BEFORE a bitstream is built; the numerical
differential itself is collected separately (cocotb leaf replay for simulation,
the hardware replay driver for the card). No device, Vivado, bitstream or
hardware access is involved.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from model import cmac, half, pool  # noqa: E402
from tools.qualification import differential  # noqa: E402

RUNNER = Path(__file__).resolve()
TB = ROOT / 'tests/tb_ypcb_numerics_replay.sv'
TB_INCLUDE = ROOT / 'tests/axil_host.svh'
RTL_SOURCES = [
    'rtl/rk_startup_reset.sv',
    'rtl/rk_fp16_alu.sv',
    'rtl/rk_fp16_product.sv',
    'rtl/ppu/rk_ppu_pool_int_k2s2.sv',
    'fpga/ypcb_numerics_replay_top.sv',
]
PASS_RE = re.compile(r'^PASS NUMERICS_REPLAY alu=(\d+) prod=(\d+) '
                     r'pmax=(\d+) pmin=(\d+) result_valid=([01]+)$')


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def tool_version(argv: list[str]) -> str:
    result = subprocess.run(argv, cwd=ROOT, text=True, capture_output=True,
                            check=False, timeout=30)
    text = (result.stdout + result.stderr).strip()
    if result.returncode:
        raise RuntimeError(f'tool version command failed: {argv}: {text}')
    return text.splitlines()[0] if text else 'unknown'


def int8_atom(values: list[int]) -> int:
    """Mirror of verification/cocotb/harness.py int8_atom.

    harness.py imports cocotb at module scope, so this runner cannot import it
    directly; the packing contract is the same: lane i occupies bits [8*i +: 8]
    of the little-endian 128-bit atom.
    """
    if len(values) != 16:
        raise ValueError('an INT8 atom holds exactly 16 lanes')
    word = 0
    for lane, value in enumerate(values):
        if not -128 <= value <= 127:
            raise ValueError(f'lane {lane}: {value} is not INT8')
        word |= (value & 0xFF) << (8 * lane)
    return word


def atom_words(atom: list[int]) -> list[int]:
    """One 128-bit atom as four little-endian 32-bit IN words.

    IN word k lands at in_q[32*k +: 32], so atom a is the contiguous slice
    in_q[128*a +: 128] -- exactly what the replay top feeds the reducer.
    """
    packed = int8_atom(atom)
    return [(packed >> (32 * k)) & 0xFFFFFFFF for k in range(4)]


def result_words(expected: list[int]) -> list[int]:
    """Sixteen reduced lanes as four little-endian RES words.

    The reducer's out_atom packs all sixteen lanes (int8_atom); RES_k reads
    reduced bits [32*k+31 : 32*k], i.e. channels 4*k..4*k+3.
    """
    packed = int8_atom(expected)
    return [(packed >> (32 * k)) & 0xFFFFFFFF for k in range(4)]


def checked_families(corpus: dict) -> dict:
    """Validate the corpus against the registered oracles and extract replay
    words. Raises ValueError on any disagreement with model.half / model.cmac /
    model.pool, so the gate cannot drift from the oracles."""
    if corpus.get('schema') != differential.SCHEMA:
        raise ValueError(f"unexpected corpus schema {corpus.get('schema')!r}")
    if corpus.get('sha256') != differential.corpus_sha256(corpus):
        raise ValueError('corpus hash does not match its content')
    families = corpus['families']

    alu = families['fp16-alu']
    if len(alu['vectors']) != len(alu['expected']):
        raise ValueError('fp16-alu: vector/expected length mismatch')
    want = [half.alu(v['a'], v['b'], v['op']) for v in alu['vectors']]
    if alu['expected'] != want:
        raise ValueError('fp16-alu: corpus expectations disagree with model.half.alu')
    alu_in: list[int] = []
    alu_exp: list[int] = []
    for vector, expected in zip(alu['vectors'], alu['expected']):
        alu_in += [vector['a'] & 0xFFFF, vector['b'] & 0xFFFF,
                   differential.EW_OPS.index(vector['op'])]
        alu_exp.append(expected & 0xFFFF)

    prod = families['cmac-product']
    if len(prod['vectors']) != len(prod['expected']):
        raise ValueError('cmac-product: vector/expected length mismatch')
    want = [cmac.fp16_product_bits(v['a'], v['b']) for v in prod['vectors']]
    if prod['expected'] != want:
        raise ValueError('cmac-product: corpus expectations disagree with '
                         'model.cmac.fp16_product_bits')
    prod_in: list[int] = []
    prod_exp: list[int] = []
    for vector, expected in zip(prod['vectors'], prod['expected']):
        prod_in += [vector['a'] & 0xFFFF, vector['b'] & 0xFFFF]
        prod_exp.append(expected & 0xFFFFFFFF)

    pools: dict[str, tuple[list[int], list[int]]] = {}
    for method in ('max', 'min'):
        family = families[f'ppu-int-{method}']
        if len(family['vectors']) != len(family['expected']):
            raise ValueError(f'ppu-int-{method}: vector/expected length mismatch')
        want = [pool.reduce_2x2_stride2(
                    [value for atom in v['atoms'] for value in atom], 16, method)
                for v in family['vectors']]
        if family['expected'] != want:
            raise ValueError(f'ppu-int-{method}: corpus expectations disagree '
                             'with model.pool.reduce_2x2_stride2')
        ins: list[int] = []
        exps: list[int] = []
        for vector, expected in zip(family['vectors'], family['expected']):
            for atom in vector['atoms']:
                ins.extend(atom_words(atom))
            exps.extend(result_words(expected))
        pools[method] = (ins, exps)

    return {'alu_in': alu_in, 'alu_exp': alu_exp,
            'prod_in': prod_in, 'prod_exp': prod_exp,
            'pmax_in': pools['max'][0], 'pmax_exp': pools['max'][1],
            'pmin_in': pools['min'][0], 'pmin_exp': pools['min'][1]}


def hex_file(path: Path, words: list[int]) -> None:
    path.write_text(''.join(f'{word & 0xFFFFFFFF:08x}\n' for word in words))


def plusargs(counts: dict, hexdir: Path) -> list[str]:
    return [
        f'+ALU_N={counts["alu"]}', f'+PROD_N={counts["prod"]}',
        f'+PMAX_N={counts["pmax"]}', f'+PMIN_N={counts["pmin"]}',
        f'+ALU_IN_HEX={hexdir / "alu_in.hex"}',
        f'+ALU_EXP_HEX={hexdir / "alu_exp.hex"}',
        f'+PROD_IN_HEX={hexdir / "prod_in.hex"}',
        f'+PROD_EXP_HEX={hexdir / "prod_exp.hex"}',
        f'+PMAX_IN_HEX={hexdir / "pmax_in.hex"}',
        f'+PMAX_EXP_HEX={hexdir / "pmax_exp.hex"}',
        f'+PMIN_IN_HEX={hexdir / "pmin_in.hex"}',
        f'+PMIN_EXP_HEX={hexdir / "pmin_exp.hex"}',
    ]


def build_arguments(outdir: Path, sources: list[Path]) -> tuple[list[str], list[str]]:
    compiler = shutil.which('verilator')
    if not compiler:
        raise RuntimeError('verilator is not installed')
    binary = outdir / 'obj_dir'
    argv = [compiler, '--binary', '--timing', '--assert', '-Wall', '-Wno-fatal',
            '-j', '2', '--timescale-override', '1ns/1ps', '-Irtl', '-Itests',
            '--top-module', 'tb_ypcb_numerics_replay', '--Mdir', str(binary),
            '-o', 'sim', *[str(path) for path in sources]]
    return argv, [str(binary / 'sim')]


def run(outdir: Path, corpus_path: Path, keep_build: bool) -> dict:
    corpus = json.loads(corpus_path.read_text())
    extracted = checked_families(corpus)
    counts = {'alu': len(extracted['alu_exp']), 'prod': len(extracted['prod_exp']),
              'pmax': len(extracted['pmax_exp']) // 4,
              'pmin': len(extracted['pmin_exp']) // 4}

    outdir.mkdir(parents=True, exist_ok=False)
    hexdir = outdir / 'memories'
    hexdir.mkdir()
    hex_file(hexdir / 'alu_in.hex', extracted['alu_in'])
    hex_file(hexdir / 'alu_exp.hex', extracted['alu_exp'])
    hex_file(hexdir / 'prod_in.hex', extracted['prod_in'])
    hex_file(hexdir / 'prod_exp.hex', extracted['prod_exp'])
    hex_file(hexdir / 'pmax_in.hex', extracted['pmax_in'])
    hex_file(hexdir / 'pmax_exp.hex', extracted['pmax_exp'])
    hex_file(hexdir / 'pmin_in.hex', extracted['pmin_in'])
    hex_file(hexdir / 'pmin_exp.hex', extracted['pmin_exp'])

    sources = [ROOT / name for name in RTL_SOURCES] + [TB]
    tracked = [ROOT / name for name in RTL_SOURCES] + [
        TB, TB_INCLUDE, RUNNER,
        ROOT / 'tools/qualification/differential.py',
        ROOT / 'model/half.py', ROOT / 'model/cmac.py', ROOT / 'model/pool.py',
        corpus_path,
    ]
    tracked = [path for path in dict.fromkeys(tracked) if path.is_file()]
    hashes_before = {str(path.relative_to(ROOT)): sha(path) for path in tracked}

    verilator = shutil.which('verilator')
    if not verilator:
        raise RuntimeError('verilator is not installed')
    build_dir = outdir / 'build'
    build_dir.mkdir()
    argv, run_prefix = build_arguments(build_dir, sources)
    report = {
        'status': 'RUNNING', 'mode': 'numerics-replay-sim',
        'simulator': 'verilator', 'started_utc': utc_now(),
        'tool_version': tool_version([verilator, '--version']),
        'compile_command': [str(arg) for arg in argv],
        'source_hashes_before': hashes_before,
        'corpus': {'path': str(corpus_path.relative_to(ROOT)),
                   'sha256': differential.corpus_sha256(corpus),
                   'seed': corpus.get('seed'),
                   'source_revision': corpus.get('source_revision')},
        'vectors': counts,
        'hardware_accessed': False, 'vivado_executed': False,
        'bitstream_emitted': False,
    }
    compile_log = outdir / 'compile.log'
    build = subprocess.run(argv, cwd=ROOT, text=True, capture_output=True,
                           check=False, timeout=3600)
    compile_log.write_text(build.stdout + build.stderr)
    report['compile'] = {'returncode': build.returncode,
                         'log': str(compile_log.relative_to(ROOT))}
    if build.returncode:
        report.update(status='FAIL',
                      failure=(build.stdout + build.stderr)[-4000:])
        (outdir / 'report.json').write_text(json.dumps(report, indent=2,
                                                       sort_keys=True) + '\n')
        return report

    run_log = outdir / 'run.log'
    started = time.monotonic()
    with run_log.open('w') as stream:
        run = subprocess.run(run_prefix + plusargs(counts, hexdir), cwd=ROOT,
                             text=True, capture_output=True, check=False,
                             timeout=1800)
        output = run.stdout + run.stderr
        stream.write(output + '\n')
        match = next((PASS_RE.match(line) for line in output.splitlines()
                      if PASS_RE.match(line)), None)
        ok = run.returncode == 0 and match is not None
        if match:
            ok = ok and match.group(5) == '1111'
            report['pass_line'] = match.group(0)
        else:
            report['failure'] = 'bench did not print PASS NUMERICS_REPLAY'
        report['run'] = {'returncode': run.returncode,
                         'pass': ok,
                         'log': str(run_log.relative_to(ROOT)),
                         'seconds': round(time.monotonic() - started, 3)}

    report['status'] = 'PASS' if report['run']['pass'] else 'FAIL'
    if report['status'] != 'FAIL':
        report['finished_utc'] = utc_now()
    hashes_after = {str(path.relative_to(ROOT)): sha(path) for path in tracked}
    report['source_hashes_after'] = hashes_after
    changed = sorted(name for name in set(hashes_before) | set(hashes_after)
                     if hashes_before.get(name) != hashes_after.get(name))
    report['source_changed_during_run'] = changed
    report['source_match'] = not changed
    report['comparison_contract'] = (
        'every corpus vector replayed through the register map and compared '
        'exactly: fp16-alu RESULT[15:0], cmac-product RESULT[31:0], pool '
        'RES0..RES3 word-for-word (harness int8_atom lane order)')
    if changed:
        report['status'] = 'FAIL'
        report['failure'] = 'source changed during the run: ' + ', '.join(changed)
    if not keep_build:
        shutil.rmtree(build_dir)
        report['build_products_pruned'] = True
    (outdir / 'report.json').write_text(json.dumps(report, indent=2,
                                                   sort_keys=True) + '\n')
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--corpus', type=Path,
                        default=ROOT / 'build/differential/corpus.json',
                        help='corpus written by differential.py generate')
    parser.add_argument('--out', type=Path, default=None,
                        help='output directory (must not exist)')
    parser.add_argument('--keep-build', action='store_true')
    args = parser.parse_args()
    if not args.corpus.is_file():
        parser.error(f'corpus not found: {args.corpus} '
                     '(run `make qualification-differential` first)')
    outdir = (args.out or (ROOT / 'build/numerics-replay-sim' /
                           datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ'))).resolve()
    if outdir.exists():
        parser.error(f'output already exists: {outdir}')
    try:
        report = run(outdir, args.corpus, args.keep_build)
    except ValueError as exc:
        print(f'FAIL corpus validation: {exc}', file=sys.stderr)
        return 1
    print(f"{report['status']} numerics-replay sim: {outdir.relative_to(ROOT)}")
    if report['status'] != 'PASS':
        print(str(report.get('failure', ''))[-2000:], file=sys.stderr)
        return 1
    print(f"  vectors: {report['vectors']}")
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
