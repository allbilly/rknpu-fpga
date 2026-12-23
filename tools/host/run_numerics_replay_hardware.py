#!/usr/bin/env python3
"""Audited hardware differential replay of the pin-free numerics-replay image.

Drives the *already loaded* ``ypcb_numerics_replay_jtag_top`` image on the
audited YPCB_00338_1P1 (xc7k480tffg1156-2) card through the same USER2
OpenTPU mailbox the simulation protocol gate proved
(tests/tb_ypcb_numerics_replay.sv), replaying every vector of the raw-bit
differential corpus (tools/qualification/differential.py) and comparing each
RESULT against the oracle-derived expectation inline.

This tool NEVER programs or reconfigures the FPGA, never resets fabric state,
never writes configuration flash and never touches a bitstream device. The
image must be loaded by a separate, documented, authorized volatile-SRAM step;
the tool only opens an owned hw_server + native Vivado bridge, checks the
loaded image identity via USR_ACCESS, and shifts mailbox frames.

Hardware-proven operations only:
  * Only mailbox opcodes 1 and 2 (single 32-bit word read/write) are used.
    Block opcodes 3/4 (16 AXI beats per frame) are not hardware-proven at this
    image's top and are deliberately left unused; even the 16-word pool IN
    line is written as 16 word writes, mirroring the simulation bench.
  * The unmapped-address SLVERR probe (both read and write) is deliberately
    NOT run on hardware. ``rk_jtag_axil_bridge.sv`` maps AXI SLVERR/DECERR to
    quarantine status 7 (ST_DOWNSTREAM) on both channels, which quarantines
    the bridge until reconfiguration. The SLVERR contract is proven in
    simulation (tests/tb_ypcb_numerics_replay.sv); the hardware replay skips
    the probe so the bridge stays usable.

Refusal gates (checked before any hardware access):
  * ``--authorized`` and a verbatim ``--authorization-note`` are required for
    hardware runs.
  * Image binding chain: ``--image`` must be a bitstream file whose SHA-256
    equals ``--image-sha256``, and ``--receipt`` must be a PASS build receipt
    for that exact bitstream, top, part, profile, source_tag and manifest;
    recorded source hashes must still match the current tree.
  * ``--source-tag`` must equal the receipt's ``source_tag`` (embedded in
    BITSTREAM.CONFIG.USR_ACCESS and re-checked by the bridge Tcl).
  * The corpus must validate against ``differential.SCHEMA``/``corpus_sha256``
    and the registered model oracles (``checked_families`` in
    tools/numerics/run_numerics_replay_sim.py).
  * ``--target`` must be an exact local audited cable URI; ``--lease`` must be
    the shared YPCB JTAG lease; no other controller/hw_server may run; ports
    3121/3721/3741 plus the target/bridge ports must be free; exactly one
    initialized DLC10 (03fd:0008) must be present.

Per-family raw result lists are written as ``<family>.json`` under ``--out``
(fp16-alu/cmac-product: int lists; ppu-int-*: 16-int lists) together with
``receipt.json``; ``differential.py collect --kind hardware`` and ``compare``
run separately on that directory. Raw lists are written even on mismatch for
diagnosis; status is PASS only with zero mismatches.

Offline mode: ``--check`` validates every audited input (image, receipt,
source freshness, corpus, target, lease path) without touching a lease lock,
USB, socket, hw_server or Vivado; it prints PASS_CHECK and writes a receipt
with ``hardware_accessed=false`` when ``--out`` is given.

Exit codes: 0 PASS/PASS_CHECK, 1 FAIL, 2 REFUSED.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.host import run_jtag_dual_hardware as dual  # noqa: E402
from tools.numerics.run_numerics_replay_sim import checked_families  # noqa: E402
from tools.qualification import differential  # noqa: E402

TOOL = 'tools/host/run_numerics_replay_hardware.py'
PROFILE = 'ypcb_numerics_replay'
TOP = 'ypcb_numerics_replay_jtag_top'
PART = 'xc7k480tffg1156-2'
TARGET_NAME = 'YPCB_00338_1P1/xc7k480tffg1156-2'
HEX64_RE = re.compile('^[0-9a-f]{64}$')
TAG_RE = re.compile('^[0-9a-f]{8}$')

# Six 64-byte register lines the replay top decodes (fpga/ypcb_numerics_replay_top.sv).
ALU_BASE = 0x000
PROD_BASE = 0x040
PMAX_CTRL = 0x080
PMAX_IN = 0x0C0
PMIN_CTRL = 0x100
PMIN_IN = 0x140
LINE_IDS = (
    ('alu', ALU_BASE, 0x414C5501),
    ('product', PROD_BASE, 0x50524F44),
    ('pool-max', PMAX_CTRL, 0x504D4158),
    ('pool-min', PMIN_CTRL, 0x504D494E),
)
# Word byte offsets within a line (word index = byte offset >> 2).
W_A = 0x04
W_B = 0x08
W_GO = 0x0C
W_STATUS = 0x10
W_RESULT = 0x14
POOL_W_STATUS = 0x04
POOL_W_GO = 0x08
POOL_W_RES0 = 0x10
# STATUS word is {30'd0, result_valid, busy}; done = busy cleared with result_valid set.
STATUS_MASK = 0b11
STATUS_DONE = 0b10
FAMILIES = ('fp16-alu', 'cmac-product', 'ppu-int-max', 'ppu-int-min')


def utc_now():
    return datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def sha256_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def manifest_sha(files):
    text = ''.join(f'{digest}  {name}\n' for name, digest in sorted(files.items()))
    return hashlib.sha256(text.encode()).hexdigest()


class Refused(RuntimeError):
    """A precondition refused before any hardware access."""


def check_image_binding(args, receipt):
    """Validate the complete image/receipt/source-freshness binding chain."""
    if not HEX64_RE.fullmatch(args.image_sha256 or ''):
        raise Refused('--image-sha256 must be 64 lowercase hex digits')
    if not TAG_RE.fullmatch(args.source_tag or ''):
        raise Refused('--source-tag must be 8 lowercase hex digits')
    image = Path(args.image).resolve()
    if not image.is_file():
        raise Refused(f'--image is not a file: {image}')
    actual = sha256_file(image)
    if actual != args.image_sha256:
        raise Refused(f'--image sha256 is {actual}, expected --image-sha256 '
                      f'{args.image_sha256}')
    receipt_path = Path(args.receipt).resolve()
    if not receipt_path.is_file():
        raise Refused(f'--receipt is not a file: {receipt_path}')
    try:
        build = json.loads(receipt_path.read_text())
    except (OSError, ValueError) as error:
        raise Refused(f'--receipt is unreadable: {error}')
    if not isinstance(build, dict):
        raise Refused('--receipt does not contain a JSON object')
    if build.get('schema') != 1:
        raise Refused(f"build receipt schema is {build.get('schema')!r}, expected 1")
    if build.get('profile') != PROFILE:
        raise Refused(f"build receipt profile is {build.get('profile')!r}, expected {PROFILE!r}")
    if build.get('top') != TOP:
        raise Refused(f"build receipt top is {build.get('top')!r}, expected {TOP!r}")
    if build.get('part') != PART:
        raise Refused(f"build receipt part is {build.get('part')!r}, expected {PART!r}")
    if build.get('status') != 'PASS':
        raise Refused(f"build receipt status is {build.get('status')!r}, expected 'PASS'")
    if build.get('vivado_executed') is not True:
        raise Refused('build receipt does not record vivado_executed=true')
    if build.get('bitstream_emitted') is not True:
        raise Refused('build receipt does not record bitstream_emitted=true')
    if build.get('hardware_accessed') is not False:
        raise Refused('build receipt does not record hardware_accessed=false')
    if build.get('source_match') is not True:
        raise Refused('build receipt does not record source_match=true')
    if build.get('bitstream_sha256') != args.image_sha256:
        raise Refused('build receipt bitstream_sha256 does not match --image-sha256')
    if build.get('source_tag') != args.source_tag:
        raise Refused('build receipt source_tag does not match --source-tag')
    bit_name = build.get('bitstream')
    if not isinstance(bit_name, str) or not bit_name:
        raise Refused('build receipt records no bitstream file name')
    recorded_bit = receipt_path.parent / 'implementation' / bit_name
    if not recorded_bit.is_file():
        raise Refused(f'bitstream next to the receipt is missing: {recorded_bit}')
    if recorded_bit.resolve() != image:
        raise Refused(f'--image ({image}) is not the bitstream built by the receipt '
                      f'({recorded_bit.resolve()})')
    if sha256_file(recorded_bit) != args.image_sha256:
        raise Refused('bitstream file next to the receipt no longer matches --image-sha256')
    recorded = build.get('source_hashes')
    if not isinstance(recorded, dict) or not recorded:
        raise Refused('build receipt records no source_hashes')
    manifest = manifest_sha(recorded)
    if build.get('source_manifest_sha256') != manifest:
        raise Refused('build receipt source_manifest_sha256 does not match its source_hashes')
    if build.get('source_tag') != manifest[:8]:
        raise Refused('build receipt source_tag does not match its source manifest digest')
    changed, missing = [], []
    for name, digest in sorted(recorded.items()):
        path = ROOT / name
        if not path.is_file():
            missing.append(name)
        elif sha256_file(path) != digest:
            changed.append(name)
    freshness = {
        'files_recorded': len(recorded),
        'matched': len(recorded) - len(changed) - len(missing),
        'changed': changed[:40],
        'missing': missing[:40],
        'current_tree_matches_image_sources': not changed and not missing,
    }
    if changed or missing:
        raise Refused('current tree does not match the recorded source manifest: '
                      f'changed={changed[:8]} missing={missing[:8]}')
    return {
        'path': str(image),
        'sha256': actual,
        'bytes': image.stat().st_size,
        'receipt_path': str(receipt_path),
        'receipt_sha256': sha256_file(receipt_path),
        'receipt_status': build['status'],
        'profile': build['profile'],
        'top': build['top'],
        'part': build['part'],
        'source_tag': build['source_tag'],
        'source_manifest_sha256': manifest,
        'source_freshness': freshness,
        'binding_verified': True,
    }


def check_corpus(args, receipt):
    """Validate the corpus and extract the exact replay words."""
    corpus_path = Path(args.corpus)
    if not corpus_path.is_file():
        raise Refused(f'--corpus not found: {corpus_path} '
                      '(run `make qualification-differential` first)')
    try:
        corpus = json.loads(corpus_path.read_text())
    except (OSError, ValueError) as error:
        raise Refused(f'corpus is unreadable: {error}')
    if corpus.get('schema') != differential.SCHEMA:
        raise Refused(f"corpus schema is {corpus.get('schema')!r}, expected {differential.SCHEMA}")
    if corpus.get('sha256') != differential.corpus_sha256(corpus):
        raise Refused('corpus sha256 does not match its content')
    try:
        extracted = checked_families(corpus)
    except Exception as error:
        raise Refused(f'corpus does not validate against the registered model '
                      f'oracles: {error}')
    counts = {
        'fp16-alu': len(extracted['alu_exp']),
        'cmac-product': len(extracted['prod_exp']),
        'ppu-int-max': len(extracted['pmax_exp']) // 4,
        'ppu-int-min': len(extracted['pmin_exp']) // 4,
    }
    record = {
        'path': str(corpus_path.resolve()),
        'sha256': corpus['sha256'],
        'seed': corpus.get('seed'),
        'source_revision': corpus.get('source_revision'),
        'vectors': counts,
    }
    return corpus, extracted, record


def unpack_words(words):
    """Four little-endian result words -> the 16 signed int8 lanes of the atom."""
    packed = 0
    for index, word in enumerate(words):
        packed |= (word & 0xFFFFFFFF) << (32 * index)
    lanes = []
    for lane in range(16):
        byte = (packed >> (8 * lane)) & 0xFF
        lanes.append(byte - 256 if byte > 127 else byte)
    return lanes


def replay(session, extracted, poll_timeout, raw):
    """Replay every corpus vector through the register map; returns mismatches."""
    mismatches = []

    alu_exp = extracted['alu_exp']
    alu_in = extracted['alu_in']
    for index in range(len(alu_exp)):
        a, b, op = alu_in[3 * index:3 * index + 3]
        session.write_word(ALU_BASE + W_A, a & 0xFFFF)
        session.write_word(ALU_BASE + W_B, b & 0xFFFF)
        session.write_word(ALU_BASE + W_GO, op & 0x7)
        session.poll_status(ALU_BASE + W_STATUS, STATUS_MASK, STATUS_DONE,
                            poll_timeout, f'fp16-alu vector {index}')
        got = session.read_word(ALU_BASE + W_RESULT) & 0xFFFF
        want = alu_exp[index] & 0xFFFF
        raw['fp16-alu'].append(got)
        if got != want:
            mismatches.append({'family': 'fp16-alu', 'vector': index,
                               'expected': want, 'got': got})

    prod_exp = extracted['prod_exp']
    prod_in = extracted['prod_in']
    for index in range(len(prod_exp)):
        a, b = prod_in[2 * index:2 * index + 2]
        session.write_word(PROD_BASE + W_A, a & 0xFFFF)
        session.write_word(PROD_BASE + W_B, b & 0xFFFF)
        session.write_word(PROD_BASE + W_GO, 0)
        session.poll_status(PROD_BASE + W_STATUS, STATUS_MASK, STATUS_DONE,
                            poll_timeout, f'cmac-product vector {index}')
        got = session.read_word(PROD_BASE + W_RESULT) & 0xFFFFFFFF
        want = prod_exp[index] & 0xFFFFFFFF
        raw['cmac-product'].append(got)
        if got != want:
            mismatches.append({'family': 'cmac-product', 'vector': index,
                               'expected': want, 'got': got})

    for family, ctrl, in_line, words_in, words_exp in (
            ('ppu-int-max', PMAX_CTRL, PMAX_IN, extracted['pmax_in'], extracted['pmax_exp']),
            ('ppu-int-min', PMIN_CTRL, PMIN_IN, extracted['pmin_in'], extracted['pmin_exp'])):
        count = len(words_exp) // 4
        for index in range(count):
            for k in range(16):
                session.write_word(in_line + 4 * k, words_in[16 * index + k] & 0xFFFFFFFF)
            session.write_word(ctrl + POOL_W_GO, 0)
            session.poll_status(ctrl + POOL_W_STATUS, STATUS_MASK, STATUS_DONE,
                                poll_timeout, f'{family} vector {index}')
            words = [session.read_word(ctrl + POOL_W_RES0 + 4 * k) for k in range(4)]
            got = unpack_words(words)
            want = unpack_words(words_exp[4 * index:4 * index + 4])
            raw[family].append(got)
            if got != want:
                mismatches.append({'family': family, 'vector': index,
                                   'expected': want, 'got': got})
    return mismatches


def build_parser():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--image', required=True,
                        help='bitstream file produced by the numerics-replay build')
    parser.add_argument('--image-sha256', required=True,
                        help='64-hex SHA-256 the bitstream file must have')
    parser.add_argument('--receipt', required=True,
                        help='build receipt (inputs.json) of that same bitstream')
    parser.add_argument('--source-tag', required=True,
                        help='8-hex USR_ACCESS source tag recorded in the receipt')
    parser.add_argument('--corpus', type=Path,
                        default=ROOT / 'build/differential/corpus.json')
    parser.add_argument('--target', default=dual.DEFAULT_TARGET)
    parser.add_argument('--lease', default=dual.DEFAULT_LEASE)
    parser.add_argument('--authorized', action='store_true',
                        help='required for hardware runs')
    parser.add_argument('--authorization-note', default='',
                        help='verbatim user authorization; stored in the receipt')
    parser.add_argument('--out', type=Path, default=None,
                        help='fresh output directory for results and receipt')
    parser.add_argument('--bridge-port', type=int, default=dual.DEFAULT_BRIDGE_PORT)
    parser.add_argument('--bridge-timeout', type=float, default=dual.DEFAULT_BRIDGE_TIMEOUT)
    parser.add_argument('--command-timeout', type=float, default=30.0)
    parser.add_argument('--poll-timeout', type=float, default=5.0)
    parser.add_argument('--check', action='store_true',
                        help='offline validation of args/image/receipt/corpus; no lease, '
                             'USB, socket, hw_server or Vivado is touched')
    return parser


def main(argv=None):
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    parser = build_parser()
    args = parser.parse_args(raw_argv)
    command = [sys.executable, str(Path(__file__).resolve()), *raw_argv]
    if args.out is None:
        stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
        out = None if args.check else (ROOT / 'build/numerics-replay-hardware' / stamp)
    else:
        out = Path(args.out).resolve()
    if out is not None and out.exists():
        print(f'REFUSED: --out already exists; preserve earlier evidence: {out}',
              file=sys.stderr)
        return 2

    receipt = {
        'schema': 1,
        'tool': TOOL,
        'tool_sha256': sha256_file(Path(__file__).resolve()),
        'mode': 'numerics-replay-hardware-check' if args.check else 'numerics-replay-hardware',
        'status': 'RUNNING',
        'command': command,
        'started_utc': utc_now(),
        'hardware_accessed': False,
        'flash_written': False,
        'fabric_programmed': False,
        'fabric_reset': False,
        'authorization': {'authorized': bool(args.authorized),
                          'note': args.authorization_note},
        'args': {
            'image': str(args.image), 'image_sha256': args.image_sha256,
            'receipt': str(args.receipt), 'source_tag': args.source_tag,
            'corpus': str(Path(args.corpus).resolve()),
            'target': args.target, 'lease': str(args.lease),
            'bridge_port': args.bridge_port, 'bridge_timeout': args.bridge_timeout,
            'command_timeout': args.command_timeout,
            'poll_timeout': args.poll_timeout, 'check': bool(args.check),
        },
    }

    def write_receipt():
        if out is not None and out.is_dir():
            (out / 'receipt.json').write_text(
                json.dumps(receipt, indent=2, sort_keys=True) + '\n')

    try:
        if not args.check:
            if not args.authorized:
                raise Refused('--authorized is required for a hardware run; '
                              'no hardware was touched')
            if not args.authorization_note.strip():
                raise Refused('--authorization-note (verbatim user authorization) is '
                              'required for a hardware run')
            for name in ('bridge_timeout', 'command_timeout', 'poll_timeout'):
                value = getattr(args, name)
                if isinstance(value, bool) or not isinstance(value, (int, float)) or not value > 0:
                    raise Refused(f'--{name.replace("_", "-")} must be positive')
            if type(args.bridge_port) is not int or not 1 <= args.bridge_port <= 65535:
                raise Refused('--bridge-port must be in 1..65535')
        try:
            target = dual.parse_target(args.target)
            lease_info = dual.validate_lease(args.lease)
        except ValueError as error:
            raise Refused(str(error))
        receipt['target'] = target
        receipt['lease'] = lease_info
        receipt['image'] = check_image_binding(args, receipt)
        corpus, extracted, corpus_record = check_corpus(args, receipt)
        receipt['corpus'] = corpus_record
        receipt['seed'] = corpus_record['seed']
        receipt['source_revision'] = corpus_record['source_revision']

        if args.check:
            if out is not None:
                out.mkdir(parents=True, exist_ok=False)
            receipt['status'] = 'PASS_CHECK'
            receipt['finished_utc'] = utc_now()
            write_receipt()
            print(f"PASS_CHECK numerics-replay hardware preconditions: "
                  f"image={receipt['image']['sha256'][:12]}... "
                  f"source_tag={args.source_tag} "
                  f"vectors={sum(corpus_record['vectors'].values())} "
                  f"target={args.target}")
            return 0

        try:
            receipt['preflight'] = {
                'controllers': dual.check_controllers(),
                'ports': dual.check_ports(target['port'], args.bridge_port),
                'cable': dual.check_cable(),
            }
        except (ValueError, dual.Refusal) as error:
            raise Refused(str(error))
        receipt['tools'] = dual.tool_versions(probe=True)
        out.mkdir(parents=True, exist_ok=False)

        source_tag = {'present': True, 'expected_usr_access': args.source_tag}
        raw = {family: [] for family in FAMILIES}
        lease_fd = None
        context = None
        session = None
        mismatches = []
        replay_error = None
        try:
            try:
                lease_fd = dual.acquire_lease(args.lease)
            except dual.Refusal as error:
                raise Refused(str(error)) from error
            receipt['lease']['held'] = True
            receipt['hardware_accessed'] = True
            receipt['status'] = 'HARDWARE_RUNNING'
            write_receipt()
            try:
                context = dual.run_bridge_hardware(args, target, receipt['image'],
                                                   source_tag, out)
                receipt['bridge'] = context['record']
                session = dual.MailboxSession(context['link'],
                                              timeout=args.command_timeout)
                receipt['attach_identity'] = session.attach()
                id_reads = []
                for name, base, expected_id in LINE_IDS:
                    got = session.read_word(base)
                    id_reads.append({'line': name, 'address': f'{base:#010x}',
                                     'expected': f'{expected_id:08x}',
                                     'got': f'{got:08x}',
                                     'passed': got == expected_id})
                    if got != expected_id:
                        raise RuntimeError(
                            f'{name} line ID at {base:#010x} is {got:08x}, '
                            f'expected {expected_id:08x}')
                receipt['id_reads'] = id_reads
                # Identity reads precede any write (opcodes 2/4 gated on verified).
                session._verified = True
                receipt['session'] = {'attached': True, 'verified': True}
                try:
                    mismatches = replay(session, extracted, args.poll_timeout, raw)
                except Exception as error:
                    replay_error = f'{type(error).__name__}: {error}'
                    receipt['replay_error'] = replay_error
                receipt['session'].update({
                    'commands': session.commands, 'scans': session.scans,
                    'polls': session.polls, 'opcodes_used': [1, 2],
                })
            finally:
                if context is not None:
                    receipt['cleanup'] = dual.close_bridge_hardware(context, session)
                    receipt['bridge'] = context['record']
                elif session is not None:
                    try:
                        session.close()
                    except Exception:
                        pass
        finally:
            if lease_fd is not None:
                try:
                    dual.release_lease(lease_fd, args.lease)
                    receipt['lease_released'] = True
                except Exception as error:
                    receipt['lease_release_error'] = str(error)

        # Raw per-family result lists are written even on mismatch/partial replay.
        results = {}
        for family in FAMILIES:
            path = out / f'{family}.json'
            path.write_text(json.dumps(raw[family]) + '\n')
            family_mismatches = [m for m in mismatches if m['family'] == family]
            results[family] = {
                'file': path.name,
                'sha256': sha256_file(path),
                'vectors_recorded': len(raw[family]),
                'vectors_expected': corpus_record['vectors'][family],
                'complete': len(raw[family]) == corpus_record['vectors'][family],
                'mismatches': len(family_mismatches),
                'first_mismatches': family_mismatches[:16],
            }
        receipt['families'] = results
        receipt['mismatch_count'] = len(mismatches)
        receipt['first_mismatches'] = mismatches[:24]
        incomplete = [family for family in FAMILIES
                      if not results[family]['complete']]
        if replay_error is not None or mismatches or incomplete:
            reason = replay_error or (
                f'{len(mismatches)} mismatched vector(s), incomplete families={incomplete}'
                if mismatches or incomplete else 'replay incomplete')
            receipt['status'] = 'FAIL'
            receipt['failure'] = reason
            receipt['finished_utc'] = utc_now()
            write_receipt()
            print(f'FAIL numerics-replay hardware: {reason} '
                  f'(raw results and receipt preserved in {out})', file=sys.stderr)
            return 1
        receipt['status'] = 'PASS'
        receipt['finished_utc'] = utc_now()
        write_receipt()
        print(f"PASS NUMERICS_REPLAY_HARDWARE target={TARGET_NAME} "
              f"source_tag={args.source_tag} "
              f"image={receipt['image']['sha256'][:12]}... "
              f"vectors={sum(corpus_record['vectors'].values())} mismatches=0 "
              f"commands={receipt['session']['commands']} receipt={out / 'receipt.json'}")
        return 0
    except (Refused, dual.Refusal) as error:
        receipt['status'] = 'REFUSED'
        receipt['refusal'] = str(error)
        receipt['finished_utc'] = utc_now()
        write_receipt()
        print(f'REFUSED: {error}', file=sys.stderr)
        return 2
    except Exception as error:
        receipt['status'] = 'FAIL'
        receipt['failure'] = f'{type(error).__name__}: {error}'
        receipt['finished_utc'] = utc_now()
        write_receipt()
        print(f'FAIL: {receipt["failure"]}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())

