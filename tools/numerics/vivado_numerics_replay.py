#!/usr/bin/env python3
"""Render or run the source-gated numerics-replay FPGA image build. Never programs.

The explicit profile lives in ``fpga/numerics_replay/sources.json``; this tool
refuses a profile whose part, clock, top, constraints, CDC file or sources
differ, then:

* ``render`` writes a fresh ``build.tcl`` from the template (no Vivado),
* ``run`` re-validates and launches full Vivado batch synthesis and
  implementation.

No hardware is opened and no bitstream is emitted unless ``RK_EMIT_BITSTREAM=1``
is passed through, which the Tcl itself requires a board-verified
``CONFIG_VOLTAGE``/``CFGBVS`` pair, ``RK_CONFIRM_BOARD=YPCB_00338_1P1`` and an
explicit ``RK_LED_ACTIVE_LOW`` for. Source hashes are taken before and after the
run; a file that changes while the build runs makes the receipt fail closed
instead of being attributable to the wrong source state.

The emitted bitstream's ``BITSTREAM.CONFIG.USR_ACCESS`` carries a source-derived
tag (the first 8 hex digits of the SHA-256 of the source manifest), so the
hardware replay driver and the Vivado bridge Tcl can re-check that the
programmed device was built from the recorded source state. This is the build
gate for the numerics-replay image; board replay is a separate, authorized step
(``tools/host/run_numerics_replay_hardware.py``).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
SPEC = ROOT / 'fpga/numerics_replay/sources.json'
TEMPLATE = ROOT / 'fpga/numerics_replay/build_numerics_replay.tcl.in'
PART = 'xc7k480tffg1156-2'
TOP = 'ypcb_numerics_replay_jtag_top'
CLOCK_NS = 20.0
CONSTRAINTS = 'fpga/ypcb_numerics_replay.xdc'
CDC = 'fpga/host/mailbox_cdc.tcl'
BITSTREAM = 'rk_numerics_replay.bit'


def sha(path: Path) -> str:
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def tcl_path(path: Path) -> str:
    value = str(path)
    if any(char in value for char in '{}\\\n\r'):
        raise ValueError(f'Unsupported Tcl path characters: {value}')
    return '{' + value + '}'


def manifest_sha(files: dict) -> str:
    text = ''.join(f'{digest}  {name}\n' for name, digest in sorted(files.items()))
    return hashlib.sha256(text.encode()).hexdigest()


def load_spec() -> dict:
    spec = json.loads(SPEC.read_text())
    if spec.get('top') != TOP or spec.get('part') != PART:
        raise ValueError('numerics-replay profile top/part changed')
    if float(spec.get('clock_period_ns', 0)) != CLOCK_NS:
        raise ValueError('numerics-replay profile must keep the 50 MHz clock')
    if spec.get('constraints') != CONSTRAINTS:
        raise ValueError('numerics-replay constraints changed')
    if spec.get('cdc') != CDC:
        raise ValueError('numerics-replay CDC file changed')
    sources = spec.get('sources')
    if not isinstance(sources, list) or not sources:
        raise ValueError('numerics-replay profile has no sources')
    if len(sources) != len(set(sources)):
        raise ValueError('numerics-replay profile lists a source twice')
    for name in sources + [spec['constraints'], spec['cdc']]:
        path = ROOT / name
        if not path.is_file() or path.is_symlink():
            raise ValueError(f'Missing or unsafe numerics-replay input: {name}')
    return spec


def inputs(spec: dict) -> list[Path]:
    files = [ROOT / name for name in spec['sources'] +
             [spec['constraints'], spec['cdc']]]
    files += [SPEC, TEMPLATE, Path(__file__).resolve()]
    return files


def source_hashes(spec: dict) -> dict:
    return {str(p.relative_to(ROOT)): sha(p) for p in inputs(spec)}


def render(spec: dict, out: Path, source_tag: str, max_threads: int = 1) -> str:
    sources = '\n'.join('read_verilog -sv ' + tcl_path(ROOT / name)
                        for name in spec['sources'])
    text = TEMPLATE.read_text()
    replacements = {
        '@ROOT@': tcl_path(ROOT), '@OUT@': tcl_path(out),
        '@PART@': PART, '@TOP@': TOP, '@BITSTREAM@': BITSTREAM,
        '@MAX_THREADS@': str(max_threads), '@SOURCE_TAG@': source_tag,
        '@CONSTRAINTS@': tcl_path(ROOT / CONSTRAINTS),
        '@CDC@': tcl_path(ROOT / CDC),
        '@READ_SOURCES@': sources,
        '@INCLUDE_DIRS@': ' '.join(tcl_path(ROOT / name) for name in
                                   ('rtl', 'rtl/host', 'rtl/ppu',
                                    'rtl/vendor/opentpu')),
    }
    allowed = {'@PART@': 2}  # create_project + synth_design both name the part
    for token, value in replacements.items():
        if text.count(token) != allowed.get(token, 1):
            raise ValueError(f'Unexpected numerics-replay template token count: {token}')
        text = text.replace(token, value)
    if re.search(r'@[A-Z_]+@', text):
        raise ValueError('Unexpanded Tcl token remains')
    return text


def new_record(spec: dict, files: dict, source_tag: str, mode: str) -> dict:
    return {
        'schema': 1, 'status': 'RUNNING', 'mode': mode,
        'profile': spec['profile'], 'top': TOP, 'part': PART,
        'clock_period_ns': CLOCK_NS, 'bitstream': BITSTREAM,
        'source_tag': source_tag, 'source_manifest_sha256': manifest_sha(files),
        'source_hashes': files,
        'started_utc': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
        'vivado_executed': False, 'hardware_accessed': False,
        'bitstream_emitted': False,
        'scope': ('Pin-free numerics-replay image: the USER2 JTAG mailbox drives '
                  'the bare AXI4-Lite register map of the FP16 ALU, FP16 product '
                  'and two INT8 pool reducers, replaying the raw-bit differential '
                  'corpus. Synthesis and implementation only; no board run.'),
        'commands': [],
    }


def write_record(out: Path, record: dict) -> None:
    (out / 'inputs.json').write_text(json.dumps(record, indent=2, sort_keys=True) + '\n')


def finish_source_hashes(record: dict, spec: dict, failed: bool) -> bool:
    before = record['source_hashes']
    after = source_hashes(spec)
    record['source_hashes_after'] = after
    changed = sorted(name for name in set(before) | set(after)
                     if before.get(name) != after.get(name))
    if changed:
        failed = True
        record['source_changed_during_build'] = changed
        record['source_match'] = False
        record['failure'] = ('Source changed during the build, so the image is not '
                             'attributable to the recorded source state: ' +
                             ', '.join(changed))
    else:
        record['source_match'] = True
    return failed


def parse_reports(directory: Path) -> dict:
    for name in ('timing.rpt', 'drc.rpt', 'utilization.rpt', 'routed.dcp'):
        if not (directory / name).is_file():
            raise ValueError(f'Missing required implementation report: {name}')
    lines = (directory / 'timing.rpt').read_text().splitlines()
    wns = whs = None
    for index, line in enumerate(lines):
        if line.strip().startswith('WNS(ns)'):
            for row in lines[index + 1:index + 6]:
                columns = row.split()
                if len(columns) >= 6:
                    try:
                        wns, whs = float(columns[0]), float(columns[4])
                    except ValueError:
                        continue
                    break
            break
    if wns is None or whs is None:
        raise ValueError('Could not read WNS/WHS from timing.rpt')
    drc_rows = [line.strip() for line in (directory / 'drc.rpt').read_text().splitlines()
                if re.match(r'^\|\s*[A-Z][A-Z0-9_]+-\d+\s*\|', line)]
    luts = None
    brams = 0
    for line in (directory / 'utilization.rpt').read_text().splitlines():
        if 'RAMB36E1 only' in line:
            brams = int(line.split('|')[2].strip())
        if luts is None:
            match = re.search(r'\| Slice LUTs\*?\s*\|\s*(\d+)', line)
            if match:
                luts = int(match.group(1))
    return {'wns_ns': wns, 'whs_ns': whs, 'drc_rows': drc_rows,
            'ramb36e1': brams, 'slice_luts': luts,
            'timing_met': wns >= 0 and whs >= 0}


def report_gate_ok(reports: dict, bitstream: bool) -> bool:
    # This image has no block RAM (the register map is flops), so unlike the
    # pooling-corpus image there is no BRAM-inference requirement; timing, DRC
    # and the CFGBVS strap check are unchanged.
    if not reports.get('timing_met'):
        return False
    if reports.get('slice_luts') is None:
        return False
    rows = reports.get('drc_rows', [])
    if any('| Error' in row for row in rows):
        return False
    if bitstream and any('CFGBVS-1' in row for row in rows):
        return False
    return True


def run_with_vivado(out: Path, vivado: str, max_threads: int = 1,
                    render_only: bool = False) -> int:
    spec = load_spec()
    files = source_hashes(spec)
    source_tag = manifest_sha(files)[:8]
    if out.exists():
        raise ValueError('Output already exists; preserve earlier evidence')
    out.mkdir(parents=True, exist_ok=False)
    script = out / 'build.tcl'
    script.write_text(render(spec, out / 'implementation', source_tag, max_threads))
    record = new_record(spec, files, source_tag, 'full')
    record['run_parameters'] = {
        'general_maxThreads': max_threads,
        'note': 'Build-tool thread count only; timing/DRC/results unchanged.',
    }
    write_record(out, record)
    if render_only:
        record['status'] = 'RENDERED'
        record['rendered_tcl'] = str(script.relative_to(ROOT))
        write_record(out, record)
        print(script)
        return 0
    argv = [vivado, '-mode', 'batch', '-source', str(script),
            '-log', str(out / 'vivado.log'), '-journal', str(out / 'vivado.jou')]
    started = time.monotonic()
    result = subprocess.run(argv, cwd=ROOT, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, check=False)
    (out / 'vivado-stdout.log').write_text(result.stdout)
    record['commands'].append({'argv': argv, 'returncode': result.returncode,
                               'seconds': round(time.monotonic() - started, 3)})
    record['vivado_executed'] = True
    record['bitstream_emitted'] = (out / 'implementation' / BITSTREAM).is_file()
    failed = result.returncode != 0
    if failed:
        record['failure'] = result.stdout[-4000:]
    else:
        try:
            record['reports'] = parse_reports(out / 'implementation')
            if not report_gate_ok(record['reports'], record['bitstream_emitted']):
                failed = True
                record['failure'] = 'Implementation reports failed the physical gate'
        except ValueError as error:
            failed = True
            record['failure'] = str(error)
    if record['bitstream_emitted']:
        record['bitstream_sha256'] = sha(out / 'implementation' / BITSTREAM)
    record['finished_utc'] = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())
    failed = finish_source_hashes(record, spec, failed)
    record['status'] = 'FAIL' if failed else 'PASS'
    write_record(out, record)
    return 1 if failed else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('render', 'run'))
    parser.add_argument('--out', type=Path)
    parser.add_argument('--vivado', default=(shutil.which('vivado')
                                             or ('/home/fedora/vivado/2026.1/Vivado/bin/vivado'
                                                 if Path('/home/fedora/vivado/2026.1/Vivado/bin/vivado').is_file()
                                                 else 'vivado')))
    parser.add_argument('--render-only', action='store_true',
                        help='render the build Tcl and receipt without running Vivado')
    parser.add_argument('--max-threads', type=int, default=1,
                        help='Vivado general.maxThreads (does not change results)')
    args = parser.parse_args()
    out = (args.out or ROOT / 'build/numerics-replay-image' /
           time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())).resolve()
    if not out.is_relative_to(ROOT / 'build'):
        parser.exit(2, 'Output must be below build/\n')
    try:
        spec = load_spec()
        if args.action == 'render':
            files = source_hashes(spec)
            source_tag = manifest_sha(files)[:8]
            if out.exists():
                raise ValueError('Output already exists; preserve earlier evidence')
            out.mkdir(parents=True, exist_ok=False)
            script = out / 'build.tcl'
            script.write_text(render(spec, out / 'implementation', source_tag,
                                     args.max_threads))
            write_record(out, {
                'schema': 1, 'status': 'RENDERED', 'profile': spec['profile'],
                'top': TOP, 'part': PART, 'clock_period_ns': CLOCK_NS,
                'bitstream': BITSTREAM, 'source_tag': source_tag,
                'source_manifest_sha256': manifest_sha(files),
                'source_hashes': files, 'vivado_executed': False,
                'hardware_accessed': False, 'bitstream_emitted': False,
            })
            print(script)
            return 0
        return run_with_vivado(out, args.vivado, args.max_threads, args.render_only)
    except ValueError as error:
        parser.exit(1, str(error) + '\n')


if __name__ == '__main__':
    raise SystemExit(main())
