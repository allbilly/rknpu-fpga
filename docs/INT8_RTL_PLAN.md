# INT8 conv RTL plan — 70-QWORD decode, integer MAC, bias/requant

Status: **Stages 1-4 complete; both READY INT8 cases are hardware-accepted.**
The host bias bank, QWORD-61 relocation and exact device oracle are done
(`docs/INT8_BIAS_CONTRACT.md`, 8/8 tests). The 70-QWORD decoder, integer
MAC/bias/requant core and page/top integration pass their directed simulation
gates. On the fixed `eca069d1` image, the 5x5 case is **512/512** bytes and the
depthwise case **2304/2304** bytes byte-exact against the device captures, with
the output tails untouched. The six-op FP16 suite and the 28-case corpus both
PASS. No other hardware capability is claimed.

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

### Stage 3b — family select + INT8 page path (implemented)

`rk_conv_runtime_page_axi` now contains both execution paths:

- Family selection is by the declared stream length: 52/54 QWORDs -> the FP16
  runtime core; 70 QWORDs -> `rk_conv_int8_decode` + `rk_conv_int8_engine`.
  Any other length is refused at submit with code 6. The inactive decoder sees
  no valid beats; the raw QWORD stream is still the only execution boundary.
- The INT8 decoder's `config_valid` produces a one-cycle engine start in RUN;
  the engine is muxed onto the page's 16-bit req/rsp memory master and owns it
  only in RUN.
- A decoder error in either family terminates STREAM immediately into the
  acknowledged ERR state instead of leaving the page in STREAM.
- OBSERVATION was corrected to the documented 32-bit ABI
  (`{fp16, 6'b0, atoms[8:0], error[7:0], taps[7:0]}`); INT8 input/weight/output
  extents are derived from the decoded geometry.
- The integer core's requant uses an exact reciprocal multiply
  (`(y*0x8080_8081)>>39` with the standard correction) instead of a variable
  divider; both captures remain byte-exact.
- The dispatcher watchdog is raised to `1<<22` cycles for the sequential INT8
  MAC; the host-side job timeout remains 30 s.

Directed page gate: `tests/conv/tb_conv_int8_page.sv` drives the real AXI page,
preloads the complete 64 KiB image, submits the 70-QWORD stream at `0xE900`,
and dumps the complete output BO. `tests/conv/test_conv_int8_page.py` stages
both captures with `--int8-bias` and compares byte-exactly. A test-only
`tests/conv/rk_conv_runtime_core_stub.sv` variant removes the idle FP16 CMAC
array from this INT8 gate so it also runs quickly under Verilator; the real
FP16 page path is covered by `tb_page_axi_contract`. Evidence: final fast
page gate **2/2 tests PASS (both cases) in Icarus and Verilator, 89.952 s**;
Stage 2/3a core+engine **4/4 tests PASS after the requant change (168.419 s)**;
real-core page contract **PASS PAGE_AXI_CONTRACT captured=54** (Icarus).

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

## Stage 4 — first hardware run and halfword-alignment fix

The first fresh image (`a1bb2caf…`, tag `e23ac8ec`) passed the six-op FP16
suite, and the 5x5 INT8 job completed cleanly (`result_code=0`, tasks=1,
engine_code=0), but all 512 output bytes were wrong while the tail canary was
untouched. Root cause: the shared window is `rk_bram`, which rejects odd byte
addresses and returns the previous halfword; the INT8 core issued one byte per
request, so high-byte reads were stale. A Python stale-halfword model reproduced
the hardware dump **exactly (0/512 differences)**, while the correct model
reproduced `expected.bin` exactly.

Fix in this revision:

- `rk_conv_int8_engine.sv` aligns every memory request to
  `{core_addr[31:1], 1'b0}`; the core still selects the byte from the returned
  halfword using its own unmasked address.
- The engine now latches `mem_rsp_error` as error code 5 instead of ignoring it;
  the page connects the error.
- The engine/page test memory models enforce even addresses and reproduce the
  stale-halfword rule; a regression cannot pass by ignoring `addr[0]`.

Simulation after the fix: core+engine **4/4 PASS in Icarus and Verilator**
(141.938 s), page stub gate **2/2 PASS** (109.338 s), page contract
**PASS captured=54**. New source tag `eca069d1`; rebuild
`build/merged-image/synth-20261212T005026Z` is pending. The loaded `a1bb2caf…`
image is not INT8 acceptance.


## Stage 4 acceptance — fixed image on the card

The first hardware image (`a1bb2caf…`) exposed the halfword-alignment defect
above. The fixed image (`60c87e5f…`, tag `eca069d1`) was built, finalized PASS
(WNS +1.006 ns, 257,204 LUTs, 0 routing/DRC errors) and volatile-loaded
(`USR_ACCESS=eca069d1`). Results:

- Six-op FP16 suite **PASS**, 41 checks.
- Corpus **PASS**, 63 checks, **28/28 comparisons**.
- `simple_conv_int8_5x5_c8_h8_w8_oc32`: **512/512 byte-exact**, tail canary untouched.
- `simple_conv_int8_depthwise_3x3_c64_h8_w8_oc64_g64`: **2304/2304 byte-exact**, tail canary untouched.
- No flash, no fabric reset; bridge clean exit; no `hw_server`/lease left.

The two INT8 cases are removed from the hardware skip list. The remaining 26
skips are the 5 BLOCKED conv geometries, the engine-refused conv case and the
20 pooling manifest cases outside the fixed page-0 descriptor; none is an INT8
case.
