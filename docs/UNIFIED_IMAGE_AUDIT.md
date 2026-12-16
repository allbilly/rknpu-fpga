# Unified-image audit

Reviewed 2026-12-16 HKT against source tag `a64e2a27` and the accepted image
`0aaa72a1…` (`build/merged-image/synth-20261216T053300Z`). This is a structural
audit of the single deliverable top; it does not add support for any case.

## Address map

`fpga/ypcb_unified_top.sv:38-66` documents one map and `:197-256` enforces it
at elaboration with `$fatal` on any violation:

| Base | Bytes | Identity | Slot |
|---|---|---|---|
| `0x0000_0000` | 64 KiB | shared window | `memory` |
| `0x0001_0000` | 4 KiB | RKCV | `conv_runtime_page` |
| `0x0001_1000` | 4 KiB | RKCM | `gemm_page` |
| `0x0002_0000` | 4 KiB | RKOP | `op_dispatch` |
| `0x0002_3000` | 4 KiB | RKEW | `ew_page` |
| `0x0002_4000` | 4 KiB | RKEI | `ew_int_page` |
| `0x0004_0000` | 0x1_3000 | RKPP (19 pages) | `pool_band_page` |
| `0x1000_0000` | 1 MiB decode | RKEW aperture | `ew_aperture_page` |
| `0x1100_0000` | 1 MiB decode | RKEI aperture | `ew_int_aperture_page` |

Everything else decodes to `SLVERR`. `0x0002_1000..0x0002_2FFF` and
`0x0002_5000..0x0003_FFFF` are deliberate holes, not aliases.

## Findings

| Concern | Evidence | Result |
|---|---|---|
| Nine-bit page mask | `PAGE_MASK`/`REQUIRED_PAGE_MASK`/`RESERVED_PAGE_MASK`, `ALL_IDENTITIES` checks (a)–(d) | PASS, rendered `111111111` |
| Non-overlapping ranges | pairwise `ranges_overlap` checks (f); `tests.merged.test_merged_map_contract` 18/18 | PASS |
| Fixed map constants | checks (e): 64 KiB window, 0x1_3000 band on a 0x20000 boundary, 1 MiB apertures | PASS |
| Real engine instances | build-time `REF_NAME` page gate `fpga/merged/build_merged.tcl.in:92`; synthesis/routing completed | PASS |
| Descriptor fetch + dispatch | RKOP page + sequencer; hardware `rkop:*` round-trips and refusal checks | PASS |
| BO apertures incl. bias | EW/ew-int 1 MiB decode with hardware `aperture:*` checks; INT8 conv `cfg_bias_base` wired | PASS |
| Pooling page selection | `PAGE_INDEX 0x34`, 19 pages; 47-case hardware corpus 19/19 pooling | PASS |
| Status/error paths | RKOP refusal codes `0x09`/`0x0a`; hardware `rkop:undefined_op_refused` and `refused_submit_leaves_conv_idle` | PASS |
| SLVERR holes | only the Icarus unified scaffold bench exercises the seven holes | **NOT PROVEN** — that bench times out under Icarus 13.0 |

## Hardware identity evidence

`build/board-prep/20261216T115957Z-sixop-a64e2a27/report.json` (41/41 checks)
probes `identity:conv`, `identity:gemm`, `identity:ew`, `identity:ew_int`,
`identity:rkop`, `identity:pool_page0`, `identity:pool_page18` on the accepted
image, plus the shared-window and aperture round-trips.

## Remaining limitation

The deliberate-hole SLVERR behaviour is enforced in RTL and covered by an
Icarus-only bench that cannot finish inside its 1800 s budget on Icarus 13.0
(see `plan.md` §6m.15). Until that bench runs on a faster simulator, hole
decoding is unverified rather than verified-clean, and this audit does not
claim otherwise.
