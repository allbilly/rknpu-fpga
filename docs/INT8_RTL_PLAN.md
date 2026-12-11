# INT8 conv RTL plan — 70-QWORD decode, integer MAC, bias/requant

Status: **implementation plan only.** The host bias bank, QWORD-61 relocation
and exact device oracle are done (`docs/INT8_BIAS_CONTRACT.md`, 8/8 tests).
No INT8 RTL, bitstream or hardware execution exists. The two READY cases remain
skipped.

## Fixed contract (from the captures and donor)

- 70-QWORD command, task declares 69 + one zero pad.
- Bias pointer QWORD 61: target/register `0x2001:0x5020`; bias BO 128 B / 256 B.
- Exact arithmetic: `acc = packed_bias + Σ input_raw_signed·(weight_raw+128)
  = bias + Σ logical_input·logical_weight`;
  `logical = clip(round(acc/255), 0, 255)`; output raw `(logical−128)` in
  `[group][x][y][16]`.
- Captured geometry: 5x5 C8/H8/W8→OC32 (out 4x4x32); depthwise 3x3
  C64/H8/W8→OC64 g64 (out 6x6x64).
- INT8 CVT/BS fields: `OUT_CVT_OFFSET=0xffffff80`, `OUT_CVT_SCALE=0x4041`,
  `OUT_CVT_SHIFT=0x16`, `BS_CFG=0x20150`, `RDMA_BRDMA_CFG=2`,
  `PC_OP_ENABLE=0x1d`.

## Stage 1 — 70-QWORD decoder (new RTL module)

`rtl/cmac/experimental/runtime/rk_conv_int8_decode.sv`:

- Consume QWORDs 0..69; validate every `(target, offset)` against the captured
  canonical 70-entry sequence; reject any extra/missing/nonzero-pad word.
- Decode/validate geometry and the exact field set above; accept only the two
  captured shapes first (explicit `unsupported` code otherwise).
- Output config: in/out geometry, depthwise/group, kernel, input/weight/bias/out
  bases, CVT/BS fields.
- `tb_conv_int8_decode.sv`: feed both staged commands; assert config and
  negative controls (wrong tag, wrong length, nonzero pad, unsupported shape).
- Acceptance: pure simulation; no bitstream.

## Stage 2 — integer MAC + bias + requant

`rtl/cmac/experimental/runtime/rk_conv_int8_core.sv`:

- Integer datapath (DSP48 or equivalent), one job at a time; signed input
  (`u−128`), effective weight (`raw+128`), int64/int32 accumulation, packed
  bias, `round(acc/255)` half-even, clip, raw output layout.
- Sequential engine for the two shapes: 5x5 32·4·4·25·8 MACs; depthwise
  64·6·6·9 MACs. Memory master from the page's shared window; bias read port.
- Directed testbench loads the staged input/weight/bias/command and compares
  the complete output BO to `expected.bin`; negative controls for geometry,
  bias address, padding and requant bounds.

## Stage 3 — page/top integration

- `rk_conv_runtime_page_axi` selects FP16 vs INT8 by the decoded family; the
  existing FP16 path is unchanged.
- 70-QWORD command accepted by the page; `COMMAND/START_*` ABI unchanged;
  start amount 70; bias base from QWORD 61.
- Update the unified top only if the extra engine fits; run the existing
  six-op/rearm/negative JTAG suite as a regression.

## Stage 4 — build and hardware

- Fresh `render`/`synth` with timing/DRC/route acceptance; bitstream SHA; load
  with the audited program Tcl; target/DNA/USR_ACCESS checks.
- Run the two INT8 cases via `run_unified_hardware.py` (extend the corpus skip
  list to execute them) with complete-BO comparisons and tolerance 1 LSB;
  positive + negative controls; record per-case evidence.
- Only after both pass are the cases removed from the skip list.

## Risks / gates

- Resource fit at 85.7% LUTs: integer MACs must use DSPs or fit inside the
  remaining margin; measure before claiming.
- Rounding: half-even vs half-away must be pinned by the exact oracle; no
  tolerance widening.
- Weight orientation/lane order: use the exact oracle test, not the naive loop.
- No host arithmetic/layout fixups in the FPGA path; raw command boundary.
- No hardware action without the existing authorization/lease/target gates.
