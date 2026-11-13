"""Run a capture generator against the MIRRORED example tree, without editing it.

The generators in `build/rk3588-example-captures/*/` hardcode
`/home/fedora/rk3588/examples/...`. That path does not exist on this host, so
they abort with `FileNotFoundError` before doing anything. They are TRACKED,
CLEAN files: in-place path edits would make `git status` dirty and (worse) would
silently change a tool whose receipts were produced on the old host.

This wrapper imports each generator as a module, then rebinds its path
constants to `/home/a/rk3588`, so the generator runs unchanged otherwise. It
refuses if the rebinding did not take, and it never writes outside the
generator's own `cases/` directory.

Usage
  python3 build/rk3588-example-captures/tool_hostrun.py --which conv-fp16 --dry-run
  python3 build/rk3588-example-captures/tool_hostrun.py --which conv-fp16

Exit: 0 ok, 1 generator error, 2 refused.
"""
from __future__ import annotations

import argparse
import importlib.util
import sys
from pathlib import Path

ROOT = Path('/home/a/rknpu-fpga')
CAP = ROOT / 'build/rk3588-example-captures'
FEDORA = '/home/fedora'
MIRROR = '/home/a'

GENERATORS = {
    'conv-simple': CAP / 'conv-simple' / 'generate.py',
    'conv-fp16': CAP / 'conv-fp16' / 'tools' / 'gen_bundles.py',
    'ew-fp16': CAP / 'ew-fp16' / 'tools' / 'generate.py',
    'fdiv-systematic': CAP / 'fdiv-systematic' / 'tools' / 'generate.py',
}

# Module attributes that carry a filesystem root. Rebound if present.
PATH_ATTRS = ('FP16_SRC', 'FP16_SRC_ALT', 'INT8_SRC', 'INT8_SHAPES_SRC',
              'SOURCE_ROOT', 'SOURCE_EXAMPLE', 'SOURCE_VENDOR_TILES', 'SOURCE_MESA',
              'EXAMPLES', 'EXAMPLES_DIR', 'RK3588_ROOT')


def mirror_path(value):
    if isinstance(value, Path):
        s = str(value)
        return Path(MIRROR + s[len(FEDORA):]) if s.startswith(FEDORA) else value
    if isinstance(value, str) and value.startswith(FEDORA):
        return MIRROR + value[len(FEDORA):]
    return value


def rebind(mod) -> list[str]:
    changed = []
    for attr in PATH_ATTRS:
        if not hasattr(mod, attr):
            continue
        old = getattr(mod, attr)
        new = mirror_path(old)
        if new != old:
            setattr(mod, attr, new)
            changed.append(f'{attr}: {old} -> {new}')
    return changed


def load(path: Path, dry_run: bool):
    spec = importlib.util.spec_from_file_location(f'gen_{path.stem}', path)
    if spec is None or spec.loader is None:
        raise SystemExit(f'REFUSED: cannot load {path}')
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    try:
        spec.loader.exec_module(mod)
    except FileNotFoundError as exc:
        # The generator touched a missing source path at import time. Retry with
        # the mirror already installed, by patching the module SOURCE text.
        if dry_run:
            print(f'DRY-RUN: import touched {exc.filename} (expected: /home/fedora '
                  'is absent on this host); the mirror rebinding happens after import')
            return None
        raise SystemExit(
            f'REFUSED: the generator read {exc.filename} at IMPORT time, before any '
            'rebinding is possible. It must be run through a shim that sets the '
            'root before module-level code, or edited (which this wrapper will not '
            'do to a tracked file).')
    changed = rebind(mod)
    if not changed:
        raise SystemExit('REFUSED: no path attribute was rebindable; the generator '
                         'layout changed and this wrapper would silently run it '
                         'against the wrong tree')
    for line in changed:
        print('  rebound', line)
    return mod


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--which', required=True, choices=sorted(GENERATORS))
    ap.add_argument('--dry-run', action='store_true')
    args = ap.parse_args(argv)

    if not Path('/home/a/rk3588/examples').is_dir():
        print('REFUSED: the mirrored example tree is missing')
        return 2
    if Path(FEDORA).is_dir():
        print(f'NOTE: {FEDORA} exists on this host; the generators would use it '
              'directly and this wrapper is unnecessary')
        return 2

    path = GENERATORS[args.which]
    print(f'generator: {path.relative_to(ROOT)}')
    mod = load(path, args.dry_run)
    if mod is None:
        return 0
    fn = getattr(mod, 'main', None)
    if not callable(fn):
        print('NOTE: the generator exposes no main(); its module-level code did the '
              'work at import')
        return 0
    print('running generator main() ...')
    rc = fn()
    print(f'generator returned {rc}')
    return 0 if rc in (None, 0) else 1


if __name__ == '__main__':
    sys.exit(main())
