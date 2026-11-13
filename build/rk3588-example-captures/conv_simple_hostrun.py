"""Run the conv-simple capture generator against the MIRRORED example tree.

The tracked generator hardcodes `/home/fedora/rk3588` in two places:
  * `FP16_SRC` / `INT8_SRC` / `INT8_SHAPES_SRC` (Path constants)
  * `sys.path.insert(0, "/home/fedora/rk3588")` before `import conv_expt...`
The second is what makes it fail with `ModuleNotFoundError: conv_expt`, so a
post-import rebinding is too late.

This wrapper therefore pre-loads `conv_expt.conv_tile_planner` from the mirror
into `sys.modules` BEFORE importing the generator, so the generator's own
`import conv_expt` resolves without touching its source. All Path constants are
rebound afterwards.

It writes NOTHING to the tracked corpus: the case output directory is redirected
to a fresh folder, and the caller decides what to adopt.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT = Path('/home/a/rknpu-fpga')
CAP = ROOT / 'build/rk3588-example-captures'
MIRROR = Path('/home/a/rk3588')
GEN = CAP / 'conv-simple' / 'generate.py'


def install_mirror_package():
    """Make `import conv_expt...` resolve to the mirrored tree."""
    if '/home/a/rk3588' not in sys.path:
        sys.path.insert(0, '/home/a/rk3588')
    import conv_expt  # noqa: F401  (the package itself)
    import conv_expt.conv_tile_planner as planner
    sys.modules['conv_expt'] = conv_expt
    sys.modules['conv_expt.conv_tile_planner'] = planner
    return planner


def load_generator(out_cases: Path | None):
    planner = install_mirror_package()
    print(f'  conv_expt loaded from {planner.__file__}')
    spec = importlib.util.spec_from_file_location('gen_conv_simple', GEN)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    # Path constants -> mirror
    for attr in ('FP16_SRC', 'FP16_SRC_ALT', 'INT8_SRC', 'INT8_SHAPES_SRC'):
        v = getattr(mod, attr, None)
        if isinstance(v, Path) and str(v).startswith('/home/fedora'):
            setattr(mod, attr, Path('/home/a' + str(v)[len('/home/fedora'):]))
            print(f'  mirror {attr} -> {getattr(mod, attr)}')
    if out_cases is not None:
        mod.CASES_DIR = out_cases
        print(f'  output cases dir -> {out_cases}')
    return mod


if __name__ == '__main__':
    which = sys.argv[1] if len(sys.argv) > 1 else 'probe'
    if which == 'probe':
        mod = load_generator(None)
        print('  generator loaded; ready_shapes constants:')
        for name in ('FP16_SEED', 'INT8_SEED', 'TIMEOUT_NS'):
            print(f'    {name} = {getattr(mod, name, None)}')
