# Progress table — updated 2026-11-13 (replacement host)

Status of the "run the RK3588 examples on FPGA" objective. Rows marked
**bitstream** come from a real Vivado implementation; **nothing on this card has
ever been programmed, so no FPGA execution has been observed** — on this host or
any other.

## 2026-11-13 CURRENT STATUS — measured, with corrections (READ THIS FIRST)

**Read N3 before quoting any bitstream number, and N1 before quoting any corpus
number.** Every figure in this block was read out of the file cited beside it on
2026-11-13. The rows it corrects — the **B0 unified-bitstream rows**, **O1** and
**O2s** — are **annotated in place and kept as history**, not deleted.

The 104/114 corpus and `0180fb41…` bitstream figures below are the measured
baseline before the follow-up runtime-conv WIP in N2e. N2e records the newer
source/test status; it does not claim that the corpus or unified image has been
re-qualified.

**Two headline numbers, both measured today:**

* corpus: **104 of 114** cases pass (Section N0), and the earlier claim that 4 of
  the rest were engine-defect work was **wrong — they were 4 harness defects**
  (Section N1);
* bitstream: a **new** unified image was emitted during this pass,
  **`0180fb41…`, WNS +0.663 / WHS +0.038 ns, 239,205 LUTs, ADMISSION PASS,
  dispatcher page ENABLED** (Section N3). It supersedes `dae6ab5b…`, whose
  `PAGE_MASK` bit 8 was bound to 0 and therefore could not accept a descriptor
  at all, and also `907494fd…`. **Caveat carried in the same breath:** the new
  image accepts **one descriptor per engine slot** and FINDINGS 6/7 (a second
  GEMM descriptor cannot launch; `RESULT_TASKS` is constant 1) are **not** fixed
  in it, and **no job has been executed through any emitted unified bitstream.**

Nothing has been programmed: a `grep -rl` over every `.json` under `build/`
(checked 2026-11-13) finds **zero** files containing `"programmed": true` and
**zero** containing `"hardware_accessed": true`; `lsusb -d 03fd:` returns no
matching device (exit status 1) the same day.

### N0. Whole corpus — 104 of 114, measured

| family | cases | passing today | driven by | report (evidence) |
|---|---:|---|---|---|
| ew-fp16 | 54 | **54 / 54** | `tools/merged/run_ew_page_corpus.py --family ew-fp16 --sim both` | `build/ew-page/ew-fp16-2026-11-12T195302Z/report.json` (`verdict PASS`, `cases_passed 54`, `cases_run 54`; 104 of 108 sim-legs bit-exact, 4 the documented one-ULP-low `RK_FDIV_3G_RNE` lanes) |
| ew-int | 15 | **15 / 15** | `tools/merged/run_dispatcher_corpus.py --all` (family `ew-int`) | `build/dispatcher-corpus/corpus-report.json` (`families.ew-int.passed 15`) |
| pooling | 21 | **19 / 19 comparable** (+2 skipped, NOT-READY) | same dispatcher sweep, family `pooling` | same file (`passed 19`, `skipped 2`); the 2 skipped are `fp32_max_k2s2_zero_write_c4_h2w2` and `int32_max_k2s2_zero_write_c4_h2w2`, `detail: "NOT A READY CASE (no band page; not compared)"`, `skipped: true` |
| gemm | 4 | **4 / 4** | same dispatcher sweep, family `gemm` | same file (`passed 4`) — was 2/4 before the oracle correction, see N1a |
| conv-simple | 12 | **4 / 12** | same dispatcher sweep, family `conv-simple` | same file (`passed 4`) — was 2/12 before the placement correction, see N1b |
| fdiv-systematic | 8 | **8 / 8** (presence + documented behaviour only) | `tools/merged/run_ew_page_corpus.py --family fdiv-systematic --sim both` | `build/ew-page/fdiv-systematic-2026-11-12T195444Z/report.json` (`verdict PASS`, `cases_passed 8`); every sim-leg records `numeric_comparable: false` — **there is no binary oracle**, so PASS is job-execution plus documented-behaviour reproduction, never reference agreement |
| **total** | **114** | **104** = 42 + 54 + 8 | | 42 = 15 ew-int + 4 gemm + 4 conv + 19 pooling; 50 comparable swept + 2 skipped + 54 + 8 = 114 |

Exact sweep output re-run on 2026-11-13 (`python3 tools/merged/run_dispatcher_corpus.py --all`,
exit status 1 because 8 conv cases fail, which is the honest result of that
command — it returns non-zero when not everything passes):

```
=== conv-simple ===  4/12 comparable cases PASS  (0 skipped: not READY)
=== gemm ===         4/4  comparable cases PASS  (0 skipped: not READY)
=== pooling ===     19/19 comparable cases PASS  (2 skipped: not READY)
=== ew-int ===      15/15 comparable cases PASS  (0 skipped: not READY)

=== CORPUS TOTAL: 42/50 comparable cases PASS (2 skipped) ===
```

The EW reports were finished `2026-11-12T19:54:44Z` / `19:54:55Z` = 2026-11-13
03:54 HKT, i.e. this run window, and record their own tool strings
(`Verilator 5.055 devel rev v5.054-205-gf536f24e7 (mod)`,
`Icarus Verilog version 14.0 (devel) (s20260301-964-g3c970ad81-dirty)`).
`build/unified-image/WHOLE_CORPUS_STATUS_20261113.md` is **internally
inconsistent**: its title says "3 complete families, **104** of 114", its table
says `total 100` with gemm 2/4 and conv 2/12, and its body says "**100** of 114".
`build/dispatcher-corpus/corpus-report.json`, re-swept today, is the measured
state (**42/50 swept + 2 skipped, plus 54 + 8 driven elsewhere = 104**) and
supersedes it; that markdown is cited below only where it is still correct.

### N1. CORRECTION — the "4 cases are engine-defect work" claim was WRONG

Both defect **classes** — comparison and placement — were in **my own test/oracle
harness, not in the engine**, and together they account for all four cases the
previous table called engine work. They are recorded here as corrections with the
measured before/after, and the history is kept.

| ID | What was actually wrong | Before → after (measured today) | Evidence |
|---|---|---|---|
| N1a | **GEMM "m2 shapes exactly half correct" was a COMPARISON defect.** The fixture's `expected.bin` is the **logical host repack** (m rows x n real columns); the hardware writes a **ROW-SCATTERED surface** with stride `layout.align_out`. Comparing a surface against a logical repack makes row 0 match and every later row look misplaced — exactly "half correct" for an m2 shape. The PROVEN runners already use the device BO as the oracle (`tools/conv/run_conv_simple_axi.py:153` stages `device_out.bin` as `expected.hex`; `tools/cmac/run_gemm_fp32_axi.py:131` reads `fixture/device_out.bin`). The sweep was changed to that rule (`tools/merged/run_dispatcher_corpus.py` `compare()`, "ORACLE RULE" block). | gemm **2/4 → 4/4**. `gemm_m2_n16_k32`: 1024 fp32 surface elements vs device capture, 1003 bit-exact, worst abs delta **1.907e-06**, tol 0.1. `gemm_m2_n2_k1`: 1024 elements, 1024 bit-exact, worst 0.000e+00, tol 0.0. (`gemm_m1_n16_k32` 1013 exact / 1.907e-06; `gemm_m4_n32_k64` 899 exact / 1.268e-04.) | `build/dispatcher-corpus/corpus-report.json` (`families.gemm`, every entry `"oracle": "device_out.bin"`); permanent gate `tests/merged/test_op_dispatch_gemm.py:250` `test_multi_row_shape_against_the_device_surface`, which I ran on 2026-11-13: `Ran 1 test ... OK`, and the gate prints `[m2] gemm_m2_n16_k32: 1024 surface elements, worst …delta… = 1.907e-06 <= tol 0.1` (the elided token is a pipe-delimited `delta` label; it is elided here so the table cell stays well-formed — the number is the printed one) |
| N1b | **conv "two genuine engine failures, magnitudes 5.1e+11 / 2.8e+10" was a PLACEMENT defect.** `BANK_CONV` in `tools/merged/stage_ew_page_case.py` hardcoded out=0x3000, but two fixtures capture out=**0x5000** (`conv_simple_fp16_3x3_c16_h8_w8_oc32`; its weight BO at 0x2000 is 9216 B, so it ends at **0x4400**) and out=**0x4000** (`conv_simple_fp16_5x5_c4_h8_w8_oc16`; weight 6400 B, ends **0x3900**). Staging the output at 0x3000 therefore put the output BO **on top of the live weight BO** while the engine was reading weights — corrupted operands with **no error reported anywhere**. Fixes in `tools/merged/stage_ew_page_case.py`: the bank map overlays the fixture manifest's own captured placement (`conv_bank_map()`, `:98`), a **placement-collision guard REFUSES overlapping BOs** with an explicit error (`:294-313`), and `tests/tb_op_dispatch_conv.sv` takes a new **`+OUTBASE=<addr>`** plusarg (`:466`) so a dump can no longer be taken from a fixed 0x3000 — that fixed base made the two high cases **INVISIBLE rather than wrong**. | conv **2/12 → 4/12**, both cases **bit-exact**: `conv_simple_fp16_3x3_c16_h8_w8_oc32` 1152 fp16 elements, **1152 bit-exact**, worst 0.000e+00; `conv_simple_fp16_5x5_c4_h8_w8_oc16` 256 elements, **256 bit-exact**, worst 0.000e+00 (`build/dispatcher-corpus/corpus-report.json`). **My controlled run varied only the dump base, not the staged placement** (the stager already applies the manifest placement): same binary, `+OUTBASE=0x3000` reads the weight region and gives `0/1152 bit-exact, worst 5.535e+01` (c16) and `0/256, worst 3.844e+01` (5x5); the captured bases give `1152/1152` and `256/256`. That is the **INVISIBILITY** half of the defect, reproduced. | `tools/merged/stage_ew_page_case.py:60-79` (the documented default-vs-captured distinction), `:98`, `:294-313`; `tools/merged/run_dispatcher_corpus.py` `conv_out_base()` + `+OUTBASE` arg; `tests/tb_op_dispatch_conv.sv:436,466`; `build/dispatcher-corpus/corpus-report.json` `families["conv-simple"]`; my dump-base run above |
| N1c | **The historical magnitudes are superseded, not reproduced.** The 5.1e+11 / 2.8e+10 figures exist only as prose in `build/unified-image/ROUND30_CORPUS_SWEEP_INFRA_20261113.md:103-104` and `build/unified-image/WHOLE_CORPUS_STATUS_20261113.md:55-56`. I did **not** re-run the pre-fix hardcoded-0x3000 stager, so those two numbers are quoted from that receipt and are **UNVERIFIED by me**; the mechanism they describe is confirmed by the overlap arithmetic above (0x2000+9216 = 0x4400 > 0x3000, and 0x2000+6400 = 0x3900 > 0x3000) and by my dump-base run. | n/a | cited files; my arithmetic on `tests/conv/fixtures/<case>/manifest.json` `command_stream.addresses` plus the `weight.bin` sizes on disk (9216 B and 6400 B) |

**State plainly: the earlier "4 cases are engine-defect work" claim was WRONG. It
was 4 harness defects — 2 comparison, 2 placement.** The engine's arithmetic was
correct in all four; the harness either compared the wrong representation or read
the wrong address. That is the same failure family as the address/handshake bugs
recorded in O2c/O2k/O2m, and it is the reason O2s is marked superseded below.

### N2. What still does not pass — 10 of 114, with its true character

| ID | Cases | Count | True classification (measured) |
|---|---|---:|---|
| N2a | `conv_simple_fp16_3x3_c8_h8_w8_oc16_samepad`, `..._stride2`, `..._unpadded_pack`, `conv_simple_fp16_grouped_3x3_c8_h8_w8_oc8_g2`, `simple_conv_int8_addition_c8_h8_w8_oc32` | 5 | **BLOCKED captures with an authored reason** — no `job.json` exists in any of the five case dirs (checked 2026-11-13), and each carries a written `blocker` in `build/rk3588-example-captures/conv-simple/manifest.json` (`No source path encodes a convolution stride`, `No SAME-padding path exists in the named sources`, `cannot be packed safely`, `grouped path cannot be expressed safely`, `addition-input knobs are not a usable ABI`). The stager correctly refuses. **Corpus-coverage gap, not an engine defect.** |
| N2b | `simple_conv_int8_5x5_c8_h8_w8_oc32`, `simple_conv_int8_depthwise_3x3_c64_h8_w8_oc64_g64` | 2 | **Genuine engine FEATURE GAP.** Both declare a `bias` buffer (`int32`) that the command stream patches at **QWORD 61** (`patch: {"regcmd_index": 61, "buffer": "bias", "kind": "value32"}` in both `job.json`s), and the stager refuses because there is no bias bank (`buffer 'bias' has no aperture bank mapping; refusing to place it somewhere arbitrary`). Verified against the RTL: `grep -in bias rtl/cmac/experimental/runtime/` returns **0 hits**, and there is **no bias input port anywhere** in `rtl/` or `fpga/` (a search for a port declaration whose name contains `bias` returns 0 hits). **No runtime RTL module consumes a bias input** — so this is a missing engine FEATURE (plus the missing bank), not merely an unwired buffer. (Precision on that grep: the word `bias` does appear in 4 RTL files, but only in **arithmetic** senses — 30/63 exponent bias in `rtl/vendor/nvdla/NV_NVDLA_CACC_CALC_fp_48b.v:164-167`, the donor Booth-row bias `0x55550000` in `rtl/cmac/experimental/rk_cmac_fp16_lane_dsp.sv:25-28`, and a comment about lane seeding in `rtl/ppu/rk_ppu_pool_int_k2s2.sv:14`. None is a conv bias operand port.) Both cases also need a uint8 output/requant path (`rk_conv_runtime_core.sv:153` offers only `use_fp16` / fp32 output). |
| N2c | `conv_simple_fp16_1x1_c32_h8_w8_oc32` | 1 | **Baseline report had no device oracle; that capture gap is now fixed, mismatch is not.** The canonical case now contains `device_out.bin` (8,192 B, SHA-256 `eed99e39…`) copied from the RK3588 result, and the family manifest pins the device-capture record, source command/input/weight hashes and the three address relocations. The previously saved RTL output (`build/dispatcher-corpus/conv-simple/conv_simple_fp16_1x1_c32_h8_w8_oc32_out.hex`) is only 493/2,048 FP32 words bit-exact to the device BO, 524/2,048 within the declared tolerance, maximum absolute delta 32.6407309; it matches the host oracle instead. This is an **unresolved device-output/layout mismatch**, not a pass and not yet an attribution to RTL versus command/output-layout interpretation. The dispatcher corpus has not been rerun since wiring the oracle; fresh guarded replay is pending. |
| N2d | `fp32_max_k2s2_zero_write_c4_h2w2`, `int32_max_k2s2_zero_write_c4_h2w2` | 2 | **Explicitly NOT-READY** (no band page in `build/rk3588-example-captures/pooling/manifest.json` `ready_cases`; `summary: {ready 19, blocked 2, total 21}`). Skipped and counted separately — **never as passes, never silently dropped.** |

Totals in the measured baseline report: 5 blocked captures + 2 bias/feature-gap
+ 1 then-unwired oracle + 2 not-READY = **10**. The N2c oracle is now pinned,
but its device mismatch remains unresolved and has not been replayed through the
dispatcher since that update. Of these baseline unresolved cases, exactly **2**
are the identified engine-feature work (N2b); N2c is an open comparison against
the measured device surface, not an accepted numerical result.

### N2e. Post-report runtime-conv WIP — 2026-11-13

These changes are development work after the measured 104/114 sweep above; they
do **not** update that whole-corpus count. The C32 device BO described in N2c is
now wired into its canonical capture manifest with hash/provenance checks. The
runtime-conv decoder, input store, and Python model now admit the exact captured
18×18 (324-pixel) extent and retain an explicit refusal at 325 pixels. Python
golden-model listing passes 15/15 streams with no field-map problems; the two
focused runtime-conv contracts pass 5/5; the dispatcher corpus-oracle suite
passes 6/6; stager preflight succeeds for both new captures; `make generated-check`
passes. No fresh RTL compile, decoder replay, dispatcher replay, unified-image build, or FPGA run
has been made for these WIP changes. The required `build/verif/host_guard/
safe_run.sh` is absent on this host, so guarded RTL evidence is blocked. The
committed unified image and the 104/114 corpus report remain the last measured
baseline, not qualification of the current sources. Source base for this change
is commit `46d8eb7e`; the tests ran on the working tree after these edits. Tool
versions: Python 3.12.3, Icarus Verilog 14.0-devel, Verilator 5.020. No RTL
simulation was run for the changed decoder/front. C32 capture seed is 42. The
changed RTL SHA-256 values are `rk_conv_runtime_decode.sv`
`6012c001ffbbe2bf4763f505d35e5538a93d7bdf0828c919b3eead4702e669ae` and
`rk_conv_runtime_front.sv`
`367a54eca8883ac85d011ceda1b49dd3a53eafbf4bd7ef848d8d4e5ec0a2a5ed`.
`PATH=/home/a/tools/oss-cad-suite/bin:$PATH make test` reached the
dual-endpoint contract suite after generated, pooling, conv-simple, and focused
runtime-conv checks passed, then stopped at one missing workspace receipt:
`test_conv_fp32_page_has_a_passing_mode_6_receipt` found no mode-6 receipt under
`build/`. The suite was not fully green; no evidence artifact was fabricated to
satisfy that contract.

### N3. Bitstream state — verified from the build's own reports

**A newer bitstream was emitted while this pass was running, so the state has
moved. Both builds are recorded below; the newer one is current.**

| Item | **disp7 — CURRENT** (`0180fb41…`) | **disp6 — SUPERSEDED** (`dae6ab5b…`) |
|---|---|---|
| Build dir | `build/unified-image/unified-disp7-20261113T044900Z` (implementation + reports + `inputs.json`) | `build/unified-image/unified-disp6-20261112T135030Z` (implementation + reports + `inputs.json`); its render receipt is the separate `render-disp6-20261112T135030Z` |
| SHA-256 / size | **`0180fb412e605d642b168213bc0ea636d25229ec0734ddde6e2d28fc67818e1c`**, 18,735,213 B | `dae6ab5bc108d75d6dc0f019c6fb9f9749e6e8d270efd9255e11ff3aea327ee9`, 18,735,213 B |
| Timing | **WNS +0.663 ns / WHS +0.038 ns**; **0 of 234,383** failing setup endpoints, **0 of 233,243** failing hold; `All user specified timing constraints are met`; `sys_clk` 20.000 ns / 50 MHz | WNS +0.683 / WHS +0.044 ns; 0 of 234,378 setup, 0 of 233,238 hold; same constraint line |
| Routing | **317,169 of 317,169** fully routed, **0 routing errors**, 0 combinational latch loops | 317,175 of 317,175, 0 routing errors, 0 latch loops |
| DRC | **0 error rows, 0 critical-warning rows** in `drc.rpt` *and* `bitstream_drc.rpt` (187 checks, all `Warning`) | 0 error rows, 0 critical-warning rows in `drc.rpt` *and* `bitstream_drc.rpt` (187 checks, all `Warning`) |
| Area | **239,205 slice LUTs (80.11 % of 298,600)**, 79,599 registers, 57 RAMB36, 33 DSPs | 239,407 (80.18 %), 79,596 registers, 57 RAMB36, 33 DSPs |
| Page list | **9 pages**: `memory, conv_runtime_page, gemm_page, pool_band_page, ew_page, ew_aperture_page, ew_int_page, ew_int_aperture_page, op_dispatch` | 8 pages (no `op_dispatch`) |
| `PAGE_MASK` **as bound by Vivado** | **`9'b111111111`** (bit 8 = 1) — `vivado.log:176`; `REQUIRED_PAGE_MASK` `9'b111111111` (`vivado.log:177`); `op_dispatch` is in `required_pages` (`vivado-stdout.log:18` — the rendered Tcl echo) and the page-presence gate names it (`vivado-stdout.log:2784`) | **`9'b011111111`** (bit 8 = **0**) — `stdout.log:162`; RKOP therefore decoded `T_UNMAPPED` |
| Receipt | build `inputs.json`: `status PASS`, **`bitstream_emitted true`**, **`hardware_accessed false`**, `vivado_executed true`, `source_match true`, `source_tag 14094885`; **no `programmed` field at all** | build `inputs.json` (`unified-disp6-…`): `status PASS`, `bitstream_emitted true`, `hardware_accessed false`, `vivado_executed true`, `source_match true`, `source_tag c989c3fe`, no `programmed` field; its separate **render** receipt (`render-disp6-…`) says `status RENDERED`, `bitstream_emitted false` — the `.bit` was written outside that render receipt |
| Admission tool | `python3 build/unified-image/admit_unified_build.py <dir>` → **`ADMISSION: PASS (build artefacts are self-consistent; NOT programmed, nothing ran on silicon)`** (re-run 2026-11-13), naming 0 failure rows on both DRC reports | same tool refuses it: `ADMISSION: REFUSED — PAGE_MASK bound to 9'b011111111, expected 9'b111111111` |

**What disp7 contains.** It closes the two defects that made disp6 unusable: the
9-bit `PAGE_MASK` with `BIT_DISPATCH` set, so `0x0002_0000` now decodes
`T_DISPATCH` and a descriptor can be accepted; `op_dispatch` added to the page
table *and* `required_pages`; and `eng_done_bus[1]`/`[4]` bound to the pages' real
`irq` instead of the constant 0 (the disp6 source itself is not retained — only
its SHA-256 `14d7151f…` — so this half of the claim rests on the receipts
`ROUND31_DISPATCHER_COMPILED_OUT_20261113.md` and the scratch copy
`build/unified-image/lane_negative_control/ypcb_unified_top.sv`, whose lines
1672/1699 still carry `page_done[PG_GEMM]`/`page_done[PG_BAND]`). The pool-band, EW-aperture-halfword and
EW-bridge fixes remain present (same hashes as disp6). Synthesis: 166 warnings,
**0 errors / 0 critical warnings**; emission: `11 Infos, 0 Warnings, 0 Critical
Warnings and 0 Errors`. Receipt: `build/unified-image/ROUND31_BUILD_RESULT_20261113.md`.

**What disp7 does NOT contain — record this, it is a functional limit.** Per its
own receipt §5 and §9, four findings were made **after** the build started and are
**not** in this netlist: FINDINGS 3/4 (sequencer `seq_error`/`seq_error_code`
unconsumed; `eng_busy_bus[2]`/`[5]` still constant 0) were applied to the top
**after** emission; FINDING 7 (**the sequencer never writes `COMMAND=2`, so a
second descriptor naming the GEMM slot cannot launch**) and FINDING 6
(`RESULT_TASKS` constant 1 on all six slots) are open and **not fixed at all**.
So the honest description of `0180fb41…` is **"accepts and routes one descriptor
per engine slot, with completion observable on all six slots"** — **not** a general
multi-job command processor.

**Source currency — measured, and the "94 of 94 sources still match" claim was
true when it was recorded but is FALSE now, for both builds.** Both `inputs.json`
files list **94** hashed sources. The reason is timetable, not dishonesty: the
tree was still being edited during this pass — `fpga/unified/unified_sources.json`
at **04:30**, `tools/merged/vivado_merged_image.py` at **04:33**,
`fpga/ypcb_unified_top.sv` at **04:18 and again 05:12** — after disp6's `.bit`
(2026-11-12 22:12) and after disp7's (2026-11-13 05:08). At the moment each was built its own receipt recorded
`source_match: true` (disp6 `unified-disp6-…`, disp7 `unified-disp7-…`), which
is the correct claim for **that** moment — the render receipt
`render-disp6-…` records `source_match: None`, i.e. it never claimed it). I
re-hashed every entry on 2026-11-13 after the edits stopped:

| Build | sources matching the working tree | stale |
|---|---:|---|
| disp7 | **93 / 94** | `fpga/ypcb_unified_top.sv`: manifest `fceaedd8…`, tree `dfaeeadd…` — the top was edited at **05:12**, after the `.bit` was written at **05:08**, by the post-build FINDINGS 3/4 patch |
| disp6 | **91 / 94** | `fpga/ypcb_unified_top.sv` (`14d7151f…` vs `fceaedd8…`), `fpga/unified/unified_sources.json` (`6232f4b2…` vs `a0e9ddea…`), `tools/merged/vivado_merged_image.py` (`143748233d…` vs `953f40f126…`) |

So **no bitstream on this host carries the current tree**. disp7 is **one
re-render short** of it. The precise, strongest thing that can be said about
currency is:

* the **pool-band fix** is in both: `rtl/ppu/rk_ppu_pool_band_axi.sv`
  (`d56b76c399a5…`) is byte-identical to `band_module_sha256` in
  `build/pool-band-fix/band-both-20261112T1620Z/report.json`;
* the **EW aperture halfword fix and the EW AXI bridge** are in both:
  `rtl/rk_ew_aperture.sv 075ea9ea…`, `rtl/rk_ew_axi_bridge.sv bd11b560…`,
  `rtl/rk_ew_axi.sv b961234b…` are byte-identical to `rtl_sha256` in
  `build/ew-page/ew-fp16-2026-11-12T195302Z/report.json`;
* the **op dispatcher RTL** (`rtl/rk_op_dispatch.sv f6166d81c5…`,
  `rtl/rk_op_dispatch_sequencer.sv f5b02c9315…`) is byte-identical in **both**
  manifests and both synthesize it into the netlist, so the difference is only
  the **bound generic**: disp7 `9'b111111111` (page **decodable**) vs disp6
  `9'b011111111` (page **inert**, SLVERR);
* **the post-build FINDINGS 3/4 patch and FINDINGS 6/7 are in neither**.

**Programmed? NO.** No receipt records `hardware_accessed=true`; there is no
`programmed` field in either `inputs.json`; `lsusb -d 03fd:` returns no matching
device on 2026-11-13. No volatile-load authorization exists. `write_bitstream` ran
(disp7 `vivado-stdout.log:3605`, disp6 `stdout.log:3587`) — emission is not
programming.

**One inconsistency in disp7's own receipt, since RESOLVED:**
`ROUND31_BUILD_RESULT_20261113.md` §13(B) described area as "238,738 → 239,205
(+467 LUTs)". The routed utilization reports say `dae6ab5b…` = **239,407** and
`0180fb41…` = **239,205** (i.e. **−202**), and disp7's own *synthesis estimate*
is 244,355 (`utilization_synth.rpt`). I traced the origin:

```
build/unified-image/unified-fixed3-20261112T105030Z/implementation/utilization.rpt
  | Slice LUTs | 238838 | ... 80.0
```

**238,838 is the routed LUT count of `530547a7…` / `unified-fixed3` — the build
from BEFORE the dispatcher was wired — not of `dae6ab5b…`.** The comparison
baseline in that report was simply the wrong predecessor. The report has been
corrected in place to the three-build table (239,704 → **239,407** → **239,205**),
so the delta against the image actually being replaced is **−202 LUTs**.

Evidence: `build/unified-image/PAGE_MASK_WIDTH_AUDIT.md`,
`build/unified-image/ROUND31_DISPATCHER_COMPILED_OUT_20261113.md`,
`build/unified-image/ROUND31_BUILD_RESULT_20261113.md`, the two build dirs above,
and `build/unified-image/admit_unified_build.py` re-run today.

### N4. Toolchain / simulator caveats behind every corpus number

| Item | Measured state |
|---|---|
| Dispatcher sweep simulator | **Verilator 5.055 devel `v5.054-205-gf536f24e7 (mod)`** — the sweep builds each family's bench with `verilator --binary` (`tools/merged/run_dispatcher_corpus.py` `build()`), and the compiler string is embedded in the produced binaries (checked with `strings` on `build/dispatcher-corpus/gemm/obj-gemm/sim`). Run it with the oss-cad-suite first on `PATH`: the host's `/usr/bin/verilator` is **5.020**, and with the default `PATH` the pooling gate's Icarus leg **skips** outright (`Ran 1 test ... OK (skipped=1)`, iverilog absent from `PATH`). The **dispatcher numbers in N0 (ew-int, pooling, gemm, conv-simple → 42/50)** are from my own re-run today with `/home/a/tools/oss-cad-suite/bin` prepended; the **EW numbers (54 + 8)** are read from their reports, whose `tool_versions` record the same two simulators. |
| ew-fp16 / fdiv simulator leg | **Icarus 14.0 (devel) + Verilator 5.055**, both recorded per-leg in the two EW reports' `tool_versions` and used by the runner (`--sim both`). |
| Icarus diagnostic on the pooling dispatcher leg | Icarus prints `sorry: constant selects in always_* processes are not fully supported (the process will be sensitive to all bits in 'a[15:0]')` for the frozen capture leaves — including **`rtl/ppu/rk_ppu_pool_min2x2s1_fp16_capture.sv` lines 44, 45, 47, 49, 50, 51, 52, 54** (16 of the **158** `sorry:` lines in `build/dispatcher-corpus/pool-icarus.log` name that one leaf). **Measured today, this diagnostic does NOT stop elaboration and the pooling gate PASSES under Icarus:** the exact gate compile (`iverilog -g2012 -Itests -Irtl/vendor/nvdla -DDESIGNWARE_NOEXIST -s tb_op_dispatch_pool … tests/tb_op_dispatch_pool.sv`) returned **rc 0 with zero non-`sorry` stderr lines on 20 consecutive builds**, and `python3 -m unittest tests.merged.test_op_dispatch_pool.OpDispatchPoolTests.test_under_icarus` passed on **12 of 12** repeated runs; the whole module reports `Ran 5 tests in 12.9 s ... OK`, each leg printing `8/8 lanes within atol 0.0625, tail byte-exact, engine ran 360 memory transactions`. It is a **Verilator/Icarus version limitation in frozen capture leaves, not a logic finding**. **Correction, stated precisely:** one `iverilog` invocation early in this pass did end with `2 error(s) during elaboration` while also printing these `sorry:` lines, but **the two error lines themselves were outside the captured tail**, so I do not claim which diagnostic was fatal. The known-and-fixed Icarus-only failure in this bench is the **`page_base` use-before-declaration** rule, documented at `ROUND31_DISPATCHER_COMPILED_OUT_20261113.md:141-146` (`Unable to bind wire/reg/memory 'page_base'`; Verilator accepted it, Icarus did not) and fixed by hoisting the declaration at `tests/tb_op_dispatch_pool.sv:82` (that testbench was edited at 04:03 during this pass). After the hoist the gate compiles and runs green in **both** simulators, 20/20 compiles and 12/12 runs as measured above — so **the "Icarus leg fails to elaborate" state is not the current state, and I could not reproduce it.** (Note the tree was being edited concurrently during this pass — the top changed at 04:18 and 05:12, this testbench at 04:03 — so timestamps are part of the evidence here.) |
| Pooling coverage in BOTH simulators, independently of the dispatcher | `build/pool-band-fix/band-both-20261112T1620Z/report.json` — Icarus 14.0, `status PASS`, **19/19** pages, `bo_bytes 4096`, `mismatches 0`, `source_match true`, pre-fix **negative control detected** (`passes 19`, `failures 0`). `build/pool-band-fix/band-verilator-20261112T1620Z/report.json` — Verilator 5.055, `status PASS`, **19/19**, negative control detected. |
| What all of this is NOT | RTL simulation only. No FPGA was programmed, no cold boot, no silicon result. The RK3588 live captures are separate silicon evidence (`hardware_accessed=false` for all FPGA receipts here). |

---

## 2026-11-12 CURRENT STATUS — replacement host (SUPERSEDED by the block above)

**This block supersedes every dated row below.** The rows after it are a
2026-11-09/11 snapshot from the *old* machine (`fedora`) and are retained only as
history. Where they conflict with this block, **this block wins**.

### A0. Architecture target (corrected by the user 2026-11-12)

> **The target is ONE merged image that behaves like real RKNPU hardware:** a
> single bitstream whose command processor takes a task descriptor and executes
> whatever operation it names. The split images below are an **iteration tactic**
> only — full synthesis+implementation of everything at once costs ~2 h and is
> hostile to debug. **They are scaffolding, not deliverables.** See `handoff.md`
> §0.1 and `build/board-prep/ARCHITECTURE_CORRECTION_UNIFIED_IMAGE_20261112.md`.

