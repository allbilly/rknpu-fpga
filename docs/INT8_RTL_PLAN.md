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

## Stage 1 — 70-QWORD decoder (DONE, simulation)

`rtl/cmac/experimental/runtime/rk_conv_int8_decode.sv` **implemented**:

- Consumes QWORDs 0..69; validates every `(target, offset)` against the captured
  canonical 70-entry sequence; rejects wrong tags, wrong length, nonzero pad
  and unsupported shapes with codes 1/3/4/2.
- Decodes the two supported shapes, addresses, CVT/BS fields and geometry.
- `tests/conv/tb_conv_int8_decode.sv` + `tests/conv/test_conv_int8_decode.py`
  cover both captures and the four negatives.
- Evidence: **PASS_CONV_INT8_DECODE checks=383** in Icarus and Verilator; no
  hardware. Stage 1 acceptance complete.

## Stage 2 — integer MAC + bias + requant (DONE, simulation)

`rtl/cmac/experimental/runtime/rk_conv_int8_core.sv` **implemented**:

- Signed input (`u−128`), effective weight (`(raw+128)&0xff`), packed int32
  bias, int32 accumulation, `round(acc/255)` half-even, clip, raw output
  `[group][x][y][16]`.
- Sequential engine for both shapes (5x5 C8/OC32 and depthwise 3x3 C64/OC64).
- `tests/conv/tb_conv_int8_core.sv` + `tests/conv/test_conv_int8_core.py` stage
  input/weight/bias/command, run the Stage 1 decoder + core, and compare the
  complete output BO **byte-exactly** to `expected.bin`.
- Evidence: **both cases PASS in Icarus and Verilator** (2/2 test methods, each
  covering 5x5 and depthwise); no hardware. Stage 2 acceptance complete.

## Stage 3a — handshake memory adapter (DONE, simulation)

`rtl/cmac/experimental/runtime/rk_conv_int8_engine.sv` wraps the Stage 2 core
with the page's 16-bit req/rsp handshake (`mem_req_valid/ready`, `mem_req_write`,
`mem_rsp_valid/ready`); the core stalls via `mem_ready`. `tb_conv_int8_engine.sv`
uses a fixed-latency handshake memory model. Both captures are still byte-exact;
the extended gate runs **4/4 test methods** (core + engine, Icarus + Verilator,
`Ran 4 tests in 140.791s — OK`). No page/top wiring or hardware yet.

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
