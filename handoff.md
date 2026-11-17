# Handoff — running the RK3588 examples on the K8 FPGA (YPCB_00338_1P1 / XC7K480T)

Last updated: **2026-11-12 03:10 HKT**
Audience: the next coding agent picking up the work, on the replacement host.

> **Read §0.1 and then §16 if you only read two sections.** §0.1 is the
> architecture correction — it changes what "done" means. §16 is the current
> state, the exact next action, and the mistakes already made.
> §4-§13 remain the standing design map, commands, traps and evidence index.

## 0.1 ARCHITECTURE — read this before planning anything

**The target is ONE merged image that acts like real RKNPU hardware.** The split
images are an *iteration tactic*, not the deliverable.

* A real RK3588 NPU takes a task descriptor and executes whatever operation it
  names. It does not require you to relabel hardware between jobs. Our target
  image must behave the same way: **one** bitstream, one command processor,
  several sub-cores (conv, pooling, GEMM, EW/FP16, ew-int, FDIV), selected by
  the command stream.
* The separate images (A / B / six-page / pooling-corpus / EW) exist **only**
  because full synthesis+implementation of everything at once is slow (~2 h per
  build) and hostile to iteration and bug-fixing. They let a feature be developed
  and debugged against a small, fast build. **They are scaffolding.**
* Therefore *"one image per family"*, and *"a documented matrix of which image
  runs which family"*, are **intermediate states, not end states.** Do not
  present them as the shipping answer. See
  `build/board-prep/ARCHITECTURE_CORRECTION_UNIFIED_IMAGE_20261112.md`.
* **Do not spend effort making the split-image SET more complete in itself.**
  That is the single easiest way to waste a session: adding another per-family
  image, another per-family harness, or a tidier coverage matrix does not move
  the goal. Ask instead: *"does this move the UNIFIED image forward?"* The split
  images exist to **de-risk engines quickly**, and once an engine is proven in a
  small image its remaining work belongs to the unified image.
* The user's own words, recorded: *"we shd hv a merged image that acts like real
  rknpu hardware / but we hv separate images and incremental features just for
  ease and clear progress of development, because PnR all the features at once
  is slow and infeasible for iteration and bug fixes / **final goal is still a
  big merged image**."*

The unified image is **resource-feasible on this device**, measured:

| image | implemented LUTs | % of 298,600 |
|---|---:|---:|
| A (runtime conv + CMAC GEMM, post-fix) | 172,795 | 57.87 % |
| B (pooling corpus + EW + ew-int) | 62,536 | 20.9 % |
| **A + B as one image (est.)** | **≈235,331** | **≈78.8 %** |

and the six-page image already proves 77.5 % LUT utilisation closes at 50 MHz
with **+3.952 ns** slack. What is *not* yet solved, and must be measured rather
than assumed: slice/control-set packing pressure (the six-page build used
94.35 % of *slices*), the conflicting low-window address maps, the **7-bit
`PAGE_MASK`** contract (a unified image needs ≥8 bits), and the missing
**op dispatcher** in front of the conv-only runtime decoder.

## 0. State in one paragraph

The replacement host now has **five gate-clean, emitted bitstreams**, none ever
programmed. The important news of the session is that the previously-blocking
Image B timing defect (−92.008 ns in a frozen FP16 global-average pooling leaf)
is closed by freeze exception #1: Image B now passes `sys_clk` at **WNS
+2.628 ns / WHS +0.055 ns, 0 failing endpoints**, DRC-clean with **0
combinational loops**, and its bitstream is emitted. The thermal-guard abort that
killed the previous attempt was a host-cooling problem that **does not exist on
this machine**.

| Image | What it is | WNS / WHS | LUTs | SHA-256 |
|---|---|---|---:|---|
| A `ypcb_merged_top` | **runtime-decode conv + CMAC GEMM**, post-hang-fix | +1.466 / +0.044 | 172,795 | `428cfd79…fef834` |
| EW `ypcb_jtag_ew_top` | backend EW/FP16 ALU + FDIV endpoint | +0.670 / +0.053 | 6,157 | `2af6a8a5…999fc3` |
| B `ypcb_image_b_top` | pooling corpus + EW + ew-int | +2.628 / +0.055 | 62,536 | `0d1cab92…2eecd5` |
| six-page `ypcb_jtag_dual_top` | conv p0/pool/GEMM/FP32/k5/C16 | +3.952 / +0.054 | 231,316 | `017df2ea…78ba752` |
| pooling-corpus `ypcb_ppu_corpus_jtag_top` | 19-page pooling corpus | +2.650 / +0.025 | 57,486 | `bfc57195…4e8cdcf` |

Image A has **three** valid receipts now and they are not interchangeable:
`5b03e738…` (old host, pre-fix RTL, tracked in git), `42c25a0d…` (this host,
pre-fix RTL), and **`428cfd79…` (this host, POST-fix RTL — the current one)**.
The current build is the only Image A bitstream whose source contains the
runtime-conv `STREAM` hang fix. The first two disagree with the current tree in
exactly that one page file. Timing/area moved only slightly (+1.525 → +1.466 ns,
172,923 → 172,795 LUTs), which is consistent with a one-line control-logic
change.

**The runtime-decode conv engine is only partly proven**, and it had a real
defect worth reading about: it **silently hung** on the 52-word conv-simple
command family (`STATUS active=1 valid=0 err=0` forever — accepted the job,
produced no result, and never faulted, so the fail-closed path never fired).
Root cause: the page left its `STREAM` state on the `cmd_last` framing marker
(index 50) instead of after the last captured word (index 51), under-sending the
family by its trailing zero padding word and starving the decoder. **Fixed in
RTL** (one line) and proven: all 52 words now fire with `recv=0`, and the vendor
case still replays with its **written region** byte-exact and nothing written
beyond it (`atoms=49 out_c=4 written=392 mismatches=0`, canary clean) — note this
is *not* full-BO equality, see the evidence-scope note below.
See `build/merged-image/RUNTIME_CONV_HANG_FIX_20261112.md`. A **second,
independent** defect remains: `conv_1x1_c1_oc6_h4w4` faults `check_code=2` on
NHWC single-channel. Analysis (in the same file, plus a donor-level confirmation
from the runtime-conv teammate) shows NHWC C1 is **real device behaviour that
must be supported**: `conv_gemm.py:248-254` maps `in_c==1` to pack 2,
`should_use_nhwc_pack(1,2)` is true, and the captured `CNA_CONV_CON1` is exactly
the NHWC encoding `0x6000_8120`. The team's earlier idea of using an *aligned*
`pack_c2=4` was **disproved**: the device BO is genuinely 2 bytes/pixel, so an
aligned walk would mis-stride it 4×. Correct fix is true `pack_c2 = ic = 1`.

**All three runtime-conv defects are now RESOLVED and `conv_1x1_c1_oc6_h4w4`
PASSES.** Verified independently: `atoms=16 out_c=6 written=128 mismatches=0`,
with the vendor no-regression case still `atoms=49 out_c=4 written=392
mismatches=0`. Decoder final SHA
`c9245c9f6c1d5edb6dbae29cf13f61e2fe05163f15a76c552820ff7b6214596c`.
The third one (`CNA_CVT_CON0`, `0x0b` vs `0x01`) turned out to be
**donor-template-dependent and NOT derivable from stream geometry** — Across 19 fixtures carrying that word: a `d_nhwc` test matches 13/19,
the current `d_spatial` test 10/19, their union 11/19 — **none is correct**, and
a 1×1-NHWC case appears with *both* values. resolved by keying it on the **identified donor template** via the weight-BO size
words (`d_oc_major ? nhwc-rule : spatial-rule`), which scores **7/7** on the
modelled 52-word streams where both pure geometry rules score 5/7. This is a
derived stricter equality gate, **not** an `{0x01,0x0b}` accept-set. **I published
a wrong "6/6 ⇒ use d_nhwc" claim mid-session and retracted it**; the retraction
and the resolution are both in
`build/merged-image/RUNTIME_CONV_CVT0_DEFECT_20261112.md`.

**The 15-case sweep has now been RUN AND VERIFIED: 13 PASS / 2 explicit `code 2`
refusals / 0 numerical failures.** Receipt:
`build/merged-image/sweep-FINAL-20261111T214258Z/report.json`; summary
`build/merged-image/SWEEP_FINAL_RESULT_20261112.md`.
Both refusals are the same feature gap — the register stream encodes no
weight-layout/family selector, so taps>1 `_pack_default` streams cannot be
walked:

| case | refuses at |
|---|---|
| `conv_legacy_3x3_c4_oc4_h9w9` | weight-BO size gate (`ws0=576` vs chunked-derived 2304) |
| `conv_grouped_3x3_c4_oc4_g2_h5w5` | `cvt0` gate (template unidentifiable at taps>1) |

Neither was widened to pass, and this is **contract behaviour, not a defect** —
the repository's own golden model (`tests/conv/runtime/conv_runtime_model.py`)
independently refuses the same two with its own strings, so RTL and model agree.

> **Bench-comparator warning (read before citing any Image-A case receipt).**
> The bench's oracle selection was broken three separate ways this session, each
> producing walls of *false* RTL failures on correct output (291 / 390 / 8
> mismatches). It is now evidence-selected: FP32 output ⇒ float32 vs the
> documented 1e-3 bound; `len(expected.bin) > written` ⇒ physical-BO flat;
> otherwise ⇒ logical NCHW transposed. Details and the exact traps:
> `build/merged-image/COMPARATOR_FAMILY_ORDERING_FIX_20261112.md`. **Any older
> Image-A case receipt may be a comparator artefact, not an RTL result.** The repository's *own golden model*
(`tests/conv/runtime/conv_runtime_model.py`) independently refuses the same 3
cases, for the same reasons. Two of those refusals are irreducible here: the
taps>1 weight-layout profiles need a weight-layout selector (mode 3) + front
walk, which is a **feature**, not a test fix. Do not report 15/15 and do not
report these as regressions. See
`build/merged-image/CONV_REFUSAL_CONTRACT_AGREEMENT_20261112.md`.

**Five bitstreams** now exist on this host, all gate-clean, none ever programmed.

**An evidence-scope correction (from the conv-fp16 audit):** the Image-A case
bench's receipts used to say *"complete output BO byte-exact"*. That was an
overstatement — `compare_runtime_output()` compares `atoms*out_lanes` halfwords
(the **written region**) plus a canary that nothing beyond it was written. For
one case that is **392 of 2048 halfwords**. The honest claim is *"written region
byte-exact, no writes beyond it"*, and the tool's note plus a new
`comparison_scope` field now say exactly that. **Do not cite "complete BO"
equality for this bench**; use *"written region + beyond-region canary"*.

**conv-fp16 coverage is now measured, not assumed:** 8 of the 9 READY cases are
servable by Image A's runtime engine and **replay-PASS byte-exact**; the 9th
(`conv_1x1_valid_c8_h5_w5_oc8`) is **functionally correct in a derived probe**
(`atoms=25 out_c=8 written=200 mismatches=0`) but has **no plan-format fixture**,
so the plan and bench tool legitimately cannot reach it. Cite that as
"8/9 plan PASS + 1/9 derived probe", **never** as "9/9". Write-up:
`build/merged-image/CONV_FP16_COVERAGE_20261112.md`.

**The EW image is also now built and emitted** (5th bitstream) and its harness
admits it with **exactly one blocker left: `Missing board reviewer`** — a
human-only admission gate, not an emission gate.

The EW image is the newest: `2af6a8a5c3813ed472376e990d290aaac7ee59b89b40f025ff4a80b670999fc3`
(18,735,213 B, `USR_ACCESS 0xec9ecd41`), WNS +0.670 / WHS +0.053 ns, 0 of 23,204
failing, 10,829/10,829 routed, 6,157 LUTs / 256 BRAM, DRC warnings only.
Its **source fingerprint `ec9ecd4105b8…4d88` is byte-identical to the old host's**
EW package, so only the P&R bytes and the SHA differ. Emission is *not* gated by
the board review — `fpga/host/emit.tcl.in` has zero references to
`board-review`/`reviewer`/admission; the review gates **admission (board load)**.
I got that backwards at first and corrected it after a teammate challenged it; see
`build/host-jtag-preparation/EW_IMAGE_BUILD_20261112.md` (the teammate's full
build + emission receipt) and `build/host-jtag-preparation/EW_HARNESS_REPIN_20261112.md`
(the Lead-owned harness re-pin).

**Nothing has ever been programmed or observed on a board**; every receipt says
`hardware_accessed=false`. The board harness *does* now admit the six-page image
(`PASS YPCB_JTAG_DUAL_HARDWARE … pages=6 modes=[0..6]`), and the read-only
preflight is down to **one blocker: `no DLC10 cable on USB`**. But **the harness
admits only the six-page image** — Images A/B are a different family with zero
page-name overlap, so they cannot be loaded by the tooling we have. That gap
matters less than it sounds, because per §0.1 the real answer is the *unified*
image, which will need its own harness anyway.