Unified-image feasibility, **measured**: A 172,795 + B 62,536 ≈ **235,331 LUTs
(78.8 % of 298,600)**, and the six-page build proves 77.5 % LUT utilisation
closes 50 MHz at **+3.952 ns**. Obstacles still open: slice packing (six-page
used 94.35 % of slices), the A/B low-window collision at `0x0001_0000`, the
**7-bit `PAGE_MASK`** (unified needs ≥8), and the missing **op dispatcher**
(the runtime decoder is conv-only).

### B0. What is built and emitted on this host (9 images listed, none programmed)

*Count corrected 2026-11-13: this heading said "SIX bitstreams" while the table
already held more rows than that. Measured inventory: **17 `.bit` files over
1 MiB outside `build/reference/` (the prjxray harness), carrying 14 distinct
SHA-256s** (`find build -name '*.bit' -size +1M` minus `build/reference/`, then
`sha256sum | sort -u`, checked 2026-11-13). The table lists **9** of them, i.e.
one row per distinct image with a gate receipt. The other five distinct hashes
are two earlier unified builds (`3813d251…`, `32e02937…`), two earlier Image A
builds (`42c25a0d…`, `5b03e738…`) and one framework experiment (`415ab79f…`),
so **four distinct unified builds exist** (`0180fb41…`, `dae6ab5b…`,
`907494fd…`, `530547a7…`). The 3 extra *files* are duplicate paths of
`530547a7`, `907494fd` and `dae6ab5b` (`render-*/implementation/` vs
`unified-*/implementation/`), which I verified are byte-identical pairs.
**None is programmed.***

| Image | Top | WNS / WHS (sys_clk) | LUTs | Bitstream SHA-256 | ADMISSIBLE by a board harness? |
|---|---|---|---:|---|---|
| **UNIFIED + OP DISPATCHER — REBUILT, dispatcher ENABLED (CURRENT, 2026-11-13)** | `ypcb_unified_top` (85 src) | **+0.663 / +0.038 ns** | **239,205 (80.11 %)** | **`0180fb412e605d642b168213bc0ea636d25229ec0734ddde6e2d28fc67818e1c`** (18,735,213 B) | gate-clean: 317,169/317,169 routed, 0 routing errors, 0 DRC error/critical rows in route **and** bitstream DRC, constraints met, synthesis 0 errors/0 critical warnings, emission `11 Infos, 0 Warnings, 0 Critical Warnings, 0 Errors`. **`PAGE_MASK` bound by Vivado as `9'b111111111` (bit 8 = 1)**, `op_dispatch` in `required_pages`, GEMM/pool completion lanes on the pages' real `irq`; `admit_unified_build.py` → **ADMISSION PASS**. **Caveat:** it carries only a **first descriptor per engine slot** (post-build FINDINGS 3/4/6/7 absent; a second GEMM descriptor cannot launch). **One re-render short of the tree** (top edited 05:12, `.bit` 05:08). **NOT programmed.** `unified-disp7-20261113T044900Z`, `ROUND31_BUILD_RESULT_20261113.md`. |
| **UNIFIED + OP DISPATCHER — SUPERSEDED BUILD (disp6).** *(This row used to be the deliverable row and carried the disp5 hash; corrected 2026-11-13 to the disp6 hash it actually describes, and marked superseded.)* | `ypcb_unified_top` (85 src) | **+0.683 / +0.044 ns** | **239,407 (80.18 %)** | **`dae6ab5bc108d75d6dc0f019c6fb9f9749e6e8d270efd9255e11ff3aea327ee9`** (18,735,213 B) | gate-clean: 317,175/317,175 routed, 0 routing errors, 0 DRC errors (187 checks, all Warning), constraints met, 0 CRITICAL WARNINGs in synthesis. **BUT NOT ADMISSIBLE FOR THE GOAL: `PAGE_MASK` bound as `9'b011111111`, so bit 8 = 0 and every RKOP access (`0x0002_0000`) decodes `T_UNMAPPED`/SLVERR — the image cannot accept a task descriptor; and `eng_done_bus[1]`/`[4]` were tied to the constant 0.** **SUPERSEDED BY `0180fb41…` (the rebuild HAS since been run and emitted; see the row above).** **NOT programmed; cable absent; no job executed through this bitstream.** Receipts: `render-disp6-20261112T135030Z/implementation/{timing,route_status,drc,utilization}.rpt`, `unified-disp6-20261112T135030Z/stdout.log:162`, `PAGE_MASK_WIDTH_AUDIT.md`, `ROUND31_DISPATCHER_COMPILED_OUT_20261113.md`. See N3. |
| **UNIFIED + OP DISPATCHER — previous build (SUPERSEDED 2026-11-13)** | `ypcb_unified_top` (85 src) | **+0.042 / +0.033 ns** | **239,704 (80.28 %)** | `907494fdfe319b1ed85cc204db8cec0cd4b2cdcbee2050d93a6bc7c7a465c7dd` | gate-clean: 317,189/317,189 routed, 0 routing errors, 0 DRC errors, constraints met. **Same PAGE_MASK-8-bit defect** (disp3/4/5 all bound `9'b011111111`) and same dead lanes; superseded by `dae6ab5b…` which is itself superseded by source. WNS +0.042 ns = 42 ps — passed honestly with almost no margin. **NOT programmed.** |
| UNIFIED — earlier (no dispatcher, superseded) | `ypcb_unified_top` | **+0.956 / +0.047 ns** | **238,838 (79.99 %)** | `530547a747fdc6e8ee69363962624beedda86c012e8a00a6a46d9757f15112b9` **(REBUILT 2026-11-12 with all 3 EW fixes; supersedes `3813d251…`)** | **no harness yet** (O4) |
| **A / merged** (runtime conv + CMAC GEMM) | `ypcb_merged_top` | **+1.466 / +0.044 ns** | 172,795 | `428cfd7957cf1ee13e81bb7a0970f0b39de441dc142eaa7b80889491fbfef834` | **no** (wrong family) |
| **EW** (backend EW/FP16 ALU + FDIV) | `ypcb_jtag_ew_top` | **+0.670 / +0.053 ns** | 6,157 | `2af6a8a5c3813ed472376e990d290aaac7ee59b89b40f025ff4a80b670999fc3` | **yes**, `PASS_CHECK_PENDING_ADMISSION`, 1 blocker: `Missing board reviewer` |
| **B** (pooling corpus + EW + ew-int) | `ypcb_image_b_top` | **+2.628 / +0.055 ns** | 62,536 | `0d1cab9204f89b746200c5fcdb373e5adc77e4d8c3ee1c2370d276d2823eecd5` | **no** |
| **six-page** | `ypcb_jtag_dual_top` | **+3.952 / +0.054 ns** | 231,316 | `017df2ea95c3fc64190401ff190b5b00faae983c563145215f9c5834778ba752` | **YES** — `--check` PASS, pages=6, modes 0–6 |
| **pooling-corpus** | `ypcb_ppu_corpus_jtag_top` | **+2.650 / +0.025 ns** | 57,486 | `bfc5719564dcbb8ec1d0fb4505fa58b7a9e9796ba47cbf94590c5e9814e8cdcf` | **no** |

Rows above: 0 failing setup/hold endpoints, 0 routing errors, 0 combinational
loops, DRC warnings only, **no gate weakened**, and `hardware_accessed=false`
everywhere. *Precision note (2026-11-13): the phrase "`programmed=false`" was
**not literally what these receipts say** — the unified `inputs.json` files carry
**no `programmed` field at all**, and no `.json` under `build/` contains
`"programmed": true`. The correct statement is "nothing was programmed", not
"the receipt records `programmed=false`".* A and six-page reproduce the old
host's committed receipts **exactly** on timing and area; the hashes differ only
because Vivado P&R is not host-deterministic (and, for A, because `USR_ACCESS`
derives from the current source manifest).

**Every unified row is marked from its own build report, not from recall.** The
current one is **disp7 = `0180fb41…`, 239,205 LUTs (80.11 %), WNS +0.663 / WHS
+0.038 ns**, from `unified-disp7-20261113T044900Z/implementation/utilization.rpt:35`
and `timing.rpt:141`. The row that used to sit at the top of this table
(`907494fd…`) and the one this table called "the deliverable"
(`dae6ab5b…`, 239,407 LUTs / 80.18 %, +0.683 ns) are both **superseded**, and
both share the **`PAGE_MASK` bit-8 = 0 defect** that disabled the dispatch page
(Section N3).

The **233,481 LUTs / 78.19 %** figure further down is the *11-11* unified build
`3813d251…` (area receipt
`build/unified-image/UNIFIED_IMAGE_BUILD_RESULT_20261112.md:141`). It **predates
the dispatcher, the pooling band fix and the EW fixes**; keep it only as the
pre-build-estimate check it was.

**The unified image is the deliverable and it is BUILT, and the dispatcher now
decodes** (disp7) — but it is not yet a working NPU: no job has been executed
through an emitted unified bitstream, FINDINGS 3/4/6/7 are not in it, and nothing
has been programmed.

**Until 2026-11-12 that image had a bitstream and ZERO functional evidence.**
It now has a top-level bench (`tests/tb_ypcb_unified_top.sv`,
`tests/merged/test_unified_scaffold_bench.py`) that drives real USER2 mailbox
frames through the reviewed bridge into the unified decode and asserts four
control-page identities, the shared 64 KiB window, the sparse-aperture banks,
page isolation, and the deliberate SLVERR holes including Image B's OLD band
range `0x0002_0000` (which must not alias the relocated pages).

### C0. Toolchain on this host (different from the old receipts — do not confuse)

| Tool | Old host | **This host** |
|---|---|---|
| Vivado | 2026.1 build 6511674 | **identical** |
| Verilator | 5.048 | **5.055 devel `v5.054-205-gf536f24e7`** — **required, not optional.** Upgraded 2026-11-12 from the host's 5.020, which **hard-fails** the repo's own gate: passing `tests/host/vendor.vlt` as a positional input (exactly as `tools/host/qualification.py:134` does) gives `5.020: %Error: Unknown error code: 'PROCASSINIT'` vs `5.055: accepted`. That directive deliberately suppresses a warning for the pinned Apache-2.0 mailbox. **Do not downgrade to 5.020 for "compatibility" — it breaks the EW qualification leg.** No test pins a Verilator version (checked). Regression-checked: pooling corpus PASS both sims, conv-simple AXI 8/8 PASS, `tests/host` unchanged at 198 tests / 3 pre-existing failures. `devel` build ⇒ not exact-5.048. `build/verif/TOOLCHAIN_VERILATOR_UPGRADE_20261112.md` |
| Icarus | 13.0 | **14.0 (devel)**, installed root-free from oss-cad-suite `2026-11-11`, suite resolved beside the env helper (it was **absent** on arrival) |
| Python | 3.14.5 | 3.12.3 |
| Host guard `safe_run.sh` | present | **absent/untracked** — not needed; Tctl stayed 66–79 °C, two Vivado runs must still not overlap |

**Path policy: no absolute paths reach the toolchain.** `tools/`, `tests/`,
`rtl/`, `fpga/` and the `Makefile` contain **zero** hardcoded `/home/a` paths —
runners resolve simulators via `shutil.which()`/`$PATH` and the repo root via
`Path(__file__).resolve().parents[2]`. The env helper is now **self-locating**
(derives the suite from its own directory via `readlink -f BASH_SOURCE`, with
`RK_OSS_CAD_SUITE` as an override), verified under `env -i` and by relocating a
copy. The 36 `/home/a` hits you may see in `grep` output are **all
`__pycache__/*.pyc` bytecode** (gitignored, generated) or prose in docs —
never a live path in code.

**Known pre-existing breakage, unrelated to the toolchain:**
`make conv-board-lint` fails with `Cannot find file containing module:
'rk_frame_stage'` because that target's source list omits
`rtl/cmac/rk_frame_stage.sv` while `rk_conv_simple_core.sv:172` instantiates it.
Both came from the same commit (`cdef9f9f`); the `Makefile` never listed the
file. Adding it makes the target lint clean under 5.055. This is a **Makefile
defect** — do not attribute it to Verilator.

`build/verif/frozen_hashes.json` (the 518/517-file freeze manifest) **does not
exist on this host** because it lives under untracked `build/`. **The "518/518"
/ "517/518" figures below cannot be re-audited here** until it is regenerated.

### D0. Runtime-conv engine — one defect FIXED, two isolated

| Item | State |
|---|---|
| **Silent hang on the 52-word family** | **FIXED** (Lead). The page left `STREAM` on the `cmd_last` marker (index 50) instead of after the last word (index 51), under-sending the family by its trailing padding word; the decoder then sat in `STREAM` with `busy=1` forever, reporting `active=1 valid=0 err=0` — no result **and no fault**. One-line fix; proven by per-word instrumentation (52 words fire, `recv=0` each) + no-regression vendor run (`atoms=49 out_c=4 written=392 mismatches=0`). `build/merged-image/RUNTIME_CONV_HANG_FIX_20261112.md` |
| **NHWC C1 pack** | **Isolated; fix in progress.** NHWC C1 is real device behaviour (`conv_gemm.py:248-254`, `:240-241`, captured `CNA_CONV_CON1=0x6000_8120`, and the device BO is genuinely 2 bytes/pixel). Correct fix is true `pack_c2 = IC = 1`; an *aligned* pack would mis-stride the BO 4×/8× |
| **`CNA_CVT_CON0` seam** | **Isolated, NOT fixed, and not derivable.** `0x0b` vs `0x01` is donor-script-dependent: across 19 fixtures a `d_nhwc` test matches 13/19, the current `d_spatial` test 10/19, union 11/19 — **none correct**. Needs a layout/family selector (contract change) or a reviewed `{0x01,0x0b}` equivalence decision. **A wrong "6/6 ⇒ use d_nhwc" claim was published and retracted**; see `build/merged-image/RUNTIME_CONV_CVT0_DEFECT_20261112.md` |
| **taps>1 weight layout** | **Genuine feature gap.** `_pack_default` `[OC][tap][ic]` differs from conv-simple's chunked order and the stream does not encode which. For `taps==1` the two are provably identical (fixable); for taps>1 it needs a weight-layout selector + front walk |
| conv-fp16 coverage | **8/9** plan cases replay-PASS byte-exact; the 9th passes a **derived probe** but has no plan-format fixture. Cite **"8/9 + 1 probe"**, never 9/9. `build/merged-image/CONV_FP16_COVERAGE_20261112.md` |
| Evidence scope | Bench receipts compared only the **written region** (`atoms*out_lanes` halfwords), not the whole device BO (e.g. 392 of 2048). Claim is **"written region byte-exact + beyond-region canary untouched"**. The tool note was corrected and now carries `comparison_scope` |

### E0. Open blockers — user-only first

