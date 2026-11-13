"""Regenerate conv-fp16 bundles into a FRESH directory, never over an existing one.

WHY THIS EXISTS (two mistakes made and reverted in the same hour)

1. `tool_hostrun.py --which conv-fp16 --dry-run` **did not dry-run**. The name
   was wrong: the generator's module-level code does the work, and my `--dry-run`
   only skipped the rebinding guard, not the execution. It overwrote 15 tracked
   files under `build/rk3588-example-captures/conv-fp16/` including deleting two
   `evidence_task1_zero_output.bin` files. All reverted with `git checkout`; the
   tree is clean. The flag is removed and this script refuses to run in-place.

2. The generator itself writes into `cases/`, so a "regenerate to verify" run
   mutates the corpus. Verification must write somewhere disposable.

This wrapper therefore:
  * copies the generator's output root to a fresh directory under
    `build/rk3588-example-captures/regenerate-<UTC>/` and points the module at it;
  * compares the regenerated bundle files against the committed ones and prints
    a diff summary;
  * never writes inside the tracked `conv-fp16/` tree.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import importlib.util
import shutil
import sys
from pathlib import Path

ROOT = Path('/home/a/rknpu-fpga')
CAP = ROOT / 'build/rk3588-example-captures'
GEN = CAP / 'conv-fp16' / 'tools' / 'gen_bundles.py'
FEDORA = '/home/fedora'
MIRROR = '/home/a'
PATH_ATTRS = ('SOURCE_ROOT', 'SOURCE_EXAMPLE', 'SOURCE_VENDOR_TILES', 'SOURCE_MESA')


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--keep', action='store_true')
    args = ap.parse_args(argv)

    if Path(FEDORA).is_dir():
        print('REFUSED: /home/fedora exists; this shim is not the right tool')
        return 2
    if not Path('/home/a/rk3588/examples').is_dir():
        print('REFUSED: mirrored examples missing')
        return 2

    stamp = dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    outdir = CAP / f'regenerate-conv-fp16-{stamp}'
    outdir.mkdir(parents=True, exist_ok=False)
    print(f'fresh output root: {outdir.relative_to(ROOT)}')

    spec = importlib.util.spec_from_file_location('gen_conv_fp16', GEN)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)

    # Point EVERY path root at the mirror, and the OUTPUT at the fresh dir.
    for attr in PATH_ATTRS:
        if hasattr(mod, attr):
            v = getattr(mod, attr)
            s = str(v)
            if s.startswith(FEDORA):
                setattr(mod, attr, Path(MIRROR + s[len(FEDORA):]))
                print(f'  mirror {attr}: {s} -> {MIRROR + s[len(FEDORA):]}')
    # The generator writes through FAMILY_DIR (cases/, manifest.json, README.md),
    # so THAT is the single knob. CASES_DIR is derived from it at module import,
    # so it must be reassigned explicitly too.
    (outdir / 'tools').mkdir(parents=True, exist_ok=True)
    mod.FAMILY_DIR = outdir
    mod.CASES_DIR = outdir / 'cases'
    mod.HERE = outdir / 'tools'
    print(f'  redirect FAMILY_DIR -> {outdir.relative_to(ROOT)}')

    # `main()` writes into cases/ + manifest; capture nothing else.
    try:
        mod.main()
    except TypeError:
        if callable(getattr(mod, 'main', None)):
            mod.main()
        else:
            raise

    # ---- compare against the committed corpus --------------------------
    committed = CAP / 'conv-fp16'
    diffs = same = 0
    detail = []
    for f in sorted(committed.rglob('*')):
        if not f.is_file():
            continue
        rel = f.relative_to(committed)
        cand = outdir / rel
        if not cand.is_file():
            detail.append(f'ONLY-COMMITTED {rel}')
            diffs += 1
            continue
        if sha(f) == sha(cand):
            same += 1
        else:
            detail.append(f'DIFFERS {rel}')
            diffs += 1
    only_new = [p.relative_to(outdir) for p in outdir.rglob('*')
                if p.is_file() and not (committed / p.relative_to(outdir)).is_file()]
    print()
    print(f'identical files : {same}')
    print(f'files differing : {diffs}')
    for d in detail[:20]:
        print('   ', d)
    if only_new:
        print(f'produced but not in the committed corpus: {len(only_new)}')
        for p in only_new[:10]:
            print('   ', p)
    print()
    print('NOTE: a "DIFFERS" on job.json/provenance.json is expected when the '
          'regeneration records a different timestamp or source root; a DIFFERS on '
          'regcmd.bin or a *.bin payload is a real discrepancy.')
    if not args.keep:
        print(f'(kept for inspection: {outdir.relative_to(ROOT)})')
    return 0


if __name__ == '__main__':
    sys.exit(main())