## 1. Read first

1. **§0.1 of this file** — the architecture correction. Nothing else makes sense
   without it: the split images are scaffolding, the unified image is the target.
2. `AGENTS.md` — the binding rules for this repository.
3. `build/board-prep/ARCHITECTURE_CORRECTION_UNIFIED_IMAGE_20261112.md` — the
   measured feasibility case for the unified image, and the four concrete
   obstacles (address-map collision, 7-bit `PAGE_MASK`, missing op dispatcher,
   slice packing).
4. `README.md`, `docs/INTERFACE.md`, `docs/REVIEW_AND_PLAN.md`.
5. `progress.md` — the one-screen measured status.
6. `docs/PROGRESS_TABLE.md` — the long-form status and remaining-work list.
7. `docs/CONV_RUNTIME_ENGINE.md` — the runtime-decoded conv engine, its staged
   integration plan (which always intended a unified image), and its known
   limits/risks.
8. `docs/CONV_PAGE_SCALING.md` — why the six-page build exists and the measured
   evidence that adding pages by replication does not close. This is the core
   argument for the runtime engine + unified image instead of more pages.
9. `docs/CONV_FP32_PAGE.md`, `docs/GEMM_FP32_AXI_PAGE.md`,
   `docs/CONV_SIMPLE_FIXTURES.md`, `docs/CONV_GEMM_VENDOR_FIXTURES.md`.

## 2. Definition of done

The user's objective is "all `~/rk3588/examples` run on the FPGA", with the
architecture §0.1 requires: **one merged image that acts like real RKNPU
hardware.** Concretely, done means:

1. **One bitstream** carries every engine the corpus needs — runtime conv, CMAC
   GEMM, pooling corpus, EW FP16/FDIV, ew-int — behind a **command processor**
   that dispatches on the task stream. Not five images; not a per-family matrix.
2. That bitstream closes timing/DRC/route **without weakening any gate** on the
   full design at once, and is emitted with a recorded SHA-256 and `USR_ACCESS`.
3. Every captured example's command stream is **supported** by that image and
   reproduces its captured output within the family's stated bound — measured by
   replaying the whole corpus against the unified image, not by declaring
   coverage.
4. That bitstream is programmed onto an **audited** board (explicit
   authorization, volatile load only, never flash), and each family is submitted
   from the host, read back, and compared against the capture **on hardware**.

Where we actually are on each:

| # | State |
|---|---|
| 1 | **NOT met.** The engines all exist and each is proven in isolation, but the unified image does not exist: the runtime decoder is conv-only (tags `T_DPU`/`T_CNA`/`T_RDMA`), the low-window address maps of A and B collide, `PAGE_MASK` is only 7 bits, and there is no op dispatcher. |
| 2 | **Met for the split images only.** **Five** bitstreams are emitted on this host, each gate-clean; the six-page image (77.5 % LUTs) proves the device closes 50 MHz at high utilisation, which is the relevant feasibility fact for the unified design. |
| 3 | **Partly met, per engine.** pooling 19/19 dual-sim; conv-simple and vendor conv replay through the runtime page; GEMM 4 shapes; EW 54 + FDIV 8 + ew-int 15 have page-level replays *in the split images*. conv-fp16 has coverage gaps, and three vendor-BY_K cases have no RTL at all. |
| 4 | **Never happened.** No board has been programmed in this project; every receipt says `hardware_accessed=false`. The DLC10 cable is not attached and no volatile-load authorization has been given. |

The historical "two-image split" framing in this file's body (§§14-15) is a
**development tactic**, superseded as a target by §0.1. Read it as history.

## 3. Non-negotiable rules

- Raw final command QWORDs are the execution boundary. Do not bypass the backend
  encoder by passing tensor operations directly.
- Do not introduce CPU arithmetic or layout repair into the FPGA path. The
  software reference is a test target, not a hardware fallback.
- Unsupported fields must fail explicitly. Do not silently ignore unmodeled
  register writes; add support only with source evidence, shape/numerical
  contracts and tests.
- Do not weaken timing, DRC or electrical constraints to get a bitstream. Do
  not raise `dissolveMemorySizeLimit`, and do not lower the 50 MHz clock, as a
  shortcut.
- Do not program the card or flash anything without an explicit user request and
  an audited target. The RK3588 SSH target is read-only unless separately
  authorized.
- Default builds/simulations expected to exceed ~30 s to the background. Record
  tool version, source revision, seed and exact command with every receipt.
- Delete superseded receipt trees rather than citing them as evidence for
  changed RTL.

## 4. Design map

| Path | Role |
|---|---|
| `fpga/ypcb_dual_endpoint_top.sv` | six-page image, AXI4-Lite slave, 32 KiB memory window, page arbitration |
| `fpga/ypcb_jtag_dual_top.sv` | pin-free USER2 mailbox wrapper around the image (the buildable form) |
| `fpga/jtag_dual/build_jtag_dual.tcl.in` | Vivado template: synth, place, route, timing/DRC gates, page-presence gate |
| `fpga/jtag_dual.xdc` | clock, pin constraints; only `AA28` + `P30/M30/N30` may be assigned |
| `rtl/cmac/rk_conv_3x3_valid_c4_front.sv` | streaming operand front: single-port weight/input RAMs, per-frame assembly |
| `rtl/cmac/rk_frame_stage.sv` | one-deep register slice; carries address/tag fields, clears on cancel |
| `rtl/cmac/rk_conv_simple_core.sv` | four-profile conv core (FP16 tail and FP32 tail variants) |
| `rtl/cmac/rk_conv_3x3_valid_c4_core.sv` | vendor-profile conv core (8 profiles) |
| `rtl/cmac/rk_cmac_fp16_cell.sv` | 32-lane FP16 cell, **three-leg registered pipeline** (`845d7843…`): leg 1 operand decode + balanced exponent-max tree + NaN priority; leg 2 unmodified donor Booth/CSA multiply/shift + row sums; leg 3 balanced 32-way modulo-2^38 accumulate + NaN mux |
| `rtl/cmac/rk_cmac_fp16_array.sv` | K16 array of cells + **elastic 3-deep valid/tag pipe** (`473177ec…`); hold-until-ready result register; 13-port external interface unchanged, latency +2 cycles, throughput unchanged |
| `rtl/cmac/rk_cmac_cacc_fp16_array.sv` | group formation + CACC accumulation + FP32 finalisation (unchanged by the pipeline work) |
| `rtl/cmac/rk_cmac_gemm_axi.sv` | decode-driven GEMM page (all four frozen shapes) |
| `tools/dual/run_dual_endpoint.py` | nine-mode dual replay, source-hash receipts |
| `tools/host/run_jtag_dual.py` | USER2 mailbox modes 0-6 |
| `tools/conv/run_3x3_valid_c4.py` | eight vendor-profile replays, both simulators |
| `tools/conv/run_conv_simple_axi.py` | four conv-simple endpoint profiles, eight modes each |
| `tools/dual/vivado_jtag_dual.py` | source-gated Vivado runner; never programs |
| `tests/test_dual_endpoint_contract.py` | 61-test image/page contract |

Page map: `0x8000` conv p0 (RKCS), `0x9000` pooling (RKPP), `0xa000` GEMM
(RKCM), `0xb000` conv FP32 p3, `0xc000` conv k5 p1, `0xd000` conv C16 p2,
`0xe000+` SLVERR.

## 5. Resolved: the vendor core now compiles in Icarus

The declaration-after-use regression in `rtl/cmac/rk_conv_3x3_valid_c4_core.sv`
(`logic staged_valid, staged_ready;` was first used by
`assign frame_ready = staged_ready && !error;` and declared ~45 lines later) is
fixed: the block now sits next to
`logic front_busy, front_error, frame_valid, frame_ready;`. It was a
declaration-order bug, not a logic change.

First source-hashed PASS receipt (16/16 modes, Icarus 13.0, clean compile with
zero warnings): `build/convolution-3x3-valid-c4/iverilog-20261109T150257Z`.
The runner keeps treating any `warning:`/`sorry:` as a compile failure; never
suppress a warning to obtain a green run.

## 6. Resolved: the six-page image closes 50 MHz

