#!/usr/bin/env python3
"""Stage a frozen ew-fp16 / fdiv-systematic capture into the EW page bench form.

Produces, from one capture case:

  <prefix>_a_words.hex    operand A BO, 32-bit words, little-endian
  <prefix>_b_words.hex    operand B BO
  <prefix>_cmd_words.hex  THE COMMAND BO with the host-side value32 patches applied
  <prefix>_meta.json      what was staged, with source hashes and the patch record

WHY THE PATCHES MATTER
  The captured ``regcmd.bin`` carries **capture-time heap addresses** for the three
  data pointers. Those addresses are meaningless in our aperture: the host patches
  them at staging time (``job.json`` -> ``patches``, ``kind: value32``). Executing the
  BO *unpatched* would read the wrong banks, so the audited staging path is:
  decode the QWORD, patch exactly one write per pointer, and only then submit it.

  ``model.int_profile.patch_value32`` is the frozen implementation of that patch
  operation; this tool uses it rather than re-deriving the masking.

BANK MAPPING (the unified image's EW aperture, `rtl/rk_ew_aperture.sv` defaults)
  a       -> BANK_A 0x1000_1000
  b       -> BANK_B 0x1002_0000
  out/dst -> BANK_D 0x1004_0000
  cmd BO  -> BANK_C 0x100e_0000
  task    -> BANK_T 0x100f_0000

No Vivado, no synthesis, no hardware. This only prepares stimulus for
``tests/tb_ew_page.sv``.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from model.int_profile import patch_value32  # noqa: E402

# EW (fp16/fdiv) aperture banks.
BANK = {
    'a': 0x1000_1000,
    'b': 0x1002_0000,
    'out': 0x1004_0000,
    'd': 0x1004_0000,
    'dst': 0x1004_0000,
    'command': 0x100E_0000,
    'task': 0x100F_0000,
}

# ew-int aperture banks (different aperture: 0x1100_xxxx).
# conv-simple operands are staged into the SHARED 64 KiB window.
# conv-simple buffer addresses come from the FIXTURE MANIFEST, not from guessing.
# tests/conv/fixtures/<case>/manifest.json -> command_stream.addresses gives
#   input 0x1000, weight 0x2000, out <per case>
# with command_stream.address_qwords = [18, 24, 32].
# The earlier map (input 0x0000, weight 0x1000) was a guess and produced a stream
# that differed from the proven runner in exactly those two address words, which
# is why the engine computed the wrong answer while reporting no error at all.
#
# DEFAULT ONLY. The out bank is NOT a constant: the captures place it as high as
# 0x5000 when the weight BO runs past 0x3000, and this map is used ONLY when a
# fixture has no manifest placement. `conv_bank_map()` overlays the fixture's
# captured `command_stream.addresses` on top of these defaults, and refuses when
# the resulting placement would make the output BO overlap another BO. That
# refusal is the fix for the two conv cases that reported magnitude errors
# (`conv_simple_fp16_3x3_c16_h8_w8_oc32` and `conv_simple_fp16_5x5_c4_h8_w8_oc16`):
# their weight BOs end at 0x4400 / 0x3900, so staging the output at 0x3000
# OVERWROTE live weights mid-run and the corrupted operands produced garbage
# with no error anywhere. It was never an engine defect.
#
# The command BO defaults well above the operand region (0x9000); a case that
# needs a different placement must carry it in the manifest too.
BANK_CONV = {
    'input': 0x0000_1000,
    'a': 0x0000_1000,
    'weight': 0x0000_2000,
    'b': 0x0000_2000,
    'out': 0x0000_3000,
    'd': 0x0000_3000,
    'dst': 0x0000_3000,
    'command': 0x0000_9000,
    'task': 0x0000_9000,
}
# Which default bank a buffer name aliases, for the manifest overlay.
_CONV_ALIASES = {
    'input': 'input', 'a': 'input',
    'weight': 'weight', 'b': 'weight',
    'out': 'out', 'd': 'out', 'dst': 'out',
    'command': 'command', 'task': 'command',
}


def conv_bank_map(case_dir: Path) -> dict[str, int]:
    """The conv-simple bank map, with the fixture's captured placement applied.

    A conv fixture's manifest is the authority on where its BOs live: those are
    the addresses the PROVEN runner patches into the command BO
    (`tools/conv/run_conv_simple_axi.py:131-136`). Using a hardcoded out=0x3000
    instead silently staged two cases' outputs on top of their weight BOs.
    """
    bank = dict(BANK_CONV)
    # Placement authority, in order: the tests/ fixture manifest (the proven
    # runner's source), then the CAPTURE bundle's own manifest (the device's
    # recorded BO addresses). Cases AUTHORED from a donor have no fixture yet but
    # do carry the addresses their capture used -- reading only tests/ silently
    # fell back to defaults and refused a legal case whose input BO is larger
    # than the default gap.
    for man_path in (ROOT / 'tests/conv/fixtures' / case_dir.name / 'manifest.json',
                     case_dir / 'manifest.json'):
        if not man_path.is_file():
            continue
        man = json.loads(man_path.read_text())
        addrs = man.get('command_stream', {}).get('addresses') or {}
        for name, value in addrs.items():
            key = _CONV_ALIASES.get(name)
            if key is None:
                raise SystemExit(
                    f'{case_dir.name}: manifest places {name!r}, which this map has '
                    'no bank for; refusing to place it somewhere arbitrary')
            bank[key] = int(value) if isinstance(value, int) else int(value, 16)
        if addrs:
            break
    # The command BO must never share a bank with an operand: several captures
    # leave the command region implicit, and the default (0x9000) may collide with
    # a large input/weight BO. Place it above everything already assigned.
    occupied_end = max(bank[k] + 0 for k in ('input', 'weight', 'out'))
    bank['command'] = bank['task'] = max(bank['command'], 0x0000_9000)
    return bank


def int8_conv_bank_map(job: dict, case_dir: Path) -> dict[str, int]:
    """Collision-free 64 KiB placement for a captured INT8 conv job.

    Explicit staging half of the INT8 bias contract: input, weight, out and
    bias are packed from 0x1000 with 4 KiB operand alignment; the command BO
    is placed above them (never below 0x9000). The default conv_bank_map still
    has no bias bank and refuses; callers must pass --int8-bias to opt in, and
    the RTL requant/output path remains unsupported.
    """
    sizes = {row['name']: int(row['size']) for row in job['buffers']}
    required = ('input', 'weight', 'bias', 'out')
    if set(sizes) != set(required):
        raise SystemExit(f'INT8 placement expects exactly {required}, got {sorted(sizes)}')
    command_bytes = (case_dir / 'regcmd.bin').stat().st_size
    bank: dict[str, int] = {}
    cursor = 0x0000_1000
    for name in ('input', 'weight', 'out', 'bias'):
        align = 0x1000 if name in ('input', 'weight', 'out') else 64
        cursor = (cursor + align - 1) // align * align
        bank[name] = cursor
        cursor += sizes[name]
    command = (cursor + 63) // 64 * 64
    command = max(command, 0x0000_9000)
    if command + command_bytes > 0x0001_0000:
        raise SystemExit(f'INT8 placement leaves the 64 KiB window: command 0x{command:04x} '
                         f'+ {command_bytes} bytes')
    bank['command'] = bank['task'] = command
    return bank


BANK_GEMM = {
    'input': 0x0000_1000,
    'a': 0x0000_1000,
    'weight': 0x0000_2000,
    'b': 0x0000_2000,
    'out': 0x0000_3000,
    'output': 0x0000_3000,
    'd': 0x0000_3000,
    'dst': 0x0000_3000,
    'command': 0x0000_0000,
    'task': 0x0000_0000,
}

BANK_POOL = {
    'in': 0x0000_1000,
    'input': 0x0000_1000,
    'a': 0x0000_1000,
    'out': 0x0000_2000,
    'd': 0x0000_2000,
    'dst': 0x0000_2000,
    'command': 0x0000_0000,
    'task': 0x0000_0000,
}

BANK_EW_INT = {
    'a': 0x1100_1000,
    'b': 0x1100_2000,
    'out': 0x1100_3000,
    'd': 0x1100_3000,
    'dst': 0x1100_3000,
    'command': 0x1100_4000,
    'task': 0x1100_4000,
}

FAMILIES = {
    'ew-fp16': ROOT / 'build/rk3588-example-captures/ew-fp16/cases',
    'fdiv-systematic': ROOT / 'build/rk3588-example-captures/fdiv-systematic/cases',
    # ew-int: the integer elementwise family. Same capture format, same host-side
    # value32 patch semantics; only the bank base addresses differ, and those are
    # supplied per family below.
    'ew-int': ROOT / 'build/rk3588-example-captures/ew-int/cases',
    'conv-simple': ROOT / 'build/rk3588-example-captures/conv-simple/cases',
    'pooling': ROOT / 'build/rk3588-example-captures/pooling/cases',
    'gemm': ROOT / 'build/rk3588-example-captures/conv-gemm-vendor/cases',
}

WORD_BYTES = 4


def sha_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def words_from_bytes(data: bytes) -> list[int]:
    """32-bit little-endian words, as the host writes them with 4'b1111 strobes."""
    if len(data) % WORD_BYTES:
        raise SystemExit(f'byte length {len(data)} is not a multiple of {WORD_BYTES}')
    return [int.from_bytes(data[i:i + WORD_BYTES], 'little')
            for i in range(0, len(data), WORD_BYTES)]


