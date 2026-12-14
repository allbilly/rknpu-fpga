#!/usr/bin/env python3
"""Real-board replay of the unified image's six-family dispatch sequence.

This is the hardware counterpart of ``tests/tb_ypcb_unified_top.sv`` (the
same-instance mixed replay). It drives the ALREADY LOADED ``ypcb_unified_top``
image through the USER2 mailbox and the RKOP descriptor page, stages the same
frozen fixtures the simulation bench stages, and compares complete output BOs.

It NEVER programs or reconfigures the FPGA, never resets fabric state, never
writes configuration flash and never touches a bitstream device. The image must
be loaded by a separate, documented, authorized step.

Refusal gates:
  * ``--authorized`` and ``--authorization-note`` for any hardware access;
  * ``--image`` must be the bitstream SHA-256 of a real emitted unified build
    receipt (PASS, source_match, bitstream_emitted, top ypcb_unified_top);
  * ``--target`` must be the exact audited cable URI; the native bridge Tcl
    re-checks URI, DNA, INIT/DONE and USR_ACCESS;
  * ``--lease`` must be the shared YPCB JTAG lease; a nonblocking exclusive
    flock is held from before hw_server start to after hw_server stop.

Sequence (mirrors the SV bench):
  1. control-page identities (conv, GEMM, EW, ew-int) plus pool band pages 0/18;
  2. shared 64 KiB window first/last line and last word;
  3. EW/ew-int aperture bank round trips;
  4. RKOP descriptor register round trip and undefined-OP refusal;
  5. EW ADD (1.0 + 8.0 = 9.0) through one descriptor;
  6. FDIV rearm through the same EW page (eight 0.125 outputs);
  7. captured ew-int descriptor, 16 asserted output bytes;
  8. conv -> pool page 0 -> GEMM, each with complete 4096-byte BO readback and
     the same frozen comparators the simulation mixed gate uses;
  9. GEMM repeat on the same live top with a new tag.

The last steps leave the image usable (no sticky engine error). The optional
``--sequencer-failure`` negative is off by default because it leaves the EW page
error sticky until reconfiguration; run it only when a reload is planned.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import struct
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from tools.host import native_link  # noqa: E402
from tools.host import run_jtag_dual_hardware as hw  # noqa: E402
from tools.merged import run_dispatcher_corpus as corpus  # noqa: E402
from tools.merged.run_unified_top_gemm import compare_surface_and_canary  # noqa: E402

# ---- unified map (must match fpga/ypcb_unified_top.sv and the SV bench) ----
PAGE_RKCV = 0x0001_0000
PAGE_RKCM = 0x0001_1000
PAGE_RKOP = 0x0002_0000
PAGE_RKEW = 0x0002_3000
PAGE_RKEI = 0x0002_4000
BAND_BASE = 0x0004_0000
BAND_LAST_PAGE = 0x0005_2000
EW_AP_BANK_A = 0x1000_1000
EW_AP_BANK_B = 0x1002_0000
EW_AP_BANK_D = 0x1004_0000
EWI_AP_BANK_A = 0x1100_1000
EWI_AP_BANK_B = 0x1100_2000
EWI_AP_BANK_D = 0x1100_3000
EWI_AP_BANK_C = 0x1100_4000
EW_CMD_BANK = 0x100E_0000
MIX_CONV_INPUT = 0x0000_1000
MIX_CONV_WEIGHT = 0x0000_2000
MIX_CONV_OUTPUT = 0x0000_3000
MIX_CONV_COMMAND = 0x0000_9000
MIX_POOL_INPUT = 0x0000_1000
MIX_POOL_OUTPUT = 0x0000_2000
MIX_POOL_COMMAND = 0x0000_0000
MIX_GEMM_INPUT = 0x0000_1000
MIX_GEMM_WEIGHT = 0x0000_2000
MIX_GEMM_OUTPUT = 0x0000_3000
MIX_GEMM_COMMAND = 0x0000_0000

ID_RKCV = 0x524B_4356
ID_RKCM = 0x524B_434D
ID_RKEW = 0x524B_4557
ID_RKEI = 0x524B_4549
ID_RKOP = 0x524B_4F50
BAND_ID_BASE = 0x524B_5001

RKOP_COMMAND = 0x0C
RKOP_OP = 0x10
RKOP_CMD_ADDR = 0x14
RKOP_CMD_AMOUNT = 0x18
RKOP_TAG = 0x1C
RKOP_STATUS = 0x08
RKOP_RES_TAG = 0x20
RKOP_RES_TASKS = 0x24
RKOP_RES_CODE = 0x28
RKOP_RES_ENGINE = 0x2C
RKOP_ENG_CODE = 0x30
RKOP_PAGE_INDEX = 0x34

ST_BUSY = 1 << 4
ST_DONE = 1 << 5
ST_ERROR = 1 << 6

CONV_CASE = 'conv_simple_fp16_1x1_c4_h8_w8_oc16'
POOL_CASE = 'fp16_avg_global_k3x5_valid_c8_h3w5'
GEMM_CASE = 'gemm_m2_n2_k1'
EW_CASE = 'fdiv_p1_n8'
EWINT_CASE = 'int16_add_c8_w1'
CORPUS_GEMM_CASES = (
    'gemm_m2_n2_k1', 'gemm_m1_n16_k32', 'gemm_m2_n16_k32', 'gemm_m4_n32_k64',
)
CORPUS_EWINT_CASES = (
    'int8_add_c8_w1', 'int8_max_c8_w1', 'int8_min_c8_w1', 'int8_mul_c8_w1',
    'int16_add_c8_w1', 'int16_minus_c8_w1', 'int16_mul_c8_w1',
    'int32_add_c8_w2', 'int32_max_c8_w2', 'int32_mul_int16_operand_c8_w2',
    'int8_add_c9_w1_layout', 'int16_add_c9_w1_layout',
    'int16_minus_c9_w1_layout', 'int32_add_c9_w1_layout',
    'int16_add_to_int32_c8_w1',
)
CONV_CORPUS_CASES = (
    'conv_simple_fp16_1x1_c4_h8_w8_oc16',
    'conv_simple_fp16_3x3_c4_h8_w8_oc16',
    'conv_simple_fp16_5x5_c4_h8_w8_oc16',
    'conv_simple_fp16_1x1_c32_h8_w8_oc32',
    'conv_simple_fp16_3x3_c16_h8_w8_oc32',
    'conv_simple_fp16_3x3_c32_h14_w14_oc16',
    # Promoted after the 2026-12-14 hardware replay: the runtime decoder's
    # 324-pixel bound accepts this captured H18/W18 geometry and the full
    # 8192-byte device BO compares bit-exact (4096/4096 elements).
    'conv_simple_fp16_3x3_c16_h18_w18_oc16',
)
# The two READY quantized captures. They use the 70-QWORD INT8 stream and the
# gated host bias bank; the page selects the family from that declared length.
CONV_INT8_CASES = (
    'simple_conv_int8_5x5_c8_h8_w8_oc32',
    'simple_conv_int8_depthwise_3x3_c64_h8_w8_oc64_g64',
)
# The 5x5 INT8 weight BO occupies 0x2000..0xe800, so the usual 0x9000 command
# slot would overlap it. 0xe900..0xeb30 is free for both captured cases.
CONV_INT8_COMMAND = 0x0000_E900
CONV_INT8_CANARY = 0xA5A5_A5A5
_POOL_MANIFEST = json.loads(
    (ROOT / 'build/rk3588-example-captures/pooling/manifest.json').read_text())
POOL_CORPUS_CASES = tuple(sorted(_POOL_MANIFEST['ready_cases']))
POOL_CORPUS_CASE = 'fp16_avg_global_k3x5_valid_c8_h3w5'
if POOL_CORPUS_CASE != POOL_CORPUS_CASES[0]:
    raise ValueError('pool page 0 changed')
STAGER = 'tools/merged/stage_ew_page_case.py'
EW_ADD_CMD = 'tests/ew_page_cmd_for_integration.hex'
GEMM_CANARY = 0xA5C3_5A3C

SPECS = [
    ('conv-simple', CONV_CASE),
    ('pooling', POOL_CASE),
    ('gemm', GEMM_CASE),
    ('ew-fp16', EW_CASE),
    ('ew-int', EWINT_CASE),
]


def sha_file(path):
    return hw.sha_file(path)


def utc_now():
    return datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def need(condition, message):
    if not condition:
        raise ValueError(message)


def find_unified_image(image_sha):
    """Find one emitted unified PASS receipt whose bitstream re-hashes to the SHA."""
    need(len(image_sha) == 64 and all(c in '0123456789abcdef' for c in image_sha),
         '--image must be a lowercase 64-digit SHA-256')
    candidates = sorted((ROOT / 'build/merged-image').glob('*/inputs.json'))
    need(candidates, 'no build/merged-image receipts found')
    matches = []
    for receipt in candidates:
        try:
            data = json.loads(receipt.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        if data.get('bitstream_sha256') != image_sha:
            continue
        bit = receipt.parent / 'implementation' / str(data.get('bitstream', ''))
        if not bit.is_file():
            continue
        if sha_file(bit) != image_sha:
            raise ValueError(f'bitstream hash changed on disk: {bit}')
        entry = {
            'receipt': str(receipt), 'receipt_sha256': sha_file(receipt),
            'bitstream': str(bit), 'bitstream_sha256': image_sha,
            'bitstream_bytes': bit.stat().st_size,
            'status': data.get('status'), 'source_match': data.get('source_match'),
            'bitstream_emitted': data.get('bitstream_emitted'),
            'hardware_accessed': data.get('hardware_accessed'),
            'top': data.get('top'), 'profile': data.get('profile'),
            'part': data.get('part'), 'page_mask': data.get('page_mask'),
            'required_page_mask': data.get('required_page_mask'),
            'source_tag': data.get('source_tag'),
            'source_manifest_sha256': data.get('source_manifest_sha256'),
            'rendered_utc': data.get('rendered_utc'), 'finished_utc': data.get('finished_utc'),
        }
        problems = []
        if entry['status'] != 'PASS':
            problems.append('status != PASS')
        if entry['source_match'] is not True:
            problems.append('source_match != true')
        if entry['bitstream_emitted'] is not True:
            problems.append('bitstream_emitted != true')
        if entry['hardware_accessed'] is not False:
            problems.append('hardware_accessed != false')
        if entry['top'] != 'ypcb_unified_top':
            problems.append('top != ypcb_unified_top')
        if entry['profile'] != 'host-jtag-unified':
            problems.append('profile != host-jtag-unified')
        if entry['part'] != 'xc7k480tffg1156-2':
            problems.append('part != xc7k480tffg1156-2')
        if entry['page_mask'] != '111111111' or entry['required_page_mask'] != '111111111':
            problems.append('page mask is not 111111111')
        if not 1024 * 1024 <= entry['bitstream_bytes'] <= 64 * 1024 * 1024:
            problems.append('bitstream size outside 1..64 MiB')
        if problems:
            raise ValueError(f'image receipt is not admissible: {receipt}: {problems}')
        matches.append(entry)
    need(len(matches) == 1, f'expected exactly one admissible unified receipt for {image_sha}, '
                            f'found {len(matches)}')
    return matches[0]


def stage_cases(stage_dir):
    stage_dir = Path(stage_dir)
    stage_dir.mkdir(parents=True, exist_ok=True)
    records = []
    for family, case in SPECS:
        cmd = [sys.executable, str(ROOT / STAGER), '--family', family,
               '--case', case, '--out-dir', str(stage_dir)]
        started = time.monotonic()
        result = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=900)
        log = stage_dir / f'stage-{family}.log'
        log.write_text(result.stdout + result.stderr)
        records.append({'family': family, 'case': case, 'command': cmd,
                        'exit': result.returncode,
                        'seconds': round(time.monotonic() - started, 3),
                        'log': str(log), 'log_sha256': sha_file(log)})
        need(result.returncode == 0, f'staging failed for {family}/{case}: {result.stderr[-800:]}')
    return records


def read_words(path):
    return hw.read_hex_words(path)


def validate_stage(stage_dir):
    """Fail closed on every pinned length, base and declared address."""
    stage_dir = Path(stage_dir)
    conv = json.loads((stage_dir / f'{CONV_CASE}_meta.json').read_text())
    pool = json.loads((stage_dir / f'{POOL_CASE}_meta.json').read_text())
    gemm = json.loads((stage_dir / f'{GEMM_CASE}_meta.json').read_text())
    conv_b = {row['name']: row for row in conv['buffers']}
    pool_b = {row['name']: row for row in pool['buffers']}
    gemm_b = {row['name']: row for row in gemm['buffers']}
    conv_manifest = json.loads((ROOT / 'tests/conv/fixtures' / CONV_CASE / 'manifest.json').read_text())
    gemm_manifest = json.loads((ROOT / 'tests/conv/fixtures' / GEMM_CASE / 'manifest.json').read_text())
    addresses = conv_manifest['command_stream']['addresses']
    counts = {
        'conv_input': len(read_words(stage_dir / f'{CONV_CASE}_input_words.hex')),
        'conv_weight': len(read_words(stage_dir / f'{CONV_CASE}_weight_words.hex')),
        'conv_command': len(read_words(stage_dir / f'{CONV_CASE}_cmd_words.hex')),
        'pool_input': len(read_words(stage_dir / f'{POOL_CASE}_in_words.hex')),
        'pool_out_init': len(read_words(stage_dir / f'{POOL_CASE}_out_init_words.hex')),
        'pool_command': len(read_words(stage_dir / f'{POOL_CASE}_cmd_words.hex')),
        'gemm_input': len(read_words(stage_dir / f'{GEMM_CASE}_input_words.hex')),
        'gemm_weight': len(read_words(stage_dir / f'{GEMM_CASE}_weight_words.hex')),
        'gemm_command': len(read_words(stage_dir / f'{GEMM_CASE}_cmd_words.hex')),
        'fdiv_command': len(read_words(stage_dir / f'{EW_CASE}_cmd_words.hex')),
        'ewint_command': len(read_words(stage_dir / f'{EWINT_CASE}_cmd_words.hex')),
        'ewint_a': len(read_words(stage_dir / f'{EWINT_CASE}_a_words.hex')),
        'ewint_b': len(read_words(stage_dir / f'{EWINT_CASE}_b_words.hex')),
        'ew_add_command': len(read_words(ROOT / EW_ADD_CMD)),
    }
    expected_counts = {
        'conv_input': 128, 'conv_weight': 64, 'conv_command': 104,
        'pool_input': 1024, 'pool_out_init': 1024, 'pool_command': 56,
        'gemm_input': 1024, 'gemm_weight': 1024, 'gemm_command': 100,
        'fdiv_command': 44, 'ewint_command': 36,
        'ewint_a': 1024, 'ewint_b': 1024, 'ew_add_command': 44,
    }
    need(counts == expected_counts, f'staged word counts changed: {counts}')
    need(int(conv['start_amount_qwords']) == 52, 'conv amount changed')
    need(int(pool['start_amount_qwords']) == 28, 'pool amount changed')
    need(int(gemm['start_amount_qwords']) == 45, 'GEMM amount changed')
    need(int(conv_b['input']['bank'], 16) == MIX_CONV_INPUT, 'conv input base changed')
    need(int(conv_b['weight']['bank'], 16) == MIX_CONV_WEIGHT, 'conv weight base changed')
    need(int(conv_b['out']['bank'], 16) == MIX_CONV_OUTPUT, 'conv output base changed')
    need(int(conv_b['input']['bytes']) == 512 and int(conv_b['weight']['bytes']) == 256,
         'conv operand extents changed')
    need(int(addresses['input']) == MIX_CONV_INPUT and
         int(addresses['weight']) == MIX_CONV_WEIGHT and
         int(addresses['out']) == MIX_CONV_OUTPUT,
         'conv command-stream addresses no longer match the bench bases')
    need(int(pool_b['in']['bank'], 16) == MIX_POOL_INPUT and
         int(pool_b['out']['bank'], 16) == MIX_POOL_OUTPUT,
         'pool bases changed')
    need(int(pool_b['in']['bytes']) == 4096 and int(pool_b['out']['bytes']) == 4096,
         'pool extents changed')
    need(int(gemm_b['input']['bank'], 16) == MIX_GEMM_INPUT and
         int(gemm_b['weight']['bank'], 16) == MIX_GEMM_WEIGHT and
         int(gemm_b['output']['bank'], 16) == MIX_GEMM_OUTPUT,
         'GEMM bases changed')
    need(int(gemm_b['input']['bytes']) == 4096 and int(gemm_b['weight']['bytes']) == 4096 and
         int(gemm_b['output']['bytes']) == 4096, 'GEMM extents changed')
    need(int(gemm_manifest['layout']['output_bytes']) == 256, 'GEMM surface extent changed')
    need(int(gemm_manifest['comparison']['compared_bytes']) == 256, 'GEMM compared extent changed')
    for name in ('expected.bin', 'expected.mask.bin'):
        need((ROOT / 'build/rk3588-example-captures/ew-int/cases' / EWINT_CASE / name).is_file(),
             f'missing ew-int oracle {name}')
    need((ROOT / 'tests/conv/fixtures' / CONV_CASE / 'device_out.bin').is_file(),
         'missing conv device oracle')
    need((ROOT / 'tests/conv/fixtures' / GEMM_CASE / 'device_out.bin').is_file(),
         'missing GEMM device oracle')
    need((ROOT / 'tests/ppu_pooling/fixtures' / POOL_CASE / 'device_out.bin').is_file(),
         'missing pooling device oracle')
    return {'counts': counts, 'conv_meta': conv, 'pool_meta': pool, 'gemm_meta': gemm,
            'conv_manifest': conv_manifest, 'gemm_manifest': gemm_manifest}


def stage_corpus_cases(stage_dir):
    """Stage the supported GEMM, ew-int, conv-simple and pooling corpus cases."""
    stage_dir = Path(stage_dir)
    stage_dir.mkdir(parents=True, exist_ok=True)
    records = []
    for family, cases, extra in (('gemm', CORPUS_GEMM_CASES, []),
                                 ('ew-int', CORPUS_EWINT_CASES, []),
                                 ('conv-simple', CONV_CORPUS_CASES, []),
                                 ('conv-simple', CONV_INT8_CASES, ['--int8-bias']),
                                 ('pooling', POOL_CORPUS_CASES, [])):
        for case in cases:
            cmd = [sys.executable, str(ROOT / STAGER), '--family', family,
                   '--case', case, '--out-dir', str(stage_dir)] + extra
            started = time.monotonic()
            result = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True,
                                    timeout=900)
            log = stage_dir / f'stage-{family}-{case}.log'
            log.write_text(result.stdout + result.stderr)
            records.append({'family': family, 'case': case, 'command': cmd,
                            'exit': result.returncode,
                            'seconds': round(time.monotonic() - started, 3),
                            'log': str(log), 'log_sha256': sha_file(log)})
            need(result.returncode == 0,
                 f'staging failed for {family}/{case}: {result.stderr[-800:]}')
    return records


def validate_corpus_stage(stage_dir):
    """Fail closed on every corpus case's lengths, banks, oracles and surfaces."""
    stage_dir = Path(stage_dir)
    cases = {}
    for case in CORPUS_GEMM_CASES:
        meta = json.loads((stage_dir / f'{case}_meta.json').read_text())
        buffers = {row['name']: row for row in meta['buffers']}
        manifest = json.loads((ROOT / 'tests/conv/fixtures' / case / 'manifest.json').read_text())
        command_words = len(read_words(stage_dir / f'{case}_cmd_words.hex'))
        need(int(meta['start_amount_qwords']) == 45, f'{case}: GEMM amount changed')
        need(int(meta['raw_bo_qwords']) == 50, f'{case}: GEMM raw BO changed')
        need(command_words == 100, f'{case}: GEMM command words changed')
        need(len(read_words(stage_dir / f'{case}_input_words.hex')) == 1024,
             f'{case}: GEMM input length changed')
        need(len(read_words(stage_dir / f'{case}_weight_words.hex')) == 1024,
             f'{case}: GEMM weight length changed')
        need(int(buffers['input']['bank'], 16) == MIX_GEMM_INPUT and
             int(buffers['weight']['bank'], 16) == MIX_GEMM_WEIGHT and
             int(buffers['output']['bank'], 16) == MIX_GEMM_OUTPUT,
             f'{case}: GEMM banks changed')
        need(int(buffers['input']['bytes']) == 4096 and
             int(buffers['weight']['bytes']) == 4096 and
             int(buffers['output']['bytes']) == 4096, f'{case}: GEMM extents changed')
        addresses = manifest['command_stream']['addresses']
        need(int(addresses['input']) == MIX_GEMM_INPUT and
             int(addresses['weight']) == MIX_GEMM_WEIGHT and
             int(addresses['output']) == MIX_GEMM_OUTPUT,
             f'{case}: GEMM command addresses changed')
        oracle = ROOT / 'tests/conv/fixtures' / case / 'device_out.bin'
        need(oracle.is_file() and oracle.stat().st_size == 4096,
             f'{case}: GEMM device oracle missing/changed')
        surface = int(manifest['layout']['output_bytes'])
        compared = int(manifest['comparison']['compared_bytes'])
        need(surface in (128, 256, 512) and compared == surface,
             f'{case}: GEMM surface/comparison extent changed')
        cases[f'gemm:{case}'] = {'amount': 45, 'command_words': command_words,
                                 'surface_bytes': surface,
                                 'tolerance': float(corpus.GEMM_TOL[case])}
    for case in CORPUS_EWINT_CASES:
        meta = json.loads((stage_dir / f'{case}_meta.json').read_text())
        buffers = {row['name']: row for row in meta['buffers']}
        amount = int(meta['start_amount_qwords'])
        command_words = len(read_words(stage_dir / f'{case}_cmd_words.hex'))
        need(amount in (18, 31, 44), f'{case}: ew-int amount changed')
        need(command_words == 2 * amount, f'{case}: ew-int command length changed')
        need(len(read_words(stage_dir / f'{case}_a_words.hex')) == 1024 and
             len(read_words(stage_dir / f'{case}_b_words.hex')) == 1024,
             f'{case}: ew-int operand length changed')
        need(int(buffers['a']['bank'], 16) == EWI_AP_BANK_A and
             int(buffers['b']['bank'], 16) == EWI_AP_BANK_B and
             int(buffers['out']['bank'], 16) == EWI_AP_BANK_D,
             f'{case}: ew-int banks changed')
        capture = ROOT / 'build/rk3588-example-captures/ew-int/cases' / case
        expected = (capture / 'expected.bin').read_bytes()
        mask = (capture / 'expected.mask.bin').read_bytes()
        need(len(expected) == 4096 and len(mask) == 4096,
             f'{case}: ew-int oracle/mask length changed')
        need(set(mask) <= {0x00, 0xFF}, f'{case}: ew-int mask is not 00/ff')
        asserted = sum(1 for value in mask if value)
        need(asserted > 0, f'{case}: ew-int mask asserts no bytes')
        cases[f'ew-int:{case}'] = {'amount': amount, 'command_words': command_words,
                                   'asserted_bytes': asserted}
    for case in CONV_CORPUS_CASES:
        meta = json.loads((stage_dir / f'{case}_meta.json').read_text())
        buffers = {row['name']: row for row in meta['buffers']}
        amount = int(meta['start_amount_qwords'])
        command_words = len(read_words(stage_dir / f'{case}_cmd_words.hex'))
        input_words = len(read_words(stage_dir / f'{case}_input_words.hex'))
        weight_words = len(read_words(stage_dir / f'{case}_weight_words.hex'))
        out_bytes = int(buffers['out']['bytes'])
        need(amount == 52, f'{case}: conv amount changed')
        need(command_words == 104, f'{case}: conv command words changed')
        need(input_words * 4 == int(buffers['input']['bytes']),
             f'{case}: conv input length changed')
        need(weight_words * 4 == int(buffers['weight']['bytes']),
             f'{case}: conv weight length changed')
        need(out_bytes % 64 == 0, f'{case}: conv output extent is not block aligned')
        for name in ('input', 'weight', 'out'):
            start = int(buffers[name]['bank'], 16)
            need(start + int(buffers[name]['bytes']) <= 0x10000,
                 f'{case}: conv {name} leaves the 64 KiB window')
        need(MIX_CONV_COMMAND + command_words * 4 <= 0x10000,
             f'{case}: conv command leaves the window')
        oracle = ROOT / 'tests/conv/fixtures' / case / 'device_out.bin'
        if not oracle.is_file():
            oracle = (ROOT / 'build/rk3588-example-captures/conv-simple/cases' / case /
                      'device_out.bin')
        need(oracle.is_file() and oracle.stat().st_size == out_bytes,
             f'{case}: conv device oracle missing/changed')
        cases[f'conv:{case}'] = {'amount': 52, 'command_words': command_words,
                                 'out_bytes': out_bytes, 'tolerance': 0.001}
    for case in CONV_INT8_CASES:
        meta = json.loads((stage_dir / f'{case}_meta.json').read_text())
        buffers = {row['name']: row for row in meta['buffers']}
        amount = int(meta['start_amount_qwords'])
        command_words = len(read_words(stage_dir / f'{case}_cmd_words.hex'))
        out_bytes = int(buffers['out']['bytes'])
        bias_bytes = int(buffers['bias']['bytes'])
        capture = ROOT / 'build/rk3588-example-captures/conv-simple/cases' / case
        expected = (capture / 'expected.bin').read_bytes()
        need(amount == 70, f'{case}: INT8 amount changed')
        need(command_words == 140, f'{case}: INT8 command words changed')
        need(expected and len(expected) <= out_bytes and
             int(buffers['out']['bank'], 16) % 64 == 0,
             f'{case}: INT8 output extent/oracle changed')
        need(bias_bytes in (128, 256) and
             int(buffers['bias']['bank'], 16) in (0xF400, 0x5200),
             f'{case}: INT8 bias bank/extent changed')
        need(CONV_INT8_COMMAND + command_words * 4 <= 0x10000,
             f'{case}: INT8 command leaves the window')
        for name in ('input', 'weight', 'bias', 'out'):
            start = int(buffers[name]['bank'], 16)
            end = start + int(buffers[name]['bytes'])
            need(end <= 0x10000,
                 f'{case}: INT8 {name} leaves the 64 KiB window')
            need(end <= CONV_INT8_COMMAND or
                 start >= CONV_INT8_COMMAND + command_words * 4,
                 f'{case}: INT8 command overlaps the {name} BO')
        cases[f'conv:{case}'] = {
            'amount': 70, 'command_words': command_words,
            'command_base': CONV_INT8_COMMAND, 'out_bytes': out_bytes,
            'oracle_bytes': len(expected), 'int8': True,
            'bias_base': int(buffers['bias']['bank'], 16),
            'tolerance': 0,
        }
    for page_index, case in enumerate(POOL_CORPUS_CASES):
        meta = json.loads((stage_dir / f'{case}_meta.json').read_text())
        buffers = {row['name']: row for row in meta['buffers']}
        amount = int(meta['start_amount_qwords'])
        command_words = len(read_words(stage_dir / f'{case}_cmd_words.hex'))
        need(0 < amount <= 64 and command_words == 2 * amount,
             f'{case}: pool amount/command length changed')
        need(int(buffers['in']['bank'], 16) == MIX_POOL_INPUT and
             int(buffers['out']['bank'], 16) == MIX_POOL_OUTPUT,
             f'{case}: pool banks changed')
        need(int(buffers['in']['bytes']) == 4096 and
             int(buffers['out']['bytes']) == 4096,
             f'{case}: pool extents changed')
        pool_oracle = (ROOT / 'tests/ppu_pooling/fixtures' / case /
                       'device_out.bin')
        need(pool_oracle.is_file() and pool_oracle.stat().st_size == 4096,
             f'{case}: pool oracle missing/changed')
        need(page_index < 19, f'{case}: pool page index out of range')
        cases[f'pool:{case}'] = {'amount': amount, 'command_words': command_words,
                                 'out_bytes': 4096, 'page_index': page_index}
    skipped = []
    conv_manifest = json.loads((ROOT / 'build/rk3588-example-captures/conv-simple/'
                                'manifest.json').read_text())
    for row in conv_manifest['cases']:
        if (row['case'] not in CONV_CORPUS_CASES and
                row['case'] not in CONV_INT8_CASES):
            skipped.append({'family': 'conv-simple', 'case': row['case'],
                            'status': row.get('status'),
                            'reason': 'unsupported status or engine-refused geometry'})
    pool_manifest = json.loads((ROOT / 'build/rk3588-example-captures/pooling/'
                                'manifest.json').read_text())
    for row in pool_manifest['cases']:
        if row['case'] not in POOL_CORPUS_CASES:
            skipped.append({'family': 'pooling', 'case': row['case'],
                            'status': row.get('status'),
                            'reason': 'BLOCKED pooling manifest case'})
    return {'cases': cases, 'skipped': skipped,
            'counts': {'gemm_cases': len(CORPUS_GEMM_CASES),
                       'ew_int_cases': len(CORPUS_EWINT_CASES),
                       'conv_cases': len(CONV_CORPUS_CASES) + len(CONV_INT8_CASES),
                       'conv_int8_cases': len(CONV_INT8_CASES),
                       'pool_cases': len(POOL_CORPUS_CASES),
                       'skipped': len(skipped)}}