Adopted receipt: **`build/jtag-dual-image/20261109T160627Z`** (Vivado 2026.1,
2,908 s, six pages present per the build's page-presence gate).

| Gate | Value |
|---|---|
| Status | **PASS**, `bitstream_emitted=true`, `hardware_accessed=false`, `source_match=true` |
| WNS / TNS | **+3.952 ns** / 0.000 ns |
| Failing endpoints | **0 / 202,615** |
| WHS / THS | +0.054 ns / 0 |
| Slice LUTs | 231,316 / 298,600 (77.47%) |
| Slice registers | 71,058 (11.90%) |
| Block RAM | 19.5 tiles (19 RAMB36) |
| Routed nets | 331,098 / 331,098, 0 errors |
| DRC | 0 errors; warnings only (`CHECK-3`x2, `DPIP-1`x12, `DPOP-1`x6, `DPOP-2`x6, `REQP-1839`x20, `REQP-1840`x20) |
| Bitstream | 18,735,215 bytes, SHA-256 `81eef4cdcf97c3c86f34b4cce64ba3f436c4da22982950ea11e4b31fff674d39` |

The superseded failing build (`build/jtag-dual-image/20261109T180000Z`, WNS
-1.549 ns, 244/115,597 failing endpoints, worst path
`conv_c16_page/.../stage/data_q_reg[21] -> arithmetic/cmac/out_groups_reg[121]`,
52 levels) stays as history for the failure shape; the C16 CMAC cell cloud was
the entire failing cluster.

What changed: `rk_cmac_fp16_cell` is a three-leg registered pipeline and
`rk_cmac_fp16_array` owns a matching elastic 3-deep valid/tag pipe; the CACC
chain and all page/transport contracts are unchanged. The arithmetic is
bit-identical and the proofs are listed in §7. The worst routed path is no
longer arithmetic: it is a cross-page stall/error aggregation chain
(`conv_page/engine/state_q_reg[0] -> gemm_page/.../reader/error_code_reg[2]/CE`,
15.549 ns, 91.6% route, 18 levels). Closure is a design property, not a
placement outlier. Option-B's shared array is archived and not part of this
image (see §12).

Adoption note: the build ran in a separate snapshot tree while the option-B
experiment held the working tree. The tree was then restored to the same pre-B
sources and all 73 build inputs compare byte-identical
(`build/timing-lab-share/a_only_adoption_manifest.json`;
`build/jtag-dual-image/20261109T160627Z/ADOPTION_PROVENANCE.md`). Any future
re-timing should re-check hold (+0.054 ns, skew-dominated on a
front->frame-stage hop) and the 94.35% slice occupancy.

## 7. Evidence debt: which receipts are still valid

A receipt is evidence for the current tree only when **all** of these hold:

1. `status == "PASS"`;
2. `source_hashes_before == source_hashes_after`;
3. those hashes equal the files on disk now;
4. `tool_version` is a real version string;
5. the comparison is the one claimed (full BO, tolerance bound, negative
   controls), not a prefix.

Current state (final tree, 2026-11-10):

- Contracts pass on the current tree: 61 + 60 + 106 + 20 = **247 tests**, plus
  `make generated-check` and a clean `git diff --check`.
- The adopted six-page image `build/jtag-dual-image/20261109T160627Z` is PASS,
  source-matched (73/73 before==after) and is the image the replay receipts
  must match. Its provenance/adoption note is inside the receipt directory.
- Module-level pipeline equivalence proofs on the frozen cell/array hashes
  (Verilator 5.048 / Icarus 13.0): cell_equiv 20,000 random/directed vectors
  with identical result and invalid; array_stream 40 ordered frames / 160
  groups under independent random backpressure on both sides with identical,
  ordered groups/tags; array_xreject X operand frame rejected at the seam with
  sticky error and no emission. Benches under `build/timing-lab/`.
- `tools/conv/run_conv_simple_axi.py` now records
  `source_hashes_before`/`source_hashes_after` and fails closed if a source
  changes mid-run. `tools/dual/vivado_jtag_dual.py` likewise records
  before/after hashes and fails the build if any input changes.
- **Live RK3588 NPU verification of the image corpus (2026-11-10, authorized
  active submissions, exclusive board lock):** FDIV differential fully closed
  at **1,452/1,452 captured lanes** (class grid + 1,132 finite + 64
  reconstructed residual; three-guard-bit model confirmed live; see
  `build/rk3588-live-verify/FDIV-RESIDUAL.md`). conv-simple 4/4, pooling 1/1,
  GEMM 3/4 bit-exact raw surfaces + `m4n32k64` within 9.54e-7, all live SHA-256
  equal to the frozen 2026-11-05 captures; deterministic repeats; FDIV
  256-class grid and 1,132 finite lanes exact against the three-guard-bit
  contract. Conv p0, pooling and GEMM `m2n2k1` are three-way matched (live ==
  capture == RTL replay). Job list/race protocol:
  `docs/RK3588_LIVE_VERIFICATION_JOBS.md`; evidence
  `build/rk3588-live-verify/P0-SUMMARY.md`. No image-corpus bug was found, so
  no RTL/bitstream change was triggered.
- Frozen-tree evidence confirmed so far (label `FINAL-freeze-20261109T160627Z`):
  the **eight vendor conv profiles PASS in both simulators (16/16)**, every
  receipt hash-matching the frozen manifest with full-BO compares
  (Icarus 13.0 / Verilator 5.048). The six-page image replay matrix (dual
  0-8, mailbox 0-6, four conv-simple profiles) is still running; dual modes
  0-2 and mailbox mode 0 are PASS so far. The old dual/mailbox PASS trees
  (`build/dual-endpoint/verilator-20261109T03…`) predate the streaming front
  and are history.
- Pooling's 20 fixtures and the four GEMM shapes were measured on unchanged
  leaf RTL; their end-to-end image replay is part of the frozen-tree matrix.
- Killed-compile artifacts from the 2026-11-10 memory intervention are not
  functional failures: `build/dual-endpoint/verilator-20261109T160842Z`,
  `build/jtag-dual/verilator-20261109T155740Z`,
  `build/dual-endpoint/verilator-20261109T153555Z`, and the killed
  `build/timing-lab/ooc-*` lab trees. Abandoned `RUNNING` markers with live
  process count 0 (`build/jtag-dual-image/20261109T200000Z`,
  `/20261109T031500Z`) are not running builds either.

## 8. Exact commands

### Contracts

```sh
python3 -m unittest tests.test_dual_endpoint_contract
python3 -m unittest discover -s tests/conv -p 'test_*contract.py'
python3 -m unittest discover -s tests/ppu_pooling -p 'test_pool_*contract.py'
python3 -m unittest discover -s tests/cmac -p 'test_*contract*.py'
make generated-check
git diff --check
```

### Vendor conv profiles (eight cases, both simulators)

```sh
for c in \
  conv_3x3_valid_c4_h9_w9_oc4 \
  conv_3x3_stride2_c4_h11_w11_oc4 \
  conv_3x3_pad1_zero_frame_c4_h9_w9_oc4 \
  conv_grouped_3x3_c4_h5_w5_oc8_g2_task0 \
  conv_grouped_3x3_c4_h5_w5_oc8_g2_task1 \
  conv_splitoc_3x3_c16_h9_w9_oc16_task0 \
  conv_splitoc_3x3_c16_h9_w9_oc16_task1 \
  conv_depthwise_3x3_c3_h11_w28_oc3; do
  python3 tools/conv/run_3x3_valid_c4.py --case "$c" --simulator both
done
```

Expect the Icarus compile to fail until section 5 is fixed. The runner treats
any compiler warning as a failure on purpose.

### conv-simple endpoint (four profiles, eight modes each)

```sh
for c in \
  conv_simple_fp16_3x3_c4_h8_w8_oc16 \
  conv_simple_fp16_5x5_c4_h8_w8_oc16 \
  conv_simple_fp16_3x3_c16_h8_w8_oc32 \
  conv_simple_fp16_1x1_c4_h8_w8_oc16; do
  python3 tools/conv/run_conv_simple_axi.py --case "$c" --simulator iverilog
  python3 tools/conv/run_conv_simple_axi.py --case "$c" --simulator verilator
done
python3 tools/conv/run_conv_simple_fp32.py --simulator both
```

### Dual endpoint (nine modes)

```sh
python3 tools/dual/run_dual_endpoint.py --simulator verilator
python3 tools/dual/run_dual_endpoint.py --simulator iverilog
```

The runner has a 14,400 s per-mode wall-clock cap because the streaming feed
makes C16 frames 144 cycles long. A timeout is reported as FAIL; do not treat
it as a pass. Icarus on the six-page top is very slow; run it in the background.

### USER2 mailbox (seven modes)

```sh
python3 tools/host/run_jtag_dual.py --simulator verilator
```

Mailbox modes 1-4 are conv, pooling, GEMM and FP32 conv; modes 5-6 add the
conv k5 and C16 pages. The exact frame count is recorded in each receipt and
changes with the image and profile; do not hard-code it. Icarus at 640 scan
edges per frame is impractical; Verilator is the supported leg.

### Six-page image build

```sh
RK_CONFIRM_BOARD=YPCB_00338_1P1 \
RK_CONFIG_VOLTAGE=1.8 \
RK_CFGBVS=GND \
RK_EMIT_BITSTREAM=1 \
RK_LED_ACTIVE_LOW=0 \
python3 tools/dual/vivado_jtag_dual.py run \
  --out build/jtag-dual-image/$(date -u +%Y%m%dT%H%M%SZ)
```

`YPCB_00338_1P1`, `1.8`, `GND` and `0` are the values used so far; they are
**not** audited on this card. The Tcl refuses a bitstream without a confirmed
board/voltage pair. The gate now passes: the adopted receipt is
`build/jtag-dual-image/20261109T160627Z` (48 min, WNS +3.952 ns). The runner
records before/after hashes for all 73 inputs and fails the build if any source
changes mid-run, so freeze the tree for the whole run. Start hour-long builds
detached (`nohup ... > log 2>&1 &`) instead of as a tracked tool background job
that a session restart can SIGTERM; poll `inputs.json` status.

Read the receipt:

```sh
python3 - <<'PY'
import json, hashlib
from pathlib import Path
d = Path('build/jtag-dual-image/<stamp>')
r = json.loads((d / 'inputs.json').read_text())
print(r['status'], 'bitstream_emitted=', r['bitstream_emitted'],
      'hardware_accessed=', r['hardware_accessed'])
t = (d / 'implementation/timing.rpt').read_text().splitlines()
for i, line in enumerate(t):
    if 'WNS(ns)' in line:
        print(' '.join(t[i+2].split())); break
b = d / 'implementation/rk_jtag_dual.bit'
print(hashlib.sha256(b.read_bytes()).hexdigest() if b.exists() else 'no bitstream')
PY
```

### Freshness audit for a receipt tree

```sh
python3 - <<'PY'
import hashlib, json, glob
from pathlib import Path
files = [
  'rtl/cmac/rk_conv_3x3_valid_c4_front.sv',
  'rtl/cmac/rk_frame_stage.sv',
  'rtl/cmac/rk_conv_simple_core.sv',
  'rtl/cmac/rk_conv_3x3_valid_c4_core.sv',
  'fpga/ypcb_dual_endpoint_top.sv',
]
cur = {f: hashlib.sha256(Path(f).read_bytes()).hexdigest() for f in files}
for p in sorted(glob.glob('build/dual-endpoint/*/mode-*/report.json')):
    r = json.loads(Path(p).read_text())
    h = r.get('source_hashes_before') or {}
    fresh = all(h.get(f) == v for f, v in cur.items())
    print('FRESH' if fresh else 'STALE', r['status'], p)
PY
```

## 9. Traps

- **Uncommitted tree.** There are ~260 untracked and ~38 modified paths; the
  new RTL/docs are not in git history. Do not run `git clean`, `git checkout
  -- .`, or a reset. Work with the files on disk.
- **Source hashes are the evidence boundary.** A PASS receipt whose recorded
  hashes differ from the current files is history. Delete superseded trees
  rather than leaving them to be mistaken for current.
- **Icarus compile warnings are errors** in `run_3x3_valid_c4.py`
  (`warning:|sorry:`). Fix the warning; never suppress it.
- **Icarus prints its version on stderr**, and `vvp` does not accept `-P`;
  parameters are compile-time (`iverilog -P...`), and only for parameters in the
  module's formal list.
- **conv-simple frozen `regcmd.bin` has three zeroed address fields.** The
  runners patch them from the manifest / BO bases. Do not assume the frozen
  command stream is self-contained.
- **`rk_conv_simple_dma` needs `result_ready` tied high**, otherwise it never
  leaves `ST_FINISH`.
- **Mailbox bench scratch arrays are 4096 words.** Profile 2's weight BO is
  2304 words; a 2048-word array aborts with a `$readmem` bounds error.
- **Do not reset RAM arrays.** A reset on `weight_store`/`input_store` prevents
  block-RAM inference. Only the write port is enabled during load.
- **The front walks real channels only.** `FRAME_WEIGHT_HALFWORDS =
  KERNELS*INPUT_CHANNELS`; padded BO lanes stay zero and are masked. The frame
  bus is cleared at the start of every frame.
- **`rk_frame_stage` must clear `full_q` on cancel** and carry
  address/first/last/last_output with the payload; the CACC tag must stay stable
  across every tap of an atom.
- **The page-presence `foreach` gate** in `build_jtag_dual.tcl.in` asserts each
  page instance exists. If you add a page, update the gate and
  `tests/test_dual_endpoint_contract.py` together.
- **Vivado timing gate failure is a real refusal.** A missing timing path or an
  unparsable count is an error by design; do not edit the gate to pass.
- **Long builds:** ~48-55 min. Start them detached (`nohup ... > log 2>&1 &`)
  and poll `inputs.json` status; a tracked tool background job can be killed on
  a session restart (it happened once here and is not a functional failure).
- **One memory-heavy job at a time on this 36 GB box.** Verilator `--binary`
  with `-j 4` spawns several multi-GB `cc1plus` jobs, and two Vivado instances
  plus sims once pushed the machine to 19 GB of swap; several compiles were
  SIGTERM'd as collateral. Use `-j 1` for Verilator compiles, check `free -g`
  before launching, and never run two Vivado instances concurrently.
- **Host power + thermal limits (this ThinkPad).** Two hard crashes on
  2026-11-10 came from a power-delivery brownout with a near-empty battery and
  a weak charger (fixed with a new 39 W charger); a later thermal event killed
  runs at Tctl 98.2 °C with both fans at max (degraded cooling — idle/heat-soak
  ~84 °C). Diagnosis/prevention: `docs/HOST_CRASH_POSTMORTEM.md`. ALL heavy
  host jobs must go through `build/verif/host_guard/safe_run.sh`: battery gate
  plus a global heavy-job lock (`/tmp/rknpu-heavy.lock`), a Tctl < 82 °C
  cool-down gate, optional `BENCH_CPU_QUOTA`, and CPU pinning; the strict
  `host_guard.py` v2 kills real heavy tools above 95 °C. Run short bursts with
  cool-downs, never two heavy jobs, and prefer `BENCH_CPU_QUOTA=55-70` for long
  legs. If thermal kills recur, treat it as host cooling hardware.
- **Adopted builds from a snapshot tree are only valid with a byte-identical
  input proof.** `tools/dual/vivado_jtag_dual.py`'s `inputs()` list is the
  authority: compare every file between the snapshot and the adopted tree
  (`build/timing-lab-share/a_only_adoption_manifest.json` is the example) before
  citing the receipt against the working tree.
- **The testbench runners rebuild the RTL list per run**, so a mid-run source
  edit fails closed by design (source-hash serialization). Do not edit RTL while
  an evidence run is in flight; re-run instead.

## 10. Blocked work that RTL cannot invent

These are capture/contract questions and should not be "fixed" by guessing:

- `conv_byk_c160_h14w14_oc320_k3x3` — vendor BY_K path uses `np_submit(...,
  task_count=3, core_mask=0, subcores=((0,1),(0,1),(0,1),(0,0),(0,0)))`; Rocket
  has no `core_mask`/`subcore_task` UAPI. The 11-row layout also patches
  `PC_BASE_ADDRESS` to the regcmd BO's own DMA address, which the bundle schema
  cannot express.
- `conv_h40_c160_h40w40_oc320_k3x3` — six-task BY_Y distribution, same class of
  limitation.
- `conv_depthwise_3x3_c3_oc3_h11w28` — multitask (task0/task1) is BLOCKED; the
  two READY task captures are frozen individually.
- Capture disagreements (resolved 2026-11-10, device wins): the three
  conv-gemm-vendor "rejected" cases were bundle defects and are reconciled
  (depthwise 15,104-byte BO fix → 702/702 exact; `conv.py` case within the
  0.12 tolerance). The three conv-simple cases are stable real device behaviour
  the host oracle does not model: FP32-C32 structural chunk placement
  (6 of 8 chunks emitted, slots 6-7 zero) and two INT8 cases with 7/13 bytes at
  `expected + 1`. Device surfaces are in
  `build/rk3588-live-verify/J05-device-oracles/`. None is in the six-page image;
  no RTL or bitstream change was needed. They remain unfrozen until a
  device-derived oracle is pinned.

## 11. What only the user can decide or provide

Do not guess any of these. Two of them are **hard blockers** (the cable and the
volatile-load authorization); the rest are confirmations that must come from
someone looking at the card.

1. **Authorization to program** the card with a **volatile** JTAG load, and the
   session's **audited board identity**. No DLC10 cable is attached to this
   machine right now (`lsusb` has no `03fd:` device; the read-only preflight
   exits 2). `YPCB_00338_1P1` is only the build-time string. A prior physical
   session (2026-10-27, a different EW image) recorded cable serial
   `80802026a77a01`, DNA `004E544714C705C` and IDCODE `0x23751093`.
2. **LED polarity** (`RK_LED_ACTIVE_LOW` 0 or 1). The donor records it
   unverified; the six-page images were built with 0.
3. Confirmation of the **configuration bank**: `CONFIG_VOLTAGE 1.8` /
   `CFGBVS GND` is donor-derived from OpenTPU plus a prior-image `CFGBVS_PIN=0`
   read, not a strap measurement on this card. Note the vendor pin file
   (`~openTPU/.../vendor_ypcb003381p1.xdc`) does **not** mention the pair at all,
   so this stays donor-derived — see
   `build/verif/BOARD_ELECTRICAL_SOURCE_CONFIRMATION_20261112.md`.
3b. **A JTAG-chain decision.** `~/ypcb/DLC10_OPENFPGALOADER_DEBUG.md:223` records
   that the live scan found **one** device (`0x23751093`), contradicting the
   Inspur-CPLD-before-FPGA claim that `~/ypcb/dlc10-init.sh:11` still encodes as
   `--misc-device 0x10931093,8,inspur_cpld`. The audited bridge asserts exactly
   one device. Verify the scan on the card and reconcile the two before a
   session. `JTAG_CHAIN=2` itself is unrelated to this (it selects the USER2
   instruction, not a chain position).
4. Whether a **cold boot from flash** is ever wanted. Flash remains
   unauthorized; only volatile JTAG loads are prepared.
5. Practical session details: who attaches the cable and when, and the shared
   board lease window. **On this host the lease lives at
   `/home/a/ypcb/build/hardware-locks/ypcb-jtag.lock`** (the directory was
   recreated this session; the old `/home/fedora/...` path in earlier text is
   stale — see `build/hw-prep/LEASE_PATH_REPAIR_20261112.md`).
6. **A human board reviewer** for the EW image — five attested checks with
   evidence each (`target_identity`, `clock_input`, `led_pins_and_polarity`,
   `reset_contract`, `configuration_bank`). This gates *admission* (board load),
   **not** emission: the EW bitstream already exists and is gate-clean. No agent
   may fill this in; doing so would fabricate physical observations.

## 12. Suggested work order

**Current order (2026-11-12 replacement host) — start with §16.4.**

1. **Decide how a board session gets an image the harness can load** (§16.4.1).
   The two merged images are built and gate-clean but are *not* admitted by
   `tools/host/run_jtag_dual_hardware.py`. The cheapest route is to build the
   six-page `ypcb_jtag_dual` image here (§16.4.1 option 1).
2. **Ask the user for the cable and the authorisation** — DLC10 plugged in
   (`lsusb` → `03fd:0013`/`03fd:0008`) plus explicit authorisation for **one
   volatile load** of a named SHA-256. Flash stays unauthorised (§16.4.2).
3. **With authorisation, and only then:** preflight → DLC10 firmware init →
   read-only target audit (DNA/IDCODE/INIT/DONE) → volatile load of the exact
   bitstream → replay, capturing receipts. **Never flash.**
4. **Close the re-verification debt on this host** (§16.8): only the merged
   offline suite and the pooling dual-sim corpus have been reproduced here.
   Everything else in the evidence table is historical. Re-run what the board
   session will actually depend on, and cite only source-matched PASS receipts
   that name this host's tool versions.
5. **Run the Image-B merged-top replay** (`--mode full --execute`) — the one
   functional-evidence gap for Image B's top, as opposed to its page wrappers.
6. **Future increments** (not required for the objective): the conv corpus
   direction is a runtime-decoded conv engine (user choice 2026-10-10; task-13,
   `docs/CONV_RUNTIME_ENGINE.md`) that decodes geometry from the per-task command
   stream; staged work is under `rtl/cmac/experimental/runtime/`. The archived
   option-B shared-array work (`build/timing-lab-share/`) stays as a fallback.
   BY_K/multitask capture work stays blocked on UAPI/bundle evidence (§10).
7. Keep `progress.md` and this handoff in sync; superseded receipts stay as
   history, never as evidence for changed RTL.

Historical note: the older version of this section led with "rebuild Image B".
That is **done** (§16.3). The version before it led with "finish the frozen-tree
replay matrix" against the six-page image and `81eef4cd...`; that image is not
even present on this host (§16.5).

## 13. Evidence index

| Path | What it proves |
|---|---|
| `build/jtag-dual-image/20261109T160627Z` | **adopted six-page bitstream**: PASS, WNS +3.952 / WHS +0.054, 0/202,615 failing, 231,316 LUTs, bitstream SHA `81eef4cd…4d39`. Provenance/adoption note inside the directory |
| `build/timing-lab-share/a_only_adoption_manifest.json` | the 73 build inputs of that receipt are byte-identical to the adopted working tree |
| `build/jtag-dual-image/20261109T180000Z` | superseded: six pages, timing **FAIL** WNS -1.549, no bitstream (history of the failure shape) |
| `build/jtag-dual-image/20261109T073000Z` | superseded four-page interim image, WNS +0.044 (history; do not load as current) |
| `build/timing-lab/` | pipelined-cell equivalence proofs (`tb_cell_equiv`, `tb_array_stream`, X-reject) and the killed OOC lab (non-evidence) |
| `build/timing-lab-share/` | option-B v2 archive (`option-b-v2/`, `option_b_v2.patch`, `OPTION_B_STATUS.md`), the verified pre-B baseline copies, and the A-only adoption manifest. B is not integrated or qualified |
| `build/convolution-3x3-*` | vendor-profile replays, both simulators (each receipt records its tracked hashes; the Icarus leg now compiles) |
| `build/conv-axi/*` | conv-simple endpoint replays (source-hashed since the runner fix; check `source_hashes_*` in each report) |
| `build/dual-endpoint/*` | nine-mode dual replays through the six-page top; only receipts matching the FINAL-freeze hashes count |
| `build/jtag-dual/*` | USER2 mailbox replays modes 0-6; same hash rule |
| `build/verif/frozen_hashes.json` | FINAL-freeze manifest (label `FINAL-freeze-20261109T160627Z`) used to audit receipts |
| `docs/BOARD_RUN_PREP.md` | audited hardware programming/run procedure, preflight, user decisions, no-flash rule |
| `docs/RK3588_LIVE_VERIFICATION_JOBS.md` | live RK3588 NPU job list, race-control contract, fix/rebuild policy |
| `build/rk3588-live-verify/P0-SUMMARY.md` | live-NPU P0 evidence: per-case live==capture tables, determinism, divergence classification, FDIV |
| `build/rk3588-live-verify/J05-device-oracles/` | device surfaces and diffs for the three conv-simple host-oracle divergences |
| `tools/host/run_jtag_dual_hardware.py` + `tools/host/jtag_preflight.py` + `tests/host/` | real-board USER2-mailbox harness (refuses without authorization/audited image) and read-only cable preflight, with offline controls |
| `build/rk3588-live-verify/P1-SUMMARY.md` | P1 family-wide live differential: conv-fp16 9/9 defined-lane exact, conv-gemm-vendor 10/10, pooling 19/19 |
| `build/rk3588-live-verify/P2-SUMMARY.md` | P2 live evidence: ew-fp16 54/54 complete-BO exact (last family gap), determinism 5/5 across lock windows, class-D boundary probes |
| `build/rk3588-live-verify/FDIV-RESIDUAL.md` | FDIV differential closure: 1,452/1,452 captured lanes live-verified |
| `build/host-jtag-preparation/20261109T210015Z-emission/bitstream/host-user2-ew.bit` | emitted EW image: WNS +0.670, 6,157 LUTs, SHA `b373ee70…f59a`, admission REVIEW_PENDING (human reviewer) |
| `docs/BOARD_SESSION_RUNBOOK.md` | operator runbook for the FPGA session (both emitted images, load/replay/acceptance/rollback, no-flash rules) |
| `tools/host/run_jtag_ew_hardware.py` + `tests/host/test_run_jtag_ew_hardware.py` | pinned fail-closed EW-image replay harness (9-case raw-BO replay 872,448 B, E1 negative) + 13 offline tests; dry-run receipts in build/board-prep/ |
| `docs/HOST_SHARED_LOCK.md` | cooperative shared-lock/gate protocol for the shared laptop (one lock, sustained-cool gate, FIFO) |
| `build/host-jtag/verilator-1794255585420701915/report.json`, `build/iverilog/report.json` | EW-image qualification evidence (current tree, source-bound) |
| `docs/EW_APERTURE_AUDIT.md` | EW aperture audit PASS: 54/54 ew-fp16 + 8/8 fdiv-systematic fit the sparse six-bank layout; 1 MiB decode safe |
| `fpga/ypcb_merged_top.sv` + `fpga/merged/` + `tools/merged/` + `tests/merged/` | merged-image S0/S1 scaffolding: top skeleton, build template, renderer/`--check`, mailbox→AXI scaffold bench, address-map + EW aperture contract (35 offline tests) |
| `docs/MERGED_INTEGRATION_NOTES.md` | merged-image S0-S5 integration plan, attach points, ambiguities, build-window items |
| `docs/CONV_RUNTIME_ENGINE.md` + `build/runtime-conv-lab/` | runtime-decoded conv engine design, evidence map, decoder unit 13/13 PASS, front-fix history (#1-#9), **leg A 3/3 PASS + leg B 51/51 controls PASS** (ledgers `LEG_A_PRIMARY_RECEIPTS.md`, `LEG_B_CONTROLS_RECEIPTS.md`); area estimate pending |
| `docs/CONV_PAGE_SCALING.md` | front weight-store scaling, timing rounds 1-3, and the adopted cell-pipeline result |
| `docs/CONV_SIMPLE_FIXTURES.md` | frozen vs rejected conv-simple captures |
| `docs/CONV_GEMM_VENDOR_FIXTURES.md` | frozen vs rejected vendor/GEMM captures |
| `docs/PPU_Q16_AVERAGE.md` | Q16 average candidate semantics |
| `docs/PROGRESS_TABLE.md` | long-form status, per-family notes, remaining-work table |

## 14. Phase log (chronological; superseded by §16 for current state)

> **Receipt paths in this log are OLD-HOST and mostly ABSENT from this clone.**
> `build/` is git-ignored except for the frozen capture corpus and the Image-A
> deliverable, so receipts written on the old machine (`build/verif/S1_ATTACH_SUMMARY.md`,
> `…/S2_…`, `…/S3_…`, `…/S4_…`, `build/merged-image/IMAGE_B_TIMING_FAILURE_20261111.md`,
> `build/verif/freeze-exceptions/…`, `build/merged-image/IMAGE_B_ABORT_FOREIGN_HOLD_20261112.md`)
> **do not exist here.** They are cited as history for the *decisions* they record;
> do not go looking for the files and do not cite them as openable evidence. What
> *is* on disk and current is listed in §13 and §16.

These are the dated snapshots that produced §16. Keep them for history and for
the receipt names they cite; **do not treat any of them as current state.**

- 2026-11-10: two-image split adopted (D1). Image A = runtime conv engine +
  GEMM (~176k LUTs), Image B = pooling band + EW/ew-int (~120k LUTs). Merged
  single image rejected (engine alone 17,858 LUTs over the 150k ceiling).
- 2026-11-11: runtime engine **LEG A GREEN 3/3** on the parameterised C16xK16
  construction (receipts `iverilog-20261110T171049Z`, `T171818Z`, `T172423Z`;
  written BOs identical to the frozen captures, complete memory image equal,
  source hashes before==after). Leg B 51/51.
- 2026-11-11: **Image A S1 attach complete** — real `rk_conv_runtime_page_axi`
  replaces the ABI stub, two-master memory arbiter, page contract PASS (54/54
  captured QWORDs), scaffold bench PASS on 4/4 SLVERR holes, six RTL defects
  fixed. Receipt `build/verif/S1_ATTACH_SUMMARY.md`.
- 2026-11-11: **Image A S2 attach complete** — real `rk_cmac_gemm_axi`.
  Receipt `build/verif/S2_ATTACH_SUMMARY.md`.
- 2026-11-11: **Image A BUILD + EMIT** — 172,923 LUTs, sys_clk WNS +1.525 ns,
  bitstream `5b03e738...`. Receipt
  `build/merged-image/image-a-20261111T022739Z/BUILD_CLOSEOUT.md`.
- 2026-11-11: **Image B S3 attach complete** — real 19 x 4 KiB pooling band
  behind `rtl/ppu/rk_ppu_pool_band_axi.sv`. Receipt
  `build/verif/S3_POOL_BAND_SUMMARY.md`.
- 2026-11-11: **Image B S4 attach complete** — real `rk_ew_axi` page plus the
  new six-bank `rtl/rk_ew_aperture.sv`; all six pages real. Receipt
  `build/verif/S4_EW_PAGES_SUMMARY.md`.
- 2026-11-11: **Image B build: timing FAIL** at sys_clk -92.008 ns; pooling leaf
  isolated; freeze exception #1 filed. Receipt
  `build/merged-image/IMAGE_B_TIMING_FAILURE_20261111.md`.
- 2026-11-12: **Image B leaf fix landed** (400,012-value equivalence, 19/19
  dual-sim) and the rebuild was **aborted by the thermal guard** on the old host
  because it was launched without `BENCH_HOLD_FOREIGN=1`. *(That abort receipt,
  `IMAGE_B_ABORT_FOREIGN_HOLD_20261112.md`, lived under untracked `build/` on the
  old machine and is **not present in this clone** — see the next line, which
  supersedes it.)*
- 2026-11-12 (**this host**): Image B **built and emitted PASS** — the abort is
  history. See `build/merged-image/IMAGE_B_BUILD_CLOSEOUT_20261112.md`.
- 2026-11-12 (**this host**) — **THE UNIFIED IMAGE BUILT.** The FINAL-GOAL top
  `ypcb_unified_top` (all eight pages, 8-bit PAGE_MASK, one 4-master arbiter)
  went through the full Vivado flow and passed every gate: `sys_clk` **WNS
  +1.405 / WHS +0.018 ns**, 0 of 227,141 failing, **233,481 LUTs (78.19 %)**,
  66,454 slices (89.02 %), **309,699/309,699 nets routed, 0 DRC errors**, bitstream
  emitted (18,735,213 B, sha256 `3813d25184b809…6363f5`, `USR_ACCESS 0xe3df52d8`),
  never programmed. The pre-build estimate was ≈235,331 LUTs (78.8 %) — confirmed
  within 1,850 LUTs. Receipt: `build/unified-image/UNIFIED_IMAGE_BUILD_RESULT_20261112.md`.
- 2026-11-12 (**this host**) — **the unified image got its FIRST functional
  evidence.** It had a bitstream and nothing else before this. New top-level bench
  `tests/tb_ypcb_unified_top.sv` + `tests/merged/test_unified_scaffold_bench.py`
  drives real USER2 mailbox frames through the reviewed bridge into the unified
  decode. **All seven deliberate SLVERR holes PASS** (including Image B's OLD band
  range `0x0002_0000`, which must not alias the relocated pages — the single most
  dangerous silent-failure mode of the merge). `build/unified-image/UNIFIED_TOP_BENCH_EVIDENCE_20261112.md`.
- 2026-11-12 (**this host**) — **the bench immediately found a THIRD defect:**
  `rk_ew_aperture` exposes a 32-bit AXI slave but its hand-rolled host path stores
  only `hwdata_q[15:0]` per beat (`rtl/rk_ew_aperture.sv:173-175`), **silently
  discarding every high halfword**. Its header claims it is built from the reviewed
  `rk_axil_mem_bridge` but instantiates **zero**; the ew-int aperture does
  (`rk_ew_int_aperture.sv:233`) and round-trips the same block correctly in the same
  run — the control that proves it. Staging a 4096-byte EW operand would corrupt it
  with **no fault**. `build/unified-image/EW_APERTURE_HALFWORD_DEFECT_20261112.md`.
- 2026-11-12 (**this host**) — **the pooling blocker is FIXED and PROVEN.**
  `rtl/ppu/rk_ppu_pool_band_axi.sv` now hands each of 19 corpus pages
  `page_offset(a) = (a - BAND_BASE) & 0xFFF` on both the write and read paths, with
  page *selection* still absolute. Proven six ways: pre-fix band fails all 19
  (`slverr=205`) → post-fix band **19/19 PASS, 0 mismatches** under **both** Icarus
  14.0 and Verilator 5.055 → corpus-top regression **19/19 in both** (no regression)
  → unified top bench **`pages=6 checks=53`** (up from 4). A stale stub-era identity
  constant (`0x524b5050`) in the bench was also caught and corrected to the real
  `0x524b5001 + page`. Receipts `build/pool-band-fix/band-*/`, report
  `build/unified-image/POOL_BAND_FIX_20261112.md`.
- 2026-11-12 (**this host**) — **the EW AXI→engine adapter EXISTS**, additive and
  proven: `rtl/rk_ew_axi_bridge.sv` (438 lines, sha `bd11b560…c786`), contract
  *derived* from `rk_axi_mem` (the inverse converter) rather than guessed,
  **29/29 checks in both simulators**, 0 lint warnings, three real bugs in its own
  code caught by its own bench (including a **silent-truncation** bug where a
  byte-only strobe was dropped instead of rejected). **Not integrated into any
  built image yet**, so the EW memory path still dead-ends.
  `build/ew-adapter/EW_AXI_BRIDGE_RESULT_20261112.md`.
- Historical note: the pre-parameterisation construction was also leg-A 3/3 and
  leg-B 51/51, D1 area 167,858 LUTs. Superseded by the hash-bound reruns above.
- Verification standing totals: vendor 16/16; dual modes 0-8 9/9; 270 contracts
  green; mailbox mode 0; mailbox modes 1-2 blocked-by-host-hardware.

## 15. The documents that explain Image B

**On this host only ONE of them still exists.** The other two were written on the
old machine under untracked `build/` paths and **were never carried into this
clone** — do not look for them, and do not cite their contents as if you had read
them here.

| document | present on this host? |
|---|---|
| `build/merged-image/IMAGE_B_BUILD_CLOSEOUT_20261112.md` | **YES** — the authoritative close-out: clean build, full gate table, emitted bitstream identity |
| `build/merged-image/IMAGE_B_TIMING_FAILURE_20261111.md` | **NO** — old-host analysis of the −92.008 ns 816-level combinational path. Its headline numbers are quoted in §0 of this file and in `docs/PROGRESS_TABLE.md`; treat those as *history*, not as a file you can open |
| `build/verif/freeze-exceptions/FREEZE_EXCEPTION_001_global_avg_leaf.md` | **NO** — the freeze-exception record. The change it authorised is described in `build/merged-image/RUNTIME_CONV_HANG_FIX_20261112.md` context and in §0; the formal exception record itself is old-host-only |

For the *current* Image B state the sources of truth are, in order:

1. `build/merged-image/IMAGE_B_BUILD_CLOSEOUT_20261112.md` — gate table + close-out
2. `build/merged-image/image-b-20261111T164852Z/inputs.json` — the build receipt
3. `build/merged-image/image-b-emit-20261111T165819Z/EMISSION_RECEIPT.json` — the emission receipt
4. `build/verif/IMAGE_B_EMISSION_AUDIT_20261112.md` — the **independent** hostile-witness audit of all of the above

---

## 16. CURRENT STATE AND THE EXACT NEXT ACTION (2026-11-12, replacement host)

### 16.1 Where the repository stands

```
branch: main
HEAD:   c515a096  "handoff: rewrite current state for the new-PC agent"
origin/main = 6aa8e7a (2026-11-06); ahead/behind = 0 committed commits
       (this clone was cut at c515a096; the old host's 32 local commits are
        *already in* this history, which is why nothing is "ahead")
tree:   10 modified paths — ALL of them this session's work (see below)
host:   a-X570-UD, Ryzen 9 5900X, 24 threads, 31 GB, Ubuntu 24.04.5
```

**Uncommitted work in this tree (2026-11-12 session).** Nothing has been
committed or pushed; everything is in the working tree:

| path | why it is modified |
|---|---|
| `rtl/cmac/experimental/runtime/rk_conv_runtime_page_axi.sv` | **Lead fix** — the 52-word `STREAM` under-send hang (one logic line) |
| `rtl/cmac/experimental/runtime/rk_conv_runtime_decode.sv` | **teammate fix** — NHWC C1 `pack_c2 == IC`, and the `taps==1` provable weight order |
| `tools/host/run_jtag_ew_hardware.py` | **Lead edit** — EW image re-pin to the newly emitted bitstream (`2af6a8a5…`) |
| `tools/merged/gen_image_a_case_bench.py` | **Lead edit** — corrected the overstated "complete output BO" note; added `comparison_scope` |
| `handoff.md`, `progress.md`, `docs/PROGRESS_TABLE.md` | this session's documentation |
| `docs/BOARD_RUN_PREP.md` | host-transfer notice added (old-host paths / image hashes) |
| `docs/BOARD_SESSION_RUNBOOK.md` | 22 stale `/home/fedora` paths translated to this host |
| `clockInfo.txt` | Vivado scratch, harmless (rewritten by each run) |

**Both RTL edits are under `rtl/cmac/experimental/runtime/` — experimental
runtime-engine work, not frozen production files.** No frozen file was touched.
Review the two `tools/` edits before committing: one re-pins an image identity,
the other corrects an evidence claim; both are justified in
`build/host-jtag-preparation/EW_HARNESS_REPIN_20261112.md` and
`build/merged-image/CONV_FP16_COVERAGE_20261112.md` respectively.

`.gitignore` tracks exactly two things under `build/`:

- `build/rk3588-example-captures/` — 803 frozen capture fixtures. Every replay
  runner reads this path and **102 tools hardcode it**, so it cannot be moved
  without editing all of them.
- `build/merged-image/image-a-emit-20261111T041526Z/` — the Image A deliverable
  (bitstream, sha256, emission receipt, bitstream DRC). The repo already tracks
  emitted bitstreams (`build/framework-factored-sys-reset-v1/emission/full512-sys-reset.bit`),
  so this follows existing convention rather than inventing a new one.

Everything else under `build/` is regenerable output and is **not** in git — it
reappears when you rebuild. On this host that includes the five new builds:
(`build/merged-image/image-b-20261111T164852Z/`) and its emission
(`build/merged-image/image-b-emit-20261111T165819Z/`). To track the Image B
bitstream, add a narrow `!.gitignore` re-include for its exact path — do **not**
re-include a `build/merged-image/` subtree (that was mistake 4 in §16.6 and
dragged 1.7 GB of `.dcp`/`.vvp` into a commit).

### 16.2 Toolchain on this host

| Tool | Version | Note |
|---|---|---|
| Vivado | `v2026.1` Build 6511674 | same major version the old host used; license file present |
| Verilator | **5.055 devel `v5.054-205-gf536f24e7`** | **REQUIRED on this host** (upgraded 2026-11-12 from the host's 5.020). 5.020 hard-fails the repo's own gate: `%Error: Unknown error code: 'PROCASSINIT'` when `tests/host/vendor.vlt` is passed positionally (as `tools/host/qualification.py:134` does); 5.055 accepts it. **Do not downgrade to 5.020.** It is a `devel` build, so exact-5.048 reproduction is not available here. See `build/verif/TOOLCHAIN_VERILATOR_UPGRADE_20261112.md` |
| Icarus | **14.0 (devel)** | **newly installed, no root** — see below |
| Python | 3.12.3 | old host was 3.14.5 |

Icarus was **absent** on this host. It is now installed root-free from the
YosysHQ oss-cad-suite release `2026-11-11`
(`oss-cad-suite-linux-x64-20261111.tgz`, 750,276,227 B, sha256
`c9f2c0714e050ec704e6c708ac1d357dc47fceb6c8b158fdd8f768783a2fe2d8`) under
`~/tools/`, beside a **self-locating** env helper `~/tools/oss-cad-suite-env.sh`
that derives the suite root from its own directory (no hardcoded install path;
`RK_OSS_CAD_SUITE` overrides). The helper **prepends** the suite `bin` so its
Verilator 5.055 and Icarus 14.0 win, then re-prepends the system python3 dir so
the suite's python3.11 cannot shadow python3 3.12.3. `which` after sourcing:
verilator→suite 5.055, iverilog→suite 14.0, python3→/usr/bin 3.12.3. `iverilog -V` →
`Icarus Verilog version 14.0 (devel) (s20260301-964-g3c970ad81-dirty)`.

**The Verilator question is CLOSED — 5.055 is required, and the host's 5.020
cannot be used.** Measured A/B on the exact repo directive that gates the EW
qualification leg, by passing `tests/host/vendor.vlt` as a positional input
exactly as `tools/host/qualification.py:134` does:

```
5.055: accepts tests/host/vendor.vlt (no PROCASSINIT error)
5.020: %Error: tests/host/vendor.vlt:6:1: Unknown error code: 'PROCASSINIT'
```

`tests/host/vendor.vlt` deliberately suppresses `PROCASSINIT` for the pinned
Apache-2.0 mailbox, so 5.020 **fails the leg outright**. 5.055 is the closest
available version *above* the 5.048 the old receipts record; it is a `devel`
build, so exact-5.048 reproduction is not available here and every new receipt
records the version string it actually used. **Do not "downgrade to 5.020 for
compatibility" — it breaks the gate.** No test asserts a specific Verilator
version (checked: none do), and nothing pins one, so this is safe.

**No absolute paths are used to reach the toolchain.** `tools/`, `tests/`, `rtl/`,
`fpga/` and the `Makefile` contain **zero** hardcoded `/home/a` paths — every
runner resolves the simulator through `shutil.which()`/`$PATH` and resolves the
repo root as `Path(__file__).resolve().parents[2]` (verified:
`tools/merged/vivado_merged_image.py:44`, `tools/ppu/run_pool_corpus.py:38`).
The env helper used to be the one exception; it is now **self-locating** —
it derives the suite root from its own directory (`readlink -f` of
`BASH_SOURCE`), with `RK_OSS_CAD_SUITE` as an override, so it is relocatable and
needs no `/home/a` in any live line. Verified with `env -i` (clean environment,
no inherited vars) and by copying the helper to a path with no suite beside it
(falls back to the system toolchain) and symlinking the suite beside the copy
(resolves to 5.055). The only `/home/a` text left in the helper is in comments
recording the history.

**Known pre-existing breakage, NOT caused by the Verilator version:**
`make conv-board-lint` fails with `Cannot find file containing module:
'rk_frame_stage'` because `conv-board-lint`'s source list omits
`rtl/cmac/rk_frame_stage.sv` even though `rk_conv_simple_core.sv:172`
instantiates it. Both files came from the same commit (`cdef9f9f`) and the
`Makefile` has never listed it. Adding that one file makes the target lint
clean under 5.055 (verified). This is a **Makefile defect**, not a toolchain
one — do not file it against Verilator.

**Record the simulator version in every new receipt.** The old receipts say
Icarus 13.0 and Verilator 5.048; this host now produces Icarus 14.0 and
**Verilator 5.055 (devel)** — both *above* the old baseline, neither identical to
it. That is a real evidence difference and must not be papered over; every new
receipt records the version string it actually used.

`build/verif/host_guard/safe_run.sh` is **not tracked and not present** on this
host. The garrotting was a property of the old ThinkPad's degraded cooling; on
this machine `sensors` showed Tctl 66–79 °C through a full build and a Vivado
run. Do not invent a guard requirement, and do not relax any *design* gate
either.

### 16.A Image A — the RUNTIME-DECODE CONV image. DONE, rebuilt here, ready to load

**This is the runtime-decode conv image.** One `rk_conv_runtime_page_axi`
decodes convolution geometry from the per-task command stream and replaces the
four per-profile conv pages, alongside the real `rk_cmac_gemm_axi` page. It is
functionally proven on this host, not only built: a frozen fixture replays
byte-exact through the real page and the merged mailbox path
(`atoms=49 out_c=4 written=392 mismatches=0`, `err=0`). Evidence:
`build/merged-image/RUNTIME_CONV_EVIDENCE_20261112.md`.

Two bitstreams are valid here and **they are not interchangeable**:

| | Old host (tracked in git) | **This host (rebuild)** |
|---|---|---|
| Path | `build/merged-image/image-a-emit-20261111T041526Z/host-merged.bit` | `build/merged-image/image-a-20261111T170605Z/implementation/host-merged.bit` |
| USR_ACCESS | `396e6429` | `8121d7db` |
| Timing / area | +1.525 / +0.062 ns, 172,923 LUTs | **identical** +1.525 / +0.062 ns, 172,923 LUTs |
| Receipt | `EMISSION_RECEIPT.json` | `IMAGE_A_REBUILD_CLOSEOUT_20261112.md` |

The rebuild is *not* byte-identical to the tracked one and cannot be: the
`USR_ACCESS` tag derives from the source manifest (now `8121d7db`), and Vivado
P&R is not host-deterministic. Timing and area reproduce exactly.

#### Original old-host figures (still accurate for the tracked bitstream)

| | |
|---|---|
| Bitstream | `build/merged-image/image-a-emit-20261111T041526Z/host-merged.bit` |
| Size | 18,735,212 B |
| SHA-256 | `5b03e7388ea0d0a95462dcd7d9279277c6264085d8a801f484ea928a12ac2bfb` |
| USR_ACCESS | `396e6429` |
| Programmed? | **No** (`programmed=false`, `hardware_accessed=false`) |
| Pages | `rk_conv_runtime_page_axi` @ `0x1_0000`, `rk_cmac_gemm_axi` @ `0x1_1000`, shared 64 KiB window @ `0x0` |
| Memory arbitration | 3-master (host > conv > gemm), one outstanding response, owner latched |
| LUTs | 172,923 implemented (57.91 % of 298,600) |
| Registers / BRAM | 44,446 (7.44 %) / 28 (2.93 %) |
| **sys_clk timing** | **WNS +1.525 ns, WHS +0.062 ns, 0 failing endpoints** |
| jtag_tck timing | WNS +158.030 ns, WHS +0.084 ns |
| Constraints | 0 no-clock pins, 0 unconstrained internal endpoints, "All user specified timing constraints are met" |
| DRC | warnings only (20× `REQP-1839` RAMB36 async-control, `DPREG-4`); no errors |

**Read `timing.rpt` per clock domain.** The file holds one table per clock. The
+158.030 ns figure is the `jtag_tck` domain; the number that matters for datapath
closure is `sys_clk` **+1.525 ns**. Taking the first `Setup :` line in the file
gives the wrong domain — that mistake was made once here and had to be corrected
in the docs.

Re-emitting from an existing routed checkpoint costs ~15 min, not ~2 h, because
`fpga/merged/emit_routed.tcl` is an emission-only pass over `routed.dcp`.

### 16.3 Image B — BUILT CLEAN, timing closed, bitstream emitted

**This is now DONE.** The rebuild succeeded on this host; every gate closed. Full
receipt: `build/merged-image/IMAGE_B_BUILD_CLOSEOUT_20261112.md`.

All six pages are real modules, unchanged from the previous state:

| slot | window | module |
|---|---|---|
| `memory` | `0x0000_0000` | `rk_bram` + halfword AXI bridge |
| `pool_band_page` | `0x0001_0000..0x0002_2fff` | `rk_ppu_pool_band_axi` (19 x 4 KiB corpus pages) |
| `ew_page` | `0x0002_3000` | `rk_ew_axi` |
| `ew_aperture_page` | `0x1000_0000` (1 MiB decoded) | `rk_ew_aperture` (six banks, 100 KiB) |
| `ew_int_page` | `0x0002_4000` | `rk_ew_int_page_axi` |
| `ew_int_aperture_page` | `0x1100_0000` (1 MiB decoded) | `rk_ew_int_aperture` |

Profile state: `--profile image-b check` gives `VERIFIED_RENDER_ONLY`; Image-B replay
`--mode fixtures` gives `PLAN_READY` (pooling 19, ew-fp16 54, fdiv 8, ew-int 15);
`--mode full` still reports `HEAVY_WINDOW_REQUIRED` (it needs `--execute`).

#### The timing defect that was found and fixed

Image B's first routed build **failed sys_clk timing** while DRC-clean:

```
WNS -92.008 ns, TNS -48,615 ns, 10,682 failing endpoints of 113,012
worst path: pool_band_page/g_page_inst[0].pool_page/engine/
            input_atom_q_reg[27]_replica -> corpus/g_case_0.leaf/out_atom_q_reg[20]
Data Path Delay 111.685 ns (logic 59.062, route 52.623), Requirement 20.000 ns
Logic Levels 816 (CARRY4 = 745)
```

Root cause: `fp16_mean15()` in the **frozen** leaf
`rtl/ppu/rk_ppu_pool_avg_global3x5_c8_fp16_capture.sv` evaluated, combinationally
between two registers, three 64-bit `/ 15` and `% 15` operations **and a
variable-divisor 64-bit divide** `numerator / (15 << shift_amount)`. That is a
~5.6x overrun of the period. The pooling RTL had only ever been synthesised and
OOC-fit, never routed and timed, so it had never been visible.

**Freeze exception #1 (Lead-approved) was granted and applied.** The
variable-divisor divide was removed *by algebra*: with `total = 15*F + R`,
`shift = highest - 10`, `den = 15 << shift`, the quotient/remainder of
`total/den` are exactly `Q = F >> shift` and `rem = 15*M + R` with
`M = F & (2^shift - 1)`. Only a divide by the **constant 15** remains (it
synthesises to a multiply-high), evaluated in separate clock stages. The
`highest < 10` branch is the same formula with `shift = 0`. **No arithmetic,
rounding, special-case or output value changed.** New leaf SHA-256
`d9cc41a239c764e98df117ce30b1776a7323949e22d9ff72ab9588f0bf6a3e5f`.

#### The clean build — gate table

Command and environment are in `build/merged-image/IMAGE_B_BUILD_CLOSEOUT_20261112.md`.
Read every number from the **Design Timing Summary** / per-domain
`From Clock: sys_clk` table, never the first `Setup :` line:

| Gate | Result |
|---|---|
| Status | **PASS**, `source_match: true` (55 inputs hashed before==after) |
| `sys_clk` WNS / WHS | **+2.628 ns** / **+0.055 ns** |
| Failing endpoints | **0 of 114,460** setup; **0 of 113,320** hold |
| `Slack (VIOLATED)` count | **0** |
| Combinational loops (`LUTLP-1`) | **0** |
| DRC | 0 errors; warnings only `CHECK-3`×1, `DPIP-1`×20, `DPOP-1`×11, `DPOP-2`×11, `REQP-1839`×20 |
| Route | 83,100 / 83,100 fully routed, 0 errors |
| no_clock / unconstrained | 0 / 0 |
| Constraints | "All user specified timing constraints are met" ×1 |
| Waivers | 0 |
| Area | **62,536 LUTs (20.94 %)**, 37,144 regs, 45 RAMB36 |

The `jtag_tck` domain also reports +156.853 ns. That is a **different clock**;
it is not the datapath number and must not be quoted as one.

#### Bitstream

| | |
|---|---|
| Path | `build/merged-image/image-b-emit-20261111T165819Z/host-merged.bit` |
| Size | **18,735,213 B** |
| SHA-256 | **`0d1cab9204f89b746200c5fcdb373e5adc77e4d8c3ee1c2370d276d2823eecd5`** |
| `USR_ACCESS` | `0x665c35fe` (= source tag) |
| Source manifest | `665c35fed00c529e62f6ef0721c3ddcb5c1d8b6b147344f365d8284f7aadd4d5` |
| Programmed? | **No** (`programmed=false`, `hardware_accessed=false`) |

Emitted with `fpga/merged/emit_routed.tcl` over the verified routed checkpoint
(~16 s, versus the ~2 h full flow). The script re-applies the same reviewed gate
family: no waivers, `ROUTED_FULLY`==1, `ERRORS_IN_ROUTES`==0, pinned
AA28/P30/M30/N30 LVCMOS18, `CONFIG_VOLTAGE 1.8` / `CFGBVS GND`, reviewed
bitstream DRC deck. Nothing was reprogrammed or waived.

### 16.4 THE EXACT NEXT ACTION

**Two parallel tracks, and per §0.1 the second is the real one.**

**Track 1 (the deliverable): build the UNIFIED image — the skeleton now EXISTS.**

| piece | state |
|---|---|
| `fpga/ypcb_unified_top.sv` (1277 lines, sha `7ee95ffd…07042d`) | **DONE** — lints `rc=0` with **zero** warnings from its own file (191 remaining sites all pre-exist in the split-image baselines), elaborates `rc=0`, decode probes `24/24 PASS` |
| Renderer 8-bit support (`tools/merged/vivado_merged_image.py`, `fpga/unified/`) | **DONE** — `--profile unified check` returns `VERIFIED_RENDER_ONLY` for the first time |
| Unified address map | **DONE** — window `0x0`, conv `0x1_0000`, gemm `0x1_1000`, EW `0x2_3000`, ew-int `0x2_4000`, **band moved to `0x4_0000..0x5_2FFF`**, apertures `0x1000_0000`/`0x1100_0000`; pairwise disjoint, re-checked at elaboration |
| 8-bit `PAGE_MASK` | **DONE** — all 8 bits allocated, `RESERVED=8'h00`, 8 `$fatal` self-checks proven by 3 negative tests + 1 legal control |
| 4-master arbiter `host>conv>gemm>pool_band` | **DONE** — NOT 6; EW/ew-int have no low-window memory port at all (cited in the report) |
| op dispatcher | **SPECIFIED, not implemented** (by instruction) — report §8 |
| synthesis / P&R / timing / DRC / bitstream | **DONE 2026-11-12 — gate-clean.** See §16.4.0 |
| pooling + EW-FP16 execution | **BLOCKED** by defects *outside* the top (see below), now **three** including a new one found by simulation |

#### 16.4.0a DUAL TRANSPORT (JTAG + PCIe) — RTL built and proven, no PCIe bitstream yet

The user requirement *"ensure the images support both jtag and pcie"* is **NOT
met yet**: every built image is JTAG-only. What now exists is the **transport
layer**, proven in both simulators, plus a measured feasibility answer.

| artifact | state |
|---|---|
| `rtl/rk_axil_cdc.sv` (sha `630002aa…`) | **NEW, additive** — AXI4-Lite crossing, xdma_aclk (125/250 MHz) → sys_clk (50 MHz), toggle handshake + per-domain async-assert/sync-release reset |
| `rtl/rk_axil_dual_transport.sv` (sha `7eacf83a…`) | **NEW, additive** — two-master arbiter, **JTAG > PCIe** priority, single outstanding transaction, owner held until the slave presents its response |
| `fpga/ypcb_pcie.xdc` | **NEW** — PCIe pins taken from the vendor XDC: refclk **J8**, PERST **Y26** (LVCMOS18/PULLUP), 8 GTXE2 lanes at `X0Y23..X0Y16` |
| fresh XDMA OOC checkpoint | `build/pcie-image/xdma-ooc/run-3/components/xdma_ooc.dcp`, **8,996,772 B**, sha `38cb932a…`, Gen2 x8 from the **installed** `xdma_v4_2` IP. The repo's pinned external `xdma_ooc.dcp` (9,075,034 B) is **absent from this host** and this DCP is NOT byte-identical to it |
| `tests/merged/test_dual_transport.py` | **NEW permanent gate** — Icarus 13/13 + Verilator 13/13 + both design modules lint clean unsuppressed |

**Measured XDMA cost** (`xdma_0_utilization_synth.rpt`): **18,904 LUTs**,
21,013 registers, 23.5 BRAM, 0 DSP, **8 GTXE2 channels**. Combined with the
unified image that is **~84.9 % LUTs and ~93.2 % slices** — it fits, tightly. The
slice figure is arithmetic, not a routed result.

**Proven by the bench:** both transports reach one shared register map across
two unrelated clocks; a value written over PCIe is readable over JTAG and
vice-versa; 8 interleaved transactions; contention resolves without corrupting
either party; no owner wedge, no timeout.

**NOT proven — do not cite this as "the images support PCIe":** no
PCIe-bearing bitstream, no place-and-route, no link training, no BAR
enumeration, no `pcie_link_up`, XDMA's `M_AXI` **DMA** master is not connected
(register path only), `iic_pcie_scl/sda` unconstrained, and no hardware.

**Next:** build the small dual-transport image (XDMA + CDC + arbiter + mailbox +
one engine page) with `fpga/ypcb_pcie.xdc`, read every gate, then merge into the
unified image and re-measure the ~93 % slice risk.
`build/pcie-image/DUAL_TRANSPORT_RTL_EVIDENCE_20261112.md` and
`build/pcie-image/DUAL_TRANSPORT_FEASIBILITY_20261112.md`.

#### 16.4.0 THE UNIFIED IMAGE IS BUILT (2026-11-12) — but it is not yet a working NPU

The FINAL-GOAL top went through the whole Vivado flow on this host and every
gate passed. Full receipt:
`build/unified-image/UNIFIED_IMAGE_BUILD_RESULT_20261112.md`.

| gate | value |
|---|---|
| build dir | `build/unified-image/unified-20261111T222629Z` (1,220 s wall) |
| status | **PASS**, `source_match: true`, `vivado returncode 0`, `hardware_accessed: false` |
| `sys_clk` WNS / WHS | **+1.405 ns** / **+0.018 ns** (`Design State : Fully Routed`) |
| failing endpoints | **0 of 227,141** setup; **0 of 226,001** hold |
| `jtag_tck` | +157.386 / +0.084 ns — a *different clock*, never quote it as the datapath number |
| route | **309,699 / 309,699** fully routed, **0** routing errors |
| DRC | **0 Errors**; warnings only (CHECK-3, DPIP-1, DPOP-1, DPOP-2, DPOR-1, DPREG-4, REQP-1839) |
| check_timing | 0 no_clock, 0 unconstrained internal endpoints, 0 loops, 0 latch loops |
| area | **233,481 LUTs (78.19 %)**, 66,454 **slices (89.02 %)**, 77,137 regs, 57 RAMB36, 32 DSP |
| bitstream (2026-11-11, STALE) | `…/implementation/host-merged.bit`, **18,735,213 B**, sha256 `3813d25184b809524e031bd76cd7eb245c627806d9cd479417dc16b6b51363f5`, `USR_ACCESS 0xe3df52d8` — **predates the three EW fixes; do not cite for EW behaviour** |
| **bitstream (2026-11-12, CURRENT)** | `build/unified-image/unified-fixed3-20261112T105030Z/implementation/host-merged.bit`, **18,735,213 B**, sha256 **`530547a747fdc6e8ee69363962624beedda86c012e8a00a6a46d9757f15112b9`** |
| **current timing / area** | **WNS +0.956 / WHS +0.047 ns**, 0 of 233,284 failing, **238,838 LUTs (79.99 %)**, 316,307/316,307 routed, 0 DRC errors |

The pre-build estimate was ≈235,331 LUTs (78.8 %); measured 233,481 (**78.19 %**)
— 1,850 LUTs *under* the sum because one shared 4-master arbiter and one `rk_bram`
stack replaced the duplicated A+B ones. The flagged **slice** risk was the real
one to watch: 89.02 % of slices, better than the six-page precedent's 94.35 %.

**A gate-clean bitstream is not a working NPU.** But as of 2026-11-12 the three
engine defects that blocked EW-FP16/FDIV are **FIXED, PROVEN in both simulators,
and INTEGRATED**:

* **EW aperture halfword defect — FIXED.** `rtl/rk_ew_aperture.sv` now uses the
  reviewed `rk_axil_mem_bridge` per bank (mirroring the proven ew-int aperture)
  instead of a hand-rolled 16-bit host path that silently discarded every high
  halfword. Proven **16/16 in Icarus AND Verilator**
  (`tests/merged/test_ew_aperture_halfword.py`): `32'hDEADBEEF` round-trips
  intact, holes return SLVERR. Four more bugs were found and fixed during the
  change (wrong-bank response capture, stale-address bank select that made reads
  lag one write, **undriven ready outputs** that would have hung every access,
  and hardwired-OKAY `bresp`/`rresp` that swallowed downstream errors).
* **`rk_ew_axi` `busy` — ADDED** (`assign busy = core_busy;`, additive) and wired
  as the aperture's `page_busy` in both tops. **Zero combinational loops**
  (Verilator UNOPTFLAT = 0).
* **EW AXI4→aperture adapter — INTEGRATED** into `fpga/ypcb_unified_top.sv`,
  replacing both tie-offs.
* **EW-FP16/FDIV now EXECUTE end-to-end — PROVEN 2026-11-12, 62/62 cases in BOTH
  simulators.** `tests/tb_ew_page.sv` + `tools/merged/run_ew_page_corpus.py` +
  `tools/merged/stage_ew_page_case.py` wire page→adapter→aperture→`rk_bram`
  exactly as the top does, stage the frozen BOs through the real host port,
  submit the host-patched command BO, and compare to the reference.
  `ew-fp16` **54/54 PASS** (104 runs exact; 4 runs are the DOCUMENTED one-ULP-low
  `RK_FDIV_3G_RNE` behaviour, docs/INTERFACE.md:107); `fdiv-systematic` **8/8
  PASS** (no binary oracle — jobs execute, no numeric claim made).
  First concrete case: `add_p1_n1`, a=1.0 b=8.0 → hardware `0x4880` = 9.0, exact.
  **Five real bugs** were found only by executing a capture: bench `rready`/`bready`
  same-cycle sequencing; `regcmd_index` is a QWORD index not a word index;
  `START_AMOUNT` is a QWORD count not a word count (words made `rk_ew_dma` overrun
  and fault `RESULT_CODE 3`); command-BO staging truncated to the QWORD count;
  output readback truncated the same way. Permanent gate
  `tests/merged/test_ew_page_execution.py` (4 tests OK).
  `build/unified-image/EW_EXECUTION_EVIDENCE_20261112.md`.

  **The main remaining structural gap is the OP DISPATCHER** (one task descriptor
  selects the engine); selection is still AXI address decode only.

`build/unified-image/EW_ENGINE_FIXES_20261112.md`.

**A gate-clean bitstream is not a working NPU.** Of the three blockers, **one is
now fixed and proven** while two remain:

* **pooling was register-inaccessible — FIXED AND PROVEN 2026-11-12.**
  `rtl/ppu/rk_ppu_pool_band_axi.sv` forwarded the ABSOLUTE address into 19
  `rk_ppu_pool_corpus_axi` pages that decode PAGE-RELATIVE offsets
  (`:595/609`). The fix hands each page `page_offset(addr) = (addr - BAND_BASE) &
  0xFFF` on **both** the write and read paths, while page *selection* stays on
  the absolute address (the same `address - BAND_BASE` subtraction drives both,
  so they cannot disagree). Its band-level replay drives real AXI at page
  ABSOLUTE addresses and proves **19/19 pooling cases byte-exact, 0 mismatches,
  complete 4096-byte BO** under **BOTH Icarus 14.0 and Verilator 5.055**, plus a
  **pre-fix negative control in each receipt** that shows the test genuinely sees
  the bug (`slverr=205`, `device_id=00000000` on every access). Module hashes are
  bound (`band d56b76c3…`, `prefix 7a6995b7…`), `source_match: true`,
  `hardware_accessed: false`.
  `build/unified-image/POOL_BAND_ADDRESS_DEFECT_20261112.md` (diagnosis) and
  `build/pool-band-fix/band-both-20261112T1620Z/` + `band-verilator-20261112T1620Z/`
  (receipts). **The unified image's pooling path still needs its own build** —
  the fix is in RTL, not in the emitted bitstream.
* **EW-FP16/FDIV cannot execute — adapter now EXISTS, not yet integrated.**
  `rtl/rk_ew_axi_bridge.sv` (438 lines, sha `bd11b560…c786`) is the missing
  AXI4-512-bit → serialized-16-bit engine adapter; its byte math is *derived*
  from `rk_axi_mem` (the exact inverse converter inside `rk_ew_axi`) rather than
  guessed: beat stride 64 B, lane stride 2 B, partial halfword strobe = explicit
  SLVERR (never silent truncation), holes = SLVERR while still consuming every W
  beat, bounded watchdog. Bench against the REAL aperture + REAL `rk_bram`:
  **29/29 checks, 0 failures in Icarus 14.0 AND Verilator 5.055**, adapter lints
  0 warnings. `build/ew-adapter/EW_AXI_BRIDGE_RESULT_20261112.md`. It is **not
  instantiated in any built image yet**, so the EW memory path still dead-ends.
* **EW aperture silently drops the high halfword of every 32-bit write** — found
  by the new top-level bench, `rk_ew_aperture` claims to be built from the
  reviewed `rk_axil_mem_bridge` but instantiates **zero** of them and stores only
  `hwdata_q[15:0]` per 32-bit beat (`rtl/rk_ew_aperture.sv:173-175`). Host staging
  of a 4096-byte operand would silently corrupt it with **no fault**. This must be
  fixed *before* the adapter is integrated, or the engine executes on corrupted
  operands and returns a wrong result with no error.
  `build/unified-image/EW_APERTURE_HALFWORD_DEFECT_20261112.md`.
* **`rk_ew_axi` needs one new output: `busy`** (`output logic busy; assign busy =
  core_busy;` — `core_busy` already exists at `rk_ew_axi.sv:56`). It exports only
  `irq`, and feeding the aperture's own `busy` back into `page_busy` is a
  combinational loop (Image B did exactly that; the unified top removed it).
  Proposed, **NOT applied** — needs a reviewed decision.
* **the unified image had no functional evidence at all until 2026-11-12** — it had
  a bitstream and nothing else. The new bench `tests/tb_ypcb_unified_top.sv` +
  `tests/merged/test_unified_scaffold_bench.py` drives the real USER2 mailbox
  through the unified decode: **all seven deliberate holes PASS** (rc=0 each).
  With the band fix applied it reaches **six pages** (`pages=6 frames=32
  checks=53`), up from four before the fix — the extra two are pooling band page 0
  (`0x0004_0000`) and page 18 (`0x0005_2000`), each answering its own real
  identity.
  `build/unified-image/UNIFIED_TOP_BENCH_EVIDENCE_20261112.md`.

**What the unified image can and cannot do today** — read the table in
`build/unified-image/UNIFIED_TOP_REPORT_20261112.md` §7 before believing any
"unified image exists ⇒ all families work" claim. **conv, GEMM, ew-int and now
pooling are reachable**, but even those have been replayed only against Image A /
the band bench, **not against this bitstream**; and EW-FP16 still cannot execute
in any built image.

The three blocker fixes are each small and independent of each other; the order
that wastes least work is **pooling band (task-10) → EW snapshot/halfword defect →
EW AXI→engine adapter (task-11)**, because the adapter is useless until the
aperture can hold a correct 32-bit operand. Each needs a band-level-style proof
under **both** simulators before the next silent ~1.5 h unified rebuild.

**Track 2 (interim, cheap): validate on the card what already exists.** The
six-page image is admitted by the harness and the preflight is down to the
physical cable. A first authorized volatile load proves the load/flush/readback
mechanics on real silicon with a low-risk image; see §16.4.2.

**One harness mismatch to be aware of while Track 2 runs:**

#### 16.4.1 The blocker nobody had noticed: the harness cannot load these images

`tools/host/run_jtag_dual_hardware.py` is the only hardware replay harness. Its
catalog scanner admits **only** receipts with
`profile == 'ypcb_jtag_dual'`, `top == 'ypcb_jtag_dual_top'`, `status == 'PASS'`,
`bitstream_emitted: true`, `hardware_accessed: false`, found under
`build/jtag-dual-image/`; it then maps the rendered page names through a fixed
`PAGE_MAP` of six names (`conv_page`, `pool_page`, `gemm_page`, `conv_fp32_page`,
`conv_k5_page`, `conv_c16_page`).

Neither newly built image qualifies:

| Image | profile | top | page names | loadable by the harness? |
|---|---|---|---|---|
| A `5b03e738…` | `host-jtag-image-a` | `ypcb_merged_top` | `memory`, `conv_runtime_page`, `gemm_page` | **no** |
| B `0d1cab92…` | `host-jtag-image-b` | `ypcb_image_b_top` | `memory`, `pool_band_page`, `ew_page`, `ew_aperture_page`, `ew_int_page`, `ew_int_aperture_page` | **no** |

A preflight run on this host confirms it: `catalog: emitted=0 rejected=1`,
`no emitted PASS bitstream in build/jtag-dual-image; nothing to load`.
Full write-up: `build/hw-prep/BOARD_RUN_ADMISSION_FINDING_20261112.md`.

**Route 1 is DONE.** The six-page `ypcb_jtag_dual` image was built and emitted
on this host: `build/jtag-dual-image/20261111T172214Z/implementation/rk_jtag_dual.bit`,
**18,735,215 B, SHA-256 `017df2ea95c3fc64190401ff190b5b00faae983c563145215f9c5834778ba752`,
`sys_clk` WNS +3.952 ns / WHS +0.054 ns, 0 of 202,615 failing, 231,316 LUTs,
331,098/331,098 nets routed, DRC error-free.** Every timing and area figure
reproduces the committed old-host receipt exactly; the hash differs only because
Vivado P&R is not bit-deterministic across hosts. Full receipt:
`build/jtag-dual-image/SIX_PAGE_BUILD_CLOSEOUT_20261112.md`.

**And the harness now admits it.** `run_jtag_dual_hardware.py --check` returns
`PASS YPCB_JTAG_DUAL_HARDWARE ... pages=6 modes=[0..6] hardware_accessed=false`
(`build/board-prep/20261111T174908Z-check/receipt.json`). The read-only preflight
dropped from **three blockers to one**:

```
blockers:
  - no DLC10 cable on USB (plug it in, expect 03fd:0013)
```

So the *"nothing to load"* blocker is gone. **Only the physical cable remains.**

Routes 2 and 3 stay on the table only if the user wants Image A/B on the card;
they still require a new harness and are not a board-session activity.


1. **Build the six-page `ypcb_jtag_dual` image on this host.** All 49 inputs are
   present and the render gate passes (a render probe produced 49 `read_verilog`
   lines and all six page names). This is the artifact `docs/BOARD_RUN_PREP.md`
   already names for modes 0–6. Cost: one full synth+impl (~48 min on the old
   host; likely faster here). It is the lowest-risk route to an actual board run.
2. **Write a harness for Image A/B** — new tooling, new mode table, needs its own
   offline tests before it may touch hardware. Not a board-session activity.
3. **First session = identity/config reads only** (DNA, INIT/DONE, IDCODE, scan
   chain), no job replay. `tools/host/jtag_preflight.py` is the read-only half.

#### 16.4.2 What the user must supply

- Plug the DLC10 cable into this host. Check: `lsusb` shows `03fd:0013`
  (needs firmware init) or `03fd:0008` (ready). Currently **absent**.
- Explicitly authorise **one volatile JTAG load** of a named bitstream SHA-256.
  Flash is never authorised and must stay that way.
- Confirm the **LED polarity** (`LED_ACTIVE_LOW`) — genuinely unverified; no
  source states it, and every build/emission gate refuses without an explicit
  value.
- **Resolve the JTAG-chain question before cabling up.** Two separate facts
  were conflated in earlier drafts:
  * `BSCANE2 #(.JTAG_CHAIN(2))` just selects the **USER2 instruction**; it is
    *not* a chain position and is safe on any device count.
  * "There is an Inspur CPLD `0x10931093` before the FPGA" is a *board* claim and
    is **contradicted for this card** by
    `~/ypcb/DLC10_OPENFPGALOADER_DEBUG.md:223`, where two independent read-only
    scans saw only `0x23751093`. Yet `~/ypcb/dlc10-init.sh:11` still passes
    `--misc-device 0x10931093,8,inspur_cpld`, while the audited bridge
    (`fpga/host/native_rpc.tcl.in:105-106`) asserts **exactly one** device.
    Those two sides cannot both be right. Verify the scan on the card and fix
    whichever side is wrong — **before** a session, not during one.

`CONFIG_VOLTAGE 1.8` / `CFGBVS GND` is **donor-derived, not vendor-confirmed**:
`~/openTPU/.../otpu_top_ld.xdc:82-83` and `~/ZYNQ-NVDLA/.../board.xdc:25-26` agree,
but the vendor pin file (`vendor_ypcb003381p1.xdc`) says nothing about it. It is
a design target, not a strap measurement. See
`build/verif/BOARD_ELECTRICAL_SOURCE_CONFIRMATION_20261112.md`, which now
classifies each fact as vendor-confirmed / donor-derived / unverified and is the
authority over any older wording in this file.

The `~/ypcb` DLC10 prerequisites were reconstructed on this host during this
session (the preflight's `dlc10_prerequisites` blocker cleared); the lease
parent directory was recreated under this host's `$HOME`
(`build/hw-prep/LEASE_PATH_REPAIR_20261112.md`). The remaining blockers are the
physical cable and the `jtag-dual-image` catalog entry.

### 16.5 Secondary work

- **Image B replays.** `--mode fixtures` is `PLAN_READY` (pooling 19, ew-fp16 54,
  fdiv-systematic 8, ew-int 15). `--mode full` needs `--execute` because the
  ew-int page replay is ~2 min Verilator / ~10 min Icarus single-core. It is the
  one remaining functional-evidence gap for the merged Image-B *top*; the
  page-level legs below already pass.
- **Dual-simulator pooling corpus is reproduced on this host.** After installing
  Icarus root-free (see §16.2), `tools/ppu/run_pool_corpus.py` gives
  **19/19 PASS** under **Verilator 5.020**
  (`build/pooling-corpus-refresh/20261111T165442Z-verilator/report.json`) and
  **19/19 PASS** under **Icarus 14.0**
  (`build/pooling-image/iverilog-corpus-20261111T171013Z/report.json`), each
  comparing the complete 4096-byte BO with 0 mismatches and 0 over-tolerance.
  Both receipts record `source_match: true`.
- **Merged offline suite on this host:** `python3 -m unittest discover -s tests/merged`
  gives **79 tests, 1 failure, 1 skip** with Icarus absent, and **79 tests, 1 failure,
  0 skips** with it on `PATH` (248 s). The failure is pre-existing and is *missing
  untracked evidence*, not an RTL finding:
  `test_ew_int_comment_only_refresh_and_receipt_policy` needs
  `build/ew-int-page/comment-only-refresh-20261110T143500Z.txt` and
  `build/ew-int-page/20261110T151749Z/report.json`, which live under `build/` and
  are therefore not in git. Those artifacts must be regenerated (or the test's
  expectation revisited) before "79/79" may be quoted on this host. Do not edit
  the assertion to make it green.
- **Hardware session.** See §16.4. **Nothing is loadable by the harness yet.**
  Never flash.
- **Older candidate bitstreams are NOT present on this host.** The six-page
  `81eef4cd…4d39` (`build/jtag-dual-image/20261109T160627Z/`) and the EW image
  `b373ee70…f59a` (`build/host-jtag-preparation/20261109T210015Z-emission/`) were
  never tracked in git and do not exist in this clone. Only Image A
  (`build/merged-image/image-a-emit-20261111T041526Z/`, tracked) and the new
  Image B are on disk.

### 16.6 Six mistakes already made — do not repeat them

1. **Launching a build without `BENCH_HOLD_FOREIGN=1` on a cooling-bound host.**
   That was the old laptop's failure mode, not a design defect. On this host the
   guard scripts are absent and Tctl stayed 66–79 °C through a full build, so the
   guard is **not** required here — but the underlying lesson stands: do not let
   ungoverned foreign work share a host that cannot cool itself.
2. **Reading the wrong `Setup :` table in `timing.rpt`.** One table per clock
   domain. Use the `Design Timing Summary` section, or the per-domain
   `From Clock: sys_clk` block. The build templates were fixed to do exactly this;
   if you write your own gate, do the same. Image B's report contains a
   `jtag_tck` table at +156.853 ns — quoting it as the datapath figure is wrong.
3. **`get_timing_paths -max_paths 1` + `get_property SLACK`** returns the
   *generic pin slack*, not the path slack, and returns a single object rather than
   a list (so a naive `foreach` walks fields). It once reported -90 ns on a design
   that was +152 ns in the jtag_tck domain. Use `report_timing_summary`.
4. **Re-including a whole `build/` subtree in `.gitignore`.** `!/build/merged-image/`
   dragged 1.7 GB of `.dcp`/`.vvp` probe output into the commit. Scope the rules to
   exact paths, and remember git will not descend into an excluded parent — every
   level must be re-opened. This is exactly why the merged suite has a failure on
   this host: the receipts it asserts are build output, and build output does not
   travel.
5. **A `**/*.tar.gz` pattern silently matches nothing.** `/verification/runs/**/*.tar.gz`
   matched zero files (a `**/` needs an intervening directory), so 1.45 GB of
   historical evidence archives were queued for commit. The rule is now `*.tar.gz`.
6. **Assuming a toolchain name means the same version.** This host had **no**
   Icarus at all, and its Verilator is **5.020** where every older receipt records
   **5.048**; the newly installed Icarus is **14.0** where the receipts record
   **13.0**. A PASS receipt is bound to the tool that produced it. Record versions
   in new receipts and never copy an old PASS forward as evidence for a rerun.

### 16.7 Tooling notes — replacement host vs old laptop

Old laptop (retired from this job): **cooling-bound, not compute-bound** — idle-
degraded cooling sat at 84–99 °C with 98 % idle CPU, ~1 core sustained killed it
within 20–30 min, sensor swings of ±15 °C, healthy fan. That is why the old
handoff is full of guards, CPU quotas, cpusets and a shared heavy-job lock. None
of it is needed here.

This host: `a-X570-UD`, Ryzen 9 5900X (12C/24T), 31 GB RAM, Ubuntu 24.04.5.
`sensors` reported Tctl 66–79 °C through a full Image-B build and a concurrent
Image-A build; `free -g` showed 13–26 GB available throughout. Two Vivado runs
must still not overlap (memory), but simulators alongside one Vivado are fine.

Toolchain: **Vivado 2026.1**, part `xc7k480tffg1156-2`, 50 MHz / 20 ns.
Verilator **5.055** (required — 5.020 fails the `vendor.vlt` gate), Icarus
**14.0** (both from the root-free oss-cad-suite, resolved beside the self-locating
env helper — see §16.2), Python 3.12.3. Icarus remains the slow leg (~17 cycles/s
on the full merged top), so page-level replays stay the practical unit.

### 16.8 Verification totals

| Suite | Recorded state | Status on this host |
|---|---|---|
| Merged offline suite | 79 tests | **78 pass, 1 fail, (0/1 skip)** — the failure is missing untracked evidence (`build/ew-int-page/…`), not RTL. See §16.5 |
| Pooling corpus, 19 cases, dual sim | 19/19 each | **reproduced: Verilator 19/19, Icarus 19/19**, 0 mismatches, complete 4096-byte BO |
| Frozen manifest `build/verif/frozen_hashes.json` | 517/518 | **manifest file is absent on this host** (lives under `build/`, untracked). `tests/test_ew_int.py` errors on it. Cannot be re-audited here until regenerated |
| Vendor conv profiles | 16/16 dual-sim | historical receipts only; not reproduced here |
| Dual-endpoint modes 0–8 | 9/9 | historical receipts only |
| P1 live RK3588 differential | 38/38 | historical; needs the board, not this host |
| P2 ew-fp16 | 54/54 + determinism 5/5 | historical |
| FDIV | 1,452/1,452 | historical |
| ew-int | 15/15 dual-sim | historical |
| Runtime leg A / leg B | 3/3 + 51/51 | historical |
| Page contract | 54/54 captured QWORDs | historical |
| **Image A** | 0 timing violations, constraints met | **rebuilt on this host — see §16.2/§16A** |
| **Image B** | previously failed −92.008 ns | **NOW PASS +2.628 ns, 0 failing, bitstream emitted** |

Superseded figure: **518/518** appears throughout older documents. It is now
**517/518** because freeze exception #1 authorised exactly one file to change.

**Honest gap:** most of the table above is *historical* evidence from the old
host. On this host, only the merged suite (78/79) and the pooling corpus dual-sim
(19/19 each) have been reproduced. Everything else must be re-run before it may
be cited as evidence for the current tree on this machine.