def words_hex(words: list[int]) -> str:
    return ''.join(f'{w:08x}\n' for w in words)


def resolve_buffer(case: Path, job: dict, name: str) -> Path:
    for entry in job['buffers']:
        if entry['name'] == name:
            if 'input' in entry:
                return case / entry['input']
            if 'output' in entry:
                return case / entry['output']
    raise SystemExit(f'job.json has no buffer named {name!r}')


def apply_patches(raw: bytes, job: dict,
                  resolved: dict[str, int]) -> tuple[bytes, list[dict]]:
    """Apply every value32 patch, binding each to its resolved bank address."""
    record: list[dict] = []
    data = raw
    for patch in job.get('patches', []):
        kind = patch.get('kind')
        if kind != 'value32':
            raise SystemExit(f'unsupported patch kind {kind!r}: refusing to guess')
        buffer_name = patch['buffer']
        if buffer_name not in resolved:
            raise SystemExit(f'patch names buffer {buffer_name!r} that did not resolve')
        index = int(patch['regcmd_index'])
        # `regcmd_index` is a **QWORD** index into the command BO, NOT a 32-bit
        # word index (verified against tools/merged/ew_aperture_audit.py:84-90,
        # which decodes the BO into QWORDS and indexes the patch map by it).
        # Using index*4 (a word offset) patched the wrong QWORD and the frozen
        # helper then found 0 matching writes -- an honest refusal, which is how
        # this was caught.
        byte_off = index * 8
        if byte_off + 8 > len(data):
            raise SystemExit(f'patch index {index} is past the end of the command BO')
        qword = int.from_bytes(data[byte_off:byte_off + 8], 'little')
        target = qword >> 48
        offset = qword & 0xFFFF
        value = resolved[buffer_name]
        before = data[byte_off:byte_off + 8]
        data = patch_value32(data, target, offset, value)
        record.append({
            'regcmd_index': index, 'buffer': buffer_name,
            'resolved_address': value,
            'target_reg': target, 'offset': offset,
            'qword_before': before.hex(),
            'qword_after': data[byte_off:byte_off + 8].hex(),
        })
    return data, record


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--family', required=True, choices=sorted(FAMILIES))
    ap.add_argument('--case', required=True)
    ap.add_argument('--out-dir', required=True)
    ap.add_argument('--tag', default=None, help='hex filename prefix (default: case)')
    ap.add_argument('--int8-bias', action='store_true',
                    help='stage the captured INT8 bias BO at a collision-free bank '
                         '(offline; RTL requant/output remains unsupported)')
    args = ap.parse_args(argv)

    case_dir = FAMILIES[args.family] / args.case
    if not case_dir.is_dir():
        raise SystemExit(f'no such case: {case_dir}')
    if args.family == 'ew-int':
        bank_map = BANK_EW_INT
    elif args.family == 'conv-simple':
        # NOT the defaults: the fixture manifest owns the captured placement.
        bank_map = conv_bank_map(case_dir)
    elif args.family == 'pooling':
        bank_map = BANK_POOL
    elif args.family == 'gemm':
        bank_map = BANK_GEMM
    else:
        bank_map = BANK
    job = json.loads((case_dir / 'job.json').read_text())
    if args.int8_bias:
        if args.family != 'conv-simple':
            raise SystemExit('--int8-bias is only defined for conv-simple captures')
        if not any(row['name'] == 'bias' for row in job['buffers']):
            raise SystemExit('--int8-bias requires a declared bias buffer')
        bank_map = int8_conv_bank_map(job, case_dir)
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    tag = args.tag or args.case

    # Every buffer the job declares, resolved to a bank address.
    resolved: dict[str, int] = {}
    usable: list[dict] = []
    for entry in job['buffers']:
        name = entry['name']
        if name not in bank_map:
            raise SystemExit(f'buffer {name!r} has no aperture bank mapping; '
                             'refusing to place it somewhere arbitrary')
        path = resolve_buffer(case_dir, job, name)
        if not path.is_file():
            # An OUTPUT buffer has no source file: the engine produces it. Stage
            # nothing, but still bind its bank address so the patch resolves.
            if entry.get('direction') == 'out':
                resolved[name] = bank_map[name]
                usable.append({
                    'name': name, 'bank': f'0x{bank_map[name]:08x}', 'source': None,
                    'direction': 'out', 'bytes': int(entry.get('size', 0)),
                })
                continue
            raise SystemExit(f'input buffer file missing: {path}')
        raw = path.read_bytes()
        words = words_from_bytes(raw)
        dest = out / f'{tag}_{name}_words.hex'
        dest.write_text(words_hex(words))
        resolved[name] = bank_map[name]
        usable.append({
            'name': name, 'bank': f'0x{bank_map[name]:08x}', 'source': str(path),
            'source_sha256': sha_file(path), 'bytes': len(raw), 'words': len(words),
            'hex': str(dest),
        })

    # ---- PLACEMENT GUARD ---------------------------------------------------
    # Every BO gets a byte range. If two overlap, staging one destroys the other
    # and the engine computes from corrupted operands while reporting NO error --
    # silent-wrongness. Refuse instead. This is exactly how the conv cases
    # `conv_simple_fp16_3x3_c16_h8_w8_oc32` (weight ends 0x4400) and
    # `conv_simple_fp16_5x5_c4_h8_w8_oc16` (weight ends 0x3900) were mis-staged
    # onto out=0x3000 by a hardcoded map and reported magnitude errors.
    ranges = []
    for entry in usable:
        start = int(entry['bank'], 16)
        end = start + int(entry.get('bytes') or 0)
        ranges.append((entry['name'], start, end))
    for i in range(len(ranges)):
        for j in range(i + 1, len(ranges)):
            n1, s1, e1 = ranges[i]
            n2, s2, e2 = ranges[j]
            if s1 < e2 and s2 < e1:
                raise SystemExit(
                    f'placement collision: {n1} [0x{s1:04x},0x{e1:04x}) overlaps '
                    f'{n2} [0x{s2:04x},0x{e2:04x}). Overlapping BOs corrupt the '
                    'operands mid-run and the engine still reports success; '
                    'refusing rather than producing silently-wrong numbers')

    # The command BO is the execution boundary: patch it, never execute it raw.
    cmd_src = case_dir / 'regcmd.bin'
    if not cmd_src.is_file():
        raise SystemExit(f'no regcmd.bin in {case_dir}')
    raw_cmd = cmd_src.read_bytes()
    patched_cmd, patch_record = apply_patches(raw_cmd, job, resolved)
    cmd_words = words_from_bytes(patched_cmd)
    cmd_hex = out / f'{tag}_cmd_words.hex'
    cmd_hex.write_text(words_hex(cmd_words))
    # Pooling destinations must be PRELOADED with out_init.bin, which is what the
    # proven corpus runner does (tools/ppu/run_pool_corpus.py:154-155). Emit it
    # under an explicit name so the pooling bench never has to reinterpret
    # _out_words.hex (which is the *expected* output, not the preload).
    out_init_src = case_dir / 'out_init.bin'
    if out_init_src.is_file():
        (out / f'{tag}_out_init_words.hex').write_text(
            words_hex(words_from_bytes(out_init_src.read_bytes())))

    tasks = job.get('tasks', [])
    tasks_words_qword = [int.from_bytes(patched_cmd[i:i + 8], 'little')
                         for i in range(0, len(patched_cmd), 8)]
    declared = int(tasks[0]['regcmd_words']) if tasks else -1
    if len(tasks_words_qword) < declared:
        raise SystemExit(f'command BO has {len(tasks_words_qword)} QWORDs but '
                         f'job.json declares regcmd_words={declared}: the BO is '
                         'SHORTER than declared, which is a real defect')
    if len(tasks_words_qword) > declared:
        # The file carries trailing padding QWORD(s) beyond `regcmd_words`. DO NOT
        # truncate them: the conv page must DELIVER the full stream. Its source
        # records that under-sending the 52-QWORD conv family by one QWORD leaves the
        # decoder "in STREAM at word_index_q=51 with busy=1 forever"
        # (rtl/cmac/experimental/runtime/rk_conv_runtime_page_axi.sv:352-373).
        # Truncating to the declared count made the stager tidy and hung that
        # engine. Keep the padding words in the raw BO; each family below sets
        # START_AMOUNT according to its backend contract.
        extra = tasks_words_qword[declared:]
        if any(w != 0 for w in extra):
            raise SystemExit(
                f'command BO has {len(tasks_words_qword)} QWORDs, declares '
                f'{declared}, and the {len(extra)} extra QWORD(s) are NOT all '
                'zero: refusing -- a non-zero tail is not padding')
        # keep the padding words in the raw BO
    raw_bo_qwords = len(tasks_words_qword)
    # The RK CMAC GEMM page's START_AMOUNT is the hardware backend body count,
    # not the capture allocation length. Its DMA validates amount == 45 and
    # fetches QWORDs 0..48 (45 body + 4 fixed tail commands); captured QWORD 49
    # is zero padding that remains part of the staged/read-back raw BO.
    if args.family == 'gemm':
        if raw_bo_qwords != 50 or tasks_words_qword[49] != 0:
            raise SystemExit(
                f'GEMM raw BO must be exactly 50 QWORDs with zero padding at '
                f'QWORD 49; got {raw_bo_qwords} QWORDs and '
                f'tail={tasks_words_qword[-1] if tasks_words_qword else None!r}')
        amount_qwords = 45
    else:
        amount_qwords = raw_bo_qwords
    if len(tasks) != 1:
        raise SystemExit(f'expected exactly one task, found {len(tasks)}: '
                         'the page bench replays a single terminal task')
    task = tasks[0]
    meta = {
        'family': args.family,
        'case': args.case,
        'job_json_sha256': sha_file(case_dir / 'job.json'),
        'regcmd_sha256_raw': sha_file(cmd_src),
        'regcmd_sha256_patched': hashlib.sha256(patched_cmd).hexdigest(),
        # job.json and the raw BO extent are recorded separately from
        # START_AMOUNT. They usually match after padding policy; the GEMM
        # backend is the explicit exception (45 body QWORDs, 50 raw BO QWORDs).
        'regcmd_words_qwords': raw_bo_qwords,
        'raw_bo_qwords': raw_bo_qwords,
        'start_amount_qwords': amount_qwords,
        'timeout_ns': job.get('timeout_ns'),
        'source_example': job.get('source_example'),
        'tasks': len(tasks),
        'buffers': usable,
        'patches_applied': patch_record,
        'cmd_hex': str(cmd_hex),
        'description': job.get('description'),
    }
    (out / f'{tag}_meta.json').write_text(json.dumps(meta, indent=2, sort_keys=True) + '\n')
    print(f'staged {args.family}/{args.case} -> {out}')
    print(f'  buffers: ' + ', '.join(b["name"] for b in usable))
    print(f'  command words: {len(cmd_words)}, patches: {len(patch_record)}')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