class SuiteFailure(RuntimeError):
    pass


class Suite:
    def __init__(self, session, stage_dir, out_dir, *, job_timeout=30.0):
        self.session = session
        self.stage = Path(stage_dir)
        self.out = Path(out_dir)
        self.job_timeout = float(job_timeout)
        self.checks = []
        self.comparisons = {}
        self.dumps = {}

    # -- primitives -------------------------------------------------------
    def rd(self, address):
        return self.session.read_word(address)

    def wr(self, address, value):
        self.session.write_word(address, value)

    def check(self, name, *, passed=True, **detail):
        record = {'name': name, 'passed': bool(passed), **detail}
        self.checks.append(record)
        need(passed, f'check failed: {name}: {detail}')
        return record

    def stage_words(self, base, words):
        index = 0
        while index + 16 <= len(words):
            self.session.write_block(base + index * 4, hw.words_bytes(words[index:index + 16]))
            index += 16
        while index < len(words):
            self.session.write_word(base + index * 4, words[index])
            index += 1

    def fill_canary(self, base, value, nbytes):
        need(nbytes % 64 == 0, 'canary extent must be a whole number of blocks')
        block = struct.pack('<16I', *([value] * 16))
        for offset in range(0, nbytes, 64):
            self.session.write_block(base + offset, block)

    def dump(self, base, nbytes, name):
        need(nbytes % 64 == 0, 'dump extent must be a whole number of blocks')
        path = self.out / name
        with path.open('w') as stream:
            for offset in range(0, nbytes, 64):
                block = self.session.read_block(base + offset)
                for lane in range(16):
                    stream.write(f'{int.from_bytes(block[lane * 4:lane * 4 + 4], "little"):08x}\n')
        self.dumps[name] = {'path': str(path), 'sha256': sha_file(path), 'bytes': nbytes}
        return path

    def poll_done(self, what):
        deadline = time.monotonic() + self.job_timeout
        last = None
        while True:
            status = self.rd(PAGE_RKOP + RKOP_STATUS)
            last = status
            if status & (ST_DONE | ST_ERROR):
                return status
            if time.monotonic() >= deadline:
                raise SuiteFailure(f'{what}: completion timeout, last STATUS={status:#010x}')
            time.sleep(0.002)

    def submit(self, op, command_base, qwords, tag, slot, what, *, expect_ok=True,
               expect_tasks=1, page_index=0):
        self.wr(PAGE_RKOP + RKOP_COMMAND, 2)          # ACK prior result, if any
        self.wr(PAGE_RKOP + RKOP_OP, op)
        self.wr(PAGE_RKOP + RKOP_CMD_ADDR, command_base)
        self.wr(PAGE_RKOP + RKOP_CMD_AMOUNT, qwords)
        self.wr(PAGE_RKOP + RKOP_TAG, tag)
        self.wr(PAGE_RKOP + RKOP_PAGE_INDEX, page_index)
        self.wr(PAGE_RKOP + RKOP_COMMAND, 1)          # SUBMIT
        status = self.poll_done(what)
        result = {
            'what': what, 'op': op, 'command_base': command_base, 'qwords': qwords,
            'tag': tag, 'page_index': page_index, 'status': status,
            'result_code': self.rd(PAGE_RKOP + RKOP_RES_CODE),
            'result_tag': self.rd(PAGE_RKOP + RKOP_RES_TAG),
            'result_tasks': self.rd(PAGE_RKOP + RKOP_RES_TASKS),
            'result_engine': self.rd(PAGE_RKOP + RKOP_RES_ENGINE),
            'engine_code': self.rd(PAGE_RKOP + RKOP_ENG_CODE),
        }
        if expect_ok:
            need(status & ST_DONE and not status & ST_ERROR,
                 f'{what}: STATUS={status:#010x} is not clean completion')
            need(result['result_code'] == 0, f'{what}: RESULT_CODE={result["result_code"]}')
            need(result['result_tag'] == tag, f'{what}: RESULT_TAG={result["result_tag"]:#x}')
            if expect_tasks is not None:
                need(result['result_tasks'] == expect_tasks,
                     f'{what}: RESULT_TASKS={result["result_tasks"]} expected {expect_tasks}')
            need(result['result_engine'] == slot,
                 f'{what}: RESULT_ENGINE={result["result_engine"]} expected {slot}')
        self.checks.append({'name': what, **{k: result[k] for k in
                                             ('status', 'result_code', 'result_tag', 'result_tasks',
                                              'result_engine', 'engine_code')}, 'passed': True})
        return result

    # -- suite ------------------------------------------------------------
    def run(self):
        self.identities()
        self.window()
        self.apertures()
        self.descriptor_gate()
        self.ew_add()
        self.fdiv()
        self.ewint()
        self.conv()
        self.pool()
        self.gemm()
        return {'checks': self.checks, 'comparisons': self.comparisons, 'dumps': self.dumps}

    def identities(self):
        for name, base, ident in (
                ('conv', PAGE_RKCV, ID_RKCV), ('gemm', PAGE_RKCM, ID_RKCM),
                ('ew', PAGE_RKEW, ID_RKEW), ('ew_int', PAGE_RKEI, ID_RKEI),
                ('rkop', PAGE_RKOP, ID_RKOP),
                ('pool_page0', BAND_BASE, BAND_ID_BASE),
                ('pool_page18', BAND_LAST_PAGE, BAND_ID_BASE + 18)):
            value = self.rd(base)
            self.check(f'identity:{name}', observed=f'{value:08x}', expected=f'{ident:08x}',
                       passed=value == ident)
        self.session._verified = True

    def window(self):
        pattern_a = int.from_bytes(bytes.fromhex(
            '0123456789abcdeffedcba9876543210deadbeef0badf00d13579bdf2468ace0'), 'little')
        pattern_b = int.from_bytes(bytes.fromhex(
            'feedfacecafebabe00112233445566778899aabbccddeeff1020304050607080'), 'little')
        self.session.write_block(0x0000_0000, pattern_a.to_bytes(64, 'little'))
        self.check('window:first_line', passed=self.session.read_block(0x0000_0000) ==
                   pattern_a.to_bytes(64, 'little'))
        self.session.write_block(0x0000_FFC0, pattern_b.to_bytes(64, 'little'))
        self.check('window:last_line', passed=self.session.read_block(0x0000_FFC0) ==
                   pattern_b.to_bytes(64, 'little'))
        self.wr(0x0000_FFF8, 0xCAFE_BABE)
        self.check('window:last_word', observed=f'{self.rd(0x0000_FFF8):08x}',
                   passed=self.rd(0x0000_FFF8) == 0xCAFE_BABE)

    def apertures(self):
        for name, base, value in (('ew_a', EW_AP_BANK_A, 0xBEEF),
                                  ('ew_b', EW_AP_BANK_B, 0xCAFE),
                                  ('ew_d', EW_AP_BANK_D, 0xF00D)):
            self.wr(base, value)
            observed = self.rd(base)
            self.check(f'aperture:{name}', observed=f'{observed:08x}',
                       expected=f'{value:08x}', passed=observed == value)
        pattern_b = bytes.fromhex(
            'feedfacecafebabe00112233445566778899aabbccddeeff1020304050607080') + b'\x00' * 32
        pattern_c = bytes.fromhex(
            '111122223333444455556666777788889999aaaabbbbccccddddeeeeffff0001') + b'\x00' * 32
        for name, base, payload in (('ewi_a', EWI_AP_BANK_A, pattern_b),
                                    ('ewi_b', EWI_AP_BANK_B, pattern_c),
                                    ('ewi_d', EWI_AP_BANK_D,
                                     bytes(b ^ 0xFF for b in pattern_b)),
                                    ('ewi_c', EWI_AP_BANK_C,
                                     bytes(b ^ 0xFF for b in pattern_a_bytes()))):
            self.session.write_block(base, payload)
            self.check(f'aperture:{name}', passed=self.session.read_block(base) == payload)

    def descriptor_gate(self):
        self.wr(PAGE_RKOP + RKOP_OP, 3)
        self.check('rkop:op_roundtrip', passed=self.rd(PAGE_RKOP + RKOP_OP) == 3)
        self.wr(PAGE_RKOP + RKOP_CMD_ADDR, 0x1000_1000)
        self.check('rkop:addr_roundtrip', passed=self.rd(PAGE_RKOP + RKOP_CMD_ADDR) == 0x1000_1000)
        self.wr(PAGE_RKOP + RKOP_CMD_AMOUNT, 22)
        self.check('rkop:amount_roundtrip', passed=self.rd(PAGE_RKOP + RKOP_CMD_AMOUNT) == 22)
        self.wr(PAGE_RKOP + RKOP_TAG, 0xD15C_0001)
        self.check('rkop:tag_roundtrip', passed=self.rd(PAGE_RKOP + RKOP_TAG) == 0xD15C_0001)
        self.wr(PAGE_RKOP + RKOP_OP, 7)
        self.wr(PAGE_RKOP + RKOP_COMMAND, 1)
        code = self.rd(PAGE_RKOP + RKOP_RES_CODE)
        self.check('rkop:undefined_op_refused', observed=code, expected=1, passed=code == 1)
        self.check('rkop:refused_submit_leaves_conv_idle', passed=self.rd(PAGE_RKCV) == ID_RKCV)
        self.wr(PAGE_RKOP + RKOP_COMMAND, 2)

    def ew_add(self):
        self.wr(EW_AP_BANK_A, 0x3C00)
        self.wr(EW_AP_BANK_B, 0x4800)
        self.stage_words(EW_CMD_BANK, read_words(ROOT / EW_ADD_CMD))
        self.submit(3, EW_CMD_BANK, 22, 0xD15C_0002, 2, 'ew_add', expect_tasks=None)
        observed = self.rd(EW_AP_BANK_D)
        self.check('ew_add:output_9p0', observed=f'{observed:08x}',
                   expected='00004880', passed=observed == 0x4880)

    def fdiv(self):
        a_line = struct.pack('<32H', *([0x3C00] * 32))
        b_line = struct.pack('<32H', *([0x4800] * 32))
        self.session.write_block(EW_AP_BANK_A, a_line)
        self.session.write_block(EW_AP_BANK_B, b_line)
        self.stage_words(EW_CMD_BANK, read_words(self.stage / f'{EW_CASE}_cmd_words.hex'))
        self.submit(5, EW_CMD_BANK, 22, 0xD15C_0003, 5, 'fdiv_rearm', expect_tasks=None)
        observed = self.session.read_block(EW_AP_BANK_D)
        self.check('fdiv:eight_0p125', observed=observed[:16].hex(),
                   passed=observed[:16] == b'\x00\x30' * 8)
        self.check('fdiv:input_a_unchanged', passed=self.session.read_block(EW_AP_BANK_A) == a_line)
        self.check('fdiv:input_b_unchanged', passed=self.session.read_block(EW_AP_BANK_B) == b_line)

    def ewint(self):
        a_words = read_words(self.stage / f'{EWINT_CASE}_a_words.hex')[:16]
        b_words = read_words(self.stage / f'{EWINT_CASE}_b_words.hex')[:16]
        a_line = hw.words_bytes(a_words)
        b_line = hw.words_bytes(b_words)
        self.session.write_block(EWI_AP_BANK_A, a_line)
        self.session.write_block(EWI_AP_BANK_B, b_line)
        self.stage_words(EWI_AP_BANK_C, read_words(self.stage / f'{EWINT_CASE}_cmd_words.hex'))
        self.submit(4, EWI_AP_BANK_C, 18, 0xD15C_0004, 3, 'ewint', expect_tasks=None)
        observed = self.session.read_block(EWI_AP_BANK_D)
        expected = (ROOT / 'build/rk3588-example-captures/ew-int/cases' / EWINT_CASE /
                    'expected.bin').read_bytes()[:64]
        mask = (ROOT / 'build/rk3588-example-captures/ew-int/cases' / EWINT_CASE /
                'expected.mask.bin').read_bytes()[:64]
        asserted = [i for i in range(64) if mask[i]]
        mismatches = [i for i in asserted if observed[i] != expected[i]]
        self.check('ewint:masked_bytes', asserted=len(asserted),
                   mismatches=mismatches, passed=len(asserted) == 16 and not mismatches)
        self.check('ewint:input_a_unchanged', passed=self.session.read_block(EWI_AP_BANK_A) == a_line)
        self.check('ewint:input_b_unchanged', passed=self.session.read_block(EWI_AP_BANK_B) == b_line)

    def conv(self):
        self.stage_words(MIX_CONV_INPUT, read_words(self.stage / f'{CONV_CASE}_input_words.hex'))
        self.stage_words(MIX_CONV_WEIGHT, read_words(self.stage / f'{CONV_CASE}_weight_words.hex'))
        self.stage_words(MIX_CONV_COMMAND, read_words(self.stage / f'{CONV_CASE}_cmd_words.hex'))
        self.submit(0, MIX_CONV_COMMAND, 52, 0xC04C_0011, 0, 'conv')
        path = self.dump(MIX_CONV_OUTPUT, 4096, 'conv_output.hex')
        ok, message, record = corpus.compare('conv-simple', CONV_CASE, path)
        self.comparisons['conv'] = {'passed': ok, 'message': message, **record}
        self.check('conv:complete_bo', passed=ok, message=message)

    def pool(self):
        self.stage_words(MIX_POOL_INPUT, read_words(self.stage / f'{POOL_CASE}_in_words.hex'))
        self.stage_words(MIX_POOL_OUTPUT, read_words(self.stage / f'{POOL_CASE}_out_init_words.hex'))
        self.stage_words(MIX_POOL_COMMAND, read_words(self.stage / f'{POOL_CASE}_cmd_words.hex'))
        self.submit(1, MIX_POOL_COMMAND, 28, 0xB001_0011, 4, 'pool_page0')
        path = self.dump(MIX_POOL_OUTPUT, 4096, 'pool_output.hex')
        ok, message, record = corpus.compare('pooling', POOL_CASE, path)
        self.comparisons['pooling_page0'] = {'passed': ok, 'message': message, **record}
        self.check('pool:complete_bo', passed=ok, message=message)

    def gemm(self):
        self.stage_words(MIX_GEMM_INPUT, read_words(self.stage / f'{GEMM_CASE}_input_words.hex'))
        self.stage_words(MIX_GEMM_WEIGHT, read_words(self.stage / f'{GEMM_CASE}_weight_words.hex'))
        self.stage_words(MIX_GEMM_COMMAND, read_words(self.stage / f'{GEMM_CASE}_cmd_words.hex'))
        self.fill_canary(MIX_GEMM_OUTPUT, GEMM_CANARY, 4096)
        ref = (ROOT / 'tests/conv/fixtures' / GEMM_CASE / 'device_out.bin').read_bytes()
        tolerance = float(corpus.GEMM_TOL[GEMM_CASE])
        for label, tag, name in (
                ('gemm', 0x6E11_0C11, 'gemm_output.hex'),
                ('gemm_repeat', 0x6E11_0C12, 'gemm_repeat_output.hex')):
            self.submit(2, MIX_GEMM_COMMAND, 45, tag, 1, label)
            path = self.dump(MIX_GEMM_OUTPUT, 4096, name)
            ok, message, record = compare_surface_and_canary(
                path, ref=ref, surface_bytes=256, output_bytes=4096, tolerance=tolerance)
            self.comparisons[label] = {'passed': ok, 'message': message, **record}
            self.check(f'{label}:complete_bo', passed=ok, message=message)


    def sequencer_failure(self):
        """Sticky-error negative from the SV bench (leaves EW in error; reload after)."""
        first = self.submit(3, EW_CMD_BANK, 1, 0xD15C_E001, 2, 'ew_seq_failure_1',
                            expect_ok=False)
        need(first['status'] & ST_DONE, 'first EW failure did not terminate')
        need(first['result_code'] == 7, f"first EW failure code {first['result_code']} != 7")
        need(first['engine_code'] == 7, f"first EW engine code {first['engine_code']} != 7")
        need(first['result_tag'] == 0xD15C_E001, 'first EW failure lost its tag')
        second = self.submit(3, EW_CMD_BANK, 22, 0xD15C_E002, 2, 'ew_seq_failure_2',
                             expect_ok=False)
        need(second['status'] & ST_DONE, 'refused EW relaunch did not terminate')
        need(second['result_code'] == 7, f"refused relaunch code {second['result_code']} != 7")
        need(second['engine_code'] == 0x11, f"refused relaunch engine code {second['engine_code']:#x} != 0x11")
        need(second['result_tag'] == 0xD15C_E002, 'refused relaunch lost its tag')
        need(second['result_tasks'] == 0, 'refused relaunch reported completed tasks')
        need(second['result_engine'] == 2, 'refused relaunch did not identify EW slot 2')
        return {'first': first, 'second': second}


