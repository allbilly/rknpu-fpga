#!/usr/bin/env python3
"""Generate and compare a raw-bit differential corpus for candidate numerics.

The corpus is deterministic and oracle-derived, so the same vector set can be
replayed by Verilator, by the FPGA and by an authorized RK3588 capture session.
`compare` refuses to label a result hardware evidence unless the results file
names an audited YPCB target, a bitstream hash and the corpus source revision.

No hardware result is produced or implied by `generate` or by a simulation
results file.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import random
import sys

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from model import cmac, half, pool  # noqa: E402
from tools.evidence import source_revision  # noqa: E402

SCHEMA = 1
FP16_SPECIALS = [
    0x0000, 0x8000, 0x0001, 0x8001, 0x03FF, 0x0400, 0x3C00, 0xBC00,
    0x4000, 0xC000, 0x7BFF, 0xFBFF, 0x7C00, 0xFC00, 0x7E00, 0xFE01,
]
EW_OPS = ['ADD', 'SUB', 'MUL', 'MAX', 'FDIV']
HEX64 = set('0123456789abcdef')


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _int8_pixels(rng: random.Random) -> list[list[int]]:
    return [[rng.randint(-128, 127) for _ in range(16)] for _ in range(4)]


def build_corpus(seed: int = 20261222) -> dict:
    rng = random.Random(seed)
    families: dict[str, dict] = {}

    alu_vectors = []
    for op in EW_OPS:
        for a in FP16_SPECIALS:
            for b in FP16_SPECIALS:
                alu_vectors.append({'op': op, 'a': a, 'b': b})
        for _ in range(200):
            a, b = rng.getrandbits(16), rng.getrandbits(16)
            alu_vectors.append({'op': op, 'a': a, 'b': b})
    families['fp16-alu'] = {
        'rtl': 'rtl/rk_fp16_alu.sv',
        'oracle': 'fp16.alu',
        'vectors': alu_vectors,
        'expected': [half.alu(v['a'], v['b'], v['op']) for v in alu_vectors],
    }

    product_vectors = [
        {'a': a, 'b': b}
        for a in FP16_SPECIALS for b in FP16_SPECIALS
    ] + [{'a': rng.getrandbits(16), 'b': rng.getrandbits(16)} for _ in range(500)]
    families['cmac-product'] = {
        'rtl': 'rtl/rk_fp16_product.sv',
        'oracle': 'cmac.fp16_product',
        'vectors': product_vectors,
        'expected': [cmac.fp16_product_bits(v['a'], v['b']) for v in product_vectors],
    }

    for method in ('max', 'min'):
        ppu_vectors = [{'atoms': _int8_pixels(rng)} for _ in range(40)]
        expected = []
        for entry in ppu_vectors:
            flat = [value for atom in entry['atoms'] for value in atom]
            expected.append(pool.reduce_2x2_stride2(flat, 16, method))
        families[f'ppu-int-{method}'] = {
            'rtl': 'rtl/ppu/rk_ppu_pool_int_k2s2.sv',
            'oracle': 'ppu.reduce_2x2_stride2',
            'vectors': ppu_vectors,
            'expected': expected,
        }

    return {
        'schema': SCHEMA,
        'tool': 'tools/qualification/differential.py',
        'seed': seed,
        'source_revision': source_revision(),
        'families': families,
    }


def corpus_sha256(corpus: dict) -> str:
    payload = {key: value for key, value in corpus.items() if key != 'sha256'}
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def _is_hash(value) -> bool:
    return (isinstance(value, str) and len(value) == 64
            and set(value.lower()) <= HEX64)


def compare(corpus: dict, results: dict) -> tuple[bool, list[str], str]:
    """Return (ok, errors, evidence_label)."""
    errors: list[str] = []
    target = results.get('target') or {}
    kind = target.get('kind', 'simulation')
    label = 'simulation'
    if kind == 'hardware':
        if 'YPCB' not in str(target.get('name', '')):
            errors.append('hardware results must name the audited YPCB target')
        if not _is_hash(target.get('bitstream_sha256')):
            errors.append('hardware results need a 64-hex bitstream_sha256')
        if results.get('source_revision') != corpus.get('source_revision'):
            errors.append('results source_revision does not match the corpus')
        label = 'hardware' if not errors else 'simulation (invalid hardware claim)'
    elif kind != 'simulation':
        errors.append(f'unknown results target kind {kind!r}')

    if results.get('corpus_sha256') not in (None, corpus_sha256(corpus)):
        errors.append('results corpus_sha256 does not match this corpus')

    actual_families = results.get('families', {})
    for name, family in corpus['families'].items():
        actual = actual_families.get(name)
        if actual is None:
            errors.append(f'{name}: no results')
            continue
        if len(actual) != len(family['expected']):
            errors.append(f'{name}: {len(actual)} results for {len(family["expected"])} vectors')
            continue
        mismatches = [
            index for index, (got, want) in enumerate(zip(actual, family['expected']))
            if got != want
        ]
        if mismatches:
            index = mismatches[0]
            errors.append(
                f'{name}: {len(mismatches)} mismatches; first at {index} '
                f'expected {family["expected"][index]!r} got {actual[index]!r}')
    return not errors, errors, label


def collect(corpus: dict, results_dir: Path, *, kind: str = 'simulation',
            target_name: str = 'cocotb', bitstream_sha256: str | None = None) -> dict:
    """Assemble per-family raw results into the file `compare` consumes."""
    if kind == 'hardware':
        if 'YPCB' not in target_name:
            raise ValueError('hardware target must name the audited YPCB board')
        if not _is_hash(bitstream_sha256):
            raise ValueError('hardware target needs a 64-hex bitstream_sha256')
    elif kind != 'simulation':
        raise ValueError(f'unknown target kind {kind!r}')
    families = {}
    for name in corpus['families']:
        path = results_dir / f'{name}.json'
        if not path.is_file():
            raise ValueError(f'{name}: no raw results at {path}')
        families[name] = json.loads(path.read_text())
    target = {'kind': kind, 'name': target_name}
    if bitstream_sha256:
        target['bitstream_sha256'] = bitstream_sha256
    return {
        'corpus_sha256': corpus_sha256(corpus),
        'source_revision': corpus['source_revision'],
        'target': target,
        'families': families,
    }


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    gen = sub.add_parser('generate', help='write the deterministic corpus')
    gen.add_argument('output', type=Path)
    gen.add_argument('--seed', type=int, default=20261222)
    cmp_ = sub.add_parser('compare', help='compare raw results against the corpus')
    cmp_.add_argument('corpus', type=Path)
    cmp_.add_argument('results', type=Path)
    col = sub.add_parser('collect', help='assemble per-family raw results')
    col.add_argument('corpus', type=Path)
    col.add_argument('results_dir', type=Path)
    col.add_argument('output', type=Path)
    col.add_argument('--kind', choices=['simulation', 'hardware'], default='simulation')
    col.add_argument('--target-name', default='cocotb')
    col.add_argument('--bitstream-sha256')
    args = parser.parse_args(argv)

    if args.command == 'generate':
        corpus = build_corpus(args.seed)
        corpus['sha256'] = corpus_sha256(corpus)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(corpus, indent=2) + '\n')
        total = sum(len(f['vectors']) for f in corpus['families'].values())
        print(f'wrote {args.output} ({total} vectors, sha256 {corpus["sha256"]})')
        return 0

    corpus = json.loads(args.corpus.read_text())
    if corpus.get('sha256') != corpus_sha256(corpus):
        print('FAIL corpus hash does not match its content', file=sys.stderr)
        return 1

    if args.command == 'collect':
        try:
            results = collect(corpus, args.results_dir, kind=args.kind,
                              target_name=args.target_name,
                              bitstream_sha256=args.bitstream_sha256)
        except ValueError as exc:
            print(f'FAIL {exc}', file=sys.stderr)
            return 1
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(results, indent=2) + '\n')
        print(f'wrote {args.output} ({len(results["families"])} families, '
              f'target {results["target"]["kind"]})')
        return 0

    results = json.loads(args.results.read_text())
    ok, errors, label = compare(corpus, results)
    if ok:
        print(f'PASS {label} results match {len(corpus["families"])} families')
        return 0
    print(f'FAIL ({label})', file=sys.stderr)
    for error in errors:
        print(f'  - {error}', file=sys.stderr)
    return 1


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1:]))
