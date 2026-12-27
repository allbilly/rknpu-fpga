#!/usr/bin/env python3
"""One out-of-context 50 MHz synthesis run for the C32 x K8 INT8 array.

Synthesis only: no implementation, no bitstream, no board access.  The
wrapper registers all inputs so the timing report measures the array's
combinational dot-product path.  The result is an estimate, not routed or
board timing and not a device-fit claim.
"""
import argparse
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from evidence import ROOT, fingerprint, timestamp

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--part', default='xc7k480tffg1156-2')
p.add_argument('--period-ns', type=float, default=20.0)
p.add_argument('--out', type=Path)
a = p.parse_args()
if not __debug__:
    p.error('INT8 synthesis checks require Python assertions enabled')
if a.out is None:
    a.out = ROOT / f'build/rknpu-int8-cmac/synth-{time.time_ns()}'
out = a.out.resolve()
out.mkdir(parents=True, exist_ok=False)

sources = [
    ROOT / 'rtl/cmac/rk_cmac_int8_cell.sv',
    ROOT / 'rtl/cmac/rk_cmac_int8_array.sv',
    ROOT / 'tests/cmac/int8_array_area_top.sv',
]
tracked = sources + [Path(__file__).resolve()]
report = dict(status='RUNNING', started_utc=timestamp(), part=a.part,
              clock_period_ns=a.period_ns, source=fingerprint(tracked),
              commands=[], scope=('OOC synthesis only; no place/route, DRC, '
                                  'bitstream, board programming or FPGA execution.'))
for path in tracked:
    dest = out / 'snapshot' / path.relative_to(ROOT)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(path.read_bytes())


def save():
    (out / 'report.json').write_text(json.dumps(report, indent=2) + '\n')


def run(argv, name, timeout=1800):
    step = dict(argv=list(map(str, argv)), status='RUNNING',
                log=str((out / (name + '.log')).relative_to(ROOT)))
    report['commands'].append(step)
    save()
    started = time.monotonic()
    try:
        with (ROOT / step['log']).open('w') as log:
            result = subprocess.run(step['argv'], cwd=out, stdout=log,
                                    stderr=subprocess.STDOUT, timeout=timeout)
        text = (ROOT / step['log']).read_text()
        step['returncode'] = result.returncode
        assert result.returncode == 0, text[-8000:]
        step['status'] = 'PASS'
        return text
    except Exception:
        step['status'] = 'FAIL'
        raise
    finally:
        step['seconds'] = round(time.monotonic() - started, 3)
        save()


save()
try:
    report['tool_version'] = run(['vivado', '-version'], 'version', 120).splitlines()[0]
    tcl = out / 'synth.tcl'
    source_lines = '\n'.join(f'read_verilog -sv {{{p}}}' for p in sources)
    tcl.write_text(f'''# Generated OOC synthesis script; no implementation or bitstream.
set_part {{{a.part}}}
{source_lines}
synth_design -top int8_array_area_top -part {{{a.part}}} -flatten_hierarchy rebuilt
create_clock -name clk -period {a.period_ns:.3f} [get_ports clk]
report_utilization -file {{{out / 'utilization.rpt'}}}
report_utilization -hierarchical -file {{{out / 'utilization_hier.rpt'}}}
report_timing_summary -delay_type min_max -max_paths 10 -report_unconstrained \\
    -file {{{out / 'timing_summary.rpt'}}}
report_timing -delay_type max -max_paths 10 -sort_by group \\
    -file {{{out / 'timing_paths.rpt'}}}
set wns [get_property SLACK [get_timing_paths -delay_type max -max_paths 1]]
set whs [get_property SLACK [get_timing_paths -delay_type min -max_paths 1]]
set fp [open {{{out / 'timing_values.txt'}}} w]
puts $fp "WNS $wns"
puts $fp "WHS $whs"
close $fp
puts "OOC_SYNTH_DONE WNS=$wns WHS=$whs"
''')
    text = run(['vivado', '-mode', 'batch', '-nojournal', '-nolog',
                '-source', str(tcl)], 'vivado', 1800)
    assert 'OOC_SYNTH_DONE' in text, text[-8000:]
    values = (out / 'timing_values.txt').read_text()
    wns = float(re.search(r'WNS\s+(-?[0-9.]+)', values).group(1))
    whs = float(re.search(r'WHS\s+(-?[0-9.]+)', values).group(1))

    util = (out / 'utilization.rpt').read_text()

    def number(pattern: str) -> int:
        m = re.search(pattern, util)
        if not m:
            raise AssertionError(f'utilization pattern not found: {pattern}')
        return int(m.group(1).replace(',', ''))

    resources = dict(
        slice_luts=number(r'\|\s*Slice LUTs\*?\s*\|\s*([0-9,]+)'),
        slice_registers=number(r'\|\s*Slice Registers\s*\|\s*([0-9,]+)'),
        dsp=number(r'\|\s*DSPs?\s*\|\s*([0-9,]+)'),
        block_ram_tiles=number(r'\|\s*Block RAM Tile\s*\|\s*([0-9,]+)'),
    )
    assert resources['dsp'] > 0, 'no DSP inference for the INT8 multipliers'
    estimated_period = a.period_ns - wns
    report.update(
        resources=resources,
        timing=dict(wns_ns=wns, whs_ns=whs,
                    estimated_min_period_ns=estimated_period,
                    estimated_fmax_mhz=(1000.0 / estimated_period
                                        if estimated_period > 0 else None)),
        synthesis_log=str((out / 'vivado.log').relative_to(ROOT)),
        artifacts=fingerprint([out / n for n in (
            'utilization.rpt', 'utilization_hier.rpt', 'timing_summary.rpt',
            'timing_paths.rpt', 'timing_values.txt', 'vivado.log')]),
    )
    assert fingerprint(tracked) == report['source']
    if wns < 0 or whs < 0:
        raise RuntimeError(f'OOC timing failed: WNS={wns} ns, WHS={whs} ns')
    report['status'] = 'PASS_OOC_SYNTHESIS_TIMING_MET'
except Exception as exc:
    report['status'] = 'FAIL'
    report['reason'] = str(exc)
    raise
finally:
    # Remove regenerable tool state; reports and logs remain.
    shutil.rmtree(out / '.Xil', ignore_errors=True)
    report['finished_utc'] = timestamp()
    save()
    print(out / 'report.json')
print(report['status'], report.get('resources'), report.get('timing'))