class CorpusSuite(Suite):
    """Replay the supported GEMM, ew-int, conv-simple and pooling corpus cases.

    The page identities are read first (this also enables writes); each case
    then stages its own frozen BOs, submits one RKOP descriptor, reads the
    complete output BO and applies the same oracle the dispatcher corpus uses.
    GEMM additionally preserves the declared output-tail canary. Pooling is
    limited to the unified dispatcher's fixed page 0; the other band pages are
    recorded as skipped, never silently mapped onto page 0.
    """

    def run(self):
        self.identities()
        for index, case in enumerate(CORPUS_GEMM_CASES):
            self.gemm_case(case, 0x6E11_1000 + index)
        for index, case in enumerate(CORPUS_EWINT_CASES):
            self.ewint_case(case, 0xE1A7_0000 + index)
        for index, case in enumerate(CONV_CORPUS_CASES):
            self.conv_case(case, 0xC0DE_1000 + index)
        for index, case in enumerate(CONV_INT8_CASES):
            self.conv_case(case, 0xC0DE_2000 + index)
        for index, case in enumerate(POOL_CORPUS_CASES):
            self.pool_case(case, 0xB001_1000 + index)
        return {'checks': self.checks, 'comparisons': self.comparisons,
                'dumps': self.dumps}

    def _case_meta(self, case):
        return json.loads((self.stage / f'{case}_meta.json').read_text())

    def gemm_case(self, case, tag):
        meta = self._case_meta(case)
        buffers = {row['name']: row for row in meta['buffers']}
        input_bank = int(buffers['input']['bank'], 16)
        weight_bank = int(buffers['weight']['bank'], 16)
        output_bank = int(buffers['output']['bank'], 16)
        command_words = read_words(self.stage / f'{case}_cmd_words.hex')
        self.stage_words(input_bank, read_words(self.stage / f'{case}_input_words.hex'))
        self.stage_words(weight_bank, read_words(self.stage / f'{case}_weight_words.hex'))
        self.stage_words(MIX_GEMM_COMMAND, command_words)
        self.fill_canary(output_bank, GEMM_CANARY, 4096)
        self.submit(2, MIX_GEMM_COMMAND, int(meta['start_amount_qwords']), tag, 1,
                    f'gemm:{case}')
        path = self.dump(output_bank, 4096, f'{case}_output.hex')
        manifest = json.loads(
            (ROOT / 'tests/conv/fixtures' / case / 'manifest.json').read_text())
        # The proven dispatcher corpus is the comparison authority: GEMM_TOL is
        # 0.0 for gemm_m2_n2_k1 and 0.1 for the other captured GEMM cases. The
        # fixture manifest's "exact" field describes the device-capture oracle,
        # not the proven FPGA comparison tolerance.
        tolerance = float(corpus.GEMM_TOL[case])
        ok, message, record = compare_surface_and_canary(
            path, ref=(ROOT / 'tests/conv/fixtures' / case / 'device_out.bin').read_bytes(),
            surface_bytes=int(manifest['layout']['output_bytes']), output_bytes=4096,
            tolerance=tolerance)
        self.comparisons[f'gemm:{case}'] = {'passed': ok, 'message': message, **record}
        self.check(f'gemm:{case}:complete_bo', passed=ok, message=message)

    def ewint_case(self, case, tag):
        meta = self._case_meta(case)
        buffers = {row['name']: row for row in meta['buffers']}
        a_bank = int(buffers['a']['bank'], 16)
        b_bank = int(buffers['b']['bank'], 16)
        out_bank = int(buffers['out']['bank'], 16)
        self.stage_words(a_bank, read_words(self.stage / f'{case}_a_words.hex'))
        self.stage_words(b_bank, read_words(self.stage / f'{case}_b_words.hex'))
        self.stage_words(EWI_AP_BANK_C, read_words(self.stage / f'{case}_cmd_words.hex'))
        self.submit(4, EWI_AP_BANK_C, int(meta['start_amount_qwords']), tag, 3,
                    f'ewint:{case}', expect_tasks=None)
        path = self.dump(out_bank, 4096, f'{case}_output.hex')
        ok, message, record = corpus.compare('ew-int', case, path)
        self.comparisons[f'ewint:{case}'] = {'passed': ok, 'message': message, **record}
        self.check(f'ewint:{case}:complete_bo', passed=ok, message=message)

    def conv_case(self, case, tag):
        meta = self._case_meta(case)
        buffers = {row['name']: row for row in meta['buffers']}
        int8 = case in CONV_INT8_CASES
        input_bank = int(buffers['input']['bank'], 16)
        weight_bank = int(buffers['weight']['bank'], 16)
        out_bank = int(buffers['out']['bank'], 16)
        out_bytes = int(buffers['out']['bytes'])
        command_base = CONV_INT8_COMMAND if int8 else MIX_CONV_COMMAND
        self.stage_words(input_bank, read_words(self.stage / f'{case}_input_words.hex'))
        self.stage_words(weight_bank, read_words(self.stage / f'{case}_weight_words.hex'))
        if int8:
            self.stage_words(int(buffers['bias']['bank'], 16),
                             read_words(self.stage / f'{case}_bias_words.hex'))
            self.fill_canary(out_bank, CONV_INT8_CANARY, out_bytes)
        self.stage_words(command_base,
                         read_words(self.stage / f'{case}_cmd_words.hex'))
        self.submit(0, command_base, int(meta['start_amount_qwords']), tag, 0,
                    f'conv:{case}')
        path = self.dump(out_bank, out_bytes, f'{case}_output.hex')
        if int8:
            expected = (ROOT / 'build/rk3588-example-captures/conv-simple/cases' /
                        case / 'expected.bin').read_bytes()
            words = corpus.dump_words_to_bytes(corpus.parse_dump(path))
            need(all(value is not None for value in words),
                 f'{case}: output dump contains x/z')
            raw = bytes(words)
            bad = [i for i, (got, want) in
                   enumerate(zip(raw[:len(expected)], expected)) if got != want]
            tail_bad = sum(1 for value in raw[len(expected):]
                           if value != (CONV_INT8_CANARY & 0xFF))
            ok = not bad and tail_bad == 0
            message = (f'{len(expected)} raw uint8 bytes vs device capture, '
                       f'failures={len(bad)}, untouched-tail byte mismatches={tail_bad}')
            record = {'elements': len(expected), 'failures': len(bad),
                      'untouched_tail_byte_mismatches': tail_bad,
                      'oracle': 'device-captured-BO'}
        else:
            ok, message, record = corpus.compare('conv-simple', case, path)
        self.comparisons[f'conv:{case}'] = {'passed': ok, 'message': message, **record}
        self.check(f'conv:{case}:complete_bo', passed=ok, message=message)

    def pool_case(self, case, tag):
        meta = self._case_meta(case)
        buffers = {row['name']: row for row in meta['buffers']}
        in_bank = int(buffers['in']['bank'], 16)
        out_bank = int(buffers['out']['bank'], 16)
        self.stage_words(in_bank, read_words(self.stage / f'{case}_in_words.hex'))
        self.stage_words(out_bank, read_words(self.stage / f'{case}_out_init_words.hex'))
        self.stage_words(MIX_POOL_COMMAND, read_words(self.stage / f'{case}_cmd_words.hex'))
        self.submit(1, MIX_POOL_COMMAND, int(meta['start_amount_qwords']), tag, 4,
                    f'pool:{case}', page_index=POOL_CORPUS_CASES.index(case))
        path = self.dump(out_bank, 4096, f'{case}_output.hex')
        ok, message, record = corpus.compare('pooling', case, path)
        self.comparisons[f'pool:{case}'] = {'passed': ok, 'message': message, **record}
        self.check(f'pool:{case}:complete_bo', passed=ok, message=message)


