# Pooling-band page selector contract

## Register

The RKOP descriptor page adds one writable/readable register:

| Offset | Name | Access | Meaning |
|---|---|---|---|
| `0x34` | `PAGE_INDEX` | RW | Pooling-band corpus page, 0..18 for `OP=1` (`OP_POOL`). Reset 0. |

`CMD_ADDR` remains the raw command-BO address and is never overloaded as a
page selector. The descriptor's four existing words (OP, CMD_ADDR, CMD_AMOUNT,
TAG) are unchanged; `PAGE_INDEX` is an explicit fifth field.

## Dispatcher behavior

- On `COMMAND=1` with `OP=OP_POOL`, the dispatcher requires
  `PAGE_INDEX < 19`; otherwise it latches error code **`0x09`** and starts
  nothing.
- On `COMMAND=1` with any non-pool OP, the dispatcher requires
  `PAGE_INDEX == 0`; otherwise it latches error code **`0x0a`** and starts
  nothing. A selector is never silently ignored.
- On acceptance, `job_page_index` is latched for the whole job. It is stable
  from the start pulse through completion.
- `COMMAND=2` clears the result and resets `PAGE_INDEX` to 0, so a following
  non-pool descriptor that does not rewrite it is valid.

## Routing

- The sequencer's launch/ACK base for slot 4 is
  `0x0004_0000 + job_page_index * 4096`; the band then normalizes the child
  address to its 12-bit page offset.
- The band snapshots `job_page_index` on the slot-4 start pulse and uses it for
  `dispatch_irq` / `dispatch_error` / `dispatch_error_code` /
  `dispatch_completed_tasks`, independent of later host AW/AR traffic.
- The 19 page indices are the sorted READY order in
  `build/rk3588-example-captures/pooling/manifest.json`
  (`ready_cases`); the same order generates the band pages. Page 0 is
  `fp16_avg_global_k3x5_valid_c8_h3w5`; page 18 is
  `int8_min_k2s2_valid_c16_h2w2`.

## Evidence

- `tests/tb_op_dispatch_pool.sv` now writes RKOP `0x34` and derives both the
  sequencer page base and the band selector from the dispatcher's
  `job_page_index`. Page 18 (`int8_min_k2s2_valid_c16_h2w2`) completes with
  `RESULT_CODE=0`, `RESULT_ENGINE=4`, `RESULT_TASKS=1`, and the sequencer writes
  land at `0x0005_200c/10/14/18` (page 18 base).
- `tools/host/run_unified_hardware.py --check --corpus` now stages and validates
  **19 pooling pages** (47 cases total, 7 explicit skips after the C16/H18/W18
  conv promotion; the remaining skips are 5 source-blocked conv-simple cases
  and the 2 BLOCKED pooling zero-write probes).

## Hardware status (intermediate)

- Image `547b949d…` / tag `39becf93`: page 14
  (`int8_avg_q16_k2s2_valid_c16_h2w2`) **PASS** (8 lanes, worst 0); pages 17/18
  (`int8_max_k2s2`, `int8_min_k2s2`) **PASS** (8 lanes, worst 0). Page 15
  (`int8_avg_q16_k3x3`) still hung and page 16 (`int8_max_k1s1`) still failed
  its second-output `out_last` check on this image; both were page-local and
  are addressed by the registered-handshake source tag `645bdca6`.
- Pages 14–16 passed on `645bdca6`. On `6b8a9d59`, pages 7 and 14 passed
  before page 15 stalled (`0x4004e15`); page 16 was not reached. The worst
  hold path reported for that image is in convolution. The 50 ps hold
  experiment does not establish a pooling timing violation.
- Offline recheck at `b9e91af`: all 37 saved per-case pooling dumps under
  `build/board-prep` passed across 19 distinct cases and multiple images.
  The checker compares all 4096 bytes, including the gap and index at
  offsets 16 and 32 on page 7. Integer values are byte-exact; only the
  specified FP16 average lanes permit a tolerance.
- **Source tag `a64e2a27`** (`0aaa72a1…`, WNS +0.684 / WHS +0.022 ns with the
  50 ps hold uncertainty, 0 routing/DRC errors) is the first image where the
  four previously failing pages pass together, probed alone on one load
  (`build/board-prep/20261216T114500Z-a64e2a27-pages`): page 7
  (`fp16_max_k2s2_index`, 8 FP16 lanes), page 14 (`int8_avg_q16_k2s2`, 16 INT8
  lanes), page 15 (`int8_avg_q16_k3x3`, 16 INT8 lanes) and page 16
  (`int8_max_k1s1`, 32 INT8 lanes) all **PASS** with worst 0 and every
  non-value byte exact. Page 7's index atom and gap are included in that
  comparison. The image also carries the reviewed DMA stall/duplicate-output
  fixes. The full 47-case corpus (19 pooling pages) then ran on the same loaded
  image: **47/47 comparisons PASS**, 101/101 checks, all 19 pooling pages
  included, 7 documented skips, receipt
  `build/board-prep/20261216T114947Z-corpus-a64e2a27/report.json`.