| # | Blocker | Owner |
|---|---|---|
| U1 | **DLC10 cable not attached** — `lsusb -d 03fd:` empty; preflight `PASS_PREFLIGHT_NOT_READY` with this as the **only** remaining blocker | user |
| U2 | **No volatile-load authorization** for any current hash (use `017df2ea…` for the six-page image) | user |
| U3 | **LED polarity** unverified (every build/emission gate refuses without an explicit value) | user |
| U4 | `CONFIG_VOLTAGE 1.8`/`CFGBVS GND` is **donor-derived**, not vendor-confirmed (vendor XDC has zero CFGBVS lines) | user confirm |
| U5 | **JTAG chain unresolved**: `~/ypcb` live scan saw only one device while `dlc10-init.sh:11` still passes `--misc-device 0x10931093`; the bridge asserts exactly one device. Settle **before** cabling | user + Lead |
| U6 | **Human board reviewer** for the EW image's 5 checks (target identity, clock, LED polarity, reset, config bank) — emission is NOT gated by this, admission is | user |
| O1 | **Unified image BUILT and the dispatcher now DECODES (2026-11-13), but it is still not a working NPU.** Current bitstream `0180fb41…`: 239,205 LUTs (80.11 %), WNS +0.663 / WHS +0.038 ns, 317,169/317,169 routed, 0 DRC error rows, `PAGE_MASK` **bound as `9'b111111111`**, `op_dispatch` in `required_pages`, GEMM/pool completion lanes on the pages' real `irq`; `admit_unified_build.py` → **ADMISSION PASS**. Supersedes `dae6ab5b…`, which had `PAGE_MASK` bound `9'b011111111` (dispatch page SLVERR/`T_UNMAPPED` — it could not accept a descriptor at all) and two completion lanes tied to constant 0. **Still open:** no job has been run through an *emitted* unified bitstream; post-build FINDINGS 3/4 are not in it and FINDINGS 6/7 are open, one of them functional (the sequencer never writes `COMMAND=2`, so a second GEMM descriptor cannot launch) — the image is "one descriptor per engine slot", **not** a general multi-job command processor; and the top source changed after emission, so it is **one re-render short of the tree**. **NOT programmed.** `build/unified-image/ROUND31_BUILD_RESULT_20261113.md`, `PAGE_MASK_WIDTH_AUDIT.md`, Section N3 above | engineering |
| O1a | **Pooling band address defect — FIX APPLIED AND PROVEN (2026-11-12).** `rtl/ppu/rk_ppu_pool_band_axi.sv` now hands each of the 19 corpus pages a page-relative 4 KiB offset (`page_offset(addr) = (addr - BAND_BASE) & 0xFFF`) on BOTH the write and read paths, while page *selection* stays on the absolute address. New band-level replay (`build/pool-band-fix/`, `tb_ppu_pool_band.sv`) drives real AXI at page ABSOLUTE addresses: **19/19 pooling cases PASS, 0 mismatches, complete 4096-byte BO each**, under **Icarus 14.0 AND Verilator 5.055**, each with a **pre-fix negative control** proving the bench detects the bug (`slverr=205`, `device_id=00000000`). Corpus-top regression stays **19/19 in both simulators** (no regression). Unified top bench now reaches **`pages=6 checks=53`** (was 4). **The fix is RTL-only.** *Currency note (2026-11-13): the bitstream named when this row was written did predate it, but the current `0180fb41…` and the superseded `dae6ab5b…` both carry it — their manifests' `rtl/ppu/rk_ppu_pool_band_axi.sv` hash is byte-identical to `band_module_sha256` in this row's receipt.* `build/unified-image/POOL_BAND_FIX_20261112.md` | engineering |
| O1bF | **EW aperture halfword defect — FIXED AND PROVEN 2026-11-12.** `rtl/rk_ew_aperture.sv` now instantiates the reviewed `rk_axil_mem_bridge` per bank (mirroring the proven ew-int aperture) instead of its hand-rolled 16-bit host path. Bench `tests/tb_ew_aperture_halfword.sv` + permanent gate `tests/merged/test_ew_aperture_halfword.py`: **16/16 checks in BOTH Icarus and Verilator.** `32'hDEADBEEF` round-trips intact (the old design returned `0x0000BEEF`); holes return SLVERR. Four further bugs found and fixed during the change: wrong-bank response capture, bank select from a stale registered address (reads lagged one write), **undriven ready outputs** (would have hung every access), and hardwired-OKAY `bresp`/`rresp` (downstream SLVERR was swallowed). `build/unified-image/EW_ENGINE_FIXES_20261112.md` | engineering |
| O1b | **EW aperture discards every high halfword** — 32-bit AXI slave whose host path stores only `hwdata_q[15:0]` per beat (`rtl/rk_ew_aperture.sv:173-175`); claims to use the reviewed `rk_axil_mem_bridge` but instantiates zero. Staging a 4096-byte EW operand silently corrupts it with no fault. `build/unified-image/EW_APERTURE_HALFWORD_DEFECT_20261112.md` | engineering |
| O2s | **SUPERSEDED 2026-11-13 — was "100/114 and FOUR FAMILIES FULLY GREEN". The measured state is 104/114, and the "4 cases are engine-defect work" claim in this row was WRONG (they were 4 harness defects).** Kept as history; the corrected rows are Section N0/N1/N2 above. What this row got right: every one of the 114 cases is measured, and pooling really did go 2/21 → 19/19 from **one selection fix** — "suspect selection, not computation". What it got wrong: it reported **gemm 2/4 and conv-simple 2/12 with 2 + 2 "genuine engine failures"** (gemm `m2` "exactly half-correct", conv magnitudes 5.1e+11 / 2.8e+10). After fixing **my own harness** today: gemm **4/4** (fixture `expected.bin` is a logical repack compared against a row-scattered surface; the device BO is the oracle; worst abs delta 1.907e-06) and conv-simple **4/12** (two fixtures capture out at 0x5000/0x4000 and a hardcoded out=0x3000 staged the output on top of the live weight BO; both now bit-exact). With those two corrections the four "engine failures" disappear. Also wrong here: the failure taxonomy (5 `bias` blanks / 1 no `job.json` / 1 no reference / 1 unclassified) — measured, **5 of those cases have no `job.json` at all** and carry authored BLOCKED reasons, the bias refusal is **2** cases expressing a real **feature gap** (`grep -in bias rtl/cmac/experimental/runtime/` = 0), and the "no reference" case has a real device capture that is merely not wired. A correct tally is **104 = 42 + 54 + 8**, 10 remaining, of which only **2** are engine-feature work. The `WHOLE_CORPUS_STATUS_20261113.md` receipt this row cites **contradicts its own title** (title says 104/114 while its table sums to 100) and is superseded by `build/dispatcher-corpus/corpus-report.json`. **ew-fp16 54/54 (measured), ew-int 15/15 (measured), pooling 19/19 comparable + 2 NOT-READY skipped, fdiv-systematic 8/8 (no binary oracle)** — and after the corrections above, **gemm 4/4 and conv-simple 4/12.** The rows it replaced (gemm 2/4, conv-simple 2/12 with 4 "engine failures") are the ones Section N1 corrects. **pooling went 2/21 → 19/19 from ONE fix:** the band selects its corpus page FROM THE ADDRESS (`page_index = (addr-BAND_BASE)>>12`) and my bench hardcoded page 0, so every case ran page 0's engine. Lesson: when exactly one case passes and all others fail, suspect **selection**, not computation. Infra: `tools/merged/run_dispatcher_corpus.py` builds each family's bench once with Verilator, compares under each family's OWN documented tolerance, and accumulates a cross-family report. fdiv-systematic has **no binary oracle** (`numeric_comparable: false`) so its PASS means documented-behaviour reproduction, not reference agreement — reported separately. `build/unified-image/WHOLE_CORPUS_STATUS_20261113.md` |
| O2r | **ALL SIX ENGINE FAMILIES PROVEN THROUGH ONE DESCRIPTOR PATH (2026-11-13).** `PASS_OP_DISPATCH_GEMM checks=10 failures=0` completes the set — conv, GEMM, EW/FP16, ew-int, pooling, FDIV — each with numerically verified output under **both Icarus and Verilator**. **Dispatcher suite: 30 tests, 0 failures, 91.9 s.** GEMM: `RESULT_CODE=0x00`, `RESULT_ENGINE=1`, `mem_reqs=2308 writes=64`, completion visible (`eng_done[1]=1 gemm_irq=1 disp_done=1`), numerics **16/16 within tolerance 0.1**. Two more of my own bugs: (1) **wrong slot binding** — page bound to slot 4 while GEMM routes to slot 1, leaving slot 1 a constant stub; `RESULT_ENGINE=1` still passed while slot 1 reported a zero (**fourth dead-stub** this session); (2) **two different irq wires** — `.irq(gemm_irq)` vs a leftover `pool_irq`, so the page completed and the dispatcher listened to nothing. **Correction:** the 'simulation is too slow' belief I held for two rounds was wrong — my AXI write task asserted AW before W while `rk_cmac_job_control` fires only when `have_aw && have_w` are both latched, so the first write **hung**; fixing it took the isolated run from **83 s + timeout** to **0.025 s + 11/11 PASS**. Gate `tests/merged/test_op_dispatch_gemm.py` (6 tests, 4 guards). `build/unified-image/ROUND30_ALL_SIX_FAMILIES_20261113.md` |
| O2q | **GEMM PAGE IN THE DELIVERABLE IMAGE — VERIFIED (2026-11-13).** `rk_cmac_gemm_axi`, the wrapper the merged image actually ships, **completes correctly in isolation**: `PASS_CMAC_GEMM_PAGE checks=11 failures=0` — `irq=1`, `busy=0`, `STATUS[2]` set and `STATUS[1]` clear, `RESULT_TAG=0x6e6d0001` echoes, **`RESULT_TASKS=1`** (core_done asserted), **`backend_code=0`**, irq held. So the image's GEMM path is **not defective** — the dispatcher-bench failure is a property of my composition. **The real bug was my own AXI write task:** it asserted AW first and only later W, but `rk_cmac_job_control` fires a write only when `have_aw && have_w` are both latched (`:55-56`), so the first write **hung** and the watchdog fired — which is why every earlier run stopped right after `PASS [2]`. Asserting AW and W **together** (the proven bench's pattern) took the run from **83 s + watchdog timeout** to **0.025 s + 11/11 PASS**. The 'simulation too slow' problem I chased for two rounds was never simulation speed; it was a hung write. Third instance this session of the address/handshake bug class, second where the correct pattern already existed in this repo. `build/unified-image/ROUND29_GEMM_PAGE_VERIFIED_20261113.md` |
| O2p | **GEMM: memory behaviour ELIMINATED; the image's GEMM wrapper has an UNVERIFIED completion path (2026-11-13).** Four memory variants (original throttle, no throttle, memory_ready held high, and the proven bench's **exact** model) give two distinct request/write counts — `3428/65` and `2308/64` — proving the engine responds to memory timing, yet **none reaches completion**. Memory is therefore eliminated. **The structural finding:** the proven GEMM bench (`ALL 5 modes PASS`) drives **`rk_cmac_nvdla_axi`** (AXI4 memory master) while the deliverable image contains only **`rk_cmac_gemm_axi`** (halfword `mem_*` port) — `grep nvdla_axi fpga/unified/unified_sources.json` returns `[]`. `rk_cmac_gemm_axi`'s **completion path is exercised by no test at all**; the only references are `test_dual_endpoint_contract.py` (structure only) and my failing bench. Completion wiring is otherwise identical between the two wrappers. So the remaining question is not my composition but whether the image's chosen wrapper can complete at all. `build/unified-image/ROUND27_GEMM_WRAPPER_FINDING_20261113.md` |
| O2o | **GEMM: completion bit isolated; TWO of my own hypotheses falsified (2026-11-13).** Measured, not inferred: `operands=1024` (full stream processed), **`op_ic==0` count **32** (IC advances correctly, ai=32), `frames=32` (one per IC boundary, correct), `frame_last=32`, `frame_last_output=1` (arrives once, correct), `writes=65`, `writer_accepts=32`. **Every measurement upstream of completion is correct**; the only failure is the final `done = frame_done && last_frame`, where `last_frame` is latched from a tag bit carrying `last_output` rather than `last`. **Corrections I made to my own record this round:** (a) my 'the command BO differs' claim was wrong — the proof is **byte-identical** across all 392 fetched bytes (an earlier comparison misread the proven `command.hex` as halfwords when it is raw bytes); (b) my '**IC never advances**' root cause was **WRONG** and disproved by the `op_ic` probe — `frame_first` on 32 frames is correct behaviour for a 32-deep IC dimension. Also confirmed the proven GEMM bench (`ALL 5 modes PASS`) drives `rk_cmac_nvdla_axi` while mine drives `rk_cmac_gemm_axi`, which its own header documents as the same job control and the same `rk_cmac_nvdla_dma(OUTPUT_FP16=0)` engine. **No regression:** 4 families proven, bitstream `dae6ab5b` unchanged. `build/unified-image/ROUND25_GEMM_STATUS_20261113.md` |
| O2n | **GEMM through the dispatcher — ROUTES, LAUNCHES, RUNS, WRITES, but does NOT complete (2026-11-13).** `RESULT_ENGINE=1` (slot 1), `launch_writes=4` with 0 bresp errors, and the engine **demonstrably executed**: `mem_reqs=3428, writes=65`. **But `RESULT_CODE=0x08`** (dispatcher watchdog): the page ends `busy=0, irq=0`, so the core wrote 65 times and stopped **without signalling done**. Output not checked against the reference. **Bug found this round (mine):** the first run showed `mem_reqs=799987, writes=0` with `req_ready=z` — a blanket `pool_`->`gemm_` rename stopped short, leaving the GEMM page's `req_ready` **undriven** so every request was proposed, never accepted, retried forever. Aligning the names took the SAME job to `req_ready=1`, addresses advancing `0x0,0x2,0x4...`, 3428 requests and **65 writes** (233x fewer requests, and the first real GEMM output). An undriven wire produced an 'engine is busy' symptom that could easily be mistaken for an engine defect. GEMM facts pinned from authoritative sources before building (slot 1 / `OP=2`, `START_AMOUNT` must be **45**, `FETCH_BYTES=392`=49 QWORDs, addresses `0x1000/0x2000/0x3000` at QWORDs **18/24/31** from the fixture manifest, FP32 output, tolerance 0.1) — staging worked first try. `build/unified-image/ROUND25_GEMM_STATUS_20261113.md` |
| O2m | **POOLING CORRECT THROUGH THE DISPATCHER — engine verified running (2026-11-13).** `PASS_OP_DISPATCH_POOL checks=10 failures=0`, `RESULT_ENGINE=4`, `band_aw_writes=4/4`, **`mem_reqs=360 writes=13`** (the engine genuinely ran), and numerics **8/8 FP16 lanes within atol 0.0625 with worst abs-delta = 0 (exact)**, `out_init` tail byte-exact. **Identical under Icarus and Verilator**, 12.5 s. Two bench bugs fixed: (1) **fabricated completion** — `eng_done[4]` was `pool_done_q && !pool_busy`, so the dispatcher reported `RESULT_CODE=0 done=1` while the engine **never ran** (`mem_reqs=0`, output all zeros) — same class as the ew-int dead stub and exactly the silent-wrongness this project forbids; now uses the band's real `irq = |pg_irq`. (2) **circular `memory_ready`** — the band was gated on its OWN busy, but `can_submit` needs `memory_ready` and busy only rises after a start; the top gates on the HOST bridge and other engines and never on the band (`ypcb_unified_top.sv:715-716`), now matched. Address map pinned from `tools/ppu/run_pool_corpus.py:47-49` **before** writing the bench, so staging worked first try (unlike conv). Gate `tests/merged/test_op_dispatch_pool.py` (2 sim runs + 3 structural guards). **FOUR families proven through ONE descriptor path: EW/FP16, ew-int, conv, pooling.** `build/unified-image/ROUND24_POOLING_SOLVED_20261113.md` |
| O2l | **POOLING through the dispatcher — ROUTES and SUBMITS, engine does NOT execute (2026-11-13).** `PASS_OP_DISPATCH_POOL checks=10 failures=0` with `RESULT_ENGINE=4` — the descriptor reaches slot 4 and all 10 routing/staging/field checks pass, with operands staged at the **proven runner's** addresses (`tools/ppu/run_pool_corpus.py:47-49`: `CMD 0x0`, `IN 0x1000`, `OUT 0x2000`, patches at QWORDs 15/22) — pinned BEFORE writing the bench, so staging worked first time (contrast with conv's guessed addresses). **BUT the engine never runs:** output bank all zeros, `mem_reqs=0 writes=0`, and only **1 of 4** launch registers lands (`band_aw_writes=1 bresp_errors=0`). Precise deadlock: the band latches the first AW (`pv_aw_q=1`) but its child never returns `pg_bvalid[0]`; with `pv_aw_q` held, `s_axil_awready` stays low, so the sequencer stalls at `step_q=0` with `aw_done=1, w_done=0`. Consequence: pooling output is **wrong** (8/8 lanes differ, worst delta 7.875 vs atol 0.0625) because nothing ran. **Fourth family attempted; first that does not work end-to-end.** No regression: bitstream `dae6ab5b` and the EW / ew-int / conv proofs are untouched. `build/unified-image/ROUND23_POOLING_STATUS_20261113.md` |
| O2k | **CONV CORRECT THROUGH THE DISPATCHER — 1024/1024 within tolerance (2026-11-12).** Root cause: **guessed buffer addresses**. The fixture manifest says `input 0x1000, weight 0x2000, out 0x3000` (address_qwords `[18,24,32]`); I had used 0x0000/0x1000. Corrected, the staged command stream is **QWORD-identical to the proven runner's own `fixture-hex/commands.hex`** (52/52, 0 diffs; before the fix exactly 2 QWORDs differed). With the wrong addresses the engine **completed with `RESULT_CODE=0x00`, `err=0`, `fault=0`, `wviol=0`, `decerr=0` and zero memory errors while computing wrong answers** — silent wrongness, and it was in my testbench, not the RTL. Result: `PASS_OP_DISPATCH_CONV checks=10 failures=0`, `RESULT_ENGINE=0`; numerics **961/1024 bit-exact, 1024/1024 within `tolerance_abs=0.001`** (the proven runner's own tolerance); the 63 non-exact are single-ULP FP32 rounding. Also proved the divergence was never memory timing: rebuilding on the proven bench's back-pressured memory model gave **bit-identical** output. Permanent gate `tests/merged/test_op_dispatch_conv.py` (2 sim runs + 3 structural guards incl. stream-identity vs the proven runner). **Three families now proven through one descriptor path: EW/FP16, ew-int, conv.** `build/unified-image/ROUND22_CONV_SOLVED_20261112.md` |
| O2j | **CONV RUNS END-TO-END THROUGH THE DISPATCHER — clean completion (2026-11-12).** `PASS_OP_DISPATCH_CONV checks=10 failures=0`: one conv descriptor routes to slot 0, operands + 52-QWORD command BO stage into the shared window, the page fetches all words, and the engine completes with `RESULT_CODE=0x00`, `CORE err=0 code=00 wviol=0 fault=0 decerr=0`. **Third engine family proven through the dispatcher** (EW/FP16, ew-int, conv). Last round's `0x06` was **NOT write_violation** — it was `rk_conv_runtime_front.sv`'s `response_data_bad`, which flags an **X memory response**; the engine was correctly refusing to run because **my bench never staged the input/weight operands**. Fixed by staging them. **BUT the conv OUTPUT does not match `expected.bin`** (847/1024 FP32 words differ; magnitudes grow with index, mean 30.1, max 737 vs reference ±5 — consistent with an uncleared accumulator, **hypothesis only**). A controlled comparison against the **proven** conv-simple replay was running at round end. `build/unified-image/ROUND21_CONV_E2E_20261112.md` |
| O2i | **CONV — HANG ROOT-CAUSED AND FIXED; now COMPLETES with a specific engine error (2026-11-12).** The 18ms stall was **my stager's fault**: I had added a rule truncating the command BO from 52 to the declared 51 QWORDs, and the conv page's own source (`rk_conv_runtime_page_axi.sv:352-373`) documents that under-sending the 52-word family leaves the decoder "in STREAM at word_index_q=51 with busy=1 forever". The state probe confirmed it exactly: `conv_st=4 (RUN) stream_idx=51 amount=51 core_busy=1`. **Truncation reverted — padding QWORDs are now delivered (amount 52)** and the page reaches **DONE** (`busy=0, done=1`) instead of hanging. Remaining error **0x06 = `write_violation`** (`rk_conv_runtime_core.sv:299`: `write_req && !write_req_write` — a read presented while the write arbiter expected a write), a read/write interleaving property of my rk_bram-backed arbitration; the isolated contract bench uses `mem_req_ready=1'b1` and does not exercise it. **Still unproven: conv output correctness.** `build/unified-image/ROUND20_CONV_ROOTCAUSE_20261112.md` |
| O2h | **CONV through the dispatcher — routes/stages/starts, then STALLS (2026-11-12).** Proven: `RESULT_ENGINE = 0` (routes to slot 0); `window[0] = 000e4004` (BO staged into the shared window after replacing a hand-rolled arbiter with the exact proven pattern from `ypcb_unified_top.sv:847-877`); `conv_busy = 1` after SUBMIT (page accepts the launch registers and starts). **NOT proven: completion.** Progress probes show `conv_busy=1, disp_busy=1` unchanged across **18 ms of simulated time** (the dispatcher's 800,000-cycle watchdog fired with `RESULT_CODE=0x08`), whereas the EW engine finishes in ~49,057 clocks (~1 ms). So conv is **stalled, not slow** — it starts and never advances. Likeliest cause: my two-master reduction of the top's four-master window arbiter may starve the conv fetch stream; a counter run (`conv_fetch_reqs` vs `conv_accepts` vs `host_grants`) was executing at round end. **This stall is in the conv bench's memory arbitration and has NOT been shown to affect the unified top**, whose own EW end-to-end proof (`frames=101 checks=133`) is unaffected. `build/unified-image/ROUND19_CONV_PROGRESS_20261112.md` |
| O2g | **CONV through the dispatcher — ROUTING proven, staging chain fixed, END-TO-END still running (2026-11-12).** `RESULT_ENGINE = 0` PASS: ONE conv descriptor routes to **engine slot 0**. The bench's shared-window staging now works (`window[0] = 000e4004` matches) after replacing a hand-rolled arbiter with the **exact proven pattern from `ypcb_unified_top.sv:847-877`**: owner latched on **request accept**, responses routed by that latched owner, and **`rsp_ready` selected by it unconditionally** — the last is what breaks the deadlock, because `rk_bram.req_ready = !rsp_valid || rsp_ready`. Five bench bugs fixed getting there (rk_bram absent; its host port floating; grant from `req_valid`; grant released per memory beat splitting the LO/HI pair; responses routed with the next-cycle grant). **The conv job itself has NOT been shown to complete** — the end-to-end run was still executing at round end. `build/unified-image/ROUND18_CONV_STATUS_20261112.md` |
| O2f | **SECOND ENGINE FAMILY THROUGH THE DISPATCHER: ew-int — PASS, both simulators (2026-11-12).** One descriptor (`OP=4`) routes to **slot 3**; page runs; engine performs **8 writes** from `0x1100_3000`; **8/8 defined output halfwords match the reference** exactly (`int16_add_c8_w1`). `DISPATCH_EWINT_SUMMARY checks=12 failures=0`; gate `tests/merged/test_op_dispatch_ewint.py` (4 tests, ~5 s). Two real bugs: page slave needed the page-relative `[11:0]` slice (not `[15:0]`); destination read-back returned zeros until a settle was added (aperture refuses reads while `page_busy`). **conv / GEMM / pooling still undriven through the dispatcher.** |
| O2e | **FUNCTIONAL UNIFIED BITSTREAM WITH THE DISPATCHER — `dae6ab5b…` (2026-11-12).** WNS **+0.683** / WHS **+0.044** ns, 0 of 234,378 failing, constraints met, 317,175/317,175 routed, 0 routing errors, 0 DRC errors, 18,735,213 B, **not programmed**. Supersedes `907494fd…` (bug E). **Second engine family driven through the dispatcher:** `tb_op_dispatch_ewint` shows ONE descriptor with `OP=4` routing to **engine slot 3 (ew-int)** — 10/11 checks pass including `RESULT_ENGINE=3` and `RESULT_CODE=0x00`; the numeric output read back all-zero for `int16_add_c8_w1`, so the **routing is proven but that case's computation is NOT**. Full 7/7 scaffold holes PASS. |
| O2d | **OP DISPATCHER — END-TO-END PROVEN: one descriptor runs a real EW job (2026-11-12).** `PASS YPCB_UNIFIED_SCAFFOLD pages=6 hole=0 frames=101 checks=133 (RC=0)` and a second receipt `frames=60 checks=92` with block-staged BO (the 41-frame difference is exactly the staging change, accounted). Through the **real JTAG transport in the real top**: host writes ONE descriptor to RKOP (`OP=3`, `CMD_ADDR=0x100E_0000`, `CMD_AMOUNT=22`, `TAG=0xD15C_0002`, `COMMAND=1`) → dispatcher routes to slot 2 → sequencer issues the EW page's own 4 launch registers at **absolute** addresses → engine computes `1.0+8.0=9.0` → host reads **`RESULT_CODE=0x00`, `RESULT_TAG=0xD15C_0002`, `RESULT_ENGINE=0x02`, dest bank `0x4880`**. Hole 4 also PASSES at `101/133`. **Bug E fixed** (sequencer emitted page-relative offsets into an absolute decode → registers landed in the shared window, engine never started, `RESULT_CODE=0x08`); before/after provenance recorded (pre-fix binary FAILS, post-fix PASSES). Structural guard added; integration gate 5 tests OK. Bench BO staging switched from 44 word-writes to 3 block writes. **Only the EW/FDIV slot is exercised end-to-end** — conv/GEMM/pooling/ew-int slots are routed but not driven. `build/unified-image/END_TO_END_DISPATCH_EVIDENCE_20261112.md` | engineering |
| O2c | **OP DISPATCHER INTEGRATION — THREE REAL BUGS FOUND AND FIXED 2026-11-12.** (A) `desc_ready` is a SEQUENCER OUTPUT but was also driven by a constant → Vivado **CRITICAL WARNING 8-6859/8-6858**, and 8-6858 means the constant wins so the sequencer's real output was DISCARDED. **Verilator reported MULTIDRIVEN: 0** — lint and synthesis do not check the same properties. (B) the dispatcher received an ABSOLUTE address while its register decode is page-relative, so **no RKOP register could ever be written** (bench: `addr=00020010 status=00`). (C) the arbiter grant dropped **mid-transaction** when the sequencer deasserted awvalid after its handshake, so the response mux flipped owner and the host re-read a STALE response (diagnostic: `seq_got=001f seq_want=0020`). All three fixed. Two stale "0x0002_0000 is unmapped" assertions (scaffold bench + `UNIFIED_TOP_PROBES`) were **updated with reasons** and positive dispatch-page probes added. **New fast verification path discovered:** `-DUNIFIED_TOP_PROBES` runs in seconds → `UNIFIED_TOP_PROBES PASS probes=28 holes=7 PAGE_MASK=111111111` (vs the 10-minute mailbox bench). Elaboration clean, UNOPTFLAT 0, synthesis CRITICAL WARNINGs now 0. **Bitstream with the dispatcher still does not exist** — clean rebuild `unified-disp4-…` in flight. `build/unified-image/DISPATCHER_INTEGRATION_BUGS_20261112.md` | engineering |
| O2b | **OP DISPATCHER — INTEGRATED into `ypcb_unified_top` 2026-11-12.** `PAGE_MASK` widened 8→**9 bits** (`BIT_DISPATCH=8`), new `T_DISPATCH` target, `0x0002_0000` decoded to the RKOP dispatch page, dispatcher+sequencer instantiated, and a **2:1 latched-grant AXI-Lite arbiter** (JTAG bridge `b_*` vs sequencer `seq_*`) feeding the existing transaction sequencer as `vh_*` — so the decode, the page routing and every proven engine page are behaviourally untouched. **Elaborates clean, `verilator -Wall` UNOPTFLAT = 0, MULTIDRIVEN = 0, no dangling dispatcher signals.** Scaffold bench hole 0 PASS (`pages=6 hole=0 frames=32 checks=53`). Four real bugs fixed during integration: MULTIDRIVEN on `eng_start_ready[0]` (sequencer `desc_ready` is not a start-ack); `decode()` still 8-bit after the 9-bit widening (would have silently dropped the dispatch bit); dead `s_axil_*` nets; and the scaffold bench's hole-0 SLVERR assertion, which MOVED to `0x0002_2000` with the reason recorded. **NOT yet in a bitstream** — full 7-hole sweep and the Vivado rebuild are still outstanding; `530547a7…` is the previous image. `build/unified-image/OP_DISPATCHER_INTEGRATED_20261112.md` | engineering |
| O2a | **OP DISPATCHER — BUILT, PROVEN end-to-end in BOTH simulators, NOT YET IN THE IMAGE.** `rtl/rk_op_dispatch.sv` (descriptor page RKOP at `0x0002_0000`: OP → engine slot, 8 refusal codes, one-job-at-a-time) + `rtl/rk_op_dispatch_sequencer.sv` (issues the selected page's own 4 launch registers over AXI). `tests/merged/test_op_dispatch.py` (5 tests, 56 checks: routing, verbatim passthrough, every refusal) and `tests/merged/test_op_dispatch_integration.py` (4 tests, 11 checks: **ONE descriptor → REAL EW page → job runs → output = 9.0**). Six real defects found by these benches (level-driven start restarting engines forever; OKAY on a refused submit; undriven sequencer AXI responses looping step 0 1000×; dead-stubbed EW slot hiding the real job; 3k-clock wait for a 49k-clock job; hand-built BO that wrote nothing). **Integration into `ypcb_unified_top` was attempted and REVERTED** — the sequencer's AXI master needs a single-mux page-bus injection plus engine busy/done aggregation; my per-page attempt produced multiple drivers of `seq_awready`. The top is back to its gate-clean state (0 UNOPTFLAT) and the bitstream is untouched. `build/unified-image/OP_DISPATCHER_20261112.md` | engineering |
| O1cG | **EW-FP16/FDIV EXECUTES end-to-end — PROVEN 2026-11-12, 62/62 cases in BOTH simulators.** New bench `tests/tb_ew_page.sv` + runner `tools/merged/run_ew_page_corpus.py` + stager `tools/merged/stage_ew_page_case.py`, wiring page → adapter → aperture → rk_bram exactly as the top does, staging through the real host port and comparing to the frozen reference. `ew-fp16` **54/54 PASS** (104 runs exact, 4 runs the DOCUMENTED one-ULP-low `RK_FDIV_3G_RNE` behaviour per docs/INTERFACE.md:107), `fdiv-systematic` **8/8 PASS** (no binary oracle: jobs execute, no numeric claim). Five real bugs found to get there (rready/bready sequencing; `regcmd_index` is a QWORD index; `START_AMOUNT` is a QWORD count — using words faulted the DMA with code 3; command-BO staging truncation; output readback truncation). Permanent gate `tests/merged/test_ew_page_execution.py` (4 tests OK). `build/unified-image/EW_EXECUTION_EVIDENCE_20261112.md` | engineering |
| O1cF | **EW adapter — INTEGRATED into the unified top 2026-11-12.** `rtl/rk_ew_axi_bridge.sv` (29/29 both sims) now replaces BOTH tie-offs in `fpga/ypcb_unified_top.sv`: the EW page's `m_axi_*` channels are real nets and the aperture's `engine_*` port is connected. **No EW job has been executed end-to-end through the unified image yet** — that is the next evidence step. | engineering |
| O1c | **EW AXI→engine adapter EXISTS (2026-11-12), not yet integrated.** `rtl/rk_ew_axi_bridge.sv` (438 lines, sha `bd11b560…c786`), additive, no proven module edited. Bench against the REAL aperture + REAL `rk_bram`: **29/29 checks, 0 failures in Icarus 14.0 AND Verilator 5.055**; adapter lints 0 warnings. Contract derived from `rk_axi_mem` (the inverse converter): beat stride 64 B, lane stride 2 B, partial halfword strobe = explicit SLVERR, holes = SLVERR while still consuming all W beats, bounded watchdog. **Not in any built image yet**, so the EW memory path still dead-ends. `build/ew-adapter/EW_AXI_BRIDGE_RESULT_20261112.md` | engineering |
| O1dF | **`rk_ew_axi` `busy` output — ADDED 2026-11-12.** `output logic busy; assign busy = core_busy;` — purely additive, it exposes existing state (`core_busy` is `rk_ew_dma.busy`, the fetch+execute window). Now wired as `page_busy` in BOTH `ypcb_image_b_top` and `ypcb_unified_top`, giving the aperture the two-way handshake the proven ew-int page uses. **Zero combinational loops** (`verilator -Wall` UNOPTFLAT = 0). | engineering |
| O1d | **`rk_ew_axi` needs one new output: `busy`.** It exports only `irq`; its internal `core_busy` already exists (`rk_ew_axi.sv:56`) and is the correct signal for `rk_ew_aperture.page_busy`. Feeding the aperture's own `busy` back is a combinational loop — **Image B did exactly that** and the unified top removed it. Minimal proposed addition (`output logic busy; assign busy = core_busy;`) is **NOT applied** — needs a reviewed decision. Precedent: `rk_ew_int_page_axi` drives `page_busy` from its own FSM (`:198`) | engineering + user decision |
| O1e | **RESOLVED 2026-11-13 — the op dispatcher now exists IN the image and its page decodes.** `rtl/rk_op_dispatch.sv` + `rtl/rk_op_dispatch_sequencer.sv` are instantiated in `ypcb_unified_top`, and the current bitstream `0180fb41…` binds `PAGE_MASK=9'b111111111` with `op_dispatch` in `required_pages`, so `0x0002_0000` routes to `T_DISPATCH` (`unified-disp7-…/vivado.log:176`, `vivado-stdout.log:18,2784`). Limit: one descriptor per engine slot, and FINDINGS 6/7 are open (Section N3). Historical spec: `build/unified-image/UNIFIED_TOP_REPORT_20261112.md` §8 | engineering |
| O2 | conv `CVT_CON0` / taps>1 weight-layout selector (contract change) | engineering |
| O3 | conv-fp16 9th fixture promotion (reviewed freezer) | engineering |
| O4 | Harnesses for A / B / pooling-corpus do not exist; only the six-page and EW images have harnesses | engineering |
| O8 | **DUAL TRANSPORT (JTAG + PCIe): RTL PROVEN 13/13 in BOTH simulators. A PCIe-bearing DESIGN now synthesises, places, ROUTES and passes DRC — but FAILS TIMING inside the XDMA IP and NO bitstream was emitted.** Measured per-clock slack: **all project clocks pass** (`sys_clk` +10.927, `pcie_refclk` +9.029, `xdma_aclk` +0.860, `jtag_tck` +156.963 ns); the failures are **XDMA-internal** — `userclk2` **−1.144 ns / 163 endpoints** and `userclk1` −0.046 ns / 1. This is a KNOWN PCIe-IP property documented in the reference tree (create_project.tcl:186-187 'r150m: userclk2 −0.176 ns', mitigation = an XDMA pblock), which has now been added to the build script; whether it closes is being measured. `build/pcie-image/DUAL_TRANSPORT_BUILD_ATTEMPT1_20261112.md` New additive RTL `rtl/rk_axil_cdc.sv` (xdma_aclk→sys_clk AXI-Lite crossing) + `rtl/rk_axil_dual_transport.sv` (JTAG>PCIe arbiter onto ONE register slave); `fpga/ypcb_pcie.xdc` (PCIe pins from vendor XDC: refclk J8, PERST Y26, GTXE2 lanes X0Y23..X0Y16); fresh XDMA OOC checkpoint `build/pcie-image/xdma-ooc/run-3/components/xdma_ooc.dcp` (8,996,772 B, sha `38cb932a…`), generated from the installed `xdma_v4_2` IP because the repo's pinned external DCP is absent. Measured XDMA cost: **18,904 LUTs / 21,013 regs / 23.5 BRAM / 8 GT lanes**, so unified+PCIe is **~84.9 % LUTs, ~93.2 % slices** (fits, tight). NOT proven: no PCIe-bearing bitstream, no link training, no BAR enumeration, XDMA `M_AXI` DMA master not connected, `iic_pcie_*` unconstrained. `build/pcie-image/DUAL_TRANSPORT_RTL_EVIDENCE_20261112.md` | engineering + user (needs card in a PCIe slot) |
| O5 | No image or harness demonstrates the `ew-fp16` **54** or `fdiv-systematic` **8** bundle cases on FPGA — the EW harness drives 9 *production backend* captures with **zero name overlap** | engineering |
| O6 | Verilator pin ≥5.048 needed on this host (or a reviewed version-guard in `vendor.vlt`) | engineering |
| O7 | `build/verif/frozen_hashes.json` absent → freeze figures not re-auditable here | engineering |

**No board has ever been programmed or observed.** Every receipt on this host
records `hardware_accessed=false`.

---

## 2026-11-10/11 current status (supersedes the dated rows below where they conflict)

Updated 14:10 HKT. The sections after this one are the 2026-11-09 long-form
snapshot; this block is the current state. Live: the runtime-engine equivalence
verdict run is executing (long, ~35 min so far) on a cool host window.

### A. Objective-level status ("run all ~/rk3588/examples on the FPGA")

| Definition-of-done item | State |
|---|---|
| Every captured example has an executing command stream / page or leaf | **Partial, much improved**: conv-simple 4/4 in adopted image; pooling 19/19 replay through the pooling-corpus image (Icarus+Verilator PASS, bitstream deferred by cooling); GEMM 4/4 in image; conv-fp16 9/9 live-verified (defined-lane) and runtime-decoded engine prototype at equivalence-verdict stage; EW families covered by the emitted EW image; ew-int / vendor-ABI / dtype-shape cases explicitly unsupported |
| One bitstream carries needed pages, closes timing/DRC, SHA recorded | **Two emitted**: six-page `20261109T160627Z` (PASS, WNS +3.952, SHA `81eef4cd…4d39`) and EW image `host-jtag-preparation/20261109T210015Z-emission` (PASS, WNS +0.670, SHA `b373ee70…f59a`). Pooling-corpus image: design+dual-sim PASS, bitstream deferred (thermal); merged single-image plan written (`docs/MERGED_IMAGE_PLAN.md`, D1-D5 decided) |
| Image programmed onto an audited board | **No** — nothing programmed/flashed, `hardware_accessed=false`; DLC10 cable not attached |
| Examples submitted/read back/compared on hardware | **No** — FPGA board session awaits cable + user authorization (RK3588 live differential is separate silicon evidence) |

### B. Real-silicon (RK3588) differential status

| Item | State |
|---|---|
| Live capture corpus | 122/122 READY captured across 7 families |
| P0 image-corpus verification | Complete: 8 locked jobs / 35 case-runs; conv-simple 4/4, pooling 1/1, GEMM 3/4 exact + 1 within 9.54e-7; live SHA == frozen captures |
| P1 family-wide differential | **38/38 READY PASS** (conv-fp16 9/9 defined-lane exact; conv-gemm-vendor 10/10; pooling 19/19); one class-D padding non-determinism documented |
| P2 live differential + probes | **ew-fp16 54/54 complete-BO exact** (donor oracle 52/54; exactly the 20 documented A/7 one-ULP lanes), determinism **5/5 byte-identical** across separate lock windows, boundary probes reproduce only the documented class-D blockers |
| FDIV differential | **Closed 1,452/1,452 captured lanes** live-verified vs capture + three-guard-bit model |
| Race control | Single owner, `flock -x -w 900`, one runner, fresh dirs, hashes both ways — no violations |

### C. RTL / image / engine workstreams

| Workstream | State |
|---|---|
| Six-page adopted image | PASS + bitstream `81eef4cd…4d39`; replay matrix partially refreshed (vendor 16/16, dual 0-5, mailbox 0) |
| CMAC cell/array timing fix (option A) | Done; proofs PASS; 50 MHz closed |
| EW image (elementwise/simple_add/FDIV) | **Emitted** `b373ee70…f59a` (WNS +0.670, 6,157 LUTs), admission `SOURCE_INTACT_REVIEW_PENDING` (human reviewer); FDIV audited end-to-end |
| Pooling-corpus image (19 fixtures) | **Design frozen**; Icarus+Verilator 19/19 PASS; **D2 measured whole-image synth: 110,107 LUTs (36.87 %), 33,044 regs, 8 RAMB36** (2.4× the labelled pre-synth estimate — two expensive leaves page0/page3 were never sampled; OOC method validated); full build queued; hotspots page0 55.3k/page3 11.9k noted as future optimisation only. Image B budget ~120k (40 %), ample headroom |
| Runtime-decoded conv engine | **FULLY VERIFIED** (leg A 3/3 PASS byte-exact; leg B 51/51 controls); **D1 measured: 167,858 LUTs (56.2 %), 29,664 FFs, 12 BRAM, 15 DSP** with additive C16xK16 engine (-49.9 % vs 335k prototype); frozen production files untouched (518/518); **two-image split adopted** (Image A conv+GEMM ~176k; Image B pooling+EW ~40-45k); next: parameterised leg A/B hash-bound re-run → S1 page attach → builds in cool windows |
| Multi-image deployment | Documented (`BOARD_RUN_PREP.md` §15-17); **85 offline host tests OK**; two pinned fail-closed replay harnesses + operator runbook; EW inventory filled; pooling pending bitstream |
| Two-image split (S1/S3 scaffolding) | **Adopted** after D1: Image A = runtime conv + GEMM (~176k LUTs), Image B = pooling band + EW FP16/FDIV + ew-int (~40-45k). Image A top/profile/renderer/REF_NAME gates + ABI bench PASS + replay plan (15 fixtures/796 QWORDs, PLAN_READY). Image B top/profile/renderer scaffolded; **ew-int page-form complete**: 4-bank 16 KiB aperture audit PASS, RKEI page + aperture RTL, 15/15 both-sim BO replays + 8 negatives PASS, ABI STATUS correction pending profile fix; 50+ merged offline tests. Gates: conveng GREEN + wrapper → S1 replays; ewint refs flip + S3/S4 replays; builds in Lead-scheduled cool windows |
| Host power/thermal | New charger fixed brownouts; guard **v4.3** (sustained median 97 °C / instant 104 °C / streak 101×2 — temporary for shared host); shared cooperative heavy lock + gate documented (`docs/HOST_SHARED_LOCK.md`) |
| Shared host coordination | **Done**: one lock `/tmp/rknpu-heavy.lock`, shared gate `/tmp/rknpu-heavy-gate.sh` (sustained <72 °C, pin/quota, log), FIFO fairness; `foreign_hold` SIGSTOP only as fallback |

### D. Verification matrix (FINAL-freeze source-hash bound)

| Leg | State |
|---|---|
| Vendor conv 8 cases × 2 simulators | **16/16 PASS** |
| Dual-endpoint (six-page image) | modes **0-5 PASS**; mode 6 aborted ×4 (all thermal/foreign-load interruptions, excluded); modes 7-8 pending |
| USER2 mailbox | mode 0 PASS; modes 1-2 pending; 3-6 deferred |
| Conv-simple standalone 4 profiles | queued behind priority legs |
| Contract suites | 247 image/conv/ppu/cmac tests OK; `make generated-check` OK; frozen manifest 518/518 |
| Runtime-engine equivalence | decoder 13/13 PASS; replay verdict in progress (frame-stream + full-image compare) |

### E. Open blockers / decisions

| Item | Owner |
|---|---|
| DLC10 cable attached + explicit authorization for volatile load | **user** |
| Host cooling marginal + shared TPU/openTPU/ladder load; cooperative lock now in place, TPU side to adopt `/tmp/rknpu-heavy-gate.sh` | user + both projects |
| Runtime-engine equivalence verdict → leg B controls → area estimate (D1) | conveng (running) |
| verif mode-6/7/8 + mailbox 1-2; conv-simple | verif |
| Pooling exact fit + Icarus receipt refresh + full build (cool window needed) | share |
| Merged-image staged build (D1-D4 decisions recorded; needs cooling + area numbers) | timing/Lead |

## 1. Capture corpus and fixture coverage

Checked against the family manifests under
`build/rk3588-example-captures/` and the fixtures under `tests/`.

| Capture family | READY | BLOCKED | Fixtures pinned | Missing |
|---|---:|---:|---|---|
| `ew-fp16` | 54 | 0 | vectors + fixtures | 0 |
| `ew-int` | 15 | 3 | vectors | — |
| `pooling` | 19 | 2 | **19 / 19 READY** (+1 source-derived) | **0** |
| `fdiv-systematic` | 8 | 0 | vectors | 0 |
| `conv-fp16` | 9 | 5 | **9 / 9** | **0** |
| `conv-gemm-vendor` | 10 | 3 | **7 frozen** | **3 rejected** |
| `conv-simple` | 7 | 5 | **4 frozen, all executing** | **3 rejected** |

Notes that the counts above hide:

* The 20th pooling fixture, `fp16_max_k16s16_c8_h16w16`, is source-derived
  rather than captured; all 19 READY captures are frozen.
* All four frozen `conv-simple` captures now execute. The fourth,
  `conv_simple_fp16_1x1_c4_h8_w8_oc16`, has FP32 device output and runs through
  profile 3 plus `rk_conv_output_c1c2_fp32`; it is no longer data-only.
* Three `conv-simple` READY captures are **rejected**, not pending: the device
  output disagrees with the host oracle (1536, 7 and 13 elements respectively).
  Details in `docs/CONV_SIMPLE_FIXTURES.md`.

## 2. Convolution RTL — replay status

| Profile | Case | Icarus | Verilator |
|---|---|---|---|
| 1×1 C8 | `conv_1x1_valid_c8_h5_w5_oc8` | PASS | PASS |
| `VALID` | `conv_3x3_valid_c4_h9_w9_oc4` | PASS | PASS |
| `STRIDE2` | `conv_3x3_stride2_c4_h11_w11_oc4` | PASS | PASS |
| `PAD1_ZERO_FRAME` | `conv_3x3_pad1_zero_frame_c4_h9_w9_oc4` | PASS | PASS |
| `GROUPED_C2` t0 / t1 | `conv_grouped_3x3_c4_h5_w5_oc8_g2_task0/1` | PASS | PASS |
| `SPLIT_OC_C16` t0 / t1 | `conv_splitoc_3x3_c16_h9_w9_oc16_task0/1` | PASS | PASS |
| `DEPTHWISE_C3` | `conv_depthwise_3x3_c3_h11_w28_oc3` | PASS | PASS |
| **conv-simple k3×3 C4 OC16** | `conv_simple_fp16_3x3_c4_h8_w8_oc16` | **PASS** | **PASS** |
| **conv-simple k5×5 C4 OC16** | `conv_simple_fp16_5x5_c4_h8_w8_oc16` | **PASS** | **PASS** |
| **conv-simple k3×3 C16 OC32** | `conv_simple_fp16_3x3_c16_h8_w8_oc32` | **PASS** | **PASS** |
| **conv-simple k1×1 C4 OC16 (FP32)** | `conv_simple_fp16_1x1_c4_h8_w8_oc16` | **PASS** | **PASS** |

The FP32 row is a single-job replay (`tools/conv/run_conv_simple_fp32.py`,
profile 3, `OUTPUT_FP16=0`; receipts
`build/conv-simple-fp32/{iverilog,verilator}-20261108T193215Z`). The complete
4096-byte BO is compared with an explicit `0.001` absolute bound: 63 of 1024
words differ at the last bit, worst deviation 4.77e-7. Byte-exactness is not
claimed there, because the capture's oracle is float64 rounded to float32 and
this RTL accumulates in the NVDLA CACC.

The conv-simple rows run 13 modes each (complete output BO plus six
raw-profile rejections, four memory faults and one second-stream rejection) in
both simulators. The 5×5 and C16 cases only pass once their captured BO
placement (`0x4000`/`0x5000` output) is honoured; the earlier failures were
hardcoded addresses in the bench, not arithmetic.

## 3. Pooling RTL — executing profiles

**All 20 frozen pooling fixtures now execute, each in both simulators**, with
a complete-4096-byte-BO comparison and two negative controls per run:

| Group | Cases |
|---|---|
| FP16 max | valid C8 4×4, padded (−inf) 2×2, C3 tail 2×2 s2, indexed 2×2 s2, global 16×16, **padded 3×3 s2 H4W4** |
| FP16 min | valid C8 4×4 |
| FP16 average | C8 4×4 s1 (atol 0.0625), global C8 3×5, **padded 2×2 s1 H1W1 ×2** |
| INT8 | max/min C16 2×2 s2, **1×1 C32 identity**, **Q16 averages ×2** |
| INT16 | max/min C8 2×2 s2, **Q16 averages ×2** |

The Q16 average rule is documented as **candidate behaviour**: every captured
lane sum is an exact multiple of the area, so truncation toward zero and floor
division are indistinguishable in the data. The leaf divides by the kernel area
and records that the reciprocal form does *not* reproduce the k3×3 captures.
See `docs/PPU_Q16_AVERAGE.md`.

## 4. Elementwise

| Profile group | Evidence |
|---|---|
| `ew-fp16` ADD/SUB/MUL/MAX/NEG | real RK3588 differential, exact at 8 lanes |
| `ew-fp16` FDIV | 1,452 captured lanes match, incl. 20 A/7 one-ULP-low |
| `ew-int` INT8/16/32 | captured vectors, model + RTL suites pass |
| `fdiv-systematic` | 8 class-row matrices pass |

This is the only group with real-silicon differential evidence.

## 5. Endpoint / board

| Layer | State |
|---|---|
| Raw conv cores | 9 profiles + 4 conv-simple profiles, dual-simulator |
| FP32 GEMM page | **exists** — `rk_cmac_gemm_axi` (RKCM), 5 standalone modes + 2 image modes + 1 mailbox mode, all in both simulators; the page is decode-driven, so **one page serves all four frozen GEMM shapes** |
| AXI4 -> halfword bridge | **exists** — `rk_axi_mem_slave`, unit bench PASS |
| Conv descriptor DMA | C4 profiles only |
| Conv AXI-Lite endpoint | **exists** — `rk_conv_simple_axi` (RKCS), 8 modes; all four profiles pass in both simulators, and each profile is now its own image page |
| Pooling AXI-Lite endpoint | **exists** — `rk_ppu_pool_axi` (RKPP), 8 modes, both simulators |
| Host memory bridge | **exists** — `rk_axil_mem_bridge`, unit bench, 8 cases |
| Unmapped-address rejection | **exists** — `rk_axil_error_slave`, always SLVERR |
| Dual-endpoint image (`ypcb_dual_endpoint_top`) | **exists and simulates** — one AXI port, **six** pages (conv FP16 p0, pooling, FP32 GEMM, conv FP32 p3, conv k5 p1, conv C16 p2), host-loaded BOs |
| Dual-endpoint build profile | `fpga/dual/sources.json`, renderer + gates |
| Conv in a top-level design | **yes** — `ypcb_conv_simple_top`, bitstream emitted |
| conv-simple descriptor + core (`rk_conv_simple_core`) | exists, 4 profiles; all four are now separate image pages |
| Pooling raw DMA + 8 FP16 profiles | exists, simulation only |
| Signed-integer k2s2 reducer | exists, dual-simulator |
| INT8 26-QWORD descriptor endpoint | exists, 9 modes, dual-simulator |
| Pooling board image (`ypcb_ppu_i8_top`) | routed **and emitted**: `rk_ppu_i8.bit` |
| Conv board image (`ypcb_conv_simple_top`) | routed **and emitted**: `rk_conv_simple.bit` |
| Build profiles | explicit in `fpga/ppu/sources.json`, `fpga/conv/sources.json`, `fpga/dual/sources.json` |
| Bitstream | **six emitted**, all with `CONFIG_VOLTAGE 1.8` / `CFGBVS GND`. The newest (`...T073000Z`) carries **four** pages and asserts each instance exists. The **six-page** top synthesizes and routes but **FAILED the 50 MHz timing gate** (WNS -1.549 ns, no bitstream) — see "The six-page build: from synthesis failure to timing closure" below |
| FPGA board run | **none** — nothing programmed, no cold boot |
| Host driver | **none** — no driver has run on the card. The pin-free USER2 image now exists as a bitstream; the bare-AXI variant stays unbuilt (no pin budget) |

| Image | Receipt | WNS | WHS | BRAM | Bitstream SHA-256 |
|---|---|---:|---:|---:|---|
| pooling | `build/ppu-image/20261108T170500Z` | +14.633 ns | +0.037 ns | 2 | `1908003f…36a5` |
| conv | `build/conv-image/20261108T171500Z` | +0.412 ns | +0.076 ns | 8 | `cddb583b…8b08` |
| host-drivable (JTAG), two pages | `build/jtag-dual-image/20261109T001500Z` | +0.076 ns | +0.065 ns | 8 | `f53ae24a…b02e1` |
| host-drivable, three pages incl. FP32 GEMM | `build/jtag-dual-image/20261109T043000Z` | +0.141 ns | +0.036 ns | 8 | `f86d4d9c…f31416` |
| host-drivable, four pages incl. FP32 conv | `build/jtag-dual-image/20261109T062000Z` | +0.044 ns | +0.058 ns | 8 | `c849a69c…02061e` |
| **host-drivable, four pages, page-presence gated** | `build/jtag-dual-image/20261109T073000Z` | **+0.044 ns** | **+0.058 ns** | 8 | `73dd0365…94cf7` |
| host-drivable, six pages (many-port arrays) | `build/jtag-dual-image/20261109T120000Z` | **none** | **none** | — | synthesis failed: 73,728-bit many-port store |
| host-drivable, six pages (streaming RAMs) | `build/jtag-dual-image/20261109T180000Z` | **-1.549 ns** | **+0.016 ns** | 19.5 | **no bitstream: timing gate refused** (records core `7ed427c9`; current is `9da3dac4`, so rebuild for a source-matched number) |
| **host-drivable EW (elementwise/simple_add/FDIV), separate image** | `build/host-jtag-preparation/20261109T210015Z-emission/bitstream` | **+0.670 ns** | **+0.053 ns** | 256 | `b373ee70…f59a` |

All six completed runs have 0 failing endpoints, 0 `no_clock` pins and 0
unconstrained internal endpoints. The newest image adds `DPIP-1`/`DPOP-1`/`DPOP-2`
pipelining advisories alongside the existing `CHECK-3`/`REQP-1839` warnings;
none is a blocking severity. The conv image keeps three DRC warnings (`REQP-1839` ×20 on the BRAM
write address, `RTSTAT-10` on two unobserved `error_code` bits, and a `CHECK-3`
rule-limit notice); the pooling image has no DRC findings; the host-drivable
image carries `CHECK-3` and the same `REQP-1839` class, both warnings only.
CFGBVS-1 disappears once the electrical pair is supplied.

Two receipts are deliberately **not** published as evidence:

* `build/jtag-dual-image/20261109T031500Z` wrote a `.bit` but its process was
  stopped before the final report, so its `inputs.json` still says `RUNNING`.
  A `.bit` without a completed gate report is not a receipt.
* `build/jtag-dual-image/20261109T040000Z` and `...T043000Z` are superseded
  builds: the first had only three pages, the second predates the FP32 conv
  page. Their gate reports are real, but they do not describe the current top.

### The six-page build: from synthesis failure to timing closure

`build/jtag-dual-image/20261109T120000Z` was a real Vivado run of the six-page
top and it **failed at `synth_design`**. The error was not a constraint or
timing gate, it was the datapath:

```
ERROR: [Synth 8-3391] Unable to infer a block/distributed RAM for
'weight_store_reg' ... the number of bits (73728) is too large
[dissolveMemorySizeLimit is 65536]
```

`rk_conv_3x3_valid_c4_front` reads `weight_store` **combinationally at many
indices at once** (one read per kernel lane per channel) to build the 8192-bit
`frame_weight` bus. That is a many-port array, so Vivado cannot map it to BRAM
(`RAM has too many ports`), and it falls back to registers. Profile 2's C16
geometry needs `TAPS*WEIGHT_LANES*CHUNKS = 9*16*16*2 = 4608` halfwords =
**73,728 bits**, which is over the dissolve limit, so synthesis stops instead of
spending a quarter of the device on flip-flops.

Measured weight-store sizes per profile:

| Page | Capture | Weight halfwords | Bits | Fits the 65536 dissolve limit |
|---|---|---:|---:|---|
| profile 0 | 3×3 C4 OC16 | 1,152 | 18,432 | yes |
| profile 3 | 1×1 C4 OC16 | 128 | 2,048 | yes |
| profile 1 | 5×5 C4 OC16 | 3,200 | 51,200 | yes, but ~51k LUTs |
| profile 2 | 3×3 C16 OC32 | 4,608 | **73,728** | **no** |

### Round 1: the many-port arrays are gone (synthesis now passes)

`rk_conv_3x3_valid_c4_front` no longer holds a many-port array. Both the weight
BO and the feature window are **single-port block RAMs**, and
`frame_weight`/`frame_data` are registered buses filled one halfword per cycle.
Vivado maps all four conv pages' stores to block RAM:

```
conv_page       input_store_reg 2 K x 16, weight_store_reg 1 K x 16
conv_fp32_page  input_store_reg 2 K x 16, weight_store_reg 128 x 16
conv_k5_page    input_store_reg 2 K x 16, weight_store_reg 3 K x 16
conv_c16_page   input_store_reg 2 K x 16, weight_store_reg 4 K x 16
```

Synthesis now completes. `build/jtag-dual-image/20261109T180000Z` reached
routing with **324,049 nets fully routed** and a clean DRC (`CHECK-3`×2,
`DPIP-1`×12, `DPOP-1`×6, `DPOP-2`×6, `REQP-1839`×20 — all warnings).

### Round 2: it does not close timing at 50 MHz

That same run **failed the timing gate**. Receipt:

| Gate | Value |
|---|---|
| Status | **FAIL**, `bitstream_emitted=false`, `hardware_accessed=false` |
| WNS / TNS | **-1.549 ns** / -160.574 ns |
| Failing endpoints | **244 of 115,597** |
| WHS / THS | +0.016 ns / 0 |
| Slice LUTs | **228,817 (76.63%)** |
| Slice registers | 41,730 (6.99%) |
| Block RAM | 19.5 tiles (2.04%) |
| Worst path | `conv_c16_page/.../stage/data_q_reg[21]` -> `.../arithmetic/cmac/out_groups_reg[121]` |
| Path delay | 21.538 ns: **logic 4.325 ns (20%)**, **route 17.213 ns (80%)**, 52 logic levels |

`rk_frame_stage` did what it was for — the worst path starts at the stage's
output register, not the front's — but the CMAC cell's own combinational work
(32-lane exponent max, the donor multiplier, row sums, per-tag compensation and
a 32-way serial sum) plus the routing needed to reach it is 21.5 ns. With the
device at 76.6% LUT utilisation, 80% of that is routing.

**The six-page image with four separate 512-lane CMAC arrays does not fit 50 MHz.**
The failing endpoint count is 244, not a handful, so this is not a placement
outlier that another seed fixes.

Options, none of them free:

1. **Pipeline `rk_cmac_fp16_cell`.** Split the exponent-max reduction and the
   32-way sum into registered stages and carry valid/tag through them. This
   changes the cell's latency, so every conv and GEMM replay must be re-proven
   byte-for-byte.
2. **Share one CMAC array** between the conv pages with a time-multiplexed
   scheduler instead of four copies. Big architectural change; it also removes
   the 76.6% LUT pressure that makes routing dominant.
3. **Drop the C16 page** and ship five pages. Fewer endpoints failing because
   less logic, but it concedes profile 2 to simulation only.
4. **Lower the clock.** Legitimate but changes the documented 50 MHz contract;
   not done, and not proposed as a shortcut here.

No option was implemented in this turn. The receipt above is the deliverable:
the six-page build is **routed, DRC-clean and timing-refused**, and the exact
failing path is recorded rather than rounded away. See
`docs/CONV_PAGE_SCALING.md`.

### Dual-endpoint image

`ypcb_dual_endpoint_top` is the first host-drivable image: one AXI4-Lite slave
serves a 32 KiB memory window (`0x0000..0x7fff`) and **six** transport pages.

| Page | Address | Identity | Capture |
|---|---|---|---|
| conv FP16 profile 0 | `0x8000` | `0x524b4353` `RKCS` | 3×3 C4 OC16 |
| pooling | `0x9000` | `0x524b5050` `RKPP` | INT8 max k2s2 C16 |
| FP32 GEMM | `0xa000` | `0x524b434d` `RKCM` | all four GEMM shapes (decode-driven) |
| conv FP32 profile 3 | `0xb000` | `0x524b4415` | 1×1 C4 OC16, FP32 out |
| conv k5 profile 1 | `0xc000` | `0x524b4416` | 5×5 C4 OC16 |
| conv C16 profile 2 | `0xd000` | `0x524b4417` | 3×3 C16 OC32 |

`0xe000` and above is an explicit SLVERR. The host loads the frozen BOs through
the memory window (`rk_axil_mem_bridge`, one 32-bit access -> two halfword
transactions), submits through a page, and reads the complete output BO back.

Each page is a **separate instantiation**, not a run-time profile switch: the
conv geometry is an elaboration parameter. The GEMM page is the exception —
`rk_cmac_profile` derives rows/ai/ao from the command stream, so one page serves
`gemm_m2_n2_k1`, `gemm_m1_n16_k32`, `gemm_m2_n16_k32` and `gemm_m4_n32_k64`
with no extra LUTs.

`tools/dual/run_dual_endpoint.py` replays **nine** modes (0-8). Modes 1 and 2
compare the entire captured BO; mode 3 asserts the cross-page exclusion while a
conv job runs; modes 4-5 do the same for the FP32 GEMM page; mode 6 runs the
FP32 conv profile on `0xb000`; modes 7-8 run conv profiles 1 and 2 on `0xc000`
and `0xd000`. The GEMM case is selectable (`--gemm-case`). See
`docs/DUAL_ENDPOINT_IMAGE.md`, `docs/CONV_FP32_PAGE.md` and
`docs/GEMM_FP32_AXI_PAGE.md`.

A full Vivado run of the current top (`build/dual-image/20261108T134500Z`)
reached route with **WNS +0.260 ns / WHS +0.055 ns, 8 × RAMB36, 46,819 LUTs,
19,972 registers, 0 DSPs, 0 failing endpoints**, then stopped before a
bitstream on `NSTD-1`/`UCIO-1`: 152 of 156 logical ports are the 32-bit AXI
slave, and no board pin budget for it exists. **No bitstream exists for this
image, and none should be invented.** Use the pin-free successor instead:
`ypcb_jtag_dual_top` over the USER2 mailbox is routed and emitted —
see `docs/JTAG_DUAL_IMAGE.md`.

## 6. Verification run just now

```
python3 -m unittest tests.test_dual_endpoint_contract    -> Ran 61 tests  OK
python3 -m unittest discover -s tests/conv  -p 'test_*contract.py'  -> Ran 60 tests  OK
python3 -m unittest discover -s tests/ppu_pooling -p 'test_pool_*contract.py'
                                                          -> Ran 106 tests OK
python3 -m unittest discover -s tests/cmac -p 'test_*contract*.py'
                                                          -> Ran 20 tests  OK
make axil-mem-bridge-test   -> PASS AXI_MEM_BRIDGE responses=14
make jtag-axil-bridge-test  -> PASS JTAG_AXIL_BRIDGE sequences=9
make cmac-fp32-writer-test  -> PASS CMAC_FP32_WRITER writes=6 (Icarus + Verilator)
make cmac-output-fp32-test  -> PASS CMAC_OUTPUT_FP32 writes=6 (Icarus + Verilator)
make cmac-gemm-fp32-test     -> 4/4 GEMM fixtures PASS (Verilator)
make cmac-gemm-fp32-four-state-test -> 4/4 GEMM fixtures PASS (Icarus)
make conv-simple-fp32-test   -> profile 3 PASS in both simulators
make gemm-fp32-axi-test     -> 5/5 modes PASS (Verilator), k=1 byte-exact
make gemm-fp32-axi-four-state-test -> 5/5 modes PASS (Icarus)
make generated-check        -> pooling demo ROM matches the frozen capture
git diff --check           -> clean
```

Dual-endpoint replay (`tools/dual/run_dual_endpoint.py`) on the **six-page**
top: all nine modes (0-8) have **PASS** Verilator receipts
(`build/dual-endpoint/verilator-20261109T034423Z` modes 0-6,
`...verilator-20261109T031949Z` modes 7-8). Their recorded **top** hash matches
the file on disk, but the recorded `rk_conv_3x3_valid_c4_front.sv`,
`rk_frame_stage.sv` and `rk_conv_simple_core.sv` hashes predate the streaming
front and the stage, so they are **stale for the current RTL** and must be
regenerated. The Icarus nine-mode replay was started and abandoned when the
server restarted; **no Icarus receipt is claimed**, and older trees were deleted
rather than carried forward.

Mode 6 compares the complete 4096-byte BO with its explicit `0.001` bound (63 of
1024 words differ at the last bit, worst 4.77e-7). Modes 7-8 compare the complete
4096-byte BO at the capture's own output base (`0x4000` and `0x5000`) and are
byte-exact.

USER2-mailbox replay (`tools/host/run_jtag_dual.py`) on the pin-free top:
**five modes PASS in Verilator** on the **four-page** image
(`build/jtag-dual/verilator-20261109T013805Z`, modes 0-4), plus a selectable-GEMM
mode-3 run (`...T020931Z`, `gemm_m2_n16_k32`). Those receipts record a real
`Verilator 5.048` version string and source hashes before/after the run.
Mailbox modes 5 and 6 (conv profiles 1 and 2 on `0xc000`/`0xd000`) also
**PASS in Verilator**, with real tool versions and matching top hashes
(`...verilator-20261109T034146Z` mode 5, `...verilator-20261109T040013Z`
mode 6). The first mode-6 attempt failed on a **bench defect**, not RTL: the
mailbox bench's scratch arrays were fixed at 2048 words and profile 2's weight
BO is 2304; they are now 4096.

Mode 1 is a conv job loaded entirely through 64-byte frame writes with the
**complete 4096-byte BO** compared back (195 frames); mode 2 is the same for
pooling (212 frames); mode 3 is the FP32 GEMM job (280 frames); mode 4 is the
FP32 conv profile-3 job (175 frames, explicit `0.001` bound). Mode 0 covers page
identities, word/block round trips, misaligned-block refusal and unmapped-page
SLVERR + quarantine.

Conv endpoint sweep (`tools/conv/run_conv_simple_axi.py`): **8/8 modes pass in
both simulators for the three FP16 endpoint profiles**
(`build/conv-axi/iverilog-20261108T150115Z-{0,1}`,
`build/conv-axi/iverilog-20261108T163358Z-2`,
`build/conv-axi/verilator-20261108T150115Z-{0,1,2}`). The C16 run needed the
runner's wall-clock cap raised from 900 s to 7200 s; it was a timeout, never a
numerical failure.

The **FP32 endpoint profile (3)** is 8/8 in Icarus
(`build/conv-axi/iverilog-20261108T194552Z-3`). Its Verilator leg was stopped
after 3 of 8 modes, so that partial tree was deleted and **no Verilator receipt
is claimed for the FP32 endpoint** until a complete run exists.
Pooling endpoint sweep (`tools/ppu/run_pool_axi.py`): 8 modes pass in both.

GEMM FP32 replay (`tools/cmac/run_gemm_fp32.py`): **all four frozen
`conv-gemm-vendor` fixtures pass in both simulators**, each comparing the
complete 4096-byte output BO. Latest complete pair of sets:
`build/cmac-gemm-fp32/iverilog-20261108T195133Z-*` and
`build/cmac-gemm-fp32/verilator-20261108T200138Z-*`. The k=1 case is byte-exact
(worst deviation 0); the k=32 and k=64 cases carry the family's declared `0.1`
bound and measure 1.9e-6, 1.9e-6 and 1.27e-4.

## 7. Ordered remaining work

| # | Gap | Size |
|---|---|---|
| 1 | Conv + pooling AXI endpoints | **done** — both pages, 8 modes, dual-simulator |
| 2 | Host-drivable dual image | **done as a bitstream** via the pin-free USER2 wrap; the bare-AXI variant stays unbuilt |
| 3 | Physical host transport | **done to a bitstream** — `rk_jtag_axil_bridge` + `ypcb_jtag_dual_top`; Verilator replays load both BOs through frames and compare the complete output; Vivado emitted `rk_jtag_dual.bit` |
| 4 | `conv-gemm-vendor` GEMM / FP32 / vendor-BY_K RTL | **GEMM FP32 leaf done**: decoder variant, FP32 tail, FP32 address mode; 4/4 frozen GEMM fixtures pass in both simulators. Two BY_K cases and one multitask depthwise case still need a separate datapath |
| 5 | conv-simple: 3 device/host-disagreement captures | **3 captures rejected**; needs capture investigation, not RTL. The FP32 capture now executes |
| 6 | Pooling leaves | **done** — all 20 fixtures execute in both simulators |
| 7 | Board run, cold boot, PCIe observation | **none** — this is the only remaining step that needs the card and explicit authorization |
| 8 | Audited release gate: `CONFIG_VOLTAGE`/`CFGBVS` pair is donor-derived, not measured on this card | release gate |
| 9 | Six-page bitstream | **FAILED timing**: routed and DRC-clean, WNS -1.549 ns on 244/115,597 endpoints. Worst path is the C16 CMAC cell output (`stage/data_q` -> `cmac/out_groups`), 21.5 ns with 80% route at 76.6% LUT utilisation. Four 512-lane CMAC arrays do not fit 50 MHz |

The honest answer to "can it run on FPGA?" is **not yet observed**. Six
bitstreams exist, and the newest emitted one is the **four-page** image; the
six-page top synthesizes and routes but **fails 50 MHz timing**, so it has no
bitstream. Nothing has been programmed, no cold boot was measured. The corpus is
covered much more broadly in **simulation** - every frozen conv-simple profile,
all four GEMM shapes and all 20 pooling fixtures replay - but simulation is not
FPGA execution.

What remains between this tree and "all examples run on FPGA":

1. **All four conv-simple profiles are now image pages**: profile 0 at
   `0x8000`, profile 3 at `0xb000`, profile 1 at `0xc000`, profile 2 at
   `0xd000`. The GEMM page at `0xa000` is decode-driven and serves **all four
   frozen GEMM shapes**. Dual modes 0-8 and mailbox modes 0-6 have Verilator
   PASS receipts, but those receipts predate the streaming front and the frame
   stage; they are stale and must be regenerated.
2. `ypcb_dual_endpoint_top` has **six** pages now. Its bare-AXI variant still
   cannot become a bitstream (no pin budget); the JTAG USER2 image is the
   buildable form.
3. Scaling by adding pages has now been **measured and found not to close**.
   The four-page image already used **96,749 LUTs (32.4%)** with only
   **+0.044 ns WNS**. The six-page streaming-RAM design reaches placement and
   routing but misses 50 MHz at **WNS -1.549 ns** (244 endpoints, 76.6% LUTs).
   See `docs/CONV_PAGE_SCALING.md`; four separate 512-lane CMAC arrays do not
   fit the period, so the fix is architectural (pipeline the cell or share one
   array), not another page.
4. The three vendor-BY_K conv cases have no RTL at all; the four GEMM cases
   do, and pass through the page.
5. Three conv-simple and three conv-gemm-vendor captures are rejected because
   the device contradicts the host oracle. That is a capture-integrity
   question, not an RTL one.
6. The image still serves seven selected jobs, not the whole corpus. Pooling
   is one capture per image; only the GEMM page is multi-shape.
7. Programming the card and reading a cold-boot result requires an explicit
   instruction and an audited target. Nothing in this tree touches hardware.
| O2c | **OP DISPATCHER INTEGRATION — THREE REAL BUGS FOUND AND FIXED 2026-11-12.** (A) `desc_ready` is a SEQUENCER OUTPUT but was also driven by a constant → Vivado **CRITICAL WARNING 8-6859/8-6858**, and 8-6858 means the constant wins so the sequencer's real output was DISCARDED. **Verilator reported MULTIDRIVEN: 0** — lint and synthesis do not check the same properties. (B) the dispatcher received an ABSOLUTE address while its register decode is page-relative, so **no RKOP register could ever be written** (bench: `addr=00020010 status=00`). (C) the arbiter grant dropped **mid-transaction** when the sequencer deasserted awvalid after its handshake, so the response mux flipped owner and the host re-read a STALE response (diagnostic: `seq_got=001f seq_want=0020`). All three fixed. Two stale "0x0002_0000 is unmapped" assertions (scaffold bench + `UNIFIED_TOP_PROBES`) were **updated with reasons** and positive dispatch-page probes added. **New fast verification path discovered:** `-DUNIFIED_TOP_PROBES` runs in seconds → `UNIFIED_TOP_PROBES PASS probes=28 holes=7 PAGE_MASK=111111111` (vs the 10-minute mailbox bench). Elaboration clean, UNOPTFLAT 0, synthesis CRITICAL WARNINGs now 0. **Bitstream with the dispatcher still does not exist** — clean rebuild `unified-disp4-…` in flight. `build/unified-image/DISPATCHER_INTEGRATION_BUGS_20261112.md` | engineering |
| O2b | **OP DISPATCHER — INTEGRATED into `ypcb_unified_top` 2026-11-12.** `PAGE_MASK` widened 8→**9 bits** (`BIT_DISPATCH=8`), new `T_DISPATCH` target, `0x0002_0000` decoded to the RKOP dispatch page, dispatcher+sequencer instantiated, and a **2:1 latched-grant AXI-Lite arbiter** (JTAG bridge `b_*` vs sequencer `seq_*`) feeding the existing transaction sequencer as `vh_*` — so the decode, the page routing and every proven engine page are behaviourally untouched. **Elaborates clean, `verilator -Wall` UNOPTFLAT = 0, MULTIDRIVEN = 0, no dangling dispatcher signals.** Scaffold bench hole 0 PASS (`pages=6 hole=0 frames=32 checks=53`). Four real bugs fixed during integration: MULTIDRIVEN on `eng_start_ready[0]` (sequencer `desc_ready` is not a start-ack); `decode()` still 8-bit after the 9-bit widening (would have silently dropped the dispatch bit); dead `s_axil_*` nets; and the scaffold bench's hole-0 SLVERR assertion, which MOVED to `0x0002_2000` with the reason recorded. **NOT yet in a bitstream** — full 7-hole sweep and the Vivado rebuild are still outstanding; `530547a7…` is the previous image. `build/unified-image/OP_DISPATCHER_INTEGRATED_20261112.md` | engineering |
| O2a | **OP DISPATCHER — BUILT, PROVEN end-to-end in BOTH simulators, NOT YET IN THE IMAGE.** `rtl/rk_op_dispatch.sv` (descriptor page RKOP at `0x0002_0000`: OP → engine slot, 8 refusal codes, one-job-at-a-time) + `rtl/rk_op_dispatch_sequencer.sv` (issues the selected page's own 4 launch registers over AXI). `tests/merged/test_op_dispatch.py` (5 tests, 56 checks: routing, verbatim passthrough, every refusal) and `tests/merged/test_op_dispatch_integration.py` (4 tests, 11 checks: **ONE descriptor → REAL EW page → job runs → output = 9.0**). Six real defects found by these benches (level-driven start restarting engines forever; OKAY on a refused submit; undriven sequencer AXI responses looping step 0 1000×; dead-stubbed EW slot hiding the real job; 3k-clock wait for a 49k-clock job; hand-built BO that wrote nothing). **Integration into `ypcb_unified_top` was attempted and REVERTED** — the sequencer's AXI master needs a single-mux page-bus injection plus engine busy/done aggregation; my per-page attempt produced multiple drivers of `seq_awready`. The top is back to its gate-clean state (0 UNOPTFLAT) and the bitstream is untouched. `build/unified-image/OP_DISPATCHER_20261112.md` | engineering |
| O1cG | **EW-FP16/FDIV EXECUTES end-to-end — PROVEN 2026-11-12, 62/62 cases in BOTH simulators.** New bench `tests/tb_ew_page.sv` + runner `tools/merged/run_ew_page_corpus.py` + stager `tools/merged/stage_ew_page_case.py`, wiring page → adapter → aperture → rk_bram exactly as the top does, staging through the real host port and comparing to the frozen reference. `ew-fp16` **54/54 PASS** (104 runs exact, 4 runs the DOCUMENTED one-ULP-low `RK_FDIV_3G_RNE` behaviour per docs/INTERFACE.md:107), `fdiv-systematic` **8/8 PASS** (no binary oracle: jobs execute, no numeric claim). Five real bugs found to get there (rready/bready sequencing; `regcmd_index` is a QWORD index; `START_AMOUNT` is a QWORD count — using words faulted the DMA with code 3; command-BO staging truncation; output readback truncation). Permanent gate `tests/merged/test_ew_page_execution.py` (4 tests OK). `build/unified-image/EW_EXECUTION_EVIDENCE_20261112.md` | engineering |
| O1cF | **EW adapter — INTEGRATED into the unified top 2026-11-12.** `rtl/rk_ew_axi_bridge.sv` (29/29 both sims) now replaces BOTH tie-offs in `fpga/ypcb_unified_top.sv`: the EW page's `m_axi_*` channels are real nets and the aperture's `engine_*` port is connected. **No EW job has been executed end-to-end through the unified image yet** — that is the next evidence step. | engineering |
| O1c | **EW AXI→engine adapter EXISTS (2026-11-12), not yet integrated.** `rtl/rk_ew_axi_bridge.sv` (438 lines, sha `bd11b560…c786`), additive, no proven module edited. Bench against the REAL aperture + REAL `rk_bram`: **29/29 checks, 0 failures in Icarus 14.0 AND Verilator 5.055**; adapter lints 0 warnings. Contract derived from `rk_axi_mem` (the inverse converter): beat stride 64 B, lane stride 2 B, partial halfword strobe = explicit SLVERR, holes = SLVERR while still consuming all W beats, bounded watchdog. **Not in any built image yet**, so the EW memory path still dead-ends. `build/ew-adapter/EW_AXI_BRIDGE_RESULT_20261112.md` | engineering |
| O1dF | **`rk_ew_axi` `busy` output — ADDED 2026-11-12.** `output logic busy; assign busy = core_busy;` — purely additive, it exposes existing state (`core_busy` is `rk_ew_dma.busy`, the fetch+execute window). Now wired as `page_busy` in BOTH `ypcb_image_b_top` and `ypcb_unified_top`, giving the aperture the two-way handshake the proven ew-int page uses. **Zero combinational loops** (`verilator -Wall` UNOPTFLAT = 0). | engineering |
| O1d | **`rk_ew_axi` needs one new output: `busy`.** It exports only `irq`; its internal `core_busy` already exists (`rk_ew_axi.sv:56`) and is the correct signal for `rk_ew_aperture.page_busy`. Feeding the aperture's own `busy` back is a combinational loop — **Image B did exactly that** and the unified top removed it. Minimal proposed addition (`output logic busy; assign busy = core_busy;`) is **NOT applied** — needs a reviewed decision. Precedent: `rk_ew_int_page_axi` drives `page_busy` from its own FSM (`:198`) | engineering + user decision |
| O1e | **RESOLVED 2026-11-13 — the op dispatcher now exists IN the image and its page decodes.** `rtl/rk_op_dispatch.sv` + `rtl/rk_op_dispatch_sequencer.sv` are instantiated in `ypcb_unified_top`, and the current bitstream `0180fb41…` binds `PAGE_MASK=9'b111111111` with `op_dispatch` in `required_pages`, so `0x0002_0000` routes to `T_DISPATCH` (`unified-disp7-…/vivado.log:176`, `vivado-stdout.log:18,2784`). Limit: one descriptor per engine slot, and FINDINGS 6/7 are open (Section N3). Historical spec: `build/unified-image/UNIFIED_TOP_REPORT_20261112.md` §8 | engineering |
| O2 | conv `CVT_CON0` / taps>1 weight-layout selector (contract change) | engineering |
| O3 | conv-fp16 9th fixture promotion (reviewed freezer) | engineering |
| O4 | Harnesses for A / B / pooling-corpus do not exist; only the six-page and EW images have harnesses | engineering |
| O8 | **DUAL TRANSPORT (JTAG + PCIe): RTL PROVEN 13/13 in BOTH simulators. A PCIe-bearing DESIGN now synthesises, places, ROUTES and passes DRC — but FAILS TIMING inside the XDMA IP and NO bitstream was emitted.** Measured per-clock slack: **all project clocks pass** (`sys_clk` +10.927, `pcie_refclk` +9.029, `xdma_aclk` +0.860, `jtag_tck` +156.963 ns); the failures are **XDMA-internal** — `userclk2` **−1.144 ns / 163 endpoints** and `userclk1` −0.046 ns / 1. This is a KNOWN PCIe-IP property documented in the reference tree (create_project.tcl:186-187 'r150m: userclk2 −0.176 ns', mitigation = an XDMA pblock), which has now been added to the build script; whether it closes is being measured. `build/pcie-image/DUAL_TRANSPORT_BUILD_ATTEMPT1_20261112.md` New additive RTL `rtl/rk_axil_cdc.sv` (xdma_aclk→sys_clk AXI-Lite crossing) + `rtl/rk_axil_dual_transport.sv` (JTAG>PCIe arbiter onto ONE register slave); `fpga/ypcb_pcie.xdc` (PCIe pins from vendor XDC: refclk J8, PERST Y26, GTXE2 lanes X0Y23..X0Y16); fresh XDMA OOC checkpoint `build/pcie-image/xdma-ooc/run-3/components/xdma_ooc.dcp` (8,996,772 B, sha `38cb932a…`), generated from the installed `xdma_v4_2` IP because the repo's pinned external DCP is absent. Measured XDMA cost: **18,904 LUTs / 21,013 regs / 23.5 BRAM / 8 GT lanes**, so unified+PCIe is **~84.9 % LUTs, ~93.2 % slices** (fits, tight). NOT proven: no PCIe-bearing bitstream, no link training, no BAR enumeration, XDMA `M_AXI` DMA master not connected, `iic_pcie_*` unconstrained. `build/pcie-image/DUAL_TRANSPORT_RTL_EVIDENCE_20261112.md` | engineering + user (needs card in a PCIe slot) |
| O5 | No image or harness demonstrates the `ew-fp16` **54** or `fdiv-systematic` **8** bundle cases on FPGA — the EW harness drives 9 *production backend* captures with **zero name overlap** | engineering |
| O6 | Verilator pin ≥5.048 needed on this host (or a reviewed version-guard in `vendor.vlt`) | engineering |
| O7 | `build/verif/frozen_hashes.json` absent → freeze figures not re-auditable here | engineering |

**No board has ever been programmed or observed.** Every receipt on this host
records `hardware_accessed=false`.

---

## 2026-11-10/11 current status (supersedes the dated rows below where they conflict)

Updated 14:10 HKT. The sections after this one are the 2026-11-09 long-form
snapshot; this block is the current state. Live: the runtime-engine equivalence
verdict run is executing (long, ~35 min so far) on a cool host window.

### A. Objective-level status ("run all ~/rk3588/examples on the FPGA")

| Definition-of-done item | State |
|---|---|
| Every captured example has an executing command stream / page or leaf | **Partial, much improved**: conv-simple 4/4 in adopted image; pooling 19/19 replay through the pooling-corpus image (Icarus+Verilator PASS, bitstream deferred by cooling); GEMM 4/4 in image; conv-fp16 9/9 live-verified (defined-lane) and runtime-decoded engine prototype at equivalence-verdict stage; EW families covered by the emitted EW image; ew-int / vendor-ABI / dtype-shape cases explicitly unsupported |
| One bitstream carries needed pages, closes timing/DRC, SHA recorded | **Two emitted**: six-page `20261109T160627Z` (PASS, WNS +3.952, SHA `81eef4cd…4d39`) and EW image `host-jtag-preparation/20261109T210015Z-emission` (PASS, WNS +0.670, SHA `b373ee70…f59a`). Pooling-corpus image: design+dual-sim PASS, bitstream deferred (thermal); merged single-image plan written (`docs/MERGED_IMAGE_PLAN.md`, D1-D5 decided) |
| Image programmed onto an audited board | **No** — nothing programmed/flashed, `hardware_accessed=false`; DLC10 cable not attached |
| Examples submitted/read back/compared on hardware | **No** — FPGA board session awaits cable + user authorization (RK3588 live differential is separate silicon evidence) |

### B. Real-silicon (RK3588) differential status

| Item | State |
|---|---|
| Live capture corpus | 122/122 READY captured across 7 families |
| P0 image-corpus verification | Complete: 8 locked jobs / 35 case-runs; conv-simple 4/4, pooling 1/1, GEMM 3/4 exact + 1 within 9.54e-7; live SHA == frozen captures |
| P1 family-wide differential | **38/38 READY PASS** (conv-fp16 9/9 defined-lane exact; conv-gemm-vendor 10/10; pooling 19/19); one class-D padding non-determinism documented |
| P2 live differential + probes | **ew-fp16 54/54 complete-BO exact** (donor oracle 52/54; exactly the 20 documented A/7 one-ULP lanes), determinism **5/5 byte-identical** across separate lock windows, boundary probes reproduce only the documented class-D blockers |
| FDIV differential | **Closed 1,452/1,452 captured lanes** live-verified vs capture + three-guard-bit model |
| Race control | Single owner, `flock -x -w 900`, one runner, fresh dirs, hashes both ways — no violations |

### C. RTL / image / engine workstreams

| Workstream | State |
|---|---|
| Six-page adopted image | PASS + bitstream `81eef4cd…4d39`; replay matrix partially refreshed (vendor 16/16, dual 0-5, mailbox 0) |
| CMAC cell/array timing fix (option A) | Done; proofs PASS; 50 MHz closed |
| EW image (elementwise/simple_add/FDIV) | **Emitted** `b373ee70…f59a` (WNS +0.670, 6,157 LUTs), admission `SOURCE_INTACT_REVIEW_PENDING` (human reviewer); FDIV audited end-to-end |
| Pooling-corpus image (19 fixtures) | **Design frozen**; Icarus+Verilator 19/19 PASS; **D2 measured whole-image synth: 110,107 LUTs (36.87 %), 33,044 regs, 8 RAMB36** (2.4× the labelled pre-synth estimate — two expensive leaves page0/page3 were never sampled; OOC method validated); full build queued; hotspots page0 55.3k/page3 11.9k noted as future optimisation only. Image B budget ~120k (40 %), ample headroom |
| Runtime-decoded conv engine | **FULLY VERIFIED** (leg A 3/3 PASS byte-exact; leg B 51/51 controls); **D1 measured: 167,858 LUTs (56.2 %), 29,664 FFs, 12 BRAM, 15 DSP** with additive C16xK16 engine (-49.9 % vs 335k prototype); frozen production files untouched (518/518); **two-image split adopted** (Image A conv+GEMM ~176k; Image B pooling+EW ~40-45k); next: parameterised leg A/B hash-bound re-run → S1 page attach → builds in cool windows |
| Multi-image deployment | Documented (`BOARD_RUN_PREP.md` §15-17); **85 offline host tests OK**; two pinned fail-closed replay harnesses + operator runbook; EW inventory filled; pooling pending bitstream |
| Two-image split (S1/S3 scaffolding) | **Adopted** after D1: Image A = runtime conv + GEMM (~176k LUTs), Image B = pooling band + EW FP16/FDIV + ew-int (~40-45k). Image A top/profile/renderer/REF_NAME gates + ABI bench PASS + replay plan (15 fixtures/796 QWORDs, PLAN_READY). Image B top/profile/renderer scaffolded; **ew-int page-form complete**: 4-bank 16 KiB aperture audit PASS, RKEI page + aperture RTL, 15/15 both-sim BO replays + 8 negatives PASS, ABI STATUS correction pending profile fix; 50+ merged offline tests. Gates: conveng GREEN + wrapper → S1 replays; ewint refs flip + S3/S4 replays; builds in Lead-scheduled cool windows |
| Host power/thermal | New charger fixed brownouts; guard **v4.3** (sustained median 97 °C / instant 104 °C / streak 101×2 — temporary for shared host); shared cooperative heavy lock + gate documented (`docs/HOST_SHARED_LOCK.md`) |
| Shared host coordination | **Done**: one lock `/tmp/rknpu-heavy.lock`, shared gate `/tmp/rknpu-heavy-gate.sh` (sustained <72 °C, pin/quota, log), FIFO fairness; `foreign_hold` SIGSTOP only as fallback |

### D. Verification matrix (FINAL-freeze source-hash bound)

| Leg | State |
|---|---|
| Vendor conv 8 cases × 2 simulators | **16/16 PASS** |
| Dual-endpoint (six-page image) | modes **0-5 PASS**; mode 6 aborted ×4 (all thermal/foreign-load interruptions, excluded); modes 7-8 pending |
| USER2 mailbox | mode 0 PASS; modes 1-2 pending; 3-6 deferred |
| Conv-simple standalone 4 profiles | queued behind priority legs |
| Contract suites | 247 image/conv/ppu/cmac tests OK; `make generated-check` OK; frozen manifest 518/518 |
| Runtime-engine equivalence | decoder 13/13 PASS; replay verdict in progress (frame-stream + full-image compare) |

### E. Open blockers / decisions

| Item | Owner |
|---|---|
| DLC10 cable attached + explicit authorization for volatile load | **user** |
| Host cooling marginal + shared TPU/openTPU/ladder load; cooperative lock now in place, TPU side to adopt `/tmp/rknpu-heavy-gate.sh` | user + both projects |
| Runtime-engine equivalence verdict → leg B controls → area estimate (D1) | conveng (running) |
| verif mode-6/7/8 + mailbox 1-2; conv-simple | verif |
| Pooling exact fit + Icarus receipt refresh + full build (cool window needed) | share |
| Merged-image staged build (D1-D4 decisions recorded; needs cooling + area numbers) | timing/Lead |

## 1. Capture corpus and fixture coverage

Checked against the family manifests under
`build/rk3588-example-captures/` and the fixtures under `tests/`.

| Capture family | READY | BLOCKED | Fixtures pinned | Missing |
|---|---:|---:|---|---|
| `ew-fp16` | 54 | 0 | vectors + fixtures | 0 |
| `ew-int` | 15 | 3 | vectors | — |
| `pooling` | 19 | 2 | **19 / 19 READY** (+1 source-derived) | **0** |
| `fdiv-systematic` | 8 | 0 | vectors | 0 |
| `conv-fp16` | 9 | 5 | **9 / 9** | **0** |
| `conv-gemm-vendor` | 10 | 3 | **7 frozen** | **3 rejected** |
| `conv-simple` | 7 | 5 | **4 frozen, all executing** | **3 rejected** |

Notes that the counts above hide:

* The 20th pooling fixture, `fp16_max_k16s16_c8_h16w16`, is source-derived
  rather than captured; all 19 READY captures are frozen.
* All four frozen `conv-simple` captures now execute. The fourth,
  `conv_simple_fp16_1x1_c4_h8_w8_oc16`, has FP32 device output and runs through
  profile 3 plus `rk_conv_output_c1c2_fp32`; it is no longer data-only.
* Three `conv-simple` READY captures are **rejected**, not pending: the device
  output disagrees with the host oracle (1536, 7 and 13 elements respectively).
  Details in `docs/CONV_SIMPLE_FIXTURES.md`.

## 2. Convolution RTL — replay status

| Profile | Case | Icarus | Verilator |
|---|---|---|---|
| 1×1 C8 | `conv_1x1_valid_c8_h5_w5_oc8` | PASS | PASS |
| `VALID` | `conv_3x3_valid_c4_h9_w9_oc4` | PASS | PASS |
| `STRIDE2` | `conv_3x3_stride2_c4_h11_w11_oc4` | PASS | PASS |
| `PAD1_ZERO_FRAME` | `conv_3x3_pad1_zero_frame_c4_h9_w9_oc4` | PASS | PASS |
| `GROUPED_C2` t0 / t1 | `conv_grouped_3x3_c4_h5_w5_oc8_g2_task0/1` | PASS | PASS |
| `SPLIT_OC_C16` t0 / t1 | `conv_splitoc_3x3_c16_h9_w9_oc16_task0/1` | PASS | PASS |
| `DEPTHWISE_C3` | `conv_depthwise_3x3_c3_h11_w28_oc3` | PASS | PASS |
| **conv-simple k3×3 C4 OC16** | `conv_simple_fp16_3x3_c4_h8_w8_oc16` | **PASS** | **PASS** |
| **conv-simple k5×5 C4 OC16** | `conv_simple_fp16_5x5_c4_h8_w8_oc16` | **PASS** | **PASS** |
| **conv-simple k3×3 C16 OC32** | `conv_simple_fp16_3x3_c16_h8_w8_oc32` | **PASS** | **PASS** |
| **conv-simple k1×1 C4 OC16 (FP32)** | `conv_simple_fp16_1x1_c4_h8_w8_oc16` | **PASS** | **PASS** |

The FP32 row is a single-job replay (`tools/conv/run_conv_simple_fp32.py`,
profile 3, `OUTPUT_FP16=0`; receipts
`build/conv-simple-fp32/{iverilog,verilator}-20261108T193215Z`). The complete
4096-byte BO is compared with an explicit `0.001` absolute bound: 63 of 1024
words differ at the last bit, worst deviation 4.77e-7. Byte-exactness is not
claimed there, because the capture's oracle is float64 rounded to float32 and
this RTL accumulates in the NVDLA CACC.

The conv-simple rows run 13 modes each (complete output BO plus six
raw-profile rejections, four memory faults and one second-stream rejection) in
both simulators. The 5×5 and C16 cases only pass once their captured BO
placement (`0x4000`/`0x5000` output) is honoured; the earlier failures were
hardcoded addresses in the bench, not arithmetic.

## 3. Pooling RTL — executing profiles

**All 20 frozen pooling fixtures now execute, each in both simulators**, with
a complete-4096-byte-BO comparison and two negative controls per run:

| Group | Cases |
|---|---|
| FP16 max | valid C8 4×4, padded (−inf) 2×2, C3 tail 2×2 s2, indexed 2×2 s2, global 16×16, **padded 3×3 s2 H4W4** |
| FP16 min | valid C8 4×4 |
| FP16 average | C8 4×4 s1 (atol 0.0625), global C8 3×5, **padded 2×2 s1 H1W1 ×2** |
| INT8 | max/min C16 2×2 s2, **1×1 C32 identity**, **Q16 averages ×2** |
| INT16 | max/min C8 2×2 s2, **Q16 averages ×2** |

The Q16 average rule is documented as **candidate behaviour**: every captured
lane sum is an exact multiple of the area, so truncation toward zero and floor
division are indistinguishable in the data. The leaf divides by the kernel area
and records that the reciprocal form does *not* reproduce the k3×3 captures.
See `docs/PPU_Q16_AVERAGE.md`.

## 4. Elementwise

| Profile group | Evidence |
|---|---|
| `ew-fp16` ADD/SUB/MUL/MAX/NEG | real RK3588 differential, exact at 8 lanes |
| `ew-fp16` FDIV | 1,452 captured lanes match, incl. 20 A/7 one-ULP-low |
| `ew-int` INT8/16/32 | captured vectors, model + RTL suites pass |
| `fdiv-systematic` | 8 class-row matrices pass |

This is the only group with real-silicon differential evidence.

## 5. Endpoint / board

| Layer | State |
|---|---|
| Raw conv cores | 9 profiles + 4 conv-simple profiles, dual-simulator |
| FP32 GEMM page | **exists** — `rk_cmac_gemm_axi` (RKCM), 5 standalone modes + 2 image modes + 1 mailbox mode, all in both simulators; the page is decode-driven, so **one page serves all four frozen GEMM shapes** |
| AXI4 -> halfword bridge | **exists** — `rk_axi_mem_slave`, unit bench PASS |
| Conv descriptor DMA | C4 profiles only |
| Conv AXI-Lite endpoint | **exists** — `rk_conv_simple_axi` (RKCS), 8 modes; all four profiles pass in both simulators, and each profile is now its own image page |
| Pooling AXI-Lite endpoint | **exists** — `rk_ppu_pool_axi` (RKPP), 8 modes, both simulators |
| Host memory bridge | **exists** — `rk_axil_mem_bridge`, unit bench, 8 cases |
| Unmapped-address rejection | **exists** — `rk_axil_error_slave`, always SLVERR |
| Dual-endpoint image (`ypcb_dual_endpoint_top`) | **exists and simulates** — one AXI port, **six** pages (conv FP16 p0, pooling, FP32 GEMM, conv FP32 p3, conv k5 p1, conv C16 p2), host-loaded BOs |
| Dual-endpoint build profile | `fpga/dual/sources.json`, renderer + gates |
| Conv in a top-level design | **yes** — `ypcb_conv_simple_top`, bitstream emitted |
| conv-simple descriptor + core (`rk_conv_simple_core`) | exists, 4 profiles; all four are now separate image pages |
| Pooling raw DMA + 8 FP16 profiles | exists, simulation only |
| Signed-integer k2s2 reducer | exists, dual-simulator |
| INT8 26-QWORD descriptor endpoint | exists, 9 modes, dual-simulator |
| Pooling board image (`ypcb_ppu_i8_top`) | routed **and emitted**: `rk_ppu_i8.bit` |
| Conv board image (`ypcb_conv_simple_top`) | routed **and emitted**: `rk_conv_simple.bit` |
| Build profiles | explicit in `fpga/ppu/sources.json`, `fpga/conv/sources.json`, `fpga/dual/sources.json` |
| Bitstream | **six emitted**, all with `CONFIG_VOLTAGE 1.8` / `CFGBVS GND`. The newest (`...T073000Z`) carries **four** pages and asserts each instance exists. The **six-page** top synthesizes and routes but **FAILED the 50 MHz timing gate** (WNS -1.549 ns, no bitstream) — see "The six-page build: from synthesis failure to timing closure" below |
| FPGA board run | **none** — nothing programmed, no cold boot |
| Host driver | **none** — no driver has run on the card. The pin-free USER2 image now exists as a bitstream; the bare-AXI variant stays unbuilt (no pin budget) |

| Image | Receipt | WNS | WHS | BRAM | Bitstream SHA-256 |
|---|---|---:|---:|---:|---|
| pooling | `build/ppu-image/20261108T170500Z` | +14.633 ns | +0.037 ns | 2 | `1908003f…36a5` |
| conv | `build/conv-image/20261108T171500Z` | +0.412 ns | +0.076 ns | 8 | `cddb583b…8b08` |
| host-drivable (JTAG), two pages | `build/jtag-dual-image/20261109T001500Z` | +0.076 ns | +0.065 ns | 8 | `f53ae24a…b02e1` |
| host-drivable, three pages incl. FP32 GEMM | `build/jtag-dual-image/20261109T043000Z` | +0.141 ns | +0.036 ns | 8 | `f86d4d9c…f31416` |
| host-drivable, four pages incl. FP32 conv | `build/jtag-dual-image/20261109T062000Z` | +0.044 ns | +0.058 ns | 8 | `c849a69c…02061e` |
| **host-drivable, four pages, page-presence gated** | `build/jtag-dual-image/20261109T073000Z` | **+0.044 ns** | **+0.058 ns** | 8 | `73dd0365…94cf7` |
| host-drivable, six pages (many-port arrays) | `build/jtag-dual-image/20261109T120000Z` | **none** | **none** | — | synthesis failed: 73,728-bit many-port store |
| host-drivable, six pages (streaming RAMs) | `build/jtag-dual-image/20261109T180000Z` | **-1.549 ns** | **+0.016 ns** | 19.5 | **no bitstream: timing gate refused** (records core `7ed427c9`; current is `9da3dac4`, so rebuild for a source-matched number) |
| **host-drivable EW (elementwise/simple_add/FDIV), separate image** | `build/host-jtag-preparation/20261109T210015Z-emission/bitstream` | **+0.670 ns** | **+0.053 ns** | 256 | `b373ee70…f59a` |

All six completed runs have 0 failing endpoints, 0 `no_clock` pins and 0
unconstrained internal endpoints. The newest image adds `DPIP-1`/`DPOP-1`/`DPOP-2`
pipelining advisories alongside the existing `CHECK-3`/`REQP-1839` warnings;
none is a blocking severity. The conv image keeps three DRC warnings (`REQP-1839` ×20 on the BRAM
write address, `RTSTAT-10` on two unobserved `error_code` bits, and a `CHECK-3`
rule-limit notice); the pooling image has no DRC findings; the host-drivable
image carries `CHECK-3` and the same `REQP-1839` class, both warnings only.
CFGBVS-1 disappears once the electrical pair is supplied.

Two receipts are deliberately **not** published as evidence:

* `build/jtag-dual-image/20261109T031500Z` wrote a `.bit` but its process was
  stopped before the final report, so its `inputs.json` still says `RUNNING`.
  A `.bit` without a completed gate report is not a receipt.
* `build/jtag-dual-image/20261109T040000Z` and `...T043000Z` are superseded
  builds: the first had only three pages, the second predates the FP32 conv
  page. Their gate reports are real, but they do not describe the current top.

### The six-page build: from synthesis failure to timing closure

`build/jtag-dual-image/20261109T120000Z` was a real Vivado run of the six-page
top and it **failed at `synth_design`**. The error was not a constraint or
timing gate, it was the datapath:

```
ERROR: [Synth 8-3391] Unable to infer a block/distributed RAM for
'weight_store_reg' ... the number of bits (73728) is too large
[dissolveMemorySizeLimit is 65536]
```

`rk_conv_3x3_valid_c4_front` reads `weight_store` **combinationally at many
indices at once** (one read per kernel lane per channel) to build the 8192-bit
`frame_weight` bus. That is a many-port array, so Vivado cannot map it to BRAM
(`RAM has too many ports`), and it falls back to registers. Profile 2's C16
geometry needs `TAPS*WEIGHT_LANES*CHUNKS = 9*16*16*2 = 4608` halfwords =
**73,728 bits**, which is over the dissolve limit, so synthesis stops instead of
spending a quarter of the device on flip-flops.

Measured weight-store sizes per profile:

| Page | Capture | Weight halfwords | Bits | Fits the 65536 dissolve limit |
|---|---|---:|---:|---|
| profile 0 | 3×3 C4 OC16 | 1,152 | 18,432 | yes |
| profile 3 | 1×1 C4 OC16 | 128 | 2,048 | yes |
| profile 1 | 5×5 C4 OC16 | 3,200 | 51,200 | yes, but ~51k LUTs |
| profile 2 | 3×3 C16 OC32 | 4,608 | **73,728** | **no** |

### Round 1: the many-port arrays are gone (synthesis now passes)

`rk_conv_3x3_valid_c4_front` no longer holds a many-port array. Both the weight
BO and the feature window are **single-port block RAMs**, and
`frame_weight`/`frame_data` are registered buses filled one halfword per cycle.
Vivado maps all four conv pages' stores to block RAM:

```
conv_page       input_store_reg 2 K x 16, weight_store_reg 1 K x 16
conv_fp32_page  input_store_reg 2 K x 16, weight_store_reg 128 x 16
conv_k5_page    input_store_reg 2 K x 16, weight_store_reg 3 K x 16
conv_c16_page   input_store_reg 2 K x 16, weight_store_reg 4 K x 16
```

Synthesis now completes. `build/jtag-dual-image/20261109T180000Z` reached
routing with **324,049 nets fully routed** and a clean DRC (`CHECK-3`×2,
`DPIP-1`×12, `DPOP-1`×6, `DPOP-2`×6, `REQP-1839`×20 — all warnings).

### Round 2: it does not close timing at 50 MHz

That same run **failed the timing gate**. Receipt:

| Gate | Value |
|---|---|
| Status | **FAIL**, `bitstream_emitted=false`, `hardware_accessed=false` |
| WNS / TNS | **-1.549 ns** / -160.574 ns |
| Failing endpoints | **244 of 115,597** |
| WHS / THS | +0.016 ns / 0 |
| Slice LUTs | **228,817 (76.63%)** |
| Slice registers | 41,730 (6.99%) |
| Block RAM | 19.5 tiles (2.04%) |
| Worst path | `conv_c16_page/.../stage/data_q_reg[21]` -> `.../arithmetic/cmac/out_groups_reg[121]` |
| Path delay | 21.538 ns: **logic 4.325 ns (20%)**, **route 17.213 ns (80%)**, 52 logic levels |

`rk_frame_stage` did what it was for — the worst path starts at the stage's
output register, not the front's — but the CMAC cell's own combinational work
(32-lane exponent max, the donor multiplier, row sums, per-tag compensation and
a 32-way serial sum) plus the routing needed to reach it is 21.5 ns. With the
device at 76.6% LUT utilisation, 80% of that is routing.

**The six-page image with four separate 512-lane CMAC arrays does not fit 50 MHz.**
The failing endpoint count is 244, not a handful, so this is not a placement
outlier that another seed fixes.

Options, none of them free:

1. **Pipeline `rk_cmac_fp16_cell`.** Split the exponent-max reduction and the
   32-way sum into registered stages and carry valid/tag through them. This
   changes the cell's latency, so every conv and GEMM replay must be re-proven
   byte-for-byte.
2. **Share one CMAC array** between the conv pages with a time-multiplexed
   scheduler instead of four copies. Big architectural change; it also removes
   the 76.6% LUT pressure that makes routing dominant.
3. **Drop the C16 page** and ship five pages. Fewer endpoints failing because
   less logic, but it concedes profile 2 to simulation only.
4. **Lower the clock.** Legitimate but changes the documented 50 MHz contract;
   not done, and not proposed as a shortcut here.

No option was implemented in this turn. The receipt above is the deliverable:
the six-page build is **routed, DRC-clean and timing-refused**, and the exact
failing path is recorded rather than rounded away. See
`docs/CONV_PAGE_SCALING.md`.

### Dual-endpoint image

`ypcb_dual_endpoint_top` is the first host-drivable image: one AXI4-Lite slave
serves a 32 KiB memory window (`0x0000..0x7fff`) and **six** transport pages.

| Page | Address | Identity | Capture |
|---|---|---|---|
| conv FP16 profile 0 | `0x8000` | `0x524b4353` `RKCS` | 3×3 C4 OC16 |
| pooling | `0x9000` | `0x524b5050` `RKPP` | INT8 max k2s2 C16 |
| FP32 GEMM | `0xa000` | `0x524b434d` `RKCM` | all four GEMM shapes (decode-driven) |
| conv FP32 profile 3 | `0xb000` | `0x524b4415` | 1×1 C4 OC16, FP32 out |
| conv k5 profile 1 | `0xc000` | `0x524b4416` | 5×5 C4 OC16 |
| conv C16 profile 2 | `0xd000` | `0x524b4417` | 3×3 C16 OC32 |

`0xe000` and above is an explicit SLVERR. The host loads the frozen BOs through
the memory window (`rk_axil_mem_bridge`, one 32-bit access -> two halfword
transactions), submits through a page, and reads the complete output BO back.

Each page is a **separate instantiation**, not a run-time profile switch: the
conv geometry is an elaboration parameter. The GEMM page is the exception —
`rk_cmac_profile` derives rows/ai/ao from the command stream, so one page serves
`gemm_m2_n2_k1`, `gemm_m1_n16_k32`, `gemm_m2_n16_k32` and `gemm_m4_n32_k64`
with no extra LUTs.

`tools/dual/run_dual_endpoint.py` replays **nine** modes (0-8). Modes 1 and 2
compare the entire captured BO; mode 3 asserts the cross-page exclusion while a
conv job runs; modes 4-5 do the same for the FP32 GEMM page; mode 6 runs the
FP32 conv profile on `0xb000`; modes 7-8 run conv profiles 1 and 2 on `0xc000`
and `0xd000`. The GEMM case is selectable (`--gemm-case`). See
`docs/DUAL_ENDPOINT_IMAGE.md`, `docs/CONV_FP32_PAGE.md` and
`docs/GEMM_FP32_AXI_PAGE.md`.

A full Vivado run of the current top (`build/dual-image/20261108T134500Z`)
reached route with **WNS +0.260 ns / WHS +0.055 ns, 8 × RAMB36, 46,819 LUTs,
19,972 registers, 0 DSPs, 0 failing endpoints**, then stopped before a
bitstream on `NSTD-1`/`UCIO-1`: 152 of 156 logical ports are the 32-bit AXI
slave, and no board pin budget for it exists. **No bitstream exists for this
image, and none should be invented.** Use the pin-free successor instead:
`ypcb_jtag_dual_top` over the USER2 mailbox is routed and emitted —
see `docs/JTAG_DUAL_IMAGE.md`.

## 6. Verification run just now

```
python3 -m unittest tests.test_dual_endpoint_contract    -> Ran 61 tests  OK
python3 -m unittest discover -s tests/conv  -p 'test_*contract.py'  -> Ran 60 tests  OK
python3 -m unittest discover -s tests/ppu_pooling -p 'test_pool_*contract.py'
                                                          -> Ran 106 tests OK
python3 -m unittest discover -s tests/cmac -p 'test_*contract*.py'
                                                          -> Ran 20 tests  OK
make axil-mem-bridge-test   -> PASS AXI_MEM_BRIDGE responses=14
make jtag-axil-bridge-test  -> PASS JTAG_AXIL_BRIDGE sequences=9
make cmac-fp32-writer-test  -> PASS CMAC_FP32_WRITER writes=6 (Icarus + Verilator)
make cmac-output-fp32-test  -> PASS CMAC_OUTPUT_FP32 writes=6 (Icarus + Verilator)
make cmac-gemm-fp32-test     -> 4/4 GEMM fixtures PASS (Verilator)
make cmac-gemm-fp32-four-state-test -> 4/4 GEMM fixtures PASS (Icarus)
make conv-simple-fp32-test   -> profile 3 PASS in both simulators
make gemm-fp32-axi-test     -> 5/5 modes PASS (Verilator), k=1 byte-exact
make gemm-fp32-axi-four-state-test -> 5/5 modes PASS (Icarus)
make generated-check        -> pooling demo ROM matches the frozen capture
git diff --check           -> clean
```

Dual-endpoint replay (`tools/dual/run_dual_endpoint.py`) on the **six-page**
top: all nine modes (0-8) have **PASS** Verilator receipts
(`build/dual-endpoint/verilator-20261109T034423Z` modes 0-6,
`...verilator-20261109T031949Z` modes 7-8). Their recorded **top** hash matches
the file on disk, but the recorded `rk_conv_3x3_valid_c4_front.sv`,
`rk_frame_stage.sv` and `rk_conv_simple_core.sv` hashes predate the streaming
front and the stage, so they are **stale for the current RTL** and must be
regenerated. The Icarus nine-mode replay was started and abandoned when the
server restarted; **no Icarus receipt is claimed**, and older trees were deleted
rather than carried forward.

Mode 6 compares the complete 4096-byte BO with its explicit `0.001` bound (63 of
1024 words differ at the last bit, worst 4.77e-7). Modes 7-8 compare the complete
4096-byte BO at the capture's own output base (`0x4000` and `0x5000`) and are
byte-exact.

USER2-mailbox replay (`tools/host/run_jtag_dual.py`) on the pin-free top:
**five modes PASS in Verilator** on the **four-page** image
(`build/jtag-dual/verilator-20261109T013805Z`, modes 0-4), plus a selectable-GEMM
mode-3 run (`...T020931Z`, `gemm_m2_n16_k32`). Those receipts record a real
`Verilator 5.048` version string and source hashes before/after the run.
Mailbox modes 5 and 6 (conv profiles 1 and 2 on `0xc000`/`0xd000`) also
**PASS in Verilator**, with real tool versions and matching top hashes
(`...verilator-20261109T034146Z` mode 5, `...verilator-20261109T040013Z`
mode 6). The first mode-6 attempt failed on a **bench defect**, not RTL: the
mailbox bench's scratch arrays were fixed at 2048 words and profile 2's weight
BO is 2304; they are now 4096.

Mode 1 is a conv job loaded entirely through 64-byte frame writes with the
**complete 4096-byte BO** compared back (195 frames); mode 2 is the same for
pooling (212 frames); mode 3 is the FP32 GEMM job (280 frames); mode 4 is the
FP32 conv profile-3 job (175 frames, explicit `0.001` bound). Mode 0 covers page
identities, word/block round trips, misaligned-block refusal and unmapped-page
SLVERR + quarantine.

Conv endpoint sweep (`tools/conv/run_conv_simple_axi.py`): **8/8 modes pass in
both simulators for the three FP16 endpoint profiles**
(`build/conv-axi/iverilog-20261108T150115Z-{0,1}`,
`build/conv-axi/iverilog-20261108T163358Z-2`,
`build/conv-axi/verilator-20261108T150115Z-{0,1,2}`). The C16 run needed the
runner's wall-clock cap raised from 900 s to 7200 s; it was a timeout, never a
numerical failure.

The **FP32 endpoint profile (3)** is 8/8 in Icarus
(`build/conv-axi/iverilog-20261108T194552Z-3`). Its Verilator leg was stopped
after 3 of 8 modes, so that partial tree was deleted and **no Verilator receipt
is claimed for the FP32 endpoint** until a complete run exists.
Pooling endpoint sweep (`tools/ppu/run_pool_axi.py`): 8 modes pass in both.

GEMM FP32 replay (`tools/cmac/run_gemm_fp32.py`): **all four frozen
`conv-gemm-vendor` fixtures pass in both simulators**, each comparing the
complete 4096-byte output BO. Latest complete pair of sets:
`build/cmac-gemm-fp32/iverilog-20261108T195133Z-*` and
`build/cmac-gemm-fp32/verilator-20261108T200138Z-*`. The k=1 case is byte-exact
(worst deviation 0); the k=32 and k=64 cases carry the family's declared `0.1`
bound and measure 1.9e-6, 1.9e-6 and 1.27e-4.

## 7. Ordered remaining work

| # | Gap | Size |
|---|---|---|
| 1 | Conv + pooling AXI endpoints | **done** — both pages, 8 modes, dual-simulator |
| 2 | Host-drivable dual image | **done as a bitstream** via the pin-free USER2 wrap; the bare-AXI variant stays unbuilt |
| 3 | Physical host transport | **done to a bitstream** — `rk_jtag_axil_bridge` + `ypcb_jtag_dual_top`; Verilator replays load both BOs through frames and compare the complete output; Vivado emitted `rk_jtag_dual.bit` |
| 4 | `conv-gemm-vendor` GEMM / FP32 / vendor-BY_K RTL | **GEMM FP32 leaf done**: decoder variant, FP32 tail, FP32 address mode; 4/4 frozen GEMM fixtures pass in both simulators. Two BY_K cases and one multitask depthwise case still need a separate datapath |
| 5 | conv-simple: 3 device/host-disagreement captures | **3 captures rejected**; needs capture investigation, not RTL. The FP32 capture now executes |
| 6 | Pooling leaves | **done** — all 20 fixtures execute in both simulators |
| 7 | Board run, cold boot, PCIe observation | **none** — this is the only remaining step that needs the card and explicit authorization |
| 8 | Audited release gate: `CONFIG_VOLTAGE`/`CFGBVS` pair is donor-derived, not measured on this card | release gate |
| 9 | Six-page bitstream | **FAILED timing**: routed and DRC-clean, WNS -1.549 ns on 244/115,597 endpoints. Worst path is the C16 CMAC cell output (`stage/data_q` -> `cmac/out_groups`), 21.5 ns with 80% route at 76.6% LUT utilisation. Four 512-lane CMAC arrays do not fit 50 MHz |

The honest answer to "can it run on FPGA?" is **not yet observed**. Six
bitstreams exist, and the newest emitted one is the **four-page** image; the
six-page top synthesizes and routes but **fails 50 MHz timing**, so it has no
bitstream. Nothing has been programmed, no cold boot was measured. The corpus is
covered much more broadly in **simulation** - every frozen conv-simple profile,
all four GEMM shapes and all 20 pooling fixtures replay - but simulation is not
FPGA execution.

What remains between this tree and "all examples run on FPGA":

1. **All four conv-simple profiles are now image pages**: profile 0 at
   `0x8000`, profile 3 at `0xb000`, profile 1 at `0xc000`, profile 2 at
   `0xd000`. The GEMM page at `0xa000` is decode-driven and serves **all four
   frozen GEMM shapes**. Dual modes 0-8 and mailbox modes 0-6 have Verilator
   PASS receipts, but those receipts predate the streaming front and the frame
   stage; they are stale and must be regenerated.
2. `ypcb_dual_endpoint_top` has **six** pages now. Its bare-AXI variant still
   cannot become a bitstream (no pin budget); the JTAG USER2 image is the
   buildable form.
3. Scaling by adding pages has now been **measured and found not to close**.
   The four-page image already used **96,749 LUTs (32.4%)** with only
   **+0.044 ns WNS**. The six-page streaming-RAM design reaches placement and
   routing but misses 50 MHz at **WNS -1.549 ns** (244 endpoints, 76.6% LUTs).
   See `docs/CONV_PAGE_SCALING.md`; four separate 512-lane CMAC arrays do not
   fit the period, so the fix is architectural (pipeline the cell or share one
   array), not another page.
4. The three vendor-BY_K conv cases have no RTL at all; the four GEMM cases
   do, and pass through the page.
5. Three conv-simple and three conv-gemm-vendor captures are rejected because
   the device contradicts the host oracle. That is a capture-integrity
   question, not an RTL one.
6. The image still serves seven selected jobs, not the whole corpus. Pooling
   is one capture per image; only the GEMM page is multi-shape.
7. Programming the card and reading a cold-boot result requires an explicit
   instruction and an audited target. Nothing in this tree touches hardware.
| O2d | **OP DISPATCHER — END-TO-END PROVEN: one descriptor runs a real EW job (2026-11-12).** `PASS YPCB_UNIFIED_SCAFFOLD pages=6 hole=0 frames=101 checks=133 (RC=0)` and a second receipt `frames=60 checks=92` with block-staged BO (the 41-frame difference is exactly the staging change, accounted). Through the **real JTAG transport in the real top**: host writes ONE descriptor to RKOP (`OP=3`, `CMD_ADDR=0x100E_0000`, `CMD_AMOUNT=22`, `TAG=0xD15C_0002`, `COMMAND=1`) → dispatcher routes to slot 2 → sequencer issues the EW page's own 4 launch registers at **absolute** addresses → engine computes `1.0+8.0=9.0` → host reads **`RESULT_CODE=0x00`, `RESULT_TAG=0xD15C_0002`, `RESULT_ENGINE=0x02`, dest bank `0x4880`**. Hole 4 also PASSES at `101/133`. **Bug E fixed** (sequencer emitted page-relative offsets into an absolute decode → registers landed in the shared window, engine never started, `RESULT_CODE=0x08`); before/after provenance recorded (pre-fix binary FAILS, post-fix PASSES). Structural guard added; integration gate 5 tests OK. Bench BO staging switched from 44 word-writes to 3 block writes. **Only the EW/FDIV slot is exercised end-to-end** — conv/GEMM/pooling/ew-int slots are routed but not driven. `build/unified-image/END_TO_END_DISPATCH_EVIDENCE_20261112.md` | engineering |
| O2c | **OP DISPATCHER INTEGRATION — THREE REAL BUGS FOUND AND FIXED 2026-11-12.** (A) `desc_ready` is a SEQUENCER OUTPUT but was also driven by a constant → Vivado **CRITICAL WARNING 8-6859/8-6858**, and 8-6858 means the constant wins so the sequencer's real output was DISCARDED. **Verilator reported MULTIDRIVEN: 0** — lint and synthesis do not check the same properties. (B) the dispatcher received an ABSOLUTE address while its register decode is page-relative, so **no RKOP register could ever be written** (bench: `addr=00020010 status=00`). (C) the arbiter grant dropped **mid-transaction** when the sequencer deasserted awvalid after its handshake, so the response mux flipped owner and the host re-read a STALE response (diagnostic: `seq_got=001f seq_want=0020`). All three fixed. Two stale "0x0002_0000 is unmapped" assertions (scaffold bench + `UNIFIED_TOP_PROBES`) were **updated with reasons** and positive dispatch-page probes added. **New fast verification path discovered:** `-DUNIFIED_TOP_PROBES` runs in seconds → `UNIFIED_TOP_PROBES PASS probes=28 holes=7 PAGE_MASK=111111111` (vs the 10-minute mailbox bench). Elaboration clean, UNOPTFLAT 0, synthesis CRITICAL WARNINGs now 0. **Bitstream with the dispatcher still does not exist** — clean rebuild `unified-disp4-…` in flight. `build/unified-image/DISPATCHER_INTEGRATION_BUGS_20261112.md` | engineering |
| O2b | **OP DISPATCHER — INTEGRATED into `ypcb_unified_top` 2026-11-12.** `PAGE_MASK` widened 8→**9 bits** (`BIT_DISPATCH=8`), new `T_DISPATCH` target, `0x0002_0000` decoded to the RKOP dispatch page, dispatcher+sequencer instantiated, and a **2:1 latched-grant AXI-Lite arbiter** (JTAG bridge `b_*` vs sequencer `seq_*`) feeding the existing transaction sequencer as `vh_*` — so the decode, the page routing and every proven engine page are behaviourally untouched. **Elaborates clean, `verilator -Wall` UNOPTFLAT = 0, MULTIDRIVEN = 0, no dangling dispatcher signals.** Scaffold bench hole 0 PASS (`pages=6 hole=0 frames=32 checks=53`). Four real bugs fixed during integration: MULTIDRIVEN on `eng_start_ready[0]` (sequencer `desc_ready` is not a start-ack); `decode()` still 8-bit after the 9-bit widening (would have silently dropped the dispatch bit); dead `s_axil_*` nets; and the scaffold bench's hole-0 SLVERR assertion, which MOVED to `0x0002_2000` with the reason recorded. **NOT yet in a bitstream** — full 7-hole sweep and the Vivado rebuild are still outstanding; `530547a7…` is the previous image. `build/unified-image/OP_DISPATCHER_INTEGRATED_20261112.md` | engineering |
| O2a | **OP DISPATCHER — BUILT, PROVEN end-to-end in BOTH simulators, NOT YET IN THE IMAGE.** `rtl/rk_op_dispatch.sv` (descriptor page RKOP at `0x0002_0000`: OP → engine slot, 8 refusal codes, one-job-at-a-time) + `rtl/rk_op_dispatch_sequencer.sv` (issues the selected page's own 4 launch registers over AXI). `tests/merged/test_op_dispatch.py` (5 tests, 56 checks: routing, verbatim passthrough, every refusal) and `tests/merged/test_op_dispatch_integration.py` (4 tests, 11 checks: **ONE descriptor → REAL EW page → job runs → output = 9.0**). Six real defects found by these benches (level-driven start restarting engines forever; OKAY on a refused submit; undriven sequencer AXI responses looping step 0 1000×; dead-stubbed EW slot hiding the real job; 3k-clock wait for a 49k-clock job; hand-built BO that wrote nothing). **Integration into `ypcb_unified_top` was attempted and REVERTED** — the sequencer's AXI master needs a single-mux page-bus injection plus engine busy/done aggregation; my per-page attempt produced multiple drivers of `seq_awready`. The top is back to its gate-clean state (0 UNOPTFLAT) and the bitstream is untouched. `build/unified-image/OP_DISPATCHER_20261112.md` | engineering |
| O1cG | **EW-FP16/FDIV EXECUTES end-to-end — PROVEN 2026-11-12, 62/62 cases in BOTH simulators.** New bench `tests/tb_ew_page.sv` + runner `tools/merged/run_ew_page_corpus.py` + stager `tools/merged/stage_ew_page_case.py`, wiring page → adapter → aperture → rk_bram exactly as the top does, staging through the real host port and comparing to the frozen reference. `ew-fp16` **54/54 PASS** (104 runs exact, 4 runs the DOCUMENTED one-ULP-low `RK_FDIV_3G_RNE` behaviour per docs/INTERFACE.md:107), `fdiv-systematic` **8/8 PASS** (no binary oracle: jobs execute, no numeric claim). Five real bugs found to get there (rready/bready sequencing; `regcmd_index` is a QWORD index; `START_AMOUNT` is a QWORD count — using words faulted the DMA with code 3; command-BO staging truncation; output readback truncation). Permanent gate `tests/merged/test_ew_page_execution.py` (4 tests OK). `build/unified-image/EW_EXECUTION_EVIDENCE_20261112.md` | engineering |
| O1cF | **EW adapter — INTEGRATED into the unified top 2026-11-12.** `rtl/rk_ew_axi_bridge.sv` (29/29 both sims) now replaces BOTH tie-offs in `fpga/ypcb_unified_top.sv`: the EW page's `m_axi_*` channels are real nets and the aperture's `engine_*` port is connected. **No EW job has been executed end-to-end through the unified image yet** — that is the next evidence step. | engineering |
| O1c | **EW AXI→engine adapter EXISTS (2026-11-12), not yet integrated.** `rtl/rk_ew_axi_bridge.sv` (438 lines, sha `bd11b560…c786`), additive, no proven module edited. Bench against the REAL aperture + REAL `rk_bram`: **29/29 checks, 0 failures in Icarus 14.0 AND Verilator 5.055**; adapter lints 0 warnings. Contract derived from `rk_axi_mem` (the inverse converter): beat stride 64 B, lane stride 2 B, partial halfword strobe = explicit SLVERR, holes = SLVERR while still consuming all W beats, bounded watchdog. **Not in any built image yet**, so the EW memory path still dead-ends. `build/ew-adapter/EW_AXI_BRIDGE_RESULT_20261112.md` | engineering |
| O1dF | **`rk_ew_axi` `busy` output — ADDED 2026-11-12.** `output logic busy; assign busy = core_busy;` — purely additive, it exposes existing state (`core_busy` is `rk_ew_dma.busy`, the fetch+execute window). Now wired as `page_busy` in BOTH `ypcb_image_b_top` and `ypcb_unified_top`, giving the aperture the two-way handshake the proven ew-int page uses. **Zero combinational loops** (`verilator -Wall` UNOPTFLAT = 0). | engineering |
| O1d | **`rk_ew_axi` needs one new output: `busy`.** It exports only `irq`; its internal `core_busy` already exists (`rk_ew_axi.sv:56`) and is the correct signal for `rk_ew_aperture.page_busy`. Feeding the aperture's own `busy` back is a combinational loop — **Image B did exactly that** and the unified top removed it. Minimal proposed addition (`output logic busy; assign busy = core_busy;`) is **NOT applied** — needs a reviewed decision. Precedent: `rk_ew_int_page_axi` drives `page_busy` from its own FSM (`:198`) | engineering + user decision |
| O1e | **RESOLVED 2026-11-13 — the op dispatcher now exists IN the image and its page decodes.** `rtl/rk_op_dispatch.sv` + `rtl/rk_op_dispatch_sequencer.sv` are instantiated in `ypcb_unified_top`, and the current bitstream `0180fb41…` binds `PAGE_MASK=9'b111111111` with `op_dispatch` in `required_pages`, so `0x0002_0000` routes to `T_DISPATCH` (`unified-disp7-…/vivado.log:176`, `vivado-stdout.log:18,2784`). Limit: one descriptor per engine slot, and FINDINGS 6/7 are open (Section N3). Historical spec: `build/unified-image/UNIFIED_TOP_REPORT_20261112.md` §8 | engineering |
| O2 | conv `CVT_CON0` / taps>1 weight-layout selector (contract change) | engineering |
| O3 | conv-fp16 9th fixture promotion (reviewed freezer) | engineering |
| O4 | Harnesses for A / B / pooling-corpus do not exist; only the six-page and EW images have harnesses | engineering |
| O8 | **DUAL TRANSPORT (JTAG + PCIe): RTL PROVEN 13/13 in BOTH simulators. A PCIe-bearing DESIGN now synthesises, places, ROUTES and passes DRC — but FAILS TIMING inside the XDMA IP and NO bitstream was emitted.** Measured per-clock slack: **all project clocks pass** (`sys_clk` +10.927, `pcie_refclk` +9.029, `xdma_aclk` +0.860, `jtag_tck` +156.963 ns); the failures are **XDMA-internal** — `userclk2` **−1.144 ns / 163 endpoints** and `userclk1` −0.046 ns / 1. This is a KNOWN PCIe-IP property documented in the reference tree (create_project.tcl:186-187 'r150m: userclk2 −0.176 ns', mitigation = an XDMA pblock), which has now been added to the build script; whether it closes is being measured. `build/pcie-image/DUAL_TRANSPORT_BUILD_ATTEMPT1_20261112.md` New additive RTL `rtl/rk_axil_cdc.sv` (xdma_aclk→sys_clk AXI-Lite crossing) + `rtl/rk_axil_dual_transport.sv` (JTAG>PCIe arbiter onto ONE register slave); `fpga/ypcb_pcie.xdc` (PCIe pins from vendor XDC: refclk J8, PERST Y26, GTXE2 lanes X0Y23..X0Y16); fresh XDMA OOC checkpoint `build/pcie-image/xdma-ooc/run-3/components/xdma_ooc.dcp` (8,996,772 B, sha `38cb932a…`), generated from the installed `xdma_v4_2` IP because the repo's pinned external DCP is absent. Measured XDMA cost: **18,904 LUTs / 21,013 regs / 23.5 BRAM / 8 GT lanes**, so unified+PCIe is **~84.9 % LUTs, ~93.2 % slices** (fits, tight). NOT proven: no PCIe-bearing bitstream, no link training, no BAR enumeration, XDMA `M_AXI` DMA master not connected, `iic_pcie_*` unconstrained. `build/pcie-image/DUAL_TRANSPORT_RTL_EVIDENCE_20261112.md` | engineering + user (needs card in a PCIe slot) |
| O5 | No image or harness demonstrates the `ew-fp16` **54** or `fdiv-systematic` **8** bundle cases on FPGA — the EW harness drives 9 *production backend* captures with **zero name overlap** | engineering |
| O6 | Verilator pin ≥5.048 needed on this host (or a reviewed version-guard in `vendor.vlt`) | engineering |
| O7 | `build/verif/frozen_hashes.json` absent → freeze figures not re-auditable here | engineering |

**No board has ever been programmed or observed.** Every receipt on this host
records `hardware_accessed=false`.

---

## 2026-11-10/11 current status (supersedes the dated rows below where they conflict)

Updated 14:10 HKT. The sections after this one are the 2026-11-09 long-form
snapshot; this block is the current state. Live: the runtime-engine equivalence
verdict run is executing (long, ~35 min so far) on a cool host window.

### A. Objective-level status ("run all ~/rk3588/examples on the FPGA")

| Definition-of-done item | State |
|---|---|
| Every captured example has an executing command stream / page or leaf | **Partial, much improved**: conv-simple 4/4 in adopted image; pooling 19/19 replay through the pooling-corpus image (Icarus+Verilator PASS, bitstream deferred by cooling); GEMM 4/4 in image; conv-fp16 9/9 live-verified (defined-lane) and runtime-decoded engine prototype at equivalence-verdict stage; EW families covered by the emitted EW image; ew-int / vendor-ABI / dtype-shape cases explicitly unsupported |
| One bitstream carries needed pages, closes timing/DRC, SHA recorded | **Two emitted**: six-page `20261109T160627Z` (PASS, WNS +3.952, SHA `81eef4cd…4d39`) and EW image `host-jtag-preparation/20261109T210015Z-emission` (PASS, WNS +0.670, SHA `b373ee70…f59a`). Pooling-corpus image: design+dual-sim PASS, bitstream deferred (thermal); merged single-image plan written (`docs/MERGED_IMAGE_PLAN.md`, D1-D5 decided) |
| Image programmed onto an audited board | **No** — nothing programmed/flashed, `hardware_accessed=false`; DLC10 cable not attached |
| Examples submitted/read back/compared on hardware | **No** — FPGA board session awaits cable + user authorization (RK3588 live differential is separate silicon evidence) |

### B. Real-silicon (RK3588) differential status

| Item | State |
|---|---|
| Live capture corpus | 122/122 READY captured across 7 families |
| P0 image-corpus verification | Complete: 8 locked jobs / 35 case-runs; conv-simple 4/4, pooling 1/1, GEMM 3/4 exact + 1 within 9.54e-7; live SHA == frozen captures |
| P1 family-wide differential | **38/38 READY PASS** (conv-fp16 9/9 defined-lane exact; conv-gemm-vendor 10/10; pooling 19/19); one class-D padding non-determinism documented |
| P2 live differential + probes | **ew-fp16 54/54 complete-BO exact** (donor oracle 52/54; exactly the 20 documented A/7 one-ULP lanes), determinism **5/5 byte-identical** across separate lock windows, boundary probes reproduce only the documented class-D blockers |
| FDIV differential | **Closed 1,452/1,452 captured lanes** live-verified vs capture + three-guard-bit model |
| Race control | Single owner, `flock -x -w 900`, one runner, fresh dirs, hashes both ways — no violations |

### C. RTL / image / engine workstreams

| Workstream | State |
|---|---|
| Six-page adopted image | PASS + bitstream `81eef4cd…4d39`; replay matrix partially refreshed (vendor 16/16, dual 0-5, mailbox 0) |
| CMAC cell/array timing fix (option A) | Done; proofs PASS; 50 MHz closed |
| EW image (elementwise/simple_add/FDIV) | **Emitted** `b373ee70…f59a` (WNS +0.670, 6,157 LUTs), admission `SOURCE_INTACT_REVIEW_PENDING` (human reviewer); FDIV audited end-to-end |
| Pooling-corpus image (19 fixtures) | **Design frozen**; Icarus+Verilator 19/19 PASS; **D2 measured whole-image synth: 110,107 LUTs (36.87 %), 33,044 regs, 8 RAMB36** (2.4× the labelled pre-synth estimate — two expensive leaves page0/page3 were never sampled; OOC method validated); full build queued; hotspots page0 55.3k/page3 11.9k noted as future optimisation only. Image B budget ~120k (40 %), ample headroom |
| Runtime-decoded conv engine | **FULLY VERIFIED** (leg A 3/3 PASS byte-exact; leg B 51/51 controls); **D1 measured: 167,858 LUTs (56.2 %), 29,664 FFs, 12 BRAM, 15 DSP** with additive C16xK16 engine (-49.9 % vs 335k prototype); frozen production files untouched (518/518); **two-image split adopted** (Image A conv+GEMM ~176k; Image B pooling+EW ~40-45k); next: parameterised leg A/B hash-bound re-run → S1 page attach → builds in cool windows |
| Multi-image deployment | Documented (`BOARD_RUN_PREP.md` §15-17); **85 offline host tests OK**; two pinned fail-closed replay harnesses + operator runbook; EW inventory filled; pooling pending bitstream |
| Two-image split (S1/S3 scaffolding) | **Adopted** after D1: Image A = runtime conv + GEMM (~176k LUTs), Image B = pooling band + EW FP16/FDIV + ew-int (~40-45k). Image A top/profile/renderer/REF_NAME gates + ABI bench PASS + replay plan (15 fixtures/796 QWORDs, PLAN_READY). Image B top/profile/renderer scaffolded; **ew-int page-form complete**: 4-bank 16 KiB aperture audit PASS, RKEI page + aperture RTL, 15/15 both-sim BO replays + 8 negatives PASS, ABI STATUS correction pending profile fix; 50+ merged offline tests. Gates: conveng GREEN + wrapper → S1 replays; ewint refs flip + S3/S4 replays; builds in Lead-scheduled cool windows |
| Host power/thermal | New charger fixed brownouts; guard **v4.3** (sustained median 97 °C / instant 104 °C / streak 101×2 — temporary for shared host); shared cooperative heavy lock + gate documented (`docs/HOST_SHARED_LOCK.md`) |
| Shared host coordination | **Done**: one lock `/tmp/rknpu-heavy.lock`, shared gate `/tmp/rknpu-heavy-gate.sh` (sustained <72 °C, pin/quota, log), FIFO fairness; `foreign_hold` SIGSTOP only as fallback |

### D. Verification matrix (FINAL-freeze source-hash bound)

| Leg | State |
|---|---|
| Vendor conv 8 cases × 2 simulators | **16/16 PASS** |
| Dual-endpoint (six-page image) | modes **0-5 PASS**; mode 6 aborted ×4 (all thermal/foreign-load interruptions, excluded); modes 7-8 pending |
| USER2 mailbox | mode 0 PASS; modes 1-2 pending; 3-6 deferred |
| Conv-simple standalone 4 profiles | queued behind priority legs |
| Contract suites | 247 image/conv/ppu/cmac tests OK; `make generated-check` OK; frozen manifest 518/518 |
| Runtime-engine equivalence | decoder 13/13 PASS; replay verdict in progress (frame-stream + full-image compare) |

### E. Open blockers / decisions

| Item | Owner |
|---|---|
| DLC10 cable attached + explicit authorization for volatile load | **user** |
| Host cooling marginal + shared TPU/openTPU/ladder load; cooperative lock now in place, TPU side to adopt `/tmp/rknpu-heavy-gate.sh` | user + both projects |
| Runtime-engine equivalence verdict → leg B controls → area estimate (D1) | conveng (running) |
| verif mode-6/7/8 + mailbox 1-2; conv-simple | verif |
| Pooling exact fit + Icarus receipt refresh + full build (cool window needed) | share |
| Merged-image staged build (D1-D4 decisions recorded; needs cooling + area numbers) | timing/Lead |

## 1. Capture corpus and fixture coverage

Checked against the family manifests under
`build/rk3588-example-captures/` and the fixtures under `tests/`.

| Capture family | READY | BLOCKED | Fixtures pinned | Missing |
|---|---:|---:|---|---|
| `ew-fp16` | 54 | 0 | vectors + fixtures | 0 |
| `ew-int` | 15 | 3 | vectors | — |
| `pooling` | 19 | 2 | **19 / 19 READY** (+1 source-derived) | **0** |
| `fdiv-systematic` | 8 | 0 | vectors | 0 |
| `conv-fp16` | 9 | 5 | **9 / 9** | **0** |
| `conv-gemm-vendor` | 10 | 3 | **7 frozen** | **3 rejected** |
| `conv-simple` | 7 | 5 | **4 frozen, all executing** | **3 rejected** |

Notes that the counts above hide:

* The 20th pooling fixture, `fp16_max_k16s16_c8_h16w16`, is source-derived
  rather than captured; all 19 READY captures are frozen.
* All four frozen `conv-simple` captures now execute. The fourth,
  `conv_simple_fp16_1x1_c4_h8_w8_oc16`, has FP32 device output and runs through
  profile 3 plus `rk_conv_output_c1c2_fp32`; it is no longer data-only.
* Three `conv-simple` READY captures are **rejected**, not pending: the device
  output disagrees with the host oracle (1536, 7 and 13 elements respectively).
  Details in `docs/CONV_SIMPLE_FIXTURES.md`.

## 2. Convolution RTL — replay status

| Profile | Case | Icarus | Verilator |
|---|---|---|---|
| 1×1 C8 | `conv_1x1_valid_c8_h5_w5_oc8` | PASS | PASS |
| `VALID` | `conv_3x3_valid_c4_h9_w9_oc4` | PASS | PASS |
| `STRIDE2` | `conv_3x3_stride2_c4_h11_w11_oc4` | PASS | PASS |
| `PAD1_ZERO_FRAME` | `conv_3x3_pad1_zero_frame_c4_h9_w9_oc4` | PASS | PASS |
| `GROUPED_C2` t0 / t1 | `conv_grouped_3x3_c4_h5_w5_oc8_g2_task0/1` | PASS | PASS |
| `SPLIT_OC_C16` t0 / t1 | `conv_splitoc_3x3_c16_h9_w9_oc16_task0/1` | PASS | PASS |
| `DEPTHWISE_C3` | `conv_depthwise_3x3_c3_h11_w28_oc3` | PASS | PASS |
| **conv-simple k3×3 C4 OC16** | `conv_simple_fp16_3x3_c4_h8_w8_oc16` | **PASS** | **PASS** |
| **conv-simple k5×5 C4 OC16** | `conv_simple_fp16_5x5_c4_h8_w8_oc16` | **PASS** | **PASS** |
| **conv-simple k3×3 C16 OC32** | `conv_simple_fp16_3x3_c16_h8_w8_oc32` | **PASS** | **PASS** |
| **conv-simple k1×1 C4 OC16 (FP32)** | `conv_simple_fp16_1x1_c4_h8_w8_oc16` | **PASS** | **PASS** |

The FP32 row is a single-job replay (`tools/conv/run_conv_simple_fp32.py`,
profile 3, `OUTPUT_FP16=0`; receipts
`build/conv-simple-fp32/{iverilog,verilator}-20261108T193215Z`). The complete
4096-byte BO is compared with an explicit `0.001` absolute bound: 63 of 1024
words differ at the last bit, worst deviation 4.77e-7. Byte-exactness is not
claimed there, because the capture's oracle is float64 rounded to float32 and
this RTL accumulates in the NVDLA CACC.

The conv-simple rows run 13 modes each (complete output BO plus six
raw-profile rejections, four memory faults and one second-stream rejection) in
both simulators. The 5×5 and C16 cases only pass once their captured BO
placement (`0x4000`/`0x5000` output) is honoured; the earlier failures were
hardcoded addresses in the bench, not arithmetic.

## 3. Pooling RTL — executing profiles

**All 20 frozen pooling fixtures now execute, each in both simulators**, with
a complete-4096-byte-BO comparison and two negative controls per run:

| Group | Cases |
|---|---|
| FP16 max | valid C8 4×4, padded (−inf) 2×2, C3 tail 2×2 s2, indexed 2×2 s2, global 16×16, **padded 3×3 s2 H4W4** |
| FP16 min | valid C8 4×4 |
| FP16 average | C8 4×4 s1 (atol 0.0625), global C8 3×5, **padded 2×2 s1 H1W1 ×2** |
| INT8 | max/min C16 2×2 s2, **1×1 C32 identity**, **Q16 averages ×2** |
| INT16 | max/min C8 2×2 s2, **Q16 averages ×2** |

The Q16 average rule is documented as **candidate behaviour**: every captured
lane sum is an exact multiple of the area, so truncation toward zero and floor
division are indistinguishable in the data. The leaf divides by the kernel area
and records that the reciprocal form does *not* reproduce the k3×3 captures.
See `docs/PPU_Q16_AVERAGE.md`.

## 4. Elementwise

| Profile group | Evidence |
|---|---|
| `ew-fp16` ADD/SUB/MUL/MAX/NEG | real RK3588 differential, exact at 8 lanes |
| `ew-fp16` FDIV | 1,452 captured lanes match, incl. 20 A/7 one-ULP-low |
| `ew-int` INT8/16/32 | captured vectors, model + RTL suites pass |
| `fdiv-systematic` | 8 class-row matrices pass |

This is the only group with real-silicon differential evidence.

## 5. Endpoint / board

| Layer | State |
|---|---|
| Raw conv cores | 9 profiles + 4 conv-simple profiles, dual-simulator |
| FP32 GEMM page | **exists** — `rk_cmac_gemm_axi` (RKCM), 5 standalone modes + 2 image modes + 1 mailbox mode, all in both simulators; the page is decode-driven, so **one page serves all four frozen GEMM shapes** |
| AXI4 -> halfword bridge | **exists** — `rk_axi_mem_slave`, unit bench PASS |
| Conv descriptor DMA | C4 profiles only |
| Conv AXI-Lite endpoint | **exists** — `rk_conv_simple_axi` (RKCS), 8 modes; all four profiles pass in both simulators, and each profile is now its own image page |
| Pooling AXI-Lite endpoint | **exists** — `rk_ppu_pool_axi` (RKPP), 8 modes, both simulators |
| Host memory bridge | **exists** — `rk_axil_mem_bridge`, unit bench, 8 cases |
| Unmapped-address rejection | **exists** — `rk_axil_error_slave`, always SLVERR |
| Dual-endpoint image (`ypcb_dual_endpoint_top`) | **exists and simulates** — one AXI port, **six** pages (conv FP16 p0, pooling, FP32 GEMM, conv FP32 p3, conv k5 p1, conv C16 p2), host-loaded BOs |
| Dual-endpoint build profile | `fpga/dual/sources.json`, renderer + gates |
| Conv in a top-level design | **yes** — `ypcb_conv_simple_top`, bitstream emitted |
| conv-simple descriptor + core (`rk_conv_simple_core`) | exists, 4 profiles; all four are now separate image pages |
| Pooling raw DMA + 8 FP16 profiles | exists, simulation only |
| Signed-integer k2s2 reducer | exists, dual-simulator |
| INT8 26-QWORD descriptor endpoint | exists, 9 modes, dual-simulator |
| Pooling board image (`ypcb_ppu_i8_top`) | routed **and emitted**: `rk_ppu_i8.bit` |
| Conv board image (`ypcb_conv_simple_top`) | routed **and emitted**: `rk_conv_simple.bit` |
| Build profiles | explicit in `fpga/ppu/sources.json`, `fpga/conv/sources.json`, `fpga/dual/sources.json` |
| Bitstream | **six emitted**, all with `CONFIG_VOLTAGE 1.8` / `CFGBVS GND`. The newest (`...T073000Z`) carries **four** pages and asserts each instance exists. The **six-page** top synthesizes and routes but **FAILED the 50 MHz timing gate** (WNS -1.549 ns, no bitstream) — see "The six-page build: from synthesis failure to timing closure" below |
| FPGA board run | **none** — nothing programmed, no cold boot |
| Host driver | **none** — no driver has run on the card. The pin-free USER2 image now exists as a bitstream; the bare-AXI variant stays unbuilt (no pin budget) |

| Image | Receipt | WNS | WHS | BRAM | Bitstream SHA-256 |
|---|---|---:|---:|---:|---|
| pooling | `build/ppu-image/20261108T170500Z` | +14.633 ns | +0.037 ns | 2 | `1908003f…36a5` |
| conv | `build/conv-image/20261108T171500Z` | +0.412 ns | +0.076 ns | 8 | `cddb583b…8b08` |
| host-drivable (JTAG), two pages | `build/jtag-dual-image/20261109T001500Z` | +0.076 ns | +0.065 ns | 8 | `f53ae24a…b02e1` |
| host-drivable, three pages incl. FP32 GEMM | `build/jtag-dual-image/20261109T043000Z` | +0.141 ns | +0.036 ns | 8 | `f86d4d9c…f31416` |
| host-drivable, four pages incl. FP32 conv | `build/jtag-dual-image/20261109T062000Z` | +0.044 ns | +0.058 ns | 8 | `c849a69c…02061e` |
| **host-drivable, four pages, page-presence gated** | `build/jtag-dual-image/20261109T073000Z` | **+0.044 ns** | **+0.058 ns** | 8 | `73dd0365…94cf7` |
| host-drivable, six pages (many-port arrays) | `build/jtag-dual-image/20261109T120000Z` | **none** | **none** | — | synthesis failed: 73,728-bit many-port store |
| host-drivable, six pages (streaming RAMs) | `build/jtag-dual-image/20261109T180000Z` | **-1.549 ns** | **+0.016 ns** | 19.5 | **no bitstream: timing gate refused** (records core `7ed427c9`; current is `9da3dac4`, so rebuild for a source-matched number) |
| **host-drivable EW (elementwise/simple_add/FDIV), separate image** | `build/host-jtag-preparation/20261109T210015Z-emission/bitstream` | **+0.670 ns** | **+0.053 ns** | 256 | `b373ee70…f59a` |

All six completed runs have 0 failing endpoints, 0 `no_clock` pins and 0
unconstrained internal endpoints. The newest image adds `DPIP-1`/`DPOP-1`/`DPOP-2`
pipelining advisories alongside the existing `CHECK-3`/`REQP-1839` warnings;
none is a blocking severity. The conv image keeps three DRC warnings (`REQP-1839` ×20 on the BRAM
write address, `RTSTAT-10` on two unobserved `error_code` bits, and a `CHECK-3`
rule-limit notice); the pooling image has no DRC findings; the host-drivable
image carries `CHECK-3` and the same `REQP-1839` class, both warnings only.
CFGBVS-1 disappears once the electrical pair is supplied.

Two receipts are deliberately **not** published as evidence:

* `build/jtag-dual-image/20261109T031500Z` wrote a `.bit` but its process was
  stopped before the final report, so its `inputs.json` still says `RUNNING`.
  A `.bit` without a completed gate report is not a receipt.
* `build/jtag-dual-image/20261109T040000Z` and `...T043000Z` are superseded
  builds: the first had only three pages, the second predates the FP32 conv
  page. Their gate reports are real, but they do not describe the current top.

### The six-page build: from synthesis failure to timing closure

`build/jtag-dual-image/20261109T120000Z` was a real Vivado run of the six-page
top and it **failed at `synth_design`**. The error was not a constraint or
timing gate, it was the datapath:

```
ERROR: [Synth 8-3391] Unable to infer a block/distributed RAM for
'weight_store_reg' ... the number of bits (73728) is too large
[dissolveMemorySizeLimit is 65536]
```

`rk_conv_3x3_valid_c4_front` reads `weight_store` **combinationally at many
indices at once** (one read per kernel lane per channel) to build the 8192-bit
`frame_weight` bus. That is a many-port array, so Vivado cannot map it to BRAM
(`RAM has too many ports`), and it falls back to registers. Profile 2's C16
geometry needs `TAPS*WEIGHT_LANES*CHUNKS = 9*16*16*2 = 4608` halfwords =
**73,728 bits**, which is over the dissolve limit, so synthesis stops instead of
spending a quarter of the device on flip-flops.

Measured weight-store sizes per profile:

| Page | Capture | Weight halfwords | Bits | Fits the 65536 dissolve limit |
|---|---|---:|---:|---|
| profile 0 | 3×3 C4 OC16 | 1,152 | 18,432 | yes |
| profile 3 | 1×1 C4 OC16 | 128 | 2,048 | yes |
| profile 1 | 5×5 C4 OC16 | 3,200 | 51,200 | yes, but ~51k LUTs |
| profile 2 | 3×3 C16 OC32 | 4,608 | **73,728** | **no** |

### Round 1: the many-port arrays are gone (synthesis now passes)

`rk_conv_3x3_valid_c4_front` no longer holds a many-port array. Both the weight
BO and the feature window are **single-port block RAMs**, and
`frame_weight`/`frame_data` are registered buses filled one halfword per cycle.
Vivado maps all four conv pages' stores to block RAM:

```
conv_page       input_store_reg 2 K x 16, weight_store_reg 1 K x 16
conv_fp32_page  input_store_reg 2 K x 16, weight_store_reg 128 x 16
conv_k5_page    input_store_reg 2 K x 16, weight_store_reg 3 K x 16
conv_c16_page   input_store_reg 2 K x 16, weight_store_reg 4 K x 16
```

Synthesis now completes. `build/jtag-dual-image/20261109T180000Z` reached
routing with **324,049 nets fully routed** and a clean DRC (`CHECK-3`×2,
`DPIP-1`×12, `DPOP-1`×6, `DPOP-2`×6, `REQP-1839`×20 — all warnings).

### Round 2: it does not close timing at 50 MHz

That same run **failed the timing gate**. Receipt:

| Gate | Value |
|---|---|
| Status | **FAIL**, `bitstream_emitted=false`, `hardware_accessed=false` |
| WNS / TNS | **-1.549 ns** / -160.574 ns |
| Failing endpoints | **244 of 115,597** |
| WHS / THS | +0.016 ns / 0 |
| Slice LUTs | **228,817 (76.63%)** |
| Slice registers | 41,730 (6.99%) |
| Block RAM | 19.5 tiles (2.04%) |
| Worst path | `conv_c16_page/.../stage/data_q_reg[21]` -> `.../arithmetic/cmac/out_groups_reg[121]` |
| Path delay | 21.538 ns: **logic 4.325 ns (20%)**, **route 17.213 ns (80%)**, 52 logic levels |

`rk_frame_stage` did what it was for — the worst path starts at the stage's
output register, not the front's — but the CMAC cell's own combinational work
(32-lane exponent max, the donor multiplier, row sums, per-tag compensation and
a 32-way serial sum) plus the routing needed to reach it is 21.5 ns. With the
device at 76.6% LUT utilisation, 80% of that is routing.

**The six-page image with four separate 512-lane CMAC arrays does not fit 50 MHz.**
The failing endpoint count is 244, not a handful, so this is not a placement
outlier that another seed fixes.

Options, none of them free:

1. **Pipeline `rk_cmac_fp16_cell`.** Split the exponent-max reduction and the
   32-way sum into registered stages and carry valid/tag through them. This
   changes the cell's latency, so every conv and GEMM replay must be re-proven
   byte-for-byte.
2. **Share one CMAC array** between the conv pages with a time-multiplexed
   scheduler instead of four copies. Big architectural change; it also removes
   the 76.6% LUT pressure that makes routing dominant.
3. **Drop the C16 page** and ship five pages. Fewer endpoints failing because
   less logic, but it concedes profile 2 to simulation only.
4. **Lower the clock.** Legitimate but changes the documented 50 MHz contract;
   not done, and not proposed as a shortcut here.

No option was implemented in this turn. The receipt above is the deliverable:
the six-page build is **routed, DRC-clean and timing-refused**, and the exact
failing path is recorded rather than rounded away. See
`docs/CONV_PAGE_SCALING.md`.

### Dual-endpoint image

`ypcb_dual_endpoint_top` is the first host-drivable image: one AXI4-Lite slave
serves a 32 KiB memory window (`0x0000..0x7fff`) and **six** transport pages.

| Page | Address | Identity | Capture |
|---|---|---|---|
| conv FP16 profile 0 | `0x8000` | `0x524b4353` `RKCS` | 3×3 C4 OC16 |
| pooling | `0x9000` | `0x524b5050` `RKPP` | INT8 max k2s2 C16 |
| FP32 GEMM | `0xa000` | `0x524b434d` `RKCM` | all four GEMM shapes (decode-driven) |
| conv FP32 profile 3 | `0xb000` | `0x524b4415` | 1×1 C4 OC16, FP32 out |
| conv k5 profile 1 | `0xc000` | `0x524b4416` | 5×5 C4 OC16 |
| conv C16 profile 2 | `0xd000` | `0x524b4417` | 3×3 C16 OC32 |

`0xe000` and above is an explicit SLVERR. The host loads the frozen BOs through
the memory window (`rk_axil_mem_bridge`, one 32-bit access -> two halfword
transactions), submits through a page, and reads the complete output BO back.

Each page is a **separate instantiation**, not a run-time profile switch: the
conv geometry is an elaboration parameter. The GEMM page is the exception —
`rk_cmac_profile` derives rows/ai/ao from the command stream, so one page serves
`gemm_m2_n2_k1`, `gemm_m1_n16_k32`, `gemm_m2_n16_k32` and `gemm_m4_n32_k64`
with no extra LUTs.

`tools/dual/run_dual_endpoint.py` replays **nine** modes (0-8). Modes 1 and 2
compare the entire captured BO; mode 3 asserts the cross-page exclusion while a
conv job runs; modes 4-5 do the same for the FP32 GEMM page; mode 6 runs the
FP32 conv profile on `0xb000`; modes 7-8 run conv profiles 1 and 2 on `0xc000`
and `0xd000`. The GEMM case is selectable (`--gemm-case`). See
`docs/DUAL_ENDPOINT_IMAGE.md`, `docs/CONV_FP32_PAGE.md` and
`docs/GEMM_FP32_AXI_PAGE.md`.

A full Vivado run of the current top (`build/dual-image/20261108T134500Z`)
reached route with **WNS +0.260 ns / WHS +0.055 ns, 8 × RAMB36, 46,819 LUTs,
19,972 registers, 0 DSPs, 0 failing endpoints**, then stopped before a
bitstream on `NSTD-1`/`UCIO-1`: 152 of 156 logical ports are the 32-bit AXI
slave, and no board pin budget for it exists. **No bitstream exists for this
image, and none should be invented.** Use the pin-free successor instead:
`ypcb_jtag_dual_top` over the USER2 mailbox is routed and emitted —
see `docs/JTAG_DUAL_IMAGE.md`.

## 6. Verification run just now

```
python3 -m unittest tests.test_dual_endpoint_contract    -> Ran 61 tests  OK
python3 -m unittest discover -s tests/conv  -p 'test_*contract.py'  -> Ran 60 tests  OK
python3 -m unittest discover -s tests/ppu_pooling -p 'test_pool_*contract.py'
                                                          -> Ran 106 tests OK
python3 -m unittest discover -s tests/cmac -p 'test_*contract*.py'
                                                          -> Ran 20 tests  OK
make axil-mem-bridge-test   -> PASS AXI_MEM_BRIDGE responses=14
make jtag-axil-bridge-test  -> PASS JTAG_AXIL_BRIDGE sequences=9
make cmac-fp32-writer-test  -> PASS CMAC_FP32_WRITER writes=6 (Icarus + Verilator)
make cmac-output-fp32-test  -> PASS CMAC_OUTPUT_FP32 writes=6 (Icarus + Verilator)
make cmac-gemm-fp32-test     -> 4/4 GEMM fixtures PASS (Verilator)
make cmac-gemm-fp32-four-state-test -> 4/4 GEMM fixtures PASS (Icarus)
make conv-simple-fp32-test   -> profile 3 PASS in both simulators
make gemm-fp32-axi-test     -> 5/5 modes PASS (Verilator), k=1 byte-exact
make gemm-fp32-axi-four-state-test -> 5/5 modes PASS (Icarus)
make generated-check        -> pooling demo ROM matches the frozen capture
git diff --check           -> clean
```

Dual-endpoint replay (`tools/dual/run_dual_endpoint.py`) on the **six-page**
top: all nine modes (0-8) have **PASS** Verilator receipts
(`build/dual-endpoint/verilator-20261109T034423Z` modes 0-6,
`...verilator-20261109T031949Z` modes 7-8). Their recorded **top** hash matches
the file on disk, but the recorded `rk_conv_3x3_valid_c4_front.sv`,
`rk_frame_stage.sv` and `rk_conv_simple_core.sv` hashes predate the streaming
front and the stage, so they are **stale for the current RTL** and must be
regenerated. The Icarus nine-mode replay was started and abandoned when the
server restarted; **no Icarus receipt is claimed**, and older trees were deleted
rather than carried forward.

Mode 6 compares the complete 4096-byte BO with its explicit `0.001` bound (63 of
1024 words differ at the last bit, worst 4.77e-7). Modes 7-8 compare the complete
4096-byte BO at the capture's own output base (`0x4000` and `0x5000`) and are
byte-exact.

USER2-mailbox replay (`tools/host/run_jtag_dual.py`) on the pin-free top:
**five modes PASS in Verilator** on the **four-page** image
(`build/jtag-dual/verilator-20261109T013805Z`, modes 0-4), plus a selectable-GEMM
mode-3 run (`...T020931Z`, `gemm_m2_n16_k32`). Those receipts record a real
`Verilator 5.048` version string and source hashes before/after the run.
Mailbox modes 5 and 6 (conv profiles 1 and 2 on `0xc000`/`0xd000`) also
**PASS in Verilator**, with real tool versions and matching top hashes
(`...verilator-20261109T034146Z` mode 5, `...verilator-20261109T040013Z`
mode 6). The first mode-6 attempt failed on a **bench defect**, not RTL: the
mailbox bench's scratch arrays were fixed at 2048 words and profile 2's weight
BO is 2304; they are now 4096.

Mode 1 is a conv job loaded entirely through 64-byte frame writes with the
**complete 4096-byte BO** compared back (195 frames); mode 2 is the same for
pooling (212 frames); mode 3 is the FP32 GEMM job (280 frames); mode 4 is the
FP32 conv profile-3 job (175 frames, explicit `0.001` bound). Mode 0 covers page
identities, word/block round trips, misaligned-block refusal and unmapped-page
SLVERR + quarantine.

Conv endpoint sweep (`tools/conv/run_conv_simple_axi.py`): **8/8 modes pass in
both simulators for the three FP16 endpoint profiles**
(`build/conv-axi/iverilog-20261108T150115Z-{0,1}`,
`build/conv-axi/iverilog-20261108T163358Z-2`,
`build/conv-axi/verilator-20261108T150115Z-{0,1,2}`). The C16 run needed the
runner's wall-clock cap raised from 900 s to 7200 s; it was a timeout, never a
numerical failure.

The **FP32 endpoint profile (3)** is 8/8 in Icarus
(`build/conv-axi/iverilog-20261108T194552Z-3`). Its Verilator leg was stopped
after 3 of 8 modes, so that partial tree was deleted and **no Verilator receipt
is claimed for the FP32 endpoint** until a complete run exists.
Pooling endpoint sweep (`tools/ppu/run_pool_axi.py`): 8 modes pass in both.

GEMM FP32 replay (`tools/cmac/run_gemm_fp32.py`): **all four frozen
`conv-gemm-vendor` fixtures pass in both simulators**, each comparing the
complete 4096-byte output BO. Latest complete pair of sets:
`build/cmac-gemm-fp32/iverilog-20261108T195133Z-*` and
`build/cmac-gemm-fp32/verilator-20261108T200138Z-*`. The k=1 case is byte-exact
(worst deviation 0); the k=32 and k=64 cases carry the family's declared `0.1`
bound and measure 1.9e-6, 1.9e-6 and 1.27e-4.

## 7. Ordered remaining work

| # | Gap | Size |
|---|---|---|
| 1 | Conv + pooling AXI endpoints | **done** — both pages, 8 modes, dual-simulator |
| 2 | Host-drivable dual image | **done as a bitstream** via the pin-free USER2 wrap; the bare-AXI variant stays unbuilt |
| 3 | Physical host transport | **done to a bitstream** — `rk_jtag_axil_bridge` + `ypcb_jtag_dual_top`; Verilator replays load both BOs through frames and compare the complete output; Vivado emitted `rk_jtag_dual.bit` |
| 4 | `conv-gemm-vendor` GEMM / FP32 / vendor-BY_K RTL | **GEMM FP32 leaf done**: decoder variant, FP32 tail, FP32 address mode; 4/4 frozen GEMM fixtures pass in both simulators. Two BY_K cases and one multitask depthwise case still need a separate datapath |
| 5 | conv-simple: 3 device/host-disagreement captures | **3 captures rejected**; needs capture investigation, not RTL. The FP32 capture now executes |
| 6 | Pooling leaves | **done** — all 20 fixtures execute in both simulators |
| 7 | Board run, cold boot, PCIe observation | **none** — this is the only remaining step that needs the card and explicit authorization |
| 8 | Audited release gate: `CONFIG_VOLTAGE`/`CFGBVS` pair is donor-derived, not measured on this card | release gate |
| 9 | Six-page bitstream | **FAILED timing**: routed and DRC-clean, WNS -1.549 ns on 244/115,597 endpoints. Worst path is the C16 CMAC cell output (`stage/data_q` -> `cmac/out_groups`), 21.5 ns with 80% route at 76.6% LUT utilisation. Four 512-lane CMAC arrays do not fit 50 MHz |

The honest answer to "can it run on FPGA?" is **not yet observed**. Six
bitstreams exist, and the newest emitted one is the **four-page** image; the
six-page top synthesizes and routes but **fails 50 MHz timing**, so it has no
bitstream. Nothing has been programmed, no cold boot was measured. The corpus is
covered much more broadly in **simulation** - every frozen conv-simple profile,
all four GEMM shapes and all 20 pooling fixtures replay - but simulation is not
FPGA execution.

What remains between this tree and "all examples run on FPGA":

1. **All four conv-simple profiles are now image pages**: profile 0 at
   `0x8000`, profile 3 at `0xb000`, profile 1 at `0xc000`, profile 2 at
   `0xd000`. The GEMM page at `0xa000` is decode-driven and serves **all four
   frozen GEMM shapes**. Dual modes 0-8 and mailbox modes 0-6 have Verilator
   PASS receipts, but those receipts predate the streaming front and the frame
   stage; they are stale and must be regenerated.
2. `ypcb_dual_endpoint_top` has **six** pages now. Its bare-AXI variant still
   cannot become a bitstream (no pin budget); the JTAG USER2 image is the
   buildable form.
3. Scaling by adding pages has now been **measured and found not to close**.
   The four-page image already used **96,749 LUTs (32.4%)** with only
   **+0.044 ns WNS**. The six-page streaming-RAM design reaches placement and
   routing but misses 50 MHz at **WNS -1.549 ns** (244 endpoints, 76.6% LUTs).
   See `docs/CONV_PAGE_SCALING.md`; four separate 512-lane CMAC arrays do not
   fit the period, so the fix is architectural (pipeline the cell or share one
   array), not another page.
4. The three vendor-BY_K conv cases have no RTL at all; the four GEMM cases
   do, and pass through the page.
5. Three conv-simple and three conv-gemm-vendor captures are rejected because
   the device contradicts the host oracle. That is a capture-integrity
   question, not an RTL one.
6. The image still serves seven selected jobs, not the whole corpus. Pooling
   is one capture per image; only the GEMM page is multi-shape.
7. Programming the card and reading a cold-boot result requires an explicit
   instruction and an audited target. Nothing in this tree touches hardware.
| O2c | **OP DISPATCHER INTEGRATION — THREE REAL BUGS FOUND AND FIXED 2026-11-12.** (A) `desc_ready` is a SEQUENCER OUTPUT but was also driven by a constant → Vivado **CRITICAL WARNING 8-6859/8-6858**, and 8-6858 means the constant wins so the sequencer's real output was DISCARDED. **Verilator reported MULTIDRIVEN: 0** — lint and synthesis do not check the same properties. (B) the dispatcher received an ABSOLUTE address while its register decode is page-relative, so **no RKOP register could ever be written** (bench: `addr=00020010 status=00`). (C) the arbiter grant dropped **mid-transaction** when the sequencer deasserted awvalid after its handshake, so the response mux flipped owner and the host re-read a STALE response (diagnostic: `seq_got=001f seq_want=0020`). All three fixed. Two stale "0x0002_0000 is unmapped" assertions (scaffold bench + `UNIFIED_TOP_PROBES`) were **updated with reasons** and positive dispatch-page probes added. **New fast verification path discovered:** `-DUNIFIED_TOP_PROBES` runs in seconds → `UNIFIED_TOP_PROBES PASS probes=28 holes=7 PAGE_MASK=111111111` (vs the 10-minute mailbox bench). Elaboration clean, UNOPTFLAT 0, synthesis CRITICAL WARNINGs now 0. **Bitstream with the dispatcher still does not exist** — clean rebuild `unified-disp4-…` in flight. `build/unified-image/DISPATCHER_INTEGRATION_BUGS_20261112.md` | engineering |
| O2b | **OP DISPATCHER — INTEGRATED into `ypcb_unified_top` 2026-11-12.** `PAGE_MASK` widened 8→**9 bits** (`BIT_DISPATCH=8`), new `T_DISPATCH` target, `0x0002_0000` decoded to the RKOP dispatch page, dispatcher+sequencer instantiated, and a **2:1 latched-grant AXI-Lite arbiter** (JTAG bridge `b_*` vs sequencer `seq_*`) feeding the existing transaction sequencer as `vh_*` — so the decode, the page routing and every proven engine page are behaviourally untouched. **Elaborates clean, `verilator -Wall` UNOPTFLAT = 0, MULTIDRIVEN = 0, no dangling dispatcher signals.** Scaffold bench hole 0 PASS (`pages=6 hole=0 frames=32 checks=53`). Four real bugs fixed during integration: MULTIDRIVEN on `eng_start_ready[0]` (sequencer `desc_ready` is not a start-ack); `decode()` still 8-bit after the 9-bit widening (would have silently dropped the dispatch bit); dead `s_axil_*` nets; and the scaffold bench's hole-0 SLVERR assertion, which MOVED to `0x0002_2000` with the reason recorded. **NOT yet in a bitstream** — full 7-hole sweep and the Vivado rebuild are still outstanding; `530547a7…` is the previous image. `build/unified-image/OP_DISPATCHER_INTEGRATED_20261112.md` | engineering |
| O2a | **OP DISPATCHER — BUILT, PROVEN end-to-end in BOTH simulators, NOT YET IN THE IMAGE.** `rtl/rk_op_dispatch.sv` (descriptor page RKOP at `0x0002_0000`: OP → engine slot, 8 refusal codes, one-job-at-a-time) + `rtl/rk_op_dispatch_sequencer.sv` (issues the selected page's own 4 launch registers over AXI). `tests/merged/test_op_dispatch.py` (5 tests, 56 checks: routing, verbatim passthrough, every refusal) and `tests/merged/test_op_dispatch_integration.py` (4 tests, 11 checks: **ONE descriptor → REAL EW page → job runs → output = 9.0**). Six real defects found by these benches (level-driven start restarting engines forever; OKAY on a refused submit; undriven sequencer AXI responses looping step 0 1000×; dead-stubbed EW slot hiding the real job; 3k-clock wait for a 49k-clock job; hand-built BO that wrote nothing). **Integration into `ypcb_unified_top` was attempted and REVERTED** — the sequencer's AXI master needs a single-mux page-bus injection plus engine busy/done aggregation; my per-page attempt produced multiple drivers of `seq_awready`. The top is back to its gate-clean state (0 UNOPTFLAT) and the bitstream is untouched. `build/unified-image/OP_DISPATCHER_20261112.md` | engineering |
| O1cG | **EW-FP16/FDIV EXECUTES end-to-end — PROVEN 2026-11-12, 62/62 cases in BOTH simulators.** New bench `tests/tb_ew_page.sv` + runner `tools/merged/run_ew_page_corpus.py` + stager `tools/merged/stage_ew_page_case.py`, wiring page → adapter → aperture → rk_bram exactly as the top does, staging through the real host port and comparing to the frozen reference. `ew-fp16` **54/54 PASS** (104 runs exact, 4 runs the DOCUMENTED one-ULP-low `RK_FDIV_3G_RNE` behaviour per docs/INTERFACE.md:107), `fdiv-systematic` **8/8 PASS** (no binary oracle: jobs execute, no numeric claim). Five real bugs found to get there (rready/bready sequencing; `regcmd_index` is a QWORD index; `START_AMOUNT` is a QWORD count — using words faulted the DMA with code 3; command-BO staging truncation; output readback truncation). Permanent gate `tests/merged/test_ew_page_execution.py` (4 tests OK). `build/unified-image/EW_EXECUTION_EVIDENCE_20261112.md` | engineering |
| O1cF | **EW adapter — INTEGRATED into the unified top 2026-11-12.** `rtl/rk_ew_axi_bridge.sv` (29/29 both sims) now replaces BOTH tie-offs in `fpga/ypcb_unified_top.sv`: the EW page's `m_axi_*` channels are real nets and the aperture's `engine_*` port is connected. **No EW job has been executed end-to-end through the unified image yet** — that is the next evidence step. | engineering |
| O1c | **EW AXI→engine adapter EXISTS (2026-11-12), not yet integrated.** `rtl/rk_ew_axi_bridge.sv` (438 lines, sha `bd11b560…c786`), additive, no proven module edited. Bench against the REAL aperture + REAL `rk_bram`: **29/29 checks, 0 failures in Icarus 14.0 AND Verilator 5.055**; adapter lints 0 warnings. Contract derived from `rk_axi_mem` (the inverse converter): beat stride 64 B, lane stride 2 B, partial halfword strobe = explicit SLVERR, holes = SLVERR while still consuming all W beats, bounded watchdog. **Not in any built image yet**, so the EW memory path still dead-ends. `build/ew-adapter/EW_AXI_BRIDGE_RESULT_20261112.md` | engineering |
| O1dF | **`rk_ew_axi` `busy` output — ADDED 2026-11-12.** `output logic busy; assign busy = core_busy;` — purely additive, it exposes existing state (`core_busy` is `rk_ew_dma.busy`, the fetch+execute window). Now wired as `page_busy` in BOTH `ypcb_image_b_top` and `ypcb_unified_top`, giving the aperture the two-way handshake the proven ew-int page uses. **Zero combinational loops** (`verilator -Wall` UNOPTFLAT = 0). | engineering |
| O1d | **`rk_ew_axi` needs one new output: `busy`.** It exports only `irq`; its internal `core_busy` already exists (`rk_ew_axi.sv:56`) and is the correct signal for `rk_ew_aperture.page_busy`. Feeding the aperture's own `busy` back is a combinational loop — **Image B did exactly that** and the unified top removed it. Minimal proposed addition (`output logic busy; assign busy = core_busy;`) is **NOT applied** — needs a reviewed decision. Precedent: `rk_ew_int_page_axi` drives `page_busy` from its own FSM (`:198`) | engineering + user decision |
| O1e | **RESOLVED 2026-11-13 — the op dispatcher now exists IN the image and its page decodes.** `rtl/rk_op_dispatch.sv` + `rtl/rk_op_dispatch_sequencer.sv` are instantiated in `ypcb_unified_top`, and the current bitstream `0180fb41…` binds `PAGE_MASK=9'b111111111` with `op_dispatch` in `required_pages`, so `0x0002_0000` routes to `T_DISPATCH` (`unified-disp7-…/vivado.log:176`, `vivado-stdout.log:18,2784`). Limit: one descriptor per engine slot, and FINDINGS 6/7 are open (Section N3). Historical spec: `build/unified-image/UNIFIED_TOP_REPORT_20261112.md` §8 | engineering |
| O2 | conv `CVT_CON0` / taps>1 weight-layout selector (contract change) | engineering |
| O3 | conv-fp16 9th fixture promotion (reviewed freezer) | engineering |
| O4 | Harnesses for A / B / pooling-corpus do not exist; only the six-page and EW images have harnesses | engineering |
| O8 | **DUAL TRANSPORT (JTAG + PCIe): RTL PROVEN 13/13 in BOTH simulators. A PCIe-bearing DESIGN now synthesises, places, ROUTES and passes DRC — but FAILS TIMING inside the XDMA IP and NO bitstream was emitted.** Measured per-clock slack: **all project clocks pass** (`sys_clk` +10.927, `pcie_refclk` +9.029, `xdma_aclk` +0.860, `jtag_tck` +156.963 ns); the failures are **XDMA-internal** — `userclk2` **−1.144 ns / 163 endpoints** and `userclk1` −0.046 ns / 1. This is a KNOWN PCIe-IP property documented in the reference tree (create_project.tcl:186-187 'r150m: userclk2 −0.176 ns', mitigation = an XDMA pblock), which has now been added to the build script; whether it closes is being measured. `build/pcie-image/DUAL_TRANSPORT_BUILD_ATTEMPT1_20261112.md` New additive RTL `rtl/rk_axil_cdc.sv` (xdma_aclk→sys_clk AXI-Lite crossing) + `rtl/rk_axil_dual_transport.sv` (JTAG>PCIe arbiter onto ONE register slave); `fpga/ypcb_pcie.xdc` (PCIe pins from vendor XDC: refclk J8, PERST Y26, GTXE2 lanes X0Y23..X0Y16); fresh XDMA OOC checkpoint `build/pcie-image/xdma-ooc/run-3/components/xdma_ooc.dcp` (8,996,772 B, sha `38cb932a…`), generated from the installed `xdma_v4_2` IP because the repo's pinned external DCP is absent. Measured XDMA cost: **18,904 LUTs / 21,013 regs / 23.5 BRAM / 8 GT lanes**, so unified+PCIe is **~84.9 % LUTs, ~93.2 % slices** (fits, tight). NOT proven: no PCIe-bearing bitstream, no link training, no BAR enumeration, XDMA `M_AXI` DMA master not connected, `iic_pcie_*` unconstrained. `build/pcie-image/DUAL_TRANSPORT_RTL_EVIDENCE_20261112.md` | engineering + user (needs card in a PCIe slot) |
| O5 | No image or harness demonstrates the `ew-fp16` **54** or `fdiv-systematic` **8** bundle cases on FPGA — the EW harness drives 9 *production backend* captures with **zero name overlap** | engineering |
| O6 | Verilator pin ≥5.048 needed on this host (or a reviewed version-guard in `vendor.vlt`) | engineering |
| O7 | `build/verif/frozen_hashes.json` absent → freeze figures not re-auditable here | engineering |

**No board has ever been programmed or observed.** Every receipt on this host
records `hardware_accessed=false`.

---

## 2026-11-10/11 current status (supersedes the dated rows below where they conflict)

Updated 14:10 HKT. The sections after this one are the 2026-11-09 long-form
snapshot; this block is the current state. Live: the runtime-engine equivalence
verdict run is executing (long, ~35 min so far) on a cool host window.

### A. Objective-level status ("run all ~/rk3588/examples on the FPGA")

| Definition-of-done item | State |
|---|---|
| Every captured example has an executing command stream / page or leaf | **Partial, much improved**: conv-simple 4/4 in adopted image; pooling 19/19 replay through the pooling-corpus image (Icarus+Verilator PASS, bitstream deferred by cooling); GEMM 4/4 in image; conv-fp16 9/9 live-verified (defined-lane) and runtime-decoded engine prototype at equivalence-verdict stage; EW families covered by the emitted EW image; ew-int / vendor-ABI / dtype-shape cases explicitly unsupported |
| One bitstream carries needed pages, closes timing/DRC, SHA recorded | **Two emitted**: six-page `20261109T160627Z` (PASS, WNS +3.952, SHA `81eef4cd…4d39`) and EW image `host-jtag-preparation/20261109T210015Z-emission` (PASS, WNS +0.670, SHA `b373ee70…f59a`). Pooling-corpus image: design+dual-sim PASS, bitstream deferred (thermal); merged single-image plan written (`docs/MERGED_IMAGE_PLAN.md`, D1-D5 decided) |
| Image programmed onto an audited board | **No** — nothing programmed/flashed, `hardware_accessed=false`; DLC10 cable not attached |
| Examples submitted/read back/compared on hardware | **No** — FPGA board session awaits cable + user authorization (RK3588 live differential is separate silicon evidence) |

### B. Real-silicon (RK3588) differential status

| Item | State |
|---|---|
| Live capture corpus | 122/122 READY captured across 7 families |
| P0 image-corpus verification | Complete: 8 locked jobs / 35 case-runs; conv-simple 4/4, pooling 1/1, GEMM 3/4 exact + 1 within 9.54e-7; live SHA == frozen captures |
| P1 family-wide differential | **38/38 READY PASS** (conv-fp16 9/9 defined-lane exact; conv-gemm-vendor 10/10; pooling 19/19); one class-D padding non-determinism documented |
| P2 live differential + probes | **ew-fp16 54/54 complete-BO exact** (donor oracle 52/54; exactly the 20 documented A/7 one-ULP lanes), determinism **5/5 byte-identical** across separate lock windows, boundary probes reproduce only the documented class-D blockers |
| FDIV differential | **Closed 1,452/1,452 captured lanes** live-verified vs capture + three-guard-bit model |
| Race control | Single owner, `flock -x -w 900`, one runner, fresh dirs, hashes both ways — no violations |

### C. RTL / image / engine workstreams

| Workstream | State |
|---|---|
| Six-page adopted image | PASS + bitstream `81eef4cd…4d39`; replay matrix partially refreshed (vendor 16/16, dual 0-5, mailbox 0) |
| CMAC cell/array timing fix (option A) | Done; proofs PASS; 50 MHz closed |
| EW image (elementwise/simple_add/FDIV) | **Emitted** `b373ee70…f59a` (WNS +0.670, 6,157 LUTs), admission `SOURCE_INTACT_REVIEW_PENDING` (human reviewer); FDIV audited end-to-end |
| Pooling-corpus image (19 fixtures) | **Design frozen**; Icarus+Verilator 19/19 PASS; **D2 measured whole-image synth: 110,107 LUTs (36.87 %), 33,044 regs, 8 RAMB36** (2.4× the labelled pre-synth estimate — two expensive leaves page0/page3 were never sampled; OOC method validated); full build queued; hotspots page0 55.3k/page3 11.9k noted as future optimisation only. Image B budget ~120k (40 %), ample headroom |
| Runtime-decoded conv engine | **FULLY VERIFIED** (leg A 3/3 PASS byte-exact; leg B 51/51 controls); **D1 measured: 167,858 LUTs (56.2 %), 29,664 FFs, 12 BRAM, 15 DSP** with additive C16xK16 engine (-49.9 % vs 335k prototype); frozen production files untouched (518/518); **two-image split adopted** (Image A conv+GEMM ~176k; Image B pooling+EW ~40-45k); next: parameterised leg A/B hash-bound re-run → S1 page attach → builds in cool windows |
| Multi-image deployment | Documented (`BOARD_RUN_PREP.md` §15-17); **85 offline host tests OK**; two pinned fail-closed replay harnesses + operator runbook; EW inventory filled; pooling pending bitstream |
| Two-image split (S1/S3 scaffolding) | **Adopted** after D1: Image A = runtime conv + GEMM (~176k LUTs), Image B = pooling band + EW FP16/FDIV + ew-int (~40-45k). Image A top/profile/renderer/REF_NAME gates + ABI bench PASS + replay plan (15 fixtures/796 QWORDs, PLAN_READY). Image B top/profile/renderer scaffolded; **ew-int page-form complete**: 4-bank 16 KiB aperture audit PASS, RKEI page + aperture RTL, 15/15 both-sim BO replays + 8 negatives PASS, ABI STATUS correction pending profile fix; 50+ merged offline tests. Gates: conveng GREEN + wrapper → S1 replays; ewint refs flip + S3/S4 replays; builds in Lead-scheduled cool windows |
| Host power/thermal | New charger fixed brownouts; guard **v4.3** (sustained median 97 °C / instant 104 °C / streak 101×2 — temporary for shared host); shared cooperative heavy lock + gate documented (`docs/HOST_SHARED_LOCK.md`) |
| Shared host coordination | **Done**: one lock `/tmp/rknpu-heavy.lock`, shared gate `/tmp/rknpu-heavy-gate.sh` (sustained <72 °C, pin/quota, log), FIFO fairness; `foreign_hold` SIGSTOP only as fallback |

### D. Verification matrix (FINAL-freeze source-hash bound)

| Leg | State |
|---|---|
| Vendor conv 8 cases × 2 simulators | **16/16 PASS** |
| Dual-endpoint (six-page image) | modes **0-5 PASS**; mode 6 aborted ×4 (all thermal/foreign-load interruptions, excluded); modes 7-8 pending |
| USER2 mailbox | mode 0 PASS; modes 1-2 pending; 3-6 deferred |
| Conv-simple standalone 4 profiles | queued behind priority legs |
| Contract suites | 247 image/conv/ppu/cmac tests OK; `make generated-check` OK; frozen manifest 518/518 |
| Runtime-engine equivalence | decoder 13/13 PASS; replay verdict in progress (frame-stream + full-image compare) |

### E. Open blockers / decisions

| Item | Owner |
|---|---|
| DLC10 cable attached + explicit authorization for volatile load | **user** |
| Host cooling marginal + shared TPU/openTPU/ladder load; cooperative lock now in place, TPU side to adopt `/tmp/rknpu-heavy-gate.sh` | user + both projects |
| Runtime-engine equivalence verdict → leg B controls → area estimate (D1) | conveng (running) |
| verif mode-6/7/8 + mailbox 1-2; conv-simple | verif |
| Pooling exact fit + Icarus receipt refresh + full build (cool window needed) | share |
| Merged-image staged build (D1-D4 decisions recorded; needs cooling + area numbers) | timing/Lead |

## 1. Capture corpus and fixture coverage

Checked against the family manifests under
`build/rk3588-example-captures/` and the fixtures under `tests/`.

| Capture family | READY | BLOCKED | Fixtures pinned | Missing |
|---|---:|---:|---|---|
| `ew-fp16` | 54 | 0 | vectors + fixtures | 0 |
| `ew-int` | 15 | 3 | vectors | — |
| `pooling` | 19 | 2 | **19 / 19 READY** (+1 source-derived) | **0** |
| `fdiv-systematic` | 8 | 0 | vectors | 0 |
| `conv-fp16` | 9 | 5 | **9 / 9** | **0** |
| `conv-gemm-vendor` | 10 | 3 | **7 frozen** | **3 rejected** |
| `conv-simple` | 7 | 5 | **4 frozen, all executing** | **3 rejected** |

Notes that the counts above hide:

* The 20th pooling fixture, `fp16_max_k16s16_c8_h16w16`, is source-derived
  rather than captured; all 19 READY captures are frozen.
* All four frozen `conv-simple` captures now execute. The fourth,
  `conv_simple_fp16_1x1_c4_h8_w8_oc16`, has FP32 device output and runs through
  profile 3 plus `rk_conv_output_c1c2_fp32`; it is no longer data-only.
* Three `conv-simple` READY captures are **rejected**, not pending: the device
  output disagrees with the host oracle (1536, 7 and 13 elements respectively).
  Details in `docs/CONV_SIMPLE_FIXTURES.md`.

## 2. Convolution RTL — replay status

| Profile | Case | Icarus | Verilator |
|---|---|---|---|
| 1×1 C8 | `conv_1x1_valid_c8_h5_w5_oc8` | PASS | PASS |
| `VALID` | `conv_3x3_valid_c4_h9_w9_oc4` | PASS | PASS |
| `STRIDE2` | `conv_3x3_stride2_c4_h11_w11_oc4` | PASS | PASS |
| `PAD1_ZERO_FRAME` | `conv_3x3_pad1_zero_frame_c4_h9_w9_oc4` | PASS | PASS |
| `GROUPED_C2` t0 / t1 | `conv_grouped_3x3_c4_h5_w5_oc8_g2_task0/1` | PASS | PASS |
| `SPLIT_OC_C16` t0 / t1 | `conv_splitoc_3x3_c16_h9_w9_oc16_task0/1` | PASS | PASS |
| `DEPTHWISE_C3` | `conv_depthwise_3x3_c3_h11_w28_oc3` | PASS | PASS |
| **conv-simple k3×3 C4 OC16** | `conv_simple_fp16_3x3_c4_h8_w8_oc16` | **PASS** | **PASS** |
| **conv-simple k5×5 C4 OC16** | `conv_simple_fp16_5x5_c4_h8_w8_oc16` | **PASS** | **PASS** |
| **conv-simple k3×3 C16 OC32** | `conv_simple_fp16_3x3_c16_h8_w8_oc32` | **PASS** | **PASS** |
| **conv-simple k1×1 C4 OC16 (FP32)** | `conv_simple_fp16_1x1_c4_h8_w8_oc16` | **PASS** | **PASS** |

The FP32 row is a single-job replay (`tools/conv/run_conv_simple_fp32.py`,
profile 3, `OUTPUT_FP16=0`; receipts
`build/conv-simple-fp32/{iverilog,verilator}-20261108T193215Z`). The complete
4096-byte BO is compared with an explicit `0.001` absolute bound: 63 of 1024
words differ at the last bit, worst deviation 4.77e-7. Byte-exactness is not
claimed there, because the capture's oracle is float64 rounded to float32 and
this RTL accumulates in the NVDLA CACC.

The conv-simple rows run 13 modes each (complete output BO plus six
raw-profile rejections, four memory faults and one second-stream rejection) in
both simulators. The 5×5 and C16 cases only pass once their captured BO
placement (`0x4000`/`0x5000` output) is honoured; the earlier failures were
hardcoded addresses in the bench, not arithmetic.

## 3. Pooling RTL — executing profiles

**All 20 frozen pooling fixtures now execute, each in both simulators**, with
a complete-4096-byte-BO comparison and two negative controls per run:

| Group | Cases |
|---|---|
| FP16 max | valid C8 4×4, padded (−inf) 2×2, C3 tail 2×2 s2, indexed 2×2 s2, global 16×16, **padded 3×3 s2 H4W4** |
| FP16 min | valid C8 4×4 |
| FP16 average | C8 4×4 s1 (atol 0.0625), global C8 3×5, **padded 2×2 s1 H1W1 ×2** |
| INT8 | max/min C16 2×2 s2, **1×1 C32 identity**, **Q16 averages ×2** |
| INT16 | max/min C8 2×2 s2, **Q16 averages ×2** |

The Q16 average rule is documented as **candidate behaviour**: every captured
lane sum is an exact multiple of the area, so truncation toward zero and floor
division are indistinguishable in the data. The leaf divides by the kernel area
and records that the reciprocal form does *not* reproduce the k3×3 captures.
See `docs/PPU_Q16_AVERAGE.md`.

## 4. Elementwise

| Profile group | Evidence |
|---|---|
| `ew-fp16` ADD/SUB/MUL/MAX/NEG | real RK3588 differential, exact at 8 lanes |
| `ew-fp16` FDIV | 1,452 captured lanes match, incl. 20 A/7 one-ULP-low |
| `ew-int` INT8/16/32 | captured vectors, model + RTL suites pass |
| `fdiv-systematic` | 8 class-row matrices pass |

This is the only group with real-silicon differential evidence.

## 5. Endpoint / board

| Layer | State |
|---|---|
| Raw conv cores | 9 profiles + 4 conv-simple profiles, dual-simulator |
| FP32 GEMM page | **exists** — `rk_cmac_gemm_axi` (RKCM), 5 standalone modes + 2 image modes + 1 mailbox mode, all in both simulators; the page is decode-driven, so **one page serves all four frozen GEMM shapes** |
| AXI4 -> halfword bridge | **exists** — `rk_axi_mem_slave`, unit bench PASS |
| Conv descriptor DMA | C4 profiles only |
| Conv AXI-Lite endpoint | **exists** — `rk_conv_simple_axi` (RKCS), 8 modes; all four profiles pass in both simulators, and each profile is now its own image page |
| Pooling AXI-Lite endpoint | **exists** — `rk_ppu_pool_axi` (RKPP), 8 modes, both simulators |
| Host memory bridge | **exists** — `rk_axil_mem_bridge`, unit bench, 8 cases |
| Unmapped-address rejection | **exists** — `rk_axil_error_slave`, always SLVERR |
| Dual-endpoint image (`ypcb_dual_endpoint_top`) | **exists and simulates** — one AXI port, **six** pages (conv FP16 p0, pooling, FP32 GEMM, conv FP32 p3, conv k5 p1, conv C16 p2), host-loaded BOs |
| Dual-endpoint build profile | `fpga/dual/sources.json`, renderer + gates |
| Conv in a top-level design | **yes** — `ypcb_conv_simple_top`, bitstream emitted |
| conv-simple descriptor + core (`rk_conv_simple_core`) | exists, 4 profiles; all four are now separate image pages |
| Pooling raw DMA + 8 FP16 profiles | exists, simulation only |
| Signed-integer k2s2 reducer | exists, dual-simulator |
| INT8 26-QWORD descriptor endpoint | exists, 9 modes, dual-simulator |
| Pooling board image (`ypcb_ppu_i8_top`) | routed **and emitted**: `rk_ppu_i8.bit` |
| Conv board image (`ypcb_conv_simple_top`) | routed **and emitted**: `rk_conv_simple.bit` |
| Build profiles | explicit in `fpga/ppu/sources.json`, `fpga/conv/sources.json`, `fpga/dual/sources.json` |
| Bitstream | **six emitted**, all with `CONFIG_VOLTAGE 1.8` / `CFGBVS GND`. The newest (`...T073000Z`) carries **four** pages and asserts each instance exists. The **six-page** top synthesizes and routes but **FAILED the 50 MHz timing gate** (WNS -1.549 ns, no bitstream) — see "The six-page build: from synthesis failure to timing closure" below |
| FPGA board run | **none** — nothing programmed, no cold boot |
| Host driver | **none** — no driver has run on the card. The pin-free USER2 image now exists as a bitstream; the bare-AXI variant stays unbuilt (no pin budget) |

| Image | Receipt | WNS | WHS | BRAM | Bitstream SHA-256 |
|---|---|---:|---:|---:|---|
| pooling | `build/ppu-image/20261108T170500Z` | +14.633 ns | +0.037 ns | 2 | `1908003f…36a5` |
| conv | `build/conv-image/20261108T171500Z` | +0.412 ns | +0.076 ns | 8 | `cddb583b…8b08` |
| host-drivable (JTAG), two pages | `build/jtag-dual-image/20261109T001500Z` | +0.076 ns | +0.065 ns | 8 | `f53ae24a…b02e1` |
| host-drivable, three pages incl. FP32 GEMM | `build/jtag-dual-image/20261109T043000Z` | +0.141 ns | +0.036 ns | 8 | `f86d4d9c…f31416` |
| host-drivable, four pages incl. FP32 conv | `build/jtag-dual-image/20261109T062000Z` | +0.044 ns | +0.058 ns | 8 | `c849a69c…02061e` |
| **host-drivable, four pages, page-presence gated** | `build/jtag-dual-image/20261109T073000Z` | **+0.044 ns** | **+0.058 ns** | 8 | `73dd0365…94cf7` |
| host-drivable, six pages (many-port arrays) | `build/jtag-dual-image/20261109T120000Z` | **none** | **none** | — | synthesis failed: 73,728-bit many-port store |
| host-drivable, six pages (streaming RAMs) | `build/jtag-dual-image/20261109T180000Z` | **-1.549 ns** | **+0.016 ns** | 19.5 | **no bitstream: timing gate refused** (records core `7ed427c9`; current is `9da3dac4`, so rebuild for a source-matched number) |
| **host-drivable EW (elementwise/simple_add/FDIV), separate image** | `build/host-jtag-preparation/20261109T210015Z-emission/bitstream` | **+0.670 ns** | **+0.053 ns** | 256 | `b373ee70…f59a` |

All six completed runs have 0 failing endpoints, 0 `no_clock` pins and 0
unconstrained internal endpoints. The newest image adds `DPIP-1`/`DPOP-1`/`DPOP-2`
pipelining advisories alongside the existing `CHECK-3`/`REQP-1839` warnings;
none is a blocking severity. The conv image keeps three DRC warnings (`REQP-1839` ×20 on the BRAM
write address, `RTSTAT-10` on two unobserved `error_code` bits, and a `CHECK-3`
rule-limit notice); the pooling image has no DRC findings; the host-drivable
image carries `CHECK-3` and the same `REQP-1839` class, both warnings only.
CFGBVS-1 disappears once the electrical pair is supplied.

Two receipts are deliberately **not** published as evidence:

* `build/jtag-dual-image/20261109T031500Z` wrote a `.bit` but its process was
  stopped before the final report, so its `inputs.json` still says `RUNNING`.
  A `.bit` without a completed gate report is not a receipt.
* `build/jtag-dual-image/20261109T040000Z` and `...T043000Z` are superseded
  builds: the first had only three pages, the second predates the FP32 conv
  page. Their gate reports are real, but they do not describe the current top.

### The six-page build: from synthesis failure to timing closure

`build/jtag-dual-image/20261109T120000Z` was a real Vivado run of the six-page
top and it **failed at `synth_design`**. The error was not a constraint or
timing gate, it was the datapath:

```
ERROR: [Synth 8-3391] Unable to infer a block/distributed RAM for
'weight_store_reg' ... the number of bits (73728) is too large
[dissolveMemorySizeLimit is 65536]
```

`rk_conv_3x3_valid_c4_front` reads `weight_store` **combinationally at many
indices at once** (one read per kernel lane per channel) to build the 8192-bit
`frame_weight` bus. That is a many-port array, so Vivado cannot map it to BRAM
(`RAM has too many ports`), and it falls back to registers. Profile 2's C16
geometry needs `TAPS*WEIGHT_LANES*CHUNKS = 9*16*16*2 = 4608` halfwords =
**73,728 bits**, which is over the dissolve limit, so synthesis stops instead of
spending a quarter of the device on flip-flops.

Measured weight-store sizes per profile:

| Page | Capture | Weight halfwords | Bits | Fits the 65536 dissolve limit |
|---|---|---:|---:|---|
| profile 0 | 3×3 C4 OC16 | 1,152 | 18,432 | yes |
| profile 3 | 1×1 C4 OC16 | 128 | 2,048 | yes |
| profile 1 | 5×5 C4 OC16 | 3,200 | 51,200 | yes, but ~51k LUTs |
| profile 2 | 3×3 C16 OC32 | 4,608 | **73,728** | **no** |

### Round 1: the many-port arrays are gone (synthesis now passes)

`rk_conv_3x3_valid_c4_front` no longer holds a many-port array. Both the weight
BO and the feature window are **single-port block RAMs**, and
`frame_weight`/`frame_data` are registered buses filled one halfword per cycle.
Vivado maps all four conv pages' stores to block RAM:

```
conv_page       input_store_reg 2 K x 16, weight_store_reg 1 K x 16
conv_fp32_page  input_store_reg 2 K x 16, weight_store_reg 128 x 16
conv_k5_page    input_store_reg 2 K x 16, weight_store_reg 3 K x 16
conv_c16_page   input_store_reg 2 K x 16, weight_store_reg 4 K x 16
```

Synthesis now completes. `build/jtag-dual-image/20261109T180000Z` reached
routing with **324,049 nets fully routed** and a clean DRC (`CHECK-3`×2,
`DPIP-1`×12, `DPOP-1`×6, `DPOP-2`×6, `REQP-1839`×20 — all warnings).

### Round 2: it does not close timing at 50 MHz

That same run **failed the timing gate**. Receipt:

| Gate | Value |
|---|---|
| Status | **FAIL**, `bitstream_emitted=false`, `hardware_accessed=false` |
| WNS / TNS | **-1.549 ns** / -160.574 ns |
| Failing endpoints | **244 of 115,597** |
| WHS / THS | +0.016 ns / 0 |
| Slice LUTs | **228,817 (76.63%)** |
| Slice registers | 41,730 (6.99%) |
| Block RAM | 19.5 tiles (2.04%) |
| Worst path | `conv_c16_page/.../stage/data_q_reg[21]` -> `.../arithmetic/cmac/out_groups_reg[121]` |
| Path delay | 21.538 ns: **logic 4.325 ns (20%)**, **route 17.213 ns (80%)**, 52 logic levels |

`rk_frame_stage` did what it was for — the worst path starts at the stage's
output register, not the front's — but the CMAC cell's own combinational work
(32-lane exponent max, the donor multiplier, row sums, per-tag compensation and
a 32-way serial sum) plus the routing needed to reach it is 21.5 ns. With the
device at 76.6% LUT utilisation, 80% of that is routing.

**The six-page image with four separate 512-lane CMAC arrays does not fit 50 MHz.**
The failing endpoint count is 244, not a handful, so this is not a placement
outlier that another seed fixes.

Options, none of them free:

1. **Pipeline `rk_cmac_fp16_cell`.** Split the exponent-max reduction and the
   32-way sum into registered stages and carry valid/tag through them. This
   changes the cell's latency, so every conv and GEMM replay must be re-proven
   byte-for-byte.
2. **Share one CMAC array** between the conv pages with a time-multiplexed
   scheduler instead of four copies. Big architectural change; it also removes
   the 76.6% LUT pressure that makes routing dominant.
3. **Drop the C16 page** and ship five pages. Fewer endpoints failing because
   less logic, but it concedes profile 2 to simulation only.
4. **Lower the clock.** Legitimate but changes the documented 50 MHz contract;
   not done, and not proposed as a shortcut here.

No option was implemented in this turn. The receipt above is the deliverable:
the six-page build is **routed, DRC-clean and timing-refused**, and the exact
failing path is recorded rather than rounded away. See
`docs/CONV_PAGE_SCALING.md`.

### Dual-endpoint image

`ypcb_dual_endpoint_top` is the first host-drivable image: one AXI4-Lite slave
serves a 32 KiB memory window (`0x0000..0x7fff`) and **six** transport pages.

| Page | Address | Identity | Capture |
|---|---|---|---|
| conv FP16 profile 0 | `0x8000` | `0x524b4353` `RKCS` | 3×3 C4 OC16 |
| pooling | `0x9000` | `0x524b5050` `RKPP` | INT8 max k2s2 C16 |
| FP32 GEMM | `0xa000` | `0x524b434d` `RKCM` | all four GEMM shapes (decode-driven) |
| conv FP32 profile 3 | `0xb000` | `0x524b4415` | 1×1 C4 OC16, FP32 out |
| conv k5 profile 1 | `0xc000` | `0x524b4416` | 5×5 C4 OC16 |
| conv C16 profile 2 | `0xd000` | `0x524b4417` | 3×3 C16 OC32 |

`0xe000` and above is an explicit SLVERR. The host loads the frozen BOs through
the memory window (`rk_axil_mem_bridge`, one 32-bit access -> two halfword
transactions), submits through a page, and reads the complete output BO back.

Each page is a **separate instantiation**, not a run-time profile switch: the
conv geometry is an elaboration parameter. The GEMM page is the exception —
`rk_cmac_profile` derives rows/ai/ao from the command stream, so one page serves
`gemm_m2_n2_k1`, `gemm_m1_n16_k32`, `gemm_m2_n16_k32` and `gemm_m4_n32_k64`
with no extra LUTs.

`tools/dual/run_dual_endpoint.py` replays **nine** modes (0-8). Modes 1 and 2
compare the entire captured BO; mode 3 asserts the cross-page exclusion while a
conv job runs; modes 4-5 do the same for the FP32 GEMM page; mode 6 runs the
FP32 conv profile on `0xb000`; modes 7-8 run conv profiles 1 and 2 on `0xc000`
and `0xd000`. The GEMM case is selectable (`--gemm-case`). See
`docs/DUAL_ENDPOINT_IMAGE.md`, `docs/CONV_FP32_PAGE.md` and
`docs/GEMM_FP32_AXI_PAGE.md`.

A full Vivado run of the current top (`build/dual-image/20261108T134500Z`)
reached route with **WNS +0.260 ns / WHS +0.055 ns, 8 × RAMB36, 46,819 LUTs,
19,972 registers, 0 DSPs, 0 failing endpoints**, then stopped before a
bitstream on `NSTD-1`/`UCIO-1`: 152 of 156 logical ports are the 32-bit AXI
slave, and no board pin budget for it exists. **No bitstream exists for this
image, and none should be invented.** Use the pin-free successor instead:
`ypcb_jtag_dual_top` over the USER2 mailbox is routed and emitted —
see `docs/JTAG_DUAL_IMAGE.md`.

## 6. Verification run just now

```
python3 -m unittest tests.test_dual_endpoint_contract    -> Ran 61 tests  OK
python3 -m unittest discover -s tests/conv  -p 'test_*contract.py'  -> Ran 60 tests  OK
python3 -m unittest discover -s tests/ppu_pooling -p 'test_pool_*contract.py'
                                                          -> Ran 106 tests OK
python3 -m unittest discover -s tests/cmac -p 'test_*contract*.py'
                                                          -> Ran 20 tests  OK
make axil-mem-bridge-test   -> PASS AXI_MEM_BRIDGE responses=14
make jtag-axil-bridge-test  -> PASS JTAG_AXIL_BRIDGE sequences=9
make cmac-fp32-writer-test  -> PASS CMAC_FP32_WRITER writes=6 (Icarus + Verilator)
make cmac-output-fp32-test  -> PASS CMAC_OUTPUT_FP32 writes=6 (Icarus + Verilator)
make cmac-gemm-fp32-test     -> 4/4 GEMM fixtures PASS (Verilator)
make cmac-gemm-fp32-four-state-test -> 4/4 GEMM fixtures PASS (Icarus)
make conv-simple-fp32-test   -> profile 3 PASS in both simulators
make gemm-fp32-axi-test     -> 5/5 modes PASS (Verilator), k=1 byte-exact
make gemm-fp32-axi-four-state-test -> 5/5 modes PASS (Icarus)
make generated-check        -> pooling demo ROM matches the frozen capture
git diff --check           -> clean
```

Dual-endpoint replay (`tools/dual/run_dual_endpoint.py`) on the **six-page**
top: all nine modes (0-8) have **PASS** Verilator receipts
(`build/dual-endpoint/verilator-20261109T034423Z` modes 0-6,
`...verilator-20261109T031949Z` modes 7-8). Their recorded **top** hash matches
the file on disk, but the recorded `rk_conv_3x3_valid_c4_front.sv`,
`rk_frame_stage.sv` and `rk_conv_simple_core.sv` hashes predate the streaming
front and the stage, so they are **stale for the current RTL** and must be
regenerated. The Icarus nine-mode replay was started and abandoned when the
server restarted; **no Icarus receipt is claimed**, and older trees were deleted
rather than carried forward.

Mode 6 compares the complete 4096-byte BO with its explicit `0.001` bound (63 of
1024 words differ at the last bit, worst 4.77e-7). Modes 7-8 compare the complete
4096-byte BO at the capture's own output base (`0x4000` and `0x5000`) and are
byte-exact.

USER2-mailbox replay (`tools/host/run_jtag_dual.py`) on the pin-free top:
**five modes PASS in Verilator** on the **four-page** image
(`build/jtag-dual/verilator-20261109T013805Z`, modes 0-4), plus a selectable-GEMM
mode-3 run (`...T020931Z`, `gemm_m2_n16_k32`). Those receipts record a real
`Verilator 5.048` version string and source hashes before/after the run.
Mailbox modes 5 and 6 (conv profiles 1 and 2 on `0xc000`/`0xd000`) also
**PASS in Verilator**, with real tool versions and matching top hashes
(`...verilator-20261109T034146Z` mode 5, `...verilator-20261109T040013Z`
mode 6). The first mode-6 attempt failed on a **bench defect**, not RTL: the
mailbox bench's scratch arrays were fixed at 2048 words and profile 2's weight
BO is 2304; they are now 4096.

Mode 1 is a conv job loaded entirely through 64-byte frame writes with the
**complete 4096-byte BO** compared back (195 frames); mode 2 is the same for
pooling (212 frames); mode 3 is the FP32 GEMM job (280 frames); mode 4 is the
FP32 conv profile-3 job (175 frames, explicit `0.001` bound). Mode 0 covers page
identities, word/block round trips, misaligned-block refusal and unmapped-page
SLVERR + quarantine.

Conv endpoint sweep (`tools/conv/run_conv_simple_axi.py`): **8/8 modes pass in
both simulators for the three FP16 endpoint profiles**
(`build/conv-axi/iverilog-20261108T150115Z-{0,1}`,
`build/conv-axi/iverilog-20261108T163358Z-2`,
`build/conv-axi/verilator-20261108T150115Z-{0,1,2}`). The C16 run needed the
runner's wall-clock cap raised from 900 s to 7200 s; it was a timeout, never a
numerical failure.

The **FP32 endpoint profile (3)** is 8/8 in Icarus
(`build/conv-axi/iverilog-20261108T194552Z-3`). Its Verilator leg was stopped
after 3 of 8 modes, so that partial tree was deleted and **no Verilator receipt
is claimed for the FP32 endpoint** until a complete run exists.
Pooling endpoint sweep (`tools/ppu/run_pool_axi.py`): 8 modes pass in both.

GEMM FP32 replay (`tools/cmac/run_gemm_fp32.py`): **all four frozen
`conv-gemm-vendor` fixtures pass in both simulators**, each comparing the
complete 4096-byte output BO. Latest complete pair of sets:
`build/cmac-gemm-fp32/iverilog-20261108T195133Z-*` and
`build/cmac-gemm-fp32/verilator-20261108T200138Z-*`. The k=1 case is byte-exact
(worst deviation 0); the k=32 and k=64 cases carry the family's declared `0.1`
bound and measure 1.9e-6, 1.9e-6 and 1.27e-4.

## 7. Ordered remaining work

| # | Gap | Size |
|---|---|---|
| 1 | Conv + pooling AXI endpoints | **done** — both pages, 8 modes, dual-simulator |
| 2 | Host-drivable dual image | **done as a bitstream** via the pin-free USER2 wrap; the bare-AXI variant stays unbuilt |
| 3 | Physical host transport | **done to a bitstream** — `rk_jtag_axil_bridge` + `ypcb_jtag_dual_top`; Verilator replays load both BOs through frames and compare the complete output; Vivado emitted `rk_jtag_dual.bit` |
| 4 | `conv-gemm-vendor` GEMM / FP32 / vendor-BY_K RTL | **GEMM FP32 leaf done**: decoder variant, FP32 tail, FP32 address mode; 4/4 frozen GEMM fixtures pass in both simulators. Two BY_K cases and one multitask depthwise case still need a separate datapath |
| 5 | conv-simple: 3 device/host-disagreement captures | **3 captures rejected**; needs capture investigation, not RTL. The FP32 capture now executes |
| 6 | Pooling leaves | **done** — all 20 fixtures execute in both simulators |
| 7 | Board run, cold boot, PCIe observation | **none** — this is the only remaining step that needs the card and explicit authorization |
| 8 | Audited release gate: `CONFIG_VOLTAGE`/`CFGBVS` pair is donor-derived, not measured on this card | release gate |
| 9 | Six-page bitstream | **FAILED timing**: routed and DRC-clean, WNS -1.549 ns on 244/115,597 endpoints. Worst path is the C16 CMAC cell output (`stage/data_q` -> `cmac/out_groups`), 21.5 ns with 80% route at 76.6% LUT utilisation. Four 512-lane CMAC arrays do not fit 50 MHz |

The honest answer to "can it run on FPGA?" is **not yet observed**. Six
bitstreams exist, and the newest emitted one is the **four-page** image; the
six-page top synthesizes and routes but **fails 50 MHz timing**, so it has no
bitstream. Nothing has been programmed, no cold boot was measured. The corpus is
covered much more broadly in **simulation** - every frozen conv-simple profile,
all four GEMM shapes and all 20 pooling fixtures replay - but simulation is not
FPGA execution.

What remains between this tree and "all examples run on FPGA":

1. **All four conv-simple profiles are now image pages**: profile 0 at
   `0x8000`, profile 3 at `0xb000`, profile 1 at `0xc000`, profile 2 at
   `0xd000`. The GEMM page at `0xa000` is decode-driven and serves **all four
   frozen GEMM shapes**. Dual modes 0-8 and mailbox modes 0-6 have Verilator
   PASS receipts, but those receipts predate the streaming front and the frame
   stage; they are stale and must be regenerated.
2. `ypcb_dual_endpoint_top` has **six** pages now. Its bare-AXI variant still
   cannot become a bitstream (no pin budget); the JTAG USER2 image is the
   buildable form.
3. Scaling by adding pages has now been **measured and found not to close**.
   The four-page image already used **96,749 LUTs (32.4%)** with only
   **+0.044 ns WNS**. The six-page streaming-RAM design reaches placement and
   routing but misses 50 MHz at **WNS -1.549 ns** (244 endpoints, 76.6% LUTs).
   See `docs/CONV_PAGE_SCALING.md`; four separate 512-lane CMAC arrays do not
   fit the period, so the fix is architectural (pipeline the cell or share one
   array), not another page.
4. The three vendor-BY_K conv cases have no RTL at all; the four GEMM cases
   do, and pass through the page.
5. Three conv-simple and three conv-gemm-vendor captures are rejected because
   the device contradicts the host oracle. That is a capture-integrity
   question, not an RTL one.
6. The image still serves seven selected jobs, not the whole corpus. Pooling
   is one capture per image; only the GEMM page is multi-shape.
7. Programming the card and reading a cold-boot result requires an explicit
   instruction and an audited target. Nothing in this tree touches hardware.