def pattern_a_bytes():
    return bytes.fromhex(
        '0123456789abcdeffedcba9876543210deadbeef0badf00d13579bdf2468ace0') + b'\x00' * 32


def plan_check(args):
    image = find_unified_image(args.image)
    stage_dir = Path(args.stage_dir) if args.stage_dir else \
        Path(args.out) / 'stage' if args.out else Path('/tmp/opencode/unified-hw-check-stage')
    stage_dir.mkdir(parents=True, exist_ok=True)
    if getattr(args, 'corpus', False):
        records = stage_corpus_cases(stage_dir)
        contracts = validate_corpus_stage(stage_dir)
        kind = 'unified_hardware_corpus_plan'
        sequence = ([f'gemm:{case}' for case in CORPUS_GEMM_CASES] +
                    [f'ew-int:{case}' for case in CORPUS_EWINT_CASES] +
                    [f'conv:{case}' for case in CONV_CORPUS_CASES] +
                    [f'conv:{case}' for case in CONV_INT8_CASES] +
                    [f'pool:{case}' for case in POOL_CORPUS_CASES])
        contract_summary = {'counts': contracts['counts'], 'cases': contracts['cases'],
                            'skipped': contracts['skipped']}
    else:
        records = stage_cases(stage_dir)
        contracts = validate_stage(stage_dir)
        kind = 'unified_hardware_plan'
        sequence = [name for name, _ in SPECS]
        contract_summary = {'counts': contracts['counts']}
    plan = {
        'schema': 1, 'kind': kind, 'status': 'PASS_CHECK',
        'hardware_accessed': False, 'utc': utc_now(), 'image': image,
        'stage_dir': str(stage_dir), 'stage': records,
        'contracts': contract_summary, 'sequence': sequence,
    }
    if args.out:
        Path(args.out).mkdir(parents=True, exist_ok=True)
        hw.write_json(Path(args.out) / 'check.json', plan)
    print(json.dumps(plan, indent=2, sort_keys=True))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--image', required=True, help='bitstream SHA-256 of the loaded unified image')
    parser.add_argument('--target', default='localhost:3125/xilinx_tcf/Xilinx/80802026a77a01')
    parser.add_argument('--lease', default='/home/fedora/ypcb/build/hardware-locks/ypcb-jtag.lock')
    parser.add_argument('--source-tag', default='b7aaa8cf',
                        help='8-hex USR_ACCESS tag of the loaded image')
    parser.add_argument('--authorized', action='store_true')
    parser.add_argument('--authorization-note', default='')
    parser.add_argument('--out', default=None)
    parser.add_argument('--stage-dir', default=None)
    parser.add_argument('--bridge-port', type=int, default=3741)
    parser.add_argument('--bridge-timeout', type=float, default=180.0)
    parser.add_argument('--job-timeout', type=float, default=30.0)
    parser.add_argument('--sequencer-failure', action='store_true',
                        help='run the sticky-error EW negative last (needs a reload afterwards)')
    parser.add_argument('--corpus', action='store_true',
                        help='replay the four GEMM and fifteen READY ew-int corpus cases '
                             'instead of the six-family suite')
    parser.add_argument('--check', action='store_true', help='offline validation only')
    args = parser.parse_args(argv)
    need(not (args.corpus and args.sequencer_failure),
         '--corpus and --sequencer-failure are separate runs')

    if args.check:
        return plan_check(args)

    need(args.authorized, 'refusing hardware access without --authorized')
    need(args.authorization_note.strip(), 'refusing hardware access without --authorization-note')
    need(args.out, '--out is required for a hardware run')
    out = Path(args.out).resolve()
    need(out.is_relative_to(ROOT / 'build') and out != ROOT / 'build',
         'output must be a fresh directory below build/')
    need(not out.exists(), f'output already exists: {out}')
    out.mkdir(parents=True)

    image = find_unified_image(args.image)
    stage_dir = Path(args.stage_dir).resolve() if args.stage_dir else out / 'stage'
    stage_dir.mkdir(parents=True, exist_ok=True)
    if args.corpus:
        stage_records = stage_corpus_cases(stage_dir)
        contracts = validate_corpus_stage(stage_dir)
    else:
        stage_records = stage_cases(stage_dir)
        contracts = validate_stage(stage_dir)

    target = hw.parse_target(args.target)
    lease = hw.validate_lease(args.lease)
    preflight = {
        'utc': utc_now(), 'controllers': hw.check_controllers(),
        'ports': hw.check_ports(target['port'], args.bridge_port),
        'cable': hw.check_cable(), 'lease': lease,
    }
    report = {
        'schema': 1,
        'kind': 'unified_hardware_corpus' if args.corpus else 'unified_hardware_suite',
        'status': 'FAIL', 'hardware_accessed': False, 'started_utc': utc_now(),
        'authorization': args.authorization_note, 'image': image,
        'target': target, 'lease': lease, 'preflight': preflight,
        'stage_dir': str(stage_dir), 'stage': stage_records,
        'contracts': ({'counts': contracts['counts'], 'cases': contracts['cases'],
                       'skipped': contracts['skipped']}
                      if args.corpus else {'counts': contracts['counts']}),
        'source_tag': args.source_tag,
    }
    if args.corpus:
        report['sequence'] = ([f'gemm:{case}' for case in CORPUS_GEMM_CASES] +
                              [f'ew-int:{case}' for case in CORPUS_EWINT_CASES] +
                              [f'conv:{case}' for case in CONV_CORPUS_CASES] +
                              [f'conv:{case}' for case in CONV_INT8_CASES] +
                              [f'pool:{case}' for case in POOL_CORPUS_CASES])
        report['skipped'] = contracts['skipped']
    fd = hw.acquire_lease(args.lease)
    context = None
    session = None
    try:
        report['hardware_accessed'] = True
        if args.source_tag == 'none':
            tag = {'present': False, 'expected_usr_access': '00000000'}
        else:
            need(len(args.source_tag) == 8 and all(c in '0123456789abcdef' for c in args.source_tag),
                 '--source-tag must be 8 lowercase hex digits or "none"')
            need(args.source_tag == image.get('source_tag'),
                 f"--source-tag {args.source_tag} != image receipt source_tag {image.get('source_tag')}")
            tag = {'present': True, 'expected_usr_access': args.source_tag}
        context = hw.run_bridge_hardware(args, target, image, tag, out)
        report['bridge'] = context['record']
        report['tools'] = context['tools']
        session = hw.MailboxSession(context['link'])
        report['attach'] = session.attach()
        suite = (CorpusSuite(session, stage_dir, out, job_timeout=args.job_timeout)
                 if args.corpus else
                 Suite(session, stage_dir, out, job_timeout=args.job_timeout))
        report['suite'] = suite
        results = suite.run()
        report.update(results)
        report.pop('suite', None)
        if args.sequencer_failure:
            report['sequencer_failure'] = suite.sequencer_failure()
        report['status'] = 'PASS'
    except BaseException as error:
        report['error'] = f'{type(error).__name__}: {error}'
        suite = report.pop('suite', None)
        if suite is not None:
            report['checks'] = suite.checks
            report['comparisons'] = suite.comparisons
            report['dumps'] = suite.dumps
    finally:
        if context is not None:
            report['cleanup'] = hw.close_bridge_hardware(context, session)
        else:
            report['cleanup'] = {'owned_hw_server_stopped': True,
                                 'fabric_reset': False, 'fabric_programmed': False,
                                 'flash_written': False}
        hw.release_lease(fd, args.lease)
        report['finished_utc'] = utc_now()
        hw.write_json(out / 'report.json', report)
    label = 'corpus' if args.corpus else 'suite'
    print(f"{report['status']}: unified hardware {label}; report={out / 'report.json'}")
    return 0 if report['status'] == 'PASS' else 1


if __name__ == '__main__':
    sys.exit(main())
