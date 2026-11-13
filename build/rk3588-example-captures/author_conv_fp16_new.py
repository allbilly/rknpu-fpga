"""Author NEW conv-simple capture bundles for the shapes the donor can drive.

Scope and honesty
  The donor `~/rk3588/examples/expt/conv_simple.py` declares a LIST_SHAPES table
  (lines 207-217). The tracked generator can drive SOME of those shapes and
  REFUSES others with a specific padding assertion. This tool probes each
  candidate through the generator's own `derive_fp16_case`, records the outcome
  verbatim (OK or the refusal text), and only writes bundles for the OK set.

  Nothing is invented: the command stream, input packing, weight packing and the
  oracle all come from the donor module via the generator's own code path.

Output
  A fresh directory `build/rk3588-example-captures/new-conv-fp16-<UTC>/` with
  `cases/<case>/` bundles + a `triage.json`. It does NOT touch the tracked
  `conv-simple/` corpus; adoption is a separate, reviewable step.
"""
from __future__ import annotations

import contextlib
import datetime as dt
import importlib.util
import io
import json
import sys
from pathlib import Path

ROOT = Path('/home/a/rknpu-fpga')
CAP = ROOT / 'build/rk3588-example-captures'

# Shapes probed: the LIST_SHAPES entries (transcribed) plus two mid-size ones that
# the generator already accepts, so the batch is not empty if the donor table is
# mostly unsupported.
CANDIDATES = [
    # (name, in_c, in_h, in_w, out_c, k, source_list_status)
    ('conv_simple_fp16_3x3_c32_h14_w14_oc128', 32, 14, 14, 128, 3, 'supported'),
    ('conv_simple_fp16_3x3_c16_h18_w18_oc16', 16, 18, 18, 16, 3, 'try-NONE'),
    ('conv_simple_fp16_3x3_c32_h14_w14_oc64', 32, 14, 14, 64, 3, 'try-NONE'),
    ('conv_simple_fp16_3x3_c4_h9_w9_oc4', 4, 9, 9, 4, 3, 'supported'),
    ('conv_simple_fp16_3x3_c3_h5_w5_oc16', 3, 5, 5, 16, 3, 'post-recovery'),
    ('conv_simple_fp16_3x3_c32_h7_w7_oc128', 32, 7, 7, 128, 3, 'try-NONE'),
]


def load():
    spec = importlib.util.spec_from_file_location('h', CAP / 'conv_simple_hostrun.py')
    h = importlib.util.module_from_spec(spec)
    sys.modules['h'] = h
    spec.loader.exec_module(h)
    return h


def main() -> int:
    stamp = dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    outdir = CAP / f'new-conv-fp16-{stamp}'
    cases = outdir / 'cases'
    cases.mkdir(parents=True, exist_ok=False)
    h = load()
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        gen = h.load_generator(cases)

    triage = []
    for name, ic, ih, iw, oc, k, status in CANDIDATES:
        entry = dict(case=name, in_c=ic, in_h=ih, in_w=iw, out_c=oc, k=k,
                     list_shapes_status=status)
        try:
            rec, regcmd = gen.derive_fp16_case(name, ic, ih, iw, oc, k,
                                               f'donor LIST_SHAPES {status} shape')
            # The generator already wrote input.bin / weight.bin / expected.bin
            # into `cases/<name>/`; finish the bundle the way its own main() does.
            words = gen.write_regcmd(name, regcmd)
            rec['regcmd_words'] = words
            file_words = words + (words & 1)
            rec['regcmd_file_words'] = file_words
            rec['regcmd_fetch_words'] = file_words
            rec['regcmd_padding_words'] = file_words - words
            rec['regcmd_size_bytes'] = file_words * 8
            gen.write_json(cases / name / 'job.json',
                           gen.job_record(name, Path(rec['source_example']),
                                          rec['description'], rec))
            entry['result'] = 'OK'
            entry['regcmd_qwords'] = file_words
            entry['out_fp16'] = rec.get('output_fp16')
        except AssertionError as exc:
            entry['result'] = 'REFUSED'
            entry['reason'] = str(exc)
        triage.append(entry)
        print(f'  {entry["result"]:8s} {name:44s} '
              f'({ic},{ih},{iw},{oc},k{k})  {entry.get("reason", "")}')

    (outdir / 'triage.json').write_text(json.dumps(triage, indent=1) + '\n')
    ok = [t for t in triage if t['result'] == 'OK']
    print()
    print(f'generated {len(ok)} of {len(triage)} candidates into {outdir.relative_to(ROOT)}')
    for t in ok:
        print(f'   {t["case"]}  {t["regcmd_qwords"]} QWORDs')
    print(f'triage: {(outdir / "triage.json").relative_to(ROOT)}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
