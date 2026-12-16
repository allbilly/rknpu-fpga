#!/usr/bin/env python3
"""Fail-closed check of one FP16/FP32 GEMM command stream.

The accepted unified image (`ypcb_unified_top`, image `a64e2a27`) executes
CMAC GEMM bodies through `rk_cmac_nvdla_dma`, which fetches exactly 45 body
QWORDs plus a fixed 4-QWORD PC tail and requires `START_AMOUNT == 45`
(`rtl/cmac/rk_cmac_nvdla_dma.sv`). `rk_cmac_profile` defines the 45 exact
(type, register) keys, every fixed value, and the derived shape checks
(`rtl/rk_cmac_profile.sv`). This module mirrors that contract without
touching hardware, so a writer that does not match is rejected before any
cable access.

The contract is parsed from the RTL at use time; it is not a copy that can
silently drift. A stream that this module accepts is *structurally* admitted
by the accepted image. It does not prove numerical results, the loaded
bitstream, or that a writer produced the words. Those are separate gates.

Exit codes: 0 admitted, 1 rejected, 2 usage.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path
from typing import Iterable

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_PROFILE = ROOT / 'rtl/rk_cmac_profile.sv'
BODY_QWORDS = 45
TOTAL_QWORDS = BODY_QWORDS + 4
# rk_cmac_nvdla_dma's expected tail keys, in fetch order. The fourth word's
# value is the 0xd operation-enable that rk_cmac_profile requires to trigger.
TAIL = ((0x0001_0000, 0), (0x0101_0014, 0), (0x0041_0000, 0), (0x0081_0008, 0xD))

_KEY_RE = re.compile(
    r"32'h([0-9a-fA-F]{8}):\s*(?:begin\s*)?index=(\d+);"
    r"((?:\s*fixed_field=1;\s*fixed_value=([^;]+);)?)")


class ContractError(ValueError):
    """The RTL profile cannot be parsed, or was changed incompatibly."""


def parse_words(text: str) -> list[int]:
    """Parse 64-bit words from whitespace/newline separated hex (with 0x)."""
    words = []
    for item in text.split():
        low = item.lower()
        if low.startswith('0x'):
            item = item[2:]
        if not re.fullmatch(r'[0-9a-fA-F]{1,16}', item):
            raise ValueError(f'not a 64-bit hex word: {item!r}')
        words.append(int(item, 16))
    return words


def words_from_file(path: Path) -> list[int]:
    data = path.read_bytes()
    if path.suffix == '.bin':
        if len(data) % 8:
            raise ValueError(f'{path}: byte length {len(data)} is not a multiple of 8')
        return list(int.from_bytes(data[i:i + 8], 'little')
                    for i in range(0, len(data), 8))
    return parse_words(data.decode())


def _resolve(value: str | None, output: str) -> int | None:
    if value is None:
        return None
    if value.startswith("32'h"):
        return int(value[4:], 16)
    if output not in ('fp16', 'fp32'):
        raise ValueError("output must be 'fp16' or 'fp32'")
    fp16 = output == 'fp16'
    if value == 'DATA_FORMAT_VALUE':
        return ((2 if fp16 else 5) << 29) | (2 << 26) | 2
    if value == 'BS_OW_CFG_VALUE':
        size_e = 1 if fp16 else 3
        return (size_e << 8) | (size_e << 5) | (size_e << 2) | 2
    if value == 'OUT_CVT_SCALE_VALUE':
        return 0x0001_0001 if fp16 else 0
    return int(value, 0)


def _grains(k: int) -> int:
    return {32: 1024, 64: 512, 96: 342, 128: 256, 160: 206, 192: 172,
            224: 148, 256: 128, 288: 114, 320: 104, 352: 94, 384: 86}.get(k, 80)


class Profile:
    """The exact 45-body/4-tail register contract parsed from the RTL."""

    def __init__(self, sv_path: Path = DEFAULT_PROFILE) -> None:
        text = sv_path.read_text()
        start = text.find('case (key)')
        end = text.find('endcase', start)
        if start < 0 or end < 0:
            raise ContractError(f'{sv_path}: no decoder key table')
        entries: dict[int, tuple[int, int | None]] = {}
        for match in _KEY_RE.finditer(text[start:end]):
            key = int(match.group(1), 16)
            index = int(match.group(2))
            raw = (match.group(4) or '').strip() or None
            entries[key] = (index, raw)  # symbolic value resolved per output
        body = {k: v for k, v in entries.items() if v[0] < BODY_QWORDS}
        if sorted(v[0] for v in body.values()) != list(range(BODY_QWORDS)):
            raise ContractError(f'{sv_path}: body keys are not a complete 0..44 set')
        if {v[0] for v in entries.values() if v[0] >= BODY_QWORDS} != {45, 46, 47}:
            raise ContractError(f'{sv_path}: expected three decoded tail keys')
        self.entries = entries
        self.body = body
        self.path = sv_path

    def fixed(self, output: str) -> dict[int, tuple[int, int]]:
        result = {}
        for key, (index, raw) in self.body.items():
            value = _resolve(raw, output)
            if value is not None:
                result[index] = (key, value)
        return result

    def required_indices(self) -> set[int]:
        return {index for index, _ in self.body.values()}


def _key_value(word: int) -> tuple[int, int]:
    return ((word >> 48) & 0xFFFF) << 16 | (word & 0xFFFF), (word >> 16) & 0xFFFF_FFFF


def analyze(words: Iterable[int], output: str = 'fp32',
            profile: Profile | None = None) -> dict:
    """Return a JSON-ready verdict for one complete stream."""
    profile = profile or Profile()
    words = list(words)
    fixed = profile.fixed(output)
    required = profile.required_indices()
    violations: list[dict] = []

    def fail(code: str, detail: str) -> None:
        violations.append({'code': code, 'detail': detail})

    if len(words) < 4:
        fail('short-stream', f'{len(words)} words, need 45 body + 4 tail')
        return {'ok': False, 'violations': violations, 'words': len(words)}

    tail = words[-4:]
    body = words[:-4]
    if len(body) != BODY_QWORDS:
        fail('body-qwords', f'body has {len(body)} QWORDs; the accepted image '
                            f'requires exactly {BODY_QWORDS}')
    for position, (word, (want_key, want_value)) in enumerate(zip(tail, TAIL)):
        key, value = _key_value(word)
        if key != want_key or value != want_value:
            fail('tail', f'tail word {position}: {key:08x}:{value:08x} != '
                         f'{want_key:08x}:{want_value:08x}')

    seen: set[int] = set()
    duplicates: list[int] = []
    regs: dict[int, int] = {}
    unknown: list[str] = []
    for position, word in enumerate(body):
        key, value = _key_value(word)
        entry = profile.body.get(key)
        if entry is None:
            unknown.append(f'word {position}: key {key:08x}')
            continue
        index = entry[0]
        if index in seen:
            duplicates.append(index)
        seen.add(index)
        regs[index] = value
    if unknown:
        fail('unknown-key', '; '.join(unknown[:6]) +
             (f'; and {len(unknown) - 6} more' if len(unknown) > 6 else ''))
    if duplicates:
        fail('duplicate-key', f'body indices written twice: {sorted(set(duplicates))}')
    missing = sorted(required - seen)
    if missing:
        fail('missing-key', f'body indices absent: {missing}')
    for index in sorted(required & seen):
        key, want = fixed.get(index, (None, None))
        if want is not None and regs[index] != want:
            fail('fixed-value', f'index {index} key {key:08x}: '
                                f'{regs[index]:08x} != required {want:08x}')

    shape = None
    addresses = None
    if not missing:
        # Shape/address checks also run for non-canonical streams whose 45
        # required keys are all present. That reports the numerical fields a
        # foreign writer would change, instead of stopping at structure.
        shape, shape_violations = _shape(regs)
        violations.extend({'code': 'shape', 'detail': item}
                          for item in shape_violations)
        addresses, address_violations = _addresses(regs)
        violations.extend({'code': 'address', 'detail': item}
                          for item in address_violations)

    return {
        'schema': 1,
        'ok': not violations,
        'output': output,
        'profile_sv': str(profile.path),
        'words': len(words),
        'body_qwords': len(body),
        'words_sha256': hashlib.sha256(
            b''.join(w.to_bytes(8, 'little') for w in words)).hexdigest(),
        'shape': shape,
        'buffers': addresses,
        'violations': violations,
    }


def _shape(regs: dict[int, int]) -> tuple[dict, list[str]]:
    """Mirror the RTL shape_valid expressions for derived fields."""
    rows, ai, ao = regs[7], regs[23], regs[10] & 0xFFFF
    input_bytes = rows * ai * 2
    weight_bytes = ao * ai * 2
    banks = (input_bytes + 32767) >> 15
    stride = (13 if ai > 416 else ai >> 5) << 2
    notch = ((13 if ao > 416 else ao >> 5) << 3) - 1
    checks = {
        'rows': 0 < rows <= 2047,
        'input-channels': 32 <= ai <= 4096,
        'output-channels': 32 <= ao <= 16383,
        'channels-order': ai >= ao,
        'input-multiple-32': ai & 31 == 0,
        'output-multiple-32': ao & 31 == 0,
        'row-width': rows == 1 or ai <= 384,
        'input-bytes': input_bytes <= 327680,
        'weight-bytes': weight_bytes <= 360448,
        'grains': regs[2] == _grains(ai) << 4,
        'data-size0': regs[4] == (0x1_0000 | rows),
        'data-size1': regs[5] == (((ai - 1) << 16) | ai),
        'weight-size0': regs[8] == weight_bytes & 0xFFFF_FFFF,
        'weight-size1': regs[9] == ai * 2,
        'weight-size2': regs[10] == (0x1_0100_00 | ao),
        'cbuf': regs[11] == (((12 - banks) << 4) | banks),
        'depth': regs[12] == ai >> 5,
        'stride': regs[20] == stride,
        'fc-size0': regs[22] == (0x1_0000 | rows),
        'out-size0': regs[26] == (rows - 1) << 16,
        'out-size1': regs[27] == ao - 1,
        'cube-height': regs[34] == rows - 1,
        'cube-notch': regs[35] == ((notch << 16) | notch),
        'cube-channel': regs[36] == (((ao - 1) << 16) | (ao - 1)),
        'wdma0': regs[39] == ao - 1,
        'wdma1': regs[40] == (rows - 1) << 16,
    }
    shape = {'rows': rows, 'input_channels': ai, 'output_channels': ao}
    return shape, [name for name, ok in checks.items() if not ok]


def _addresses(regs: dict[int, int]) -> tuple[dict, list[str]]:
    base = {'input': regs[18], 'weight': regs[24], 'output': regs[31]}
    rows, ai, ao = regs[7], regs[23], regs[10] & 0xFFFF
    end = {'input': base['input'] + rows * ai * 2,
           'weight': base['weight'] + ao * ai * 2,
           'output': base['output'] + rows * ao * 4}
    problems = []
    for name in base:
        if base[name] & 0xF:
            problems.append(f'{name} base {base[name]:08x} is not 16-byte aligned')
        if end[name] > 1 << 32:
            problems.append(f'{name} range overflows 32 bits')
    for first, second in (('input', 'output'), ('weight', 'output')):
        if end[second] > base[first] and end[first] > base[second]:
            problems.append(f'{first} and output ranges overlap')
    return {'base': base, 'end': end}, problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--stream', type=Path, required=True)
    parser.add_argument('--output', choices=('fp16', 'fp32'), default='fp32')
    parser.add_argument('--profile', type=Path, default=DEFAULT_PROFILE)
    parser.add_argument('--json', type=Path)
    args = parser.parse_args(argv)
    try:
        report = analyze(words_from_file(args.stream), args.output,
                         Profile(args.profile))
    except (OSError, ValueError) as error:
        print(f'error: {error}', file=__import__('sys').stderr)
        return 2
    text = json.dumps(report, indent=2, sort_keys=True) + '\n'
    if args.json:
        args.json.write_text(text)
    print(text, end='')
    return 0 if report['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
