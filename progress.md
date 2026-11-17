# Progress — running the RK3588 examples on the K8 FPGA (YPCB_00338_1P1 / XC7K480T)

Updated: **2026-11-17**

This is the one-screen snapshot for the next agent. The long-form, per-feature
status is `docs/PROGRESS_TABLE.md`; feature contracts are the other files under
`docs/`. Every binary receipt lives under `build/` and is workspace-local.

> **ARCHITECTURE — read first.** The target is **ONE merged image that acts like
> real RKNPU hardware**: one bitstream, one command processor dispatching on the
> task stream across conv / pooling / GEMM / EW-FP16 / ew-int / FDIV. The
> separate images (A / B / six-page / pooling-corpus / EW) are an **iteration
> tactic** only — they exist because building everything at once is slow (~2 h)
> and hostile to bug-fixing. They are **scaffolding, not the deliverable**.
> See
> `build/board-prep/ARCHITECTURE_CORRECTION_UNIFIED_IMAGE_20261112.md`.
> Unified-image feasibility is **measured**: A 172,923 + B 62,536 ≈ **235,459
> LUTs = 78.9 %** of the device, and the six-page build already closes 50 MHz at
> 77.5 % LUTs with +3.952 ns slack. The real obstacles are slice packing
> (six-page used 94.35 % of slices), the A/B address collision at `0x0001_0000`,
> the **7-bit `PAGE_MASK`** (needs ≥8), and the missing **op dispatcher**.
>
> **Host change.** The work moved from a thermally-throttled laptop
> (`fedora`) to the workstation `a-X570-UD` (Ryzen 9 5900X, 24 threads, 31 GB).
> Almost all receipts now on disk were produced on the *old* host. On this host
> only these have been reproduced: the merged offline suite (78/79, one
> missing-evidence failure), the pooling corpus under **both** simulators
> (19/19 each), **Image A rebuilt PASS**, and **Image B built + emitted PASS**.
> Read `plan.md` for the current state (section 5 COMPLETE 2026-11-16; the
> section-6 card load is user-gated).

## Current state (2026-11-17)

- **Offline work is COMPLETE; section 6 (card load) is user-gated.** The
  official section-5 exit is the fresh unified synth
  `build/merged-image/synth-20261116T134515Z` (PASS, 1357.092 s, source-bound
  to settled revision `a5150c58`, 255,776 Slice LUTs / 85.66%, WNS +0.466 /
  WHS +0.046, 0 DRC errors, 339,711/339,711 routed): bitstream
  `implementation/host-merged.bit`, 18,735,213 B, SHA-256
  `783efde38902627bbf5d9c120acc983fe896930b1ca34cc9e48afe8d942832cf` — **the
  section-6 load candidate** (volatile load only; requires the card attached,
  a target audit and explicit authorization; nothing has ever been
  programmed).
- All four vendor-bundle decode units landed 2026-11-16 (grouped-spatial
  `9da1ae51` wmode 3, legacy kh-major `a5150c58` wmode 4, depthwise
  keep-rejection `55c85dfb`/`663036e7`, full-setup keep-rejection
  `1f8ec2ae`); sim gates re-passed on the settled revision (corpus 45/57
  per-case identical; mixed-top PASS).
- The op dispatcher is integrated and proven (six families,
  `build/unified-image/ROUND30_ALL_SIX_FAMILIES_20261113.md`). The
  2026-11-12 host handoff (`handoff.md`) was removed on 2026-11-17: its state
  sections were stale and `plan.md` is the live journal; the old text remains
  in git history.
- **Evidence note:** several cited `build/` trees are absent from this host
  because they were removed during a disk-near-full cleanup — notably
  `build/rk3588-live-verify/` (P0/P1/P2 summaries, FDIV residual, J05 device
  oracles), `build/jtag-dual-image/20261109T160627Z/`,
  `build/host-jtag-preparation/20261109T210015Z-emission/`, and
  `build/pcie-image/DUAL_TRANSPORT_FEASIBILITY_20261112.md`. Citations to them
  remain as records of where the evidence lived; they are not locally
  verifiable here.

## Bottom line (2026-11-12, replacement host)

- **SIX images are now built with every gate closed, and all six bitstreams
  are emitted on this host.** None has been programmed.
- **The UNIFIED image was REBUILT 2026-11-12 with all three EW engine fixes —
  PASS, and a new bitstream replaced the stale one.**
  `build/unified-image/unified-fixed3-20261112T105030Z/implementation/host-merged.bit`,
  **18,735,213 B, sha256 `530547a747fdc6e8ee69363962624beedda86c012e8a00a6a46d9757f15112b9`**,
  **WNS +0.956 / WHS +0.047 ns, 0 of 233,284 failing, 238,838 LUTs (79.99 %),
  316,307/316,307 nets routed, 0 DRC errors**, `hardware_accessed: false`.
  It **supersedes** `3813d251…`, which predated the fixes and could not have
  executed EW-FP16/FDIV at all. The EW engine's memory path is now physically
  connected (aperture halfword fix + `rk_ew_axi busy` + adapter integration).
  **UPDATED 2026-11-12: an EW job now EXECUTES end-to-end through this chain.**
  New bench `tests/tb_ew_page.sv` wires page -> adapter -> aperture -> rk_bram
  exactly as the top does, stages the frozen BOs through the real host port,
  submits the raw (host-patched) command BO, and compares the output.
  `ew-fp16/add_p1_n1`: inputs `a=1.0, b=8.0`, expected `0x4880` = **9.0**, hardware
  produced **9.0** — numeric match, `RESULT_CODE=0`, `RESULT_TASKS=1`, inputs
  unmodified. **Five real bugs were found getting there** (bench `rready`/`bready`
  sequencing; `regcmd_index` is a QWORD index not a word index; `START_AMOUNT` is
  a QWORD count not a word count — passing words faulted the DMA with code 3;
  command-BO staging truncated to the QWORD count; output readback truncated the
  same way). Full `ew-fp16` corpus: **52/54 exact, 2 FDIV cases accepted as the
  DOCUMENTED one-ULP-low `RK_FDIV_3G_RNE` behaviour** (docs/INTERFACE.md:107,
  docs/FDIV.md:47-72: 3 guard bits, no sticky bit, one ULP low in
  `0.5<f<0.625` even-`n`). Verified every differing lane is exactly +1 code, never
  2 ULP, never high. `build/unified-image/EW_EXECUTION_EVIDENCE_20261112.md`.
  **Still unproven: the op dispatcher does not exist, and nothing was programmed.**
  `build/unified-image/UNIFIED_REBUILD_FIXED3_20261112.md`.

  **THE FINAL-GOAL UNIFIED IMAGE IS THE SIXTH — and it is the deliverable.**
  `build/unified-image/unified-20261111T222629Z/implementation/host-merged.bit`,
  18,735,213 B, sha256 `3813d25184b809524e031bd76cd7eb245c627806d9cd479417dc16b6b51363f5`,
  `USR_ACCESS 0xe3df52d8`, **`sys_clk` WNS +1.405 / WHS +0.018 ns, 0 of 227,141
  failing, 233,481 LUTs (78.19 %), 66,454 slices (89.02 %), 309,699/309,699 nets
  routed, 0 DRC errors.** Receipt:
  `build/unified-image/UNIFIED_IMAGE_BUILD_RESULT_20261112.md`. It carries all
  eight pages of the unified map behind one USER2 mailbox. **It is NOT yet a
  working NPU** — see the three blockers below.

  | Image | WNS / WHS (sys_clk) | Failing | LUTs | Bitstream |
  |---|---|---:|---:|---:|---|
  | **UNIFIED** all engines, one image (**final goal**) | **+1.405 / +0.018 ns** | 0 / 227,141 | **233,481 (78.19 %)** | **`3813d251…6363f5`** |
  | **A** runtime conv + GEMM, **post-hang-fix** | **+1.466 / +0.044 ns** | 0 / 244,458 | 172,795 (57.87 %) | **`428cfd79…fef834`** (current) — supersedes `42c25a0d…` and old `5b03e738…` |
  | **B** pooling corpus + EW + ew-int | **+2.628 / +0.055 ns** | 0 / 227,780 | 62,536 (20.94 %) | `0d1cab92…2eecd5` (tag `665c35fe`) |
  | **six-page** conv p0/pool/GEMM/FP32/k5/C16 | **+3.952 / +0.054 ns** | 0 / 404,090 | 231,316 (77.47 %) | `017df2ea…78ba752` — **the one the board harness can load** |
  | **pooling-corpus** 19 pages | **+2.650 / +0.025 ns** | 0 / 197,322 | 57,486 (19.25 %) | `bfc57195…4e8cdcf` |
  | **EW** backend EW/FP16 ALU + FDIV | **+0.670 / +0.053 ns** | 0 / 45,268 | 6,157 (2.06 %) | `2af6a8a5…999fc3`, `USR_ACCESS 0xec9ecd41` |

  The pre-build unified estimate was ≈235,331 LUTs (78.8 %); measured 233,481
  (78.19 %), 1,850 LUTs *under* the sum because a single shared 4-master arbiter
  and one `rk_bram` stack replaced the duplicated A+B ones. The flagged risk was
  **slice** packing, not LUTs: 89.02 % of slices, which beats the six-page
  image's 94.35 % despite a bigger design.
- **The unified image was, until 2026-11-12, a bitstream with ZERO functional
  evidence.** Nothing had ever driven its merged decode. It now has a top-level
  bench, `tests/tb_ypcb_unified_top.sv` +
  `tests/merged/test_unified_scaffold_bench.py`, which pushes real USER2 mailbox
  frames through the reviewed `rk_jtag_axil_bridge` into the unified map and
  asserts all four reachable control-page identities, the shared 64 KiB window,
  the sparse-aperture banks, page isolation, and the deliberate SLVERR holes
  (including Image B's OLD band range `0x0002_0000`, which must not alias).
- **That bench immediately found a THIRD defect no one had noticed.**
  `rk_ew_aperture` presents a 32-bit AXI4-Lite slave but its hand-rolled host
  path drives each bank with `hwdata_q[15:0]` and an unchanging address
  (`rtl/rk_ew_aperture.sv:173-175`), so it performs ONE 16-bit halfword
  transaction per 32-bit beat and **silently discards every high halfword**. Its
  header claims it is "built from the reviewed `rk_axil_mem_bridge` + `rk_bram`
  pair" but instantiates **zero** bridges; the ew-int aperture does
  (`rk_ew_int_aperture.sv:233`) and round-trips the same 64-byte block correctly
  in the same run, which is the control. Consequence: staging a 4096-byte EW
  operand would silently write 2048 bytes of real data and corrupt the layout
  with **no fault**. `build/unified-image/EW_APERTURE_HALFWORD_DEFECT_20261112.md`.
- **END-TO-END PROVEN: ONE descriptor runs a real EW job through the unified
  image (2026-11-12).** Receipt:
  `PASS YPCB_UNIFIED_SCAFFOLD pages=6 hole=0 frames=101 checks=133 (RC=0)`
  (was `frames=45 checks=72` before the end-to-end block). Through the **real
  JTAG transport in the real top**: host writes ONE descriptor to RKOP
  (`OP=3` EW-FP16, `CMD_ADDR=0x100E_0000`, `CMD_AMOUNT=22`, `TAG=0xD15C_0002`,
  `COMMAND=1`) → `rk_op_dispatch` routes to slot 2 → `rk_op_dispatch_sequencer`
  issues the EW page's own 4 launch registers at **absolute** addresses →
  EW engine computes `1.0 + 8.0 = 9.0` → host reads back
  **`RESULT_CODE=0x00`, `RESULT_TAG=0xD15C_0002`, `RESULT_ENGINE=0x02`,
  destination bank `0x4880` (= 9.0)**.
  **Only the EW/FDIV slot is exercised end-to-end.** conv/GEMM/pooling/ew-int
  slots are routed but not driven through the dispatcher by this bench.
  `build/unified-image/END_TO_END_DISPATCH_EVIDENCE_20261112.md`.
- **ALL SIX ENGINE FAMILIES NOW PROVEN THROUGH ONE DESCRIPTOR PATH (2026-11-13).**
  `PASS_OP_DISPATCH_GEMM checks=10 failures=0` completes the set: **conv (slot 0),
  GEMM (slot 1), EW/FP16 (slot 2), ew-int (slot 3), pooling (slot 4), FDIV (slot 5,
  sharing the EW page)** — each with numerically verified output in RTL simulation
  under **both Icarus and Verilator**. **Dispatcher suite: 30 tests, 0 failures,
  91.9 s.**
  GEMM specifics: `RESULT_CODE=0x00`, `RESULT_ENGINE=1`, `mem_reqs=2308 writes=64`,
  completion visibly reaching the dispatcher (`eng_done[1]=1 gemm_irq=1
  disp_done=1`), and numerics **16/16 within tolerance 0.1** (the proven GEMM
  runner's own tolerance for `gemm_m1_n16_k32`).
  **Two more bugs, both mine, both invisible to routing checks:**
  (1) **wrong slot binding** — the page was bound to slot **4** while GEMM routes to
  slot **1**, leaving slot 1 a constant stub; `RESULT_ENGINE = 1` still passed while
  the thing reporting for slot 1 was a zero (the **fourth dead-stub** this session,
  after ew-int slot 3 and pooling slot 4). (2) **two different irq wires** — the page's
  `.irq(gemm_irq)` and the slot binding's `pool_irq` were different nets, so the page
  completed and the dispatcher listened to an undriven leftover.
  The decisive probe was one line: `gemm_irq=0` at the timeout while the isolated
  bench showed the page *does* raise irq — that contradiction localised it at once.
  **Also a correction:** the "simulation is too slow" belief I held for two rounds was
  wrong — my host AXI write task asserted AW before W while `rk_cmac_job_control`
  fires only when `have_aw && have_w` are both latched, so the first write **hung**.
  Fixing it took the isolated run from **83 s + timeout** to **0.025 s + 11/11 PASS**.
  Lesson, twice-earned: when something looks slow, check whether it is *working*
  before optimising it.
  Gate `tests/merged/test_op_dispatch_gemm.py` (6 tests, ~5 s, both simulators, four
  structural guards). `build/unified-image/ROUND30_ALL_SIX_FAMILIES_20261113.md`.
- **FOURTH ENGINE FAMILY PROVEN THROUGH THE DISPATCHER: pooling (2026-11-13).**
  `PASS_OP_DISPATCH_POOL checks=10 failures=0`, `RESULT_ENGINE=4`,
  **`band_aw_writes=4/4`**, and the engine **actually ran**:
  **`mem_reqs=360, writes=13`**. Numerics per the fixture's own rules:
  **8/8 FP16 lanes within atol 0.0625 with worst |delta| = 0 (exact)**, and the
  `out_init` tail byte-exact. **Identical under Icarus and Verilator**, 12.5 s.
  Two real bench bugs fixed: (1) **fabricated completion** — `eng_done[4]` was
  `pool_done_q && !pool_busy`, so the dispatcher reported `RESULT_CODE=0` and
  `done=1` while the engine **never ran** (`mem_reqs=0`, output all zeros). Same
  class as the ew-int dead stub, and exactly the silent-wrongness this project
  forbids; now uses the band's real `irq = |pg_irq`. (2) **circular
  `memory_ready`** — the band was gated on its OWN busy, but the child's
  `can_submit` needs `memory_ready` and busy only rises after a start; the top
  gates on the HOST bridge and the other engines and never on the band
  (`ypcb_unified_top.sv:715-716`), and the bench now matches that.
  The address map was pinned from `tools/ppu/run_pool_corpus.py:47-49`
  (`CMD 0x0`, `IN 0x1000`, `OUT 0x2000`, patches at QWORDs 15/22) **before** writing
  the bench — staging then worked first try, unlike conv's guessed addresses.
  Gate `tests/merged/test_op_dispatch_pool.py` (2 simulator runs + 3 structural
  guards: no fabricated completion, no circular ready, addresses from the runner).
  **Four families proven through ONE descriptor path: EW/FP16, ew-int, conv,
  pooling.** `build/unified-image/ROUND24_POOLING_SOLVED_20261113.md`.
- **THIRD ENGINE FAMILY PROVEN THROUGH THE DISPATCHER: conv (2026-11-13).**
  `PASS_OP_DISPATCH_CONV checks=10 failures=0`, `RESULT_ENGINE=0`, engine clean
  (`err=0 code=00 wviol=0 fault=0 decerr=0`), and the output is **numerically
  correct**: `<961>/1024` bit-exact, **1024/1024 within `tolerance_abs=0.001`**
  (the proven conv-simple runner's own tolerance), worst `|delta| = 4.768e-07`.
  **Identical numerics under BOTH Icarus and Verilator**, gate 29 s per simulator.
  Root cause of the long hunt was **guessed buffer addresses**: the fixture
  manifest says `input 0x1000, weight 0x2000, out 0x3000`; I had used
  `0x0000/0x1000`. With the wrong values the engine **completed with
  `RESULT_CODE=0x00` and no error anywhere while computing wrong answers** —
  silent wrongness, in my testbench, not the RTL. Fixed by taking the addresses
  from `tests/conv/fixtures/<case>/manifest.json`, after which the staged command
  stream is **QWORD-identical to the proven runner's own `fixture-hex/commands.hex`**
  (52/52, 0 diffs; exactly 2 QWORDs differed before).
  Permanent gate `tests/merged/test_op_dispatch_conv.py`: 2 simulator runs + 3
  structural guards (padding QWORD delivered, addresses from the manifest,
  stream-identity vs the proven runner).
  `build/unified-image/ROUND22_CONV_SOLVED_20261112.md`.
- **SECOND ENGINE FAMILY PROVEN THROUGH THE DISPATCHER: ew-int (2026-11-12).**
  `DISPATCH_EWINT_SUMMARY checks=12 failures=0`, `PASS_OP_DISPATCH_EWINT`, in
  **both** Icarus and Verilator. One descriptor with `OP=4` routes to **engine
  slot 3 (ew-int)**; the page runs; the engine performs **8 writes** starting at
  `0x1100_3000`; and **8/8 defined output halfwords match the reference**
  (`int16_add_c8_w1`: `b88e 32fb fbff feff 0100 0300 9204 1879`, all exact).
  So the dispatcher is **not a single-engine special case** — the same descriptor
  ABI, routing module and sequencer drive a different engine page and a different
  command family. Permanent gate `tests/merged/test_op_dispatch_ewint.py`
  (4 tests, ~5 s, both simulators, with two structural guards).
  Two real bugs found building it: (1) the page slave needs the **page-relative**
  `[11:0]` slice — `[15:0]` handed it `0x4010` instead of `0x010`, so no register
  was written and the page stayed idle (bug B/E's address-convention hazard a
  third time, third module); (2) the destination read-back returned zeros until a
  **settle** was added — the aperture refuses host reads while `page_busy` is
  high and returns a hole; the engine had written the right value all along
  (proven by the write probe: first write `0x1100_3000` = `0x8eb8`, exactly the
  reference's first halfword). `build/unified-image/DISPATCHER_SECOND_ENGINE_EWINT_20261112.md`.
  **Still undriven through the dispatcher: conv, GEMM, pooling.**
- **FUNCTIONAL BITSTREAM WITH THE DISPATCHER NOW EXISTS (2026-11-12):
  `dae6ab5b…`, every gate clean. This SUPERSEDES `907494fd…` (which had bug E).**
  `build/unified-image/unified-disp6-20261112T135030Z/implementation/host-merged.bit`,
  **18,735,213 B, sha256 `dae6ab5bc108d75d6dc0f019c6fb9f9749e6e8d270efd9255e11ff3aea327ee9`**,
  **WNS +0.683 / WHS +0.044 ns, 0 of 234,378 failing, constraints met,
  317,175/317,175 routed, 0 routing errors, 0 DRC errors**, not programmed.
  Slack is **healthier than disp5** (+0.683 vs +0.042) — the fix also improved timing.
  What it does NOT prove: no job has run through this *bitstream* on silicon; the
  EW/FDIV slot is the only one exercised end-to-end in simulation.
- **BITSTREAM `907494fd…` IS SUPERSEDED — DO NOT LOAD IT. It contains bug E
  (found after it was emitted: bitstream 21:39:42, bug E fixed 21:46).** The
  dispatcher in it routes a descriptor to the right engine but the launch
  sequencer emits PAGE-RELATIVE register offsets into the top's ABSOLUTE decode,
  so the four launch registers land in the shared 64 KiB window instead of the
  engine page; the engine never starts and the dispatcher reports its completion
  watchdog (`RESULT_CODE 0x08`). Its measured gates (timing/route/DRC/area) are
  true — it is a gate-clean image — but it is **not the functional image**.
  A rebuild with the bug E fix is required before anything is loaded.
  (Originally recorded as: "the unified image now contains the op dispatcher and
  a bitstream exists — every gate clean" — that claim was premature.)
  `build/unified-image/unified-disp5-20261112T131756Z/implementation/host-merged.bit`,
  **18,735,213 B, sha256 `907494fdfe319b1ed85cc204db8cec0cd4b2cdcbee2050d93a6bc7c7a465c7dd`**,
  **WNS +0.042 / WHS +0.033 ns, 0 of 234,375 failing, constraints met,
  317,189/317,189 routed, 0 routing errors, 0 DRC errors, 239,704 LUTs (80.28 %),
  synthesis 0 errors / 0 critical warnings**, `hardware_accessed: false`.
  This is the **first bitstream in the project containing a command processor
  that takes a task descriptor** (RKOP page at `0x0002_0000`, `DEVICE_ID`
  `0x524b4f50`) and routes the job to the engine the descriptor names, with a
  **9-bit PAGE_MASK** (`111111111`).
  **Caution: WNS +0.042 ns is 42 picoseconds.** It passes every gate honestly,
  but this image has almost no timing margin; the dispatcher cost ~0.9 ns of
  slack (+0.956 → +0.042) and ~6,200 LUTs. Do not add logic without re-running
  the gates.
  **What this does NOT prove:** no job has been executed through this
  *bitstream* (the RKOP proof is RTL sim of the same composition); the bitstream
  is **NOT programmed** and the DLC10 cable is **absent**; no volatile-load
  authorization; the EW 54/54 corpus was proven against the EW page chain, **not**
  through this top's dispatcher; conv/GEMM/pooling evidence still belongs to the
  small images.
  `build/unified-image/UNIFIED_WITH_DISPATCHER_20261112.md`.
- **OP DISPATCHER — FOUR REAL INTEGRATION BUGS FOUND AND FIXED (2026-11-12).**
  Last round reported the dispatcher "integrated and verified"; this round's
  gates found **four** defects, all now fixed:
  (A) `desc_ready` is a sequencer OUTPUT also driven by a constant → Vivado
      **CRITICAL WARNING 8-6859/8-6858**, where 8-6858 means the constant wins and
      the real output is DISCARDED. **Verilator reported MULTIDRIVEN: 0** — lint
      and synthesis do not check the same properties;
  (B) dispatcher fed the ABSOLUTE address while its decode is page-relative →
      **no RKOP register could ever be written**;
  (C) arbiter grant released MID-TRANSACTION when the sequencer dropped `awvalid`
      after its handshake → response mux flipped owner, host **re-read a stale
      response** (`seq_got=001f seq_want=0020`);
  (D) dispatcher fed the **LIVE** bus instead of the **captured** request that
      every other page receives → writes could land in the wrong RKOP register.
  All four needed a **real transaction** to expose; none was visible in
  elaboration or lint.
  **Now proven through the real JTAG transport in the real top:**
  `PASS YPCB_UNIFIED_SCAFFOLD pages=6 hole=0 frames=45 checks=72`
  (was 32 frames / 53 checks — the 7 new RKOP assertions pass: descriptor
  `OP`/`CMD_ADDR`/`CMD_AMOUNT`/`TAG` round-trips, undefined OP refused with
  `RES_CODE=0x01`, conv page not started by that refusal).
  Two stale "0x0002_0000 is unmapped" assertions (scaffold bench + the top's own
  `UNIFIED_TOP_PROBES`) were updated **with reasons**, plus 4 positive probes.
  Fast gate discovered: `-DUNIFIED_TOP_PROBES` → `PASS probes=28 holes=7` in ~1 s.
  **Bitstream with the dispatcher still does not exist** — clean rebuild
  `unified-disp5-…` (all four fixes) in flight.
  `build/unified-image/DISPATCHER_INTEGRATION_BUGS_20261112.md`.
- **OP DISPATCHER — INTEGRATED into `ypcb_unified_top` (earlier status).**
  `PAGE_MASK` widened 8→**9 bits** (`BIT_DISPATCH=8`), new `T_DISPATCH` target,
  `0x0002_0000` decoded to the RKOP dispatch page, dispatcher+sequencer
  instantiated, and a **2:1 latched-grant AXI-Lite arbiter** (JTAG `b_*` vs
  sequencer `seq_*`) feeding the existing transaction sequencer as `vh_*`, so the
  decode, the page routing and every proven engine page are behaviourally
  untouched. **Elaborates clean, 0 UNOPTFLAT, 0 MULTIDRIVEN, no dangling
  dispatcher nets.** Scaffold bench hole 0 PASS (`pages=6 hole=0 frames=32
  checks=53`).
  Four real bugs fixed during integration: MULTIDRIVEN on `eng_start_ready[0]`
  (the sequencer's `desc_ready` is its own idle flag, not a start-ack);
  `decode()` still 8-bit after the 9-bit widening (would have silently dropped
  the dispatch bit); dead `s_axil_*` nets left by the rename; and the scaffold
  bench's hole-0 SLVERR assertion — **moved to `0x0002_2000` with the reason
  recorded**, because asserting SLVERR at `0x0002_0000` would now be asserting
  that the dispatcher does not exist.
  **NOT yet in a bitstream:** the full 7-hole sweep (~9 min compile + ~10 min
  sim per hole) did not finish, and the unified image was not rebuilt —
  `host-merged.bit` `530547a7…` is the PREVIOUS image and does not contain the
  dispatcher. `build/unified-image/OP_DISPATCHER_INTEGRATED_20261112.md`.
- **OP DISPATCHER — built and proven (earlier status).**
  This is the goal's central requirement: one task descriptor names the op and
  the hardware routes it. Before this, selection lived entirely in the host's
  address. `rtl/rk_op_dispatch.sv` + `rtl/rk_op_dispatch_sequencer.sv`, with
  **two permanent gates**: `tests/merged/test_op_dispatch.py` (5 tests,
  56 checks — every OP routes to its own slot, never two engines at once,
  address/amount forwarded verbatim, 8 fail-closed refusal codes) and
  `tests/merged/test_op_dispatch_integration.py` (4 tests, 11 checks —
  **ONE descriptor → the REAL EW page → the job runs → output is 9.0**).
  Both in Icarus AND Verilator.
  **Not in `ypcb_unified_top`:** integration was attempted (PAGE_MASK widened to
  9 bits, `T_DISPATCH` added, `0x0002_0000` decoded to the dispatch page, both
  modules instantiated) and it elaborated, but the sequencer's AXI master still
  needs a single-mux injection onto the five engine pages' control bus plus
  engine busy/done aggregation. My per-page mux produced multiple drivers of
  `seq_awready`, so **I reverted the top to its gate-clean state**
  (sha `8c219d07b70e`; verified 0 UNOPTFLAT) rather than ship a top that does not
  build. The unified bitstream `530547a7…` is untouched.
  Six real defects were found by the benches: level-driven `start_valid`
  restarting engines forever (every job hit the watchdog); OKAY returned on a
  refused submit; undriven sequencer AXI responses (1000 bogus writes);
  a dead-stubbed EW job-bus slot that hid the real job; a 3k-clock wait on a
  49k-clock job; and a hand-built command BO that launched but wrote nothing.
  `build/unified-image/OP_DISPATCHER_20261112.md`.
- **DUAL TRANSPORT (JTAG + PCIe) — RTL proven, but the PCIe-BEARING IMAGE DOES NOT
  MEET TIMING, so no bitstream exists.** This is an honest negative result with a
  precise diagnosis, not an open question:

  | build | link | pblock | design WNS | failing | `userclk2` (XDMA internal) |
  |---|---|---|---:|---:|---|
  | attempt 1 | Gen2 x8 | no | −1.970 | 508 | −1.144 (163) |
  | attempt 2 | Gen2 x8 | **yes** | −1.984 | 480 | **−1.755 (125)** |

  **The pblock fixed `userclk1` (−0.046 → +0.010, 1 → 0 failing) but NOT
  `userclk2`.** Crucially, **every clock this project creates passes with wide
  margin in both builds**: `sys_clk` ≈ +10.9 ns, `pcie_refclk` +9.029,
  `xdma_aclk` ≈ +0.45, `jtag_tck` ≈ +158. The 125–163 failing endpoints are all
  inside the PCIe IP's own Gen2 clock domain. The design *synthesises, places,
  routes (32,825/32,825 nets, 0 routing errors) and passes DRC with 0 errors* —
  only timing fails, and the emission gate correctly refuses.

  This is a **known property of the PCIe IP on this carrier**: the reference tree
  records `userclk2 −0.176 ns` even after its own pblock, and needed a
  constraint-driven `route_design -auto_delay` re-route pass
  (`~/openTPU/boards/ypcb-00338/vivado/userclk1_reroute.tcl`) to close it.
  A **Gen1 x8** build (2.5 GT/s, its own OOC checkpoint `e2bf8e16…`, 9,013,506 B)
  is the current honest test of whether a lower link speed closes.
  `build/pcie-image/DUAL_TRANSPORT_BUILD_ATTEMPT1_20261112.md`.
- **The pooling blocker is FIXED AND PROVEN on 2026-11-12, with a six-step chain.**
  `rtl/ppu/rk_ppu_pool_band_axi.sv` now hands each of the 19 corpus pages a
  page-relative 4 KiB offset (`page_offset(a) = (a - BAND_BASE) & 0xFFF`) on
  **both** the write and read paths, while page *selection* stays on the absolute
  address; the same `a - BAND_BASE` subtraction drives both, so they cannot
  disagree. `BASE`/`BYTES` were confirmed to bound the child's *memory* aperture
  (`rk_ppu_pool_corpus_dma` `in_aperture`), not its AXI decode, so no change to the
  proven page module was needed. The evidence, in order:

  1. **pre-fix band** under the same band-level bench: `slverr=205`,
     `device_id=00000000`, all 19 pages fail — the bug is reproduced;
  2. **post-fix band, Icarus 14.0**: **19/19 PASS, 0 mismatches**, complete
     4096-byte BO per case;
  3. **post-fix band, Verilator 5.055**: **19/19 PASS, 0 mismatches**;
  4. **corpus-top regression, Icarus**: **19/19 PASS** — no regression;
  5. **corpus-top regression, Verilator**: **19/19 PASS** — no regression;
  6. **unified top-level bench with the band probes enabled**: **`pages=6
     checks=53` PASS** — up from `pages=4`; both relocated band pages (0 and 18)
     now answer their real identities through the real mailbox path.

  Receipts `build/pool-band-fix/band-both-20261112T1620Z/` and
  `band-verilator-20261112T1620Z/` bind the fixed module (`d56b76c3…`) and the
  pre-fix module (`7a6995b7…`) as the negative control, `source_match: true`,
  `hardware_accessed: false`.
- **The bench's own band identity constant was stale, and the teammate caught it.**
  It expected `0x524b5050` ("RKPP"), which is the **retired stub's** ID living in
  a dead `page_id()` helper in `fpga/ypcb_image_b_top.sv:186-194` with **zero**
  call sites. The real pages are 19 distinct engines returning
  `0x524b5001 + page` (`rk_ppu_pool_corpus_case.sv`), which the proven corpus
  bench already asserts (`tests/tb_ypcb_ppu_corpus.sv:234-235`). Corrected to
  `band_page_id(page)`. This is recorded because the first "fix" would otherwise
  have looked like a failure.
- **Image B's old blocker is closed.** The −92.008 ns `sys_clk` failure lived
  entirely in one frozen FP16 global-average pooling leaf, where
  `fp16_mean15()` did three 64-bit `/15`, `%15` and a variable-divisor 64-bit
  divide in a single 20 ns cycle (816 logic levels, 745 CARRY4). Freeze
  exception #1 replaced it with the algebraically identical serialised form;
  the rebuild now closes with **+2.628 ns** and **0 combinational loops**. Full
  receipt: `build/merged-image/IMAGE_B_BUILD_CLOSEOUT_20261112.md`.
- **The second half of that blocker was the host, not the design.** The previous
  attempt was killed by the thermal guard because it was launched without
  `BENCH_HOLD_FOREIGN=1` on a cooling-degraded laptop. The guard scripts are not
  tracked in git and are absent here; Tctl stayed 66–79 °C through a full build.
  No guard, quota or cpuset was used, and **no design gate was relaxed**.
- **Nothing has run on the FPGA.** No board, no cold boot, no host driver. Every
  receipt records `hardware_accessed=false`.
- **New blocker found, and it is the one that matters for the objective:**
  the only board harness (`tools/host/run_jtag_dual_hardware.py`) admits **only**
  `profile == 'ypcb_jtag_dual'` / `top == 'ypcb_jtag_dual_top'` receipts from
  `build/jtag-dual-image`, keyed to a fixed six-page `PAGE_MAP`. **Neither Image
  A nor Image B qualifies** — different profiles, different tops, zero page-name
  overlap. So "bitstream emitted" and "bitstream the tooling can load" are two
  different facts. The remedy is to rebuild the six-page `ypcb_jtag_dual` image
  here — **and that build is now DONE** (see the next bullet). See
  `build/hw-prep/BOARD_RUN_ADMISSION_FINDING_20261112.md`.
- **The six-page `ypcb_jtag_dual` image — the one the harness can load — is
  now built and emitted here.** `build/jtag-dual-image/20261111T172214Z/implementation/rk_jtag_dual.bit`,
  18,735,215 B, SHA-256 `017df2ea95c3fc64190401ff190b5b00faae983c563145215f9c5834778ba752`,
  **WNS +3.952 / WHS +0.054 ns, 0 of 202,615 failing, 231,316 LUTs (77.47 %),
  331,098/331,098 nets routed, DRC error-free.** Every timing and area figure
  reproduces the committed old-host receipt **exactly**; only the bitstream hash
  differs (Vivado P&R is not host-deterministic). Receipt:
  `build/jtag-dual-image/SIX_PAGE_BUILD_CLOSEOUT_20261112.md`.
- **Runtime-decode conv is proven functional AND built.** Image A is the
  runtime-decode image (one `rk_conv_runtime_page_axi` replaces the four
  per-profile conv pages). A frozen fixture replays through the **real runtime
  page and merged-mailbox path** byte-exact: `atoms=49 out_c=4 written=392
  mismatches=0`, `err=0`, `hardware_accessed=false`
  (`build/merged-image/runtime-conv-replay-20261111T175024Z/report.json`).
  Evidence: `build/merged-image/RUNTIME_CONV_EVIDENCE_20261112.md`.
- **REAL DEFECT found in the runtime engine (conv-simple family).** The 15-case
  replay sweep is **1 attempted, 0 completed**: the first **conv-simple** case
  `conv_1x1_c1_oc6_h4w4` **hangs** with `STATUS ... active=1 valid=0 err=0` —
  it accepts the job, never retires it, and **never faults**, so the clean
  refusal path does not trigger either. Reproduced three ways including raw
  `vvp`. The one case that passes is **vendor** family (54 QWORDs) and the one
  that hangs is **conv-simple** (52 QWORDs) — the likely root cause is the
  documented "layout seam" between the two driver families, but that is a
  hypothesis, not a proof. Full write-up with a 4-step follow-up plan:
  `build/merged-image/RUNTIME_CONV_DEFECT_1x1C1_20261112.md`. **Do not claim the
  runtime engine serves the conv corpus.**
- **The hang is now FIXED in RTL.** Root cause: the page left `STREAM` on the
  `cmd_last` framing marker (index 50) instead of after the last captured word
  (index 51), under-sending the 52-word family by its trailing zero padding
  word; the decoder then starved in `STREAM` at `word_index_q=51` with
  `busy=1` forever, giving `active=1 valid=0 err=0` — no result, no fault. One
  logic line changed (`if ((stream_idx + 6'd1) == amount_q) st_q <= RUN;`).
  Verified by per-word instrumentation (52 words fire, `recv=0` each, marker on
  word 50, padding word at 51) and by a **no-regression** vendor run
  (`atoms=49 out_c=4 written=392 mismatches=0`, unchanged). Write-up:
  `build/merged-image/RUNTIME_CONV_HANG_FIX_20261112.md`. **The emitted Image A
  bitstream `42c25a0d…` predates this fix and is therefore stale as evidence for
  the runtime page**; timing/DRC gates remain valid for the netlist they ran on.
- **All three runtime-conv defects RESOLVED; `conv_1x1_c1_oc6_h4w4` PASSES.**
  Verified independently: `atoms=16 out_c=6 written=128 mismatches=0`, with the
  vendor no-regression case at `atoms=49 out_c=4 written=392 mismatches=0`
  (`build/merged-image/final-audit-20261111T201802Z/report.json`). Decoder final
  SHA `c9245c9f…4596c`. The `CNA_CVT_CON0` seam was solved by keying it on the
  **identified donor template** via the weight-BO size words
  (`d_oc_major ? nhwc-rule : spatial-rule`), scoring **7/7** where both pure
  geometry rules score 5/7 — a derived stricter gate, not an accept-set.
  **Sweep RUN and VERIFIED: 13 PASS / 2 explicit `code 2` refusals / 0 numerical
  failures** (`build/merged-image/SWEEP_FINAL_RESULT_20261112.md`). The 2
  refusals match the repository's golden model's own verdicts — both are the
  missing weight-layout/family selector for taps>1 (`conv_legacy_3x3_c4_oc4_h9w9`,
  `conv_grouped_3x3_c4_oc4_g2_h5w5`), a declared feature gap for the unified
  image, not a regression. **The Image-A bitstream predates these decoder/bench
  edits and must be rebuilt before it is cited for conv behaviour.**
  `build/merged-image/RUNTIME_CONV_CVT0_DEFECT_20261112.md`.
- **conv-fp16 coverage measured**: **8/9** READY cases replay-PASS byte-exact
  through Image A's runtime engine; the 9th has a **derived probe PASS**
  (`atoms=25 out_c=8 written=200 mismatches=0`) but no plan-format fixture, so
  the plan cannot see it. Cite "8/9 plan + 1/9 probe", **never 9/9**.
  `build/merged-image/CONV_FP16_COVERAGE_20261112.md`.
- **EW image built and emitted** (5th bitstream): `2af6a8a5…999fc3`,
  `USR_ACCESS 0xec9ecd41`, WNS +0.670 / WHS +0.053, 0/23,204 failing,
  10,829/10,829 routed, 6,157 LUTs / 256 BRAM, DRC warnings only. Source
  fingerprint `ec9ecd4105b8…4d88` is **byte-identical to the old host's EW
  package**, so only P&R bytes differ. Emission is NOT gated by the board review
  (`fpga/host/emit.tcl.in` has zero reviewer references); the review gates
  **admission**. Harness re-pinned (`build/host-jtag-preparation/EW_HARNESS_REPIN_20261112.md`)
  and now returns `PASS_CHECK_PENDING_ADMISSION` with **one** blocker:
  `Missing board reviewer`.
- **UNIFIED IMAGE SKELETON EXISTS — the final-goal deliverable now has a top.**
  `fpga/ypcb_unified_top.sv` (1277 lines, sha `7ee95ffd…07042d`): all 8 pages on
  one AXI4-Lite slave behind the USER2 mailbox. Lint `rc=0` with **zero** warnings
  originating in the file; elaborate `rc=0`; decode probes 24/24 PASS; 8-bit
  `PAGE_MASK` with 8 `$fatal` self-checks proven by 3 negative tests + 1 legal
  control. Address map resolves the A/B collision by moving the pooling band to
  `0x0004_0000`. Arbiter is **4 masters** (host>conv>gemm>pool_band) because
  EW/ew-int genuinely have no low-window memory port. Renderer 8-bit support added
  (`--profile unified check` → `VERIFIED_RENDER_ONLY`, first time ever).
  **NOT synthesised/placed/timed/emitted; no hardware.** Report +
  per-family can/cannot-execute table:
  `build/unified-image/UNIFIED_TOP_REPORT_20261112.md` §7.
- **Two unified-image blockers, both OUTSIDE the top (confirmed by me):**
  (a) **pooling is register-inaccessible** — `rk_ppu_pool_band_axi.sv:237`
  forwards the absolute address into pages decoding page-relative offsets
  (`rk_ppu_pool_corpus_axi.sv:595/609`), so band job control never matches; a
  perfect top cannot fix it (`build/unified-image/POOL_BAND_ADDRESS_DEFECT_20261112.md`).
  (b) **EW-FP16/FDIV cannot execute** — the EW endpoint's memory path is AXI4
  `m_axi_*` with no adapter to the aperture `engine_*` port and `rk_ew_axi`
  exports no `busy`. So the unified image can currently be trusted only for
  **conv, GEMM and ew-int**.
- **openXC7 must not be resurrected.** `docs/OPENXC7.md` line 3 retires it as of
  2026-10-23 (*"do not restart openXC7 compilation, packing, placement or
  routing"*). A nextpnr-xilinx rebuild was attempted this session (and actually
  built successfully at the pinned revision) before the user redirected to
  Vivado; it was stopped. Record:
  `build/openxc7/OPENXC7_RETIRED_STOP_20261112.md`. **Vivado is the only
  build/signoff path.**
- **The board harness admits it.** `tools/host/run_jtag_dual_hardware.py --check`
  now returns `PASS YPCB_JTAG_DUAL_HARDWARE ... pages=6 modes=[0..6]
  hardware_accessed=false`. The read-only preflight dropped from **three blockers
  to one**: `no DLC10 cable on USB`. The "nothing to load" blocker is gone.
- **DLC10 cable prerequisites are now reconstructed on this host** (they were
  entirely missing): the XPСU boot/overlay hexes, `a3load.hex` and a rebuilt
  `openFPGALoader` debug binary, all hash-pinned and verified, zero fabricated
  bytes. The preflight's `dlc10_prerequisites` blocker **cleared**. Remaining:
  the physical cable and a loadable image.

## Toolchain

| Tool | Old host | **This host** |
|---|---|---|
| Icarus Verilog | 13.0 (stable) `v13_0` | **14.0 (devel)** — installed root-free from YosysHQ oss-cad-suite `2026-11-11`, suite resolved beside the self-locating env helper rather than via a hardcoded path; it was **absent** here before |
| Verilator | 5.048 2026-04-26 | **5.055 devel `v5.054-205-gf536f24e7`** — **REQUIRED, not optional.** The host's 5.020 hard-fails the repo's own gate (`%Error: Unknown error code: 'PROCASSINIT'` when `tests/host/vendor.vlt` is passed positionally, as `tools/host/qualification.py:134` does); 5.055 accepts it. **Do not downgrade to 5.020.** See `build/verif/VERILATOR_VERSION_AND_PATH_POLICY_20261112.md` |
| Python | 3.14.5 | **3.12.3** |
| Vivado | 2026.1 (build 6511674) | **2026.1 (build 6511674)** — same |

**A PASS receipt is bound to the tool that produced it.** Never copy an old-host
receipt forward as evidence for a re-run: the simulator versions differ.

The oss-cad-suite env helper is now **self-locating** (it derives the suite root
from its own directory; `RK_OSS_CAD_SUITE` overrides for an unusual layout), so
no live line in it hardcodes `/home/a`. It **prepends** its `bin` (so the
suite's Verilator 5.055 and Icarus 14.0 win over the host's too-old 5.020 /
absent iverilog), then **re-prepends the system python3 directory** so the
suite's python3.11 cannot shadow python3 3.12.3. `VERILATOR_ROOT` is deliberately
not exported. Verified after `source`: `verilator`→suite 5.055,
`iverilog`→suite 14.0, `python3`→`/usr/bin` 3.12.3; also verified under `env -i`
(clean environment), from a foreign cwd, and by relocating a copy of the helper.

**Verilator 5.055 is REQUIRED on this host, not merely convenient.** Measured
A/B on the exact repo directive that gates the EW qualification leg — passing
`tests/host/vendor.vlt` positionally, exactly as
`tools/host/qualification.py:134` does:

```
5.055: accepts tests/host/vendor.vlt
5.020: %Error: tests/host/vendor.vlt:6:1: Unknown error code: 'PROCASSINIT'
```

`vendor.vlt` deliberately suppresses `PROCASSINIT` for the pinned Apache-2.0
mailbox, so 5.020 **fails that leg**. No test pins a specific Verilator version
(checked: none do), so 5.055 is safe. It is a `devel` build, so exact-5.048
reproduction is unavailable here.

**No absolute tool paths exist in `tools/`, `tests/`, `rtl/`, `fpga/` or the
`Makefile`** — every runner resolves its simulator via `shutil.which()`/`$PATH`
and the repo root via `Path(__file__).resolve().parents[2]`, so switching the
PATH order is a supported operation and each receipt self-documents the version
it used. Absolute paths you may still see in a `grep` are **`__pycache__/*.pyc`
bytecode** (gitignored/generated) or prose in docs, never live code.

**Separately, `make conv-board-lint` is pre-existing broken** with `Cannot find
file containing module: 'rk_frame_stage'`: the target's source list omits
`rtl/cmac/rk_frame_stage.sv` although `rk_conv_simple_core.sv:172` instantiates
it. Both files are from the same commit (`cdef9f9f`) and the `Makefile` never
listed it. Adding that one file makes the target lint clean under 5.055. A
**Makefile** defect, not a toolchain one.

`build/verif/host_guard/safe_run.sh` and the whole `host_guard` tree are **not
present** on this host (not tracked in git). They were a property of the old
laptop's degraded cooling. Tctl here stayed 66–79 °C through full builds; two
Vivado runs must still not overlap (memory), but simulators beside one Vivado
are fine.

Part: `xc7k480tffg1156-2`. Clock: 20 ns (50 MHz). Device: 298,600 LUTs,
597,200 registers, 955 RAMB tiles.

## Corpus coverage

Checked against the family manifests in `build/rk3588-example-captures/` and the
fixtures in `tests/`.

| Family | READY | Fixtures pinned | State |
|---|---:|---|---|
| `ew-fp16` | 54 | vectors + fixtures | elementwise leaf has real-silicon differential evidence |
| `ew-int` | 15 | vectors | INT8/16/32; 3 captures blocked |
| `pooling` | 19 (+1 source-derived) | **20 / 20** | all 20 replay in both simulators, complete 4096-byte BO |
| `fdiv-systematic` | 8 | vectors | 8 class matrices pass |
| `conv-fp16` | 9 | **9 / 9** | 9 READY captures pinned; 5 more BLOCKED; raw cores have dual-simulator PASS receipts (matrix refresh in progress) |
| `conv-gemm-vendor` | 10 | **7 frozen** | 4 GEMM + 3 conv frozen; the 3 initially-rejected cases are reconciled live (depthwise BO-size fix → 702/702 exact; conv.py within 0.12 tolerance); 3 BLOCKED with no RTL |
| `conv-simple` | 7 | **4 frozen** | 4 executable and on the six-page image; 3 live-confirmed device/host-oracle divergences (class A, outside the image; see `docs/CONV_SIMPLE_FIXTURES.md`) |

`~/rk3588/examples` contains the source scripts (`conv.py`, `conv_simple.py`,
`conv_legacy.py`, `conv_gemm.py`, `conv_tiles.py`, `gemm.py`, `pooling.py`,
`elementwise.py`, `simple_add.py`, `kernel_6_18/`, `expt/`). The capture corpus
is the executable proxy; not every script/case has a capture or a website-ready
fixture.

## Image page map

`ypcb_dual_endpoint_top` has one AXI4-Lite slave with a 32 KiB memory window
(`0x0000..0x7fff`) and six transport pages:

| Page | Address | Identity | Capture |
|---|---|---|---|
| conv FP16 profile 0 | `0x8000` | `0x524b4353` `RKCS` | 3x3 C4 OC16 |
| pooling | `0x9000` | `0x524b5050` `RKPP` | INT8 max k2s2 C16 |
| FP32 GEMM | `0xa000` | `0x524b434d` `RKCM` | all four frozen GEMM shapes (decode-driven) |
| conv FP32 profile 3 | `0xb000` | `0x524b4415` | 1x1 C4 OC16, FP32 out |
| conv k5 profile 1 | `0xc000` | `0x524b4416` | 5x5 C4 OC16 |
| conv C16 profile 2 | `0xd000` | `0x524b4417` | 3x3 C16 OC32 |

`0xe000` and above is an explicit SLVERR. Each conv page is a separate
`rk_conv_simple_axi` instantiation because geometry is an elaboration parameter.
`ypcb_jtag_dual_top` wraps the same image behind the pin-free USER2 mailbox
transport; it is the buildable form (the bare-AXI variant has no board pin
budget and stays unbuildable rather than inventing pins).

## What has been measured

### Contracts (re-run on the final adopted tree, 2026-11-10)

```
tests.test_dual_endpoint_contract                 -> Ran 61 tests  OK
tests/conv/test_*contract.py                      -> Ran 60 tests  OK
tests/ppu_pooling/test_pool_*contract.py          -> Ran 106 tests OK
tests/cmac/test_*contract*.py                     -> Ran 20 tests  OK
make generated-check                              -> demo ROMs match frozen captures
git diff --check                                  -> clean
tests/host (mailbox harness + preflight)          -> Ran 64 tests  OK (isolated run)
```

### RTL shape

- `rtl/cmac/rk_cmac_fp16_cell.sv` (`845d7843…`) — **three-leg registered
  pipeline**. Leg 1 decodes `pair_nz`/normalised mantissas, adds lane
  exponents, reduces them with a balanced 32-entry maximum tree, and computes
  the donor's weight-before-data, lowest-channel NaN priority in
  isolate-lowest-set-bit form. Leg 2 instantiates the unmodified
  `NV_NVDLA_CMAC_CORE_MAC_mul` Booth/CSA donor with its sign-compensation shift
  and per-lane 32-bit row sums. Leg 3 performs the balanced sign-extended
  32-way modulo-2^38 accumulate and the NaN result mux. The balanced max and
  adder trees are exact reassociations of the original integer arithmetic; the
  donor row decomposition is untouched.
- `rtl/cmac/rk_cmac_fp16_array.sv` (`473177ec…`) — elastic three-deep valid/tag
  pipe plus a hold-until-ready result register. `in_ready` is the head of the
  pipe; an illegal donor row tag or an X/Z operand frame sets the sticky error
  and is never emitted. The 13-port external interface is unchanged; latency
  +2 cycles, throughput unchanged.
- `rtl/cmac/rk_conv_3x3_valid_c4_front.sv` — weights and the feature window are
  single-read-port block RAMs; `frame_weight`/`frame_data` are registered buses
  assembled one halfword per cycle. The front walks only the real
  `INPUT_CHANNELS` of each kernel lane; padded BO lanes stay zero and masked.
- `rtl/cmac/rk_frame_stage.sv` — one-deep register slice on the front/CMAC
  boundary; carries address, `first`, `last`, `last_output` with the payload
  and clears on cancel. The pipelined array keeps the same tag/order contract.
- `rk_cmac_cacc_fp16_array` / `rk_cacc_fp16_array` / `rk_nvdla_cacc` — unchanged
  by the pipeline work (hashes `b66904ee…`, `b55f02cd…`, `5a970a4d…`).

### Live RK3588 NPU verification of the image corpus (2026-11-10)

A separate authorized live-NPU pass ran the exact fixtures the six-page image
executes on the real RK3588 NPU (`orangepi5`, mainline Rocket
`/dev/accel/accel0`) under an exclusive board lock — one runner at a time,
fresh output dirs, hashes verified both ways. Results (complete BO compares):

- **conv-simple 4/4 exact**: live device == frozen expected == RTL replay for
  conv p0 (`1f002aea…`, 1152 B); 5x5 C4 (512 B), 3x3 C16 OC32 (2304 B) and
  1x1 C4 FP32 (4096 B) live == expected == capture.
- **pooling 1/1 exact**: `e1519ae1…`, 4096 B, live == expected == RTL replay.
- **GEMM 4/4**: three bit-exact raw surfaces (`e42209d1…`, `d17a7aaa…`,
  `ed9c5a8d…`); `m4n32k64` 46/1024 f32 one ULP low, `max_abs_diff
  9.5367e-07` within the documented `9.54e-7` bound (`f9a9fca4…`).
- **Determinism**: two submits per family byte-identical, and identical across
  sessions to the frozen 2026-11-05 captures.
- **FDIV**: **1,452/1,452 captured lanes live-verified** — 8/8 class-grid
  cases and 9/9 prepared finite cases exact vs capture (with exactly the 20
  documented one-ULP-low `A/7` lanes vs donor-RNE), plus the 64 residual lanes
  reconstructed from the original captured probes and verified live 64/64
  (`build/rk3588-live-verify/FDIV-RESIDUAL.md`).
- **Divergences**: the three conv-simple host-oracle divergences are stable
  device behaviour (device wins); device-oracle evidence under
  `build/rk3588-live-verify/J05-device-oracles/`. No image-corpus bug was
  found, so **no RTL change and no bitstream rebuild was triggered**.

Full job list, race-control protocol and fix/rebuild policy:
[`docs/RK3588_LIVE_VERIFICATION_JOBS.md`](docs/RK3588_LIVE_VERIFICATION_JOBS.md);
consolidated evidence: `build/rk3588-live-verify/P0-SUMMARY.md` and the
per-job receipt trees (`build/rk3588-live-verify/<RUN_ID>/`).

### Pipeline equivalence proofs (frozen hashes, before the image build)

| Proof | Tool | Result |
|---|---|---|
| `cell_equiv`: pre-change combinational cell vs pipelined cell, 20,000 random/directed vectors incl. NaN/Inf/zero/denormal heads, random masks | Verilator 5.048 | result + `invalid` identical on every vector |
| `array_stream`: pre-change 1-cycle array vs pipelined array, 40 ordered frames with independent random `out_ready` backpressure on both sides | Verilator 5.048 | 160 groups emitted identically and in order, tags stable |
| X-reject: X operand frame at the seam | Icarus 13.0 (4-state) | sticky error, `out_valid` never emitted |
| Contracts after the change | unittest | 61 image + 20 CMAC tests OK |

Benches live under `build/timing-lab/`. The image build independently records
the same two source hashes with `source_match=true`.

### Simulation receipts

| Work | Latest state | Notes |
|---|---|---|
| 8 vendor conv profiles (valid, stride2, pad1, grouped t0/t1, splitoc t0/t1, depthwise) | `build/convolution-3x3-*` | Icarus now compiles after the declaration-order fix; both-simulator receipts are being re-run against the FINAL-freeze tree |
| conv-simple endpoint profiles 0..3, 8 modes each | `build/conv-axi/*` | runner now records `source_hashes_before/after`; refresh against FINAL-freeze tree in progress |
| dual endpoint modes 0..8 | `build/dual-endpoint/*` | refresh against FINAL-freeze tree in progress; older PASS trees are history |
| USER2 mailbox modes 0..6 | `build/jtag-dual/*` | refresh against FINAL-freeze tree in progress |
| pooling 20 fixtures | earlier `build/ppu-*` receipts | PASS both sims; pooling RTL untouched this cycle |
| GEMM four shapes | `--gemm-case` on dual mode 4 | cell unchanged in semantics; refresh part of the matrix |


### Frozen-tree evidence confirmed so far

- **Vendor conv profiles: 16 / 16 PASS** — all eight frozen cases, both
  simulators (Icarus 13.0 `v13_0`, Verilator 5.048 2026-04-26), every receipt
  hash-matches the FINAL-freeze manifest (before==after==frozen) and compares
  the full device output BO (768 to 15,104 bytes per case). Receipts under
  `build/convolution-3x3-*` (latest sim stamps `20261109T154709Z`..`T175040Z`).
- **FPGA-host harnesses are pinned (2026-11-10/11):** six-page `tools/host/run_jtag_dual_hardware.py` + preflight; EW image `tools/host/run_jtag_ew_hardware.py` (774 lines) with fail-closed admission/tag/identity checks, raw captured-BO replay of all 9 EW production cases (872,448 B, complete-BO compare before ACK), E1 negative, volatile-load-only receipts; operator runbook `docs/BOARD_SESSION_RUNBOOK.md` (671 lines). Offline host-tool suite now **85 tests OK**; dry-run receipts: `PASS_CHECK_PENDING_ADMISSION`, no-auth REFUSED, admission-pending REFUSED. Remaining gates: user authorization (per family), DLC10 cable + init, audited identity re-read, electrical confirmation, EW human board-review admission.
- **Host limitations (2026-11-10):** the verification host hard-crashed twice
  under heavy multi-core compilation while its battery was at ~0 % and charging
  (power-delivery brownout; fixed by a new higher-wattage charger), and later a
  thermally induced guard kill occurred when a 53-min single-core sim pushed
  Tctl to 98.2 °C with both fans at maximum (degraded cooling, not a project
  fault). No evidence or source was lost. Heavy jobs now run one-at-a-time
  under a global lock (`/tmp/rknpu-heavy.lock`), with battery gate, Tctl < 82 °C
  launch gate, optional CPU quota, a strict-matching thermal watchdog, and
  short-burst scheduling. Full evidence and prevention in
  `docs/HOST_CRASH_POSTMORTEM.md`.
- The six-page image replay matrix (dual endpoint, USER2 mailbox, conv-simple
  standalone) runs against the same frozen manifest; before the machine reboot,
  dual modes 0, 1, 2 and mailbox mode 0 were PASS. The host crashed and was
  manually rebooted at 2026-11-10 02:15 HKT, killing the in-flight mode-3 dual
  and mode-1 mailbox runs (their RUNNING dirs are aborted receipts, not
  evidence). The tree and all receipts survived (518/518 frozen hashes still
  match), and the matrix was resumed after reboot. Only FINAL-freeze-matching
  PASS receipts count.
- **Runtime-decoded conv engine (2026-11-11) — VERIFIED:** leg A primary replay **3/3 PASS** (VALID reads900/writes392, STRIDE2 reads1060/writes200, conv-simple reads1408/writes576; all complete-memory-image equality, canary 0, written-region SHA-256 == frozen capture — `4011bdea…`, `2759906b…`, `1f002aea…`; frame META/DATA/WEIGHT matched for every atom/tap; source_match true; adopted cores/fronts unchanged). Leg B negative controls **51/51 expected==actual** (17/case: code1×3, code2×9, code3×1, code4×3, code7×1), receipts under build/runtime-conv-lab. Ledgers: `LEG_A_PRIMARY_RECEIPTS.md`, `LEG_B_CONTROLS_RECEIPTS.md`. Next: OOC area estimate (D1) → S1 page integration → merged-image candidate.
- **Merged single-image S0/S1 scaffolding (2026-11-11):** `fpga/ypcb_merged_top.sv` skeleton + `fpga/merged/` build template + `docs/MERGED_INTEGRATION_NOTES.md` (18 map/template tests), renderer `tools/merged/vivado_merged_image.py` (render/verify/check, fail-closed `synth`), mailbox→AXI scaffold bench `tests/tb_ypcb_merged_top.sv` (4 hole configs PASS), and **`docs/EW_APERTURE_AUDIT.md` PASS** (54/54 ew-fp16 + 8/8 fdiv-systematic fit the sparse six-bank aperture; 1 MiB decode + sparse banks safe; alternate-bundle failure mode documented). 35 merged offline tests OK; S1 (attach runtime conv page) unblocked on D1.


Important: only receipts whose recorded source hashes equal
`build/verif/frozen_hashes.json` (`FINAL-freeze-20261109T160627Z`, 518 files)
count. The pre-change baseline had only five source-matched receipts before the
option-A RTL landed; the frozen-tree matrix supersedes them.

## Bitstream receipts

All paths in this table are under `build/`.

| Image | Pages | WNS (ns) | WHS (ns) | LUTs | BRAM | Bitstream SHA-256 |
|---|---|---:|---:|---:|---:|---|
| `ppu-image/20261108T170500Z` | pooling | +14.633 | +0.037 | 924 | 2 | `1908003f62ac4e22d2f48470fb204208311ebeced540d926f71a451ae77836a5` |
| `conv-image/20261108T171500Z` | conv p0 | +0.412 | +0.076 | 46,026 | 8 | `cddb583b961636868432a9d0e8af5ea4d015fc0d80f4046e8d6836bb4b848b08` |
| `jtag-dual-image/20261109T001500Z` | 2 | +0.076 | +0.065 | 48,833 | 8 | `f53ae24a241972113201e8c4f0d3de0ff845d6f7f5128935327e2277439b02e1` |
| `jtag-dual-image/20261109T040000Z` | 3 | +0.227 | +0.056 | 49,038 | 8 | `4e8880d9b3c9a52086ad7173630b781824ec0aa660905f5b35c68c13fe21c8bb` |
| `jtag-dual-image/20261109T043000Z` | 3 | +0.141 | +0.036 | 55,137 | 8 | `f86d4d9cda6d56582c18a49adb1566acb595c75ad2f5d6d9a957ad98c7f31416` |
| `jtag-dual-image/20261109T062000Z` | 4 | +0.044 | +0.058 | 96,749 | 8 | `c849a69c5e3ca16687c1b63a7b9bec8fcfc6c4f914087a93f059048a4c02061e` |
| `jtag-dual-image/20261109T073000Z` | 4, page-gated | +0.044 | +0.058 | 96,749 | 8 | `73dd0365055b4664c2d8d05af634d05a754cc333808fd2ed1c5d974706c94cf7` |
| `jtag-dual-image/20261109T180000Z` | **6** | **-1.549** | +0.016 | 228,817 | 19.5 | **none: timing gate refused** (superseded) |
| **`jtag-dual-image/20261109T160627Z`** | **6, page-gated** | **+3.952** | **+0.054** | **231,316** | **19.5** | **`81eef4cdcf97c3c86f34b4cce64ba3f436c4da22982950ea11e4b31fff674d39`** |

All images record `hardware_accessed=false`. None has been loaded.
`20261109T160627Z` was built in a snapshot tree while option B held the working
tree; the adopted tree was restored to the same sources and all 73 build inputs
compare byte-identical
(`build/timing-lab-share/a_only_adoption_manifest.json`,
`build/jtag-dual-image/20261109T160627Z/ADOPTION_PROVENANCE.md`).

## Six-page timing, final numbers

`build/jtag-dual-image/20261109T160627Z`, Vivado 2026.1, 2,908 s:

| Gate | Value |
|---|---|
| Status | **PASS**, `bitstream_emitted=true`, `hardware_accessed=false`, `source_match=true` |
| WNS / TNS | **+3.952 ns** / 0.000 ns |
| Failing endpoints | **0 / 202,615** |
| WHS / THS | +0.054 ns / 0 |
| WPWS | 9.232 ns, 0 failing |
| Slice LUTs | 231,316 / 298,600 (77.47%) |
| Slice registers | 71,058 (11.90%) |
| Slices | 70,434 / 74,650 (94.35%) |
| Block RAM | 19.5 tiles (2.04%), 19 RAMB36 |
| Routed nets | 331,098 / 331,098 fully routed, 0 errors |
| DRC | 0 errors; warnings only (`CHECK-3`x2, `DPIP-1`x12, `DPOP-1`x6, `DPOP-2`x6, `REQP-1839`x20, `REQP-1840`x20) |
| Bitstream | 18,735,215 bytes, SHA-256 `81eef4cdcf97c3c86f34b4cce64ba3f436c4da22982950ea11e4b31fff674d39` |

Worst setup path is no longer arithmetic:

```
Source:      image/conv_page/engine/state_q_reg[0]/C
Destination: image/gemm_page/engine/core/frontend/reader/error_code_reg[2]/CE
Delay:       15.549 ns  (logic 1.305 ns = 8.4%, route 14.244 ns = 91.6%)
Levels:      18  (LUT3/4/5/6 only, no CARRY4)
```

This is the cross-page stall/error aggregation net
(`state_q -> arithmetic_error -> arbiter/request_pending -> memory_bridge
rsp_ready -> gemm reader CE`), not a CMAC leg. Hold margin is thin (+0.054 ns,
skew-dominated on a front->frame-stage one-flop hop): re-check it after any
clock or pin-plan change. Slice occupancy is 94.35% (4,216 slices free), so a
new page should start from option B headroom.

Superseded failure (history), `build/jtag-dual-image/20261109T180000Z`: WNS
-1.549 ns, TNS -160.574, 244/115,597 failing endpoints, 228,817 LUTs, no
bitstream. Worst path then was
`conv_c16_page/.../stage/data_q_reg[21] -> arithmetic/cmac/out_groups_reg[121]`,
21.538 ns with 80% route delay — the entire failing cluster was the C16 CMAC
cell cloud that the pipeline split.

## Why the six-page build got this far

Round 1 (2026-11-09) fixed a real synthesis blocker: the front used many-port
arrays, so Vivado could not infer block RAM and refused to dissolve profile 2's
73,728-bit weight store (`Synth 8-3391`). The streaming rewrite moved both
operands into single-port RAMs; the frame then takes
`KERNELS*INPUT_CHANNELS + INPUT_CHANNELS` cycles to assemble. Round two added
`rk_frame_stage`; it moved the path source off the front's 8,704-bit bus but
timing still failed at -1.549 ns because the CMAC cell was one combinational
cloud. Round three pipelined the cell into three registered legs (balanced max
tree, untouched donor Booth/CSA, balanced modulo-2^38 accumulate) and gave the
array an elastic valid/tag pipe: WNS +3.952 ns, bitstream emitted. Round three
also fixed the vendor-core Icarus declaration-order bug and added source-hash
receipts to the conv-simple runner. The option-B shared-array prototype was
built as a contingency and parked after A closed with margin.

## Hardware status and remaining preparation

- **Target:** Inspur YPCB-00338-1P1, `xc7k480tffg1156-2`, Xilinx Platform
  Cable USB II (DLC10). Prior physical sessions (2026-10-27/30, different
  images) used cable serial `80802026a77a01`, DNA `004E544714C705C`, IDCODE
  `0x23751093`, an owned hw_server on `localhost:3125`, and wrote no flash.
- **Current availability:** no DLC10 cable attached (`lsusb` shows no `03fd:`
  device), no hw_server, lease free. `tools/host/jtag_preflight.py` reports
  this read-only state and exits 2.
- **Prepared:** volatile-JTAG-load procedure (Vivado hw_server and
  openFPGALoader routes), `tools/host/run_jtag_dual_hardware.py` (requires
  `--authorized`, an emitted-image hash, exact local target URI and lease; it
  never programs/resets/flashes; modes 1-6 with complete 4096-byte BO
  compares, mode 0 last), offline `--check` PASS for the six-page image hash
  and modes 0-6, 64 offline host tests.
- **Needs the user:** cable attached, explicit authorization for a volatile
  load, audited target identity confirmation, LED polarity, and
  `CONFIG_VOLTAGE 1.8`/`CFGBVS GND` confirmation. Flash stays unauthorized.

## Open gaps

1. **Hardware execution.** No board run yet: needs the cable and the user's
   volatile-load authorization (see above).
2. **Frozen-tree replay matrix refresh.** Dual 0-8, mailbox 0-6, four
   conv-simple profiles and eight vendor profiles are being re-run against
   `build/verif/frozen_hashes.json`; only source-matched PASS receipts count.
   Until that table is complete, the image's functional evidence rests on the
   module-level proofs + contract suites.
3. **3 vendor cases have no RTL**: two BY_K cases
   (`conv_byk_c160_h14w14_oc320_k3x3`, `conv_h40_c160_h40w40_oc320_k3x3`) and
   the multitask depthwise case. Rocket has no `core_mask`/`subcore_task`, and
   the bundle cannot patch the self-referential `PC_BASE_ADDRESS`.
4. **Device/host-oracle divergences classified by the 2026-11-10 live P0
   verification** (evidence only, device wins): the conv-gemm-vendor
   depthwise tasks and `conv_py_3x3_c32_oc128_h14w14_fullsetup` were bundle-
   size/packed-oracle defects and are reconciled (702/702 exact after the
   15,104-byte BO fix; conv.py within 0.12 tolerance). The three conv-simple
   cases are stable real device behaviour that the host oracle does not model
   (FP32-C32 structural chunk placement; two INT8 cases with 7/13 bytes at
   `expected + 1`); device surfaces are preserved in
   `build/rk3588-live-verify/J05-device-oracles/`. None is in the six-page
   image, so no RTL/bitstream change was required.
5. **Electrical/release gates.** `CONFIG_VOLTAGE 1.8` / `CFGBVS GND` is
   donor-derived (OpenTPU) plus a prior-image CFGBVS_PIN read, not a strap
   measurement; LED polarity unverified. The image carries no USR_ACCESS tag;
   hardware identity must use DNA + INIT/DONE + page map.
6. **Slice/LUT headroom.** 94.35% slices / 77.47% LUTs: fine for this image,
   but further pages need option B v2 (archived, not integrated or qualified).
7. **Electrical, DRC and timing gates are unchanged** — the six-page image
   passes the existing gates; no gate was relaxed.

## Chosen direction for the conv corpus (2026-11-10)

The user selected the **real-NPU-style runtime-decoded conv engine** over
per-profile/per-case images (task-13, `docs/CONV_RUNTIME_ENGINE.md`): decode the
convolution geometry from the per-task command stream, so one engine serves the
9 conv-fp16 cases + 4 conv-simple profiles and can eventually replace the four
per-profile conv pages in the main image. Staged: design + evidence map →
experimental prototype + old-vs-new byte-exact equivalence on frozen fixtures →
synth-only area estimate → conv-fp16-only image → main-image replacement
proposal. The adopted six-page image and FINAL-freeze evidence stay untouched
until a fully qualified replacement exists. The archived option-B two-image
idea remains only as a fallback if the runtime engine stalls.

## Not claimed

- No FPGA execution, cold boot, PCIe observation or driver run.
- No hardware qualification of this image (it has never been loaded).
- No byte-exactness claim for the frozen-tree replays until the refreshed
  source-matched receipts are in; the module-level proofs and contract suites
  are separate evidence.
- No numerical special-value policy beyond what the existing fixture contracts
  pin. `docs/PPU_Q16_AVERAGE.md` still marks Q16 rounding as candidate
  behaviour.
- No general RK3588 backend or completed soDLA fork; this is a strict FP16
  slice plus the conv/pooling/GEMM pages needed for the captured examples.

## Superseded history

The 2026-10-23 preparation-only text that used to live here (openXC7 stopped
run, DSP-prefix preparation, "do not start a Vivado build") is retired. The
continuation is the Vivado streaming-RAM + pipelined-CMAC design described
above; older artifacts remain under `build/` as history and are not evidence
for the current RTL. The four-page `20261109T073000Z` image and the failing
`20261109T180000Z` six-page build are superseded by
`20261109T160627Z`.

## 2026-11-11 session state (post teammate-restart)

Host: dedicated (another project's workstreams finished), cooling-bound
(idle ~45-50 C, ~1 core sustained is the envelope). Guard v4.3 + shared lock.

Completed since the two-image decision:
- **Runtime-decoded conv engine**: decoder 13/13 config-field PASS; leg A
  primary replay 3/3 PASS (written-region SHA == frozen capture) and leg B
  negative controls 51/51 PASS on the PRE-parameterisation construction.
  D1 area measured at **167,858 LUTs (56.2 %)** with the additive
  C16xK16 construction (frozen production files untouched, manifest 518/518).
- **Runtime-engine parameterised re-run**: blocked by two harness issues
  (core's staged wire widths vs ATOMIC_C=16 -> Icarus port-width warnings that
  the runner rejects; TB frame-bus comparator compares different lane
  packings). Both are harness/layout fixes, no RTL logic finding; fix
  instructions issued.
- **Image B scaffold**: pooling-corpus measured whole-image fit
  **110,107 LUTs / 33,044 regs / 8 RAMB36** (D2 confirmed); ew-int page-form
  integrated (RKEI page + 4-bank 16 KiB aperture, both-sim 15/15 replays and
  8 negatives), current-file evidence refreshed; EW/FP16/FDIV oracle policy
  recorded; S3/S4 replay plan PLAN_READY.
- **Image A scaffold**: top/profile/renderer with REF_NAME page-presence,
  `{DESIGNWARE_NOEXIST SYNTHESIS}` define, ABI bench PASS, replay plan
  15 fixtures/796 QWORDs PLAN_READY; `rk_conv_runtime_axi` wrapper pending
  conveng green.
- **Hardware**: dual 0-8 PASS (9/9), vendor 16/16, mailbox mode 0; 270 contract
  tests green; mailbox 1-2 blocked-by-host-hardware; uECable still absent.

In flight: pooling image staged synth (build-synth) in the cool window; impl
stage and bitstream follow if the host stays cool.

Update (01:42 HKT): **LEG A GREEN 3/3** on the parameterised construction —
valid `4011bdea...`, stride2 `2759906b...`, conv-simple `1f002aea...`, each
identical to its frozen capture with complete memory image equality and 37/39
source hashes before==after. Receipts: `iverilog-20261110T171049Z`,
`...T171818Z`, `...T172423Z`. Leg B (51 controls) queued.

Update (01:20 HKT): the parameterised runtime engine now PASSES leg A case 1
hash-bound (`iverilog-20261110171049Z`, written BO `4011bdea...` == frozen
capture, complete memory image equal, 37 source hashes before==after). The
blocker was three harness defects, now fixed: core staged-wire widths
(#10), frame-bus lane-packing normalisation (#11), and X-propagation in that
normalisation (#12). Also fixed the staged-build page-presence gate, which
counted 172,978 descendant cells instead of 19 page instances; and guard v4.4,
which kept a stale 97 C median after a kill and killed new jobs at 58 C.


- **S1 page wrapper**: contract PASS (`PASS PAGE_AXI_CONTRACT captured=54
  streamed=0`, receipt `build/runtime-conv-lab/page-contract/20261110T191732Z`).
  Three real RTL defects were found and fixed: AXI write AW/W same-cycle
  deadlock, AXI read stale-address race, and — most important — the command
  fetch reading only 2 of the 4 halfwords per 64-bit QWORD (silently truncating
  the upper 32 bits of every command word). The bench itself also had to be
  fixed: it waited for the engine to accept arbitrary pattern words, which the
  decoder correctly rejects, and it had no watchdog so failures were silent.

- **S1 ATTACH COMPLETE** (2026-11-11 05:54): the real `rk_conv_runtime_page_axi`
  is instantiated in `ypcb_merged_top`'s `conv_runtime_page` slot, with a proper
  two-master arbiter for the single 64 KiB halfword memory port. Evidence:
  page contract **PASS captured=54 streamed=0**, merged scaffold bench **PASS on
  all four SLVERR holes (frames=19 checks=31)**, merged offline suite **79/79 OK**,
  Image-A render `VERIFIED_RENDER_ONLY`, replay `full` = `WRAPPER_ATTACHED`
  (15 cases prepared), frozen manifest **518/518**. Six RTL defects found and
  fixed (AXI write deadlock, AXI stale read address, 2-of-4-halfword command
  truncation, write-only registers, 31-bit STATUS concat, arbiter deadlock).
  Close-out receipt: `build/verif/S1_ATTACH_SUMMARY.md`.

- **S1 family replay executor** (2026-11-11 09:53): `tools/merged/gen_image_a_case_bench.py`
  drives each frozen fixture through the real page and compares the complete
  runtime output region with the leg A/B oracle rule. Building it exposed and
  fixed **three more page defects**: byte-reversed command-QWORD assembly, a
  non-simultaneous `data/last/valid` handshake, and `cmd_last` asserted on the
  wrong word (stream boundary is index 50 for the 52-QWORD family, 53 for the
  54-QWORD family). Verified: `conv_3x3_valid_c4_h9_w9_oc4` replays with
  `atoms=49 out_c=4 written=392 mismatches=0` (`build/merged-image/probeL`);
  eight further vendor fixtures match in
  `build/merged-image/s1-family-20261111T003438Z`; summary
  `build/merged-image/S1_FAMILY_SUMMARY.json`. The full 15-case sweep is not
  Icarus-throughput-feasible on this host (~800 cycles/s) and is recorded as
  such rather than papered over. Merged suite stays **79/79 OK**, frozen
  **518/518**, page contract still PASS.

- **S2 ATTACH COMPLETE** (2026-11-11 10:12): the real `rk_cmac_gemm_axi` page
  replaces the GEMM stub, so Image A now carries **both** real engines
  (runtime conv page + CMAC GEMM page) behind a **three-master** shared-memory
  arbiter. One defect found and fixed: page slaves were given the full window
  address instead of a window-relative one, so the first GEMM access decoded as
  unmapped and quarantined the host bridge. Evidence: scaffold bench PASS on
  all four SLVERR holes, merged suite **79/79 OK**, render
  `VERIFIED_RENDER_ONLY`, frozen **518/518**. Receipt
  `build/verif/S2_ATTACH_SUMMARY.md`.

- **IMAGE A BUILD COMPLETE + BITSTREAM EMITTED** (2026-11-11 12:32): routed and
  fully gated. **172,923 implemented LUTs (57.9 %)**, 44,446 registers, 28 BRAM;
  **WNS +158.03 ns / WHS +0.084 ns with 0 failing endpoints**; 0 no-clock pins,
  0 unconstrained endpoints, 231,668 fully routed nets, DRC warnings only.
  `host-merged.bit` **18,735,212 B, SHA-256
  `5b03e7388ea0d0a95462dcd7d9279277c6264085d8a801f484ea928a12ac2bfb`**,
  USR_ACCESS `396e6429`, emitted from the verified routed checkpoint through
  `fpga/merged/emit_routed.tcl` (same reviewed emission gates), **NOT
  programmed**. Receipt `build/merged-image/image-a-emit-20261111T041526Z/`.

- **S3 ATTACH COMPLETE** (2026-11-11 12:50): the real **19 x 4 KiB pooling-corpus
  band** replaces the pooling stub in Image B, behind a new additive wrapper
  (`rtl/ppu/rk_ppu_pool_band_axi.sv`: page selection + 19->1 memory arbitration,
  one AXI slave / one memory master so the top's bus is unchanged). Image B
  gained the two-master shared-memory arbiter. Evidence: wrapper compiles
  **0 warnings**, `ypcb_image_b_top` elaborates rc 0, profile render
  `VERIFIED_RENDER_ONLY` (tag `1135cf02`), merged suite **79/79 OK**. Receipt
  `build/verif/S3_POOL_BAND_SUMMARY.md`. Remaining S4: `ew_page` (`rk_ew_axi`
  exists) and the EW sparse aperture (new RTL).

- **S4 ATTACH COMPLETE** (2026-11-11 13:23): the real EW control page
  (`rk_ew_axi`) and the new six-bank sparse EW aperture
  (`rtl/rk_ew_aperture.sv`, 100 KiB physical instead of a dense 1 MiB, every
  other decoded address an explicit hole) are attached. **All six Image-B pages
  are now real modules**; profile render `VERIFIED_RENDER_ONLY` (tag `55e69cfb`),
  `ypcb_image_b_top` elaborates rc 0, merged suite **79/79 OK**, and Image-B
  replay `full` now reports **`HEAVY_WINDOW_REQUIRED`** instead of the missing-page
  refusal. Receipt `build/verif/S4_EW_PAGES_SUMMARY.md`.

- **Image B build attempt → TIMING FAILS on pooling datapath** (2026-11-11 20:10,
  `build/merged-image/IMAGE_B_TIMING_FAILURE_20261111.md`): routed, **DRC clean
  (the 19 `LUTLP-1` loops were my own band-wrapper self-reference and are fixed)**,
  0 no-clock/unconstrained, but the **authoritative Design Timing Summary is
  WNS −92.008 ns / 10,682 failing endpoints** on a path with **816 logic levels
  (745 CARRY4) in ONE 20 ns cycle** — the FP16-average leaf adder trees need
  ~5–6× pipelining. This is a real RTL finding: the pooling RTL had only ever
  been synthesised and OOC-fit, never routed+timed. Image A is unaffected
  (0 violations, WNS +158 ns). Also fixed the templates' worst-slack gate: it
  read SLACK off `get_timing_paths` (generic pin slack, giving −90 ns on a clean
  design) instead of parsing the Design Timing Summary; note `timing.rpt` carries
  a **jtag_tck** table and a **sys_clk** table and they must be read per-domain
  (I mis-read this once and corrected it).

- **Image-B timing root cause isolated** (2026-11-11 23:10): the whole failure is
  in ONE frozen leaf, `rtl/ppu/rk_ppu_pool_avg_global3x5_c8_fp16_capture.sv`,
  where `fp16_mean15()` performs three 64-bit `/15 %15` operations
  combinationally in a single 20 ns cycle on top of an 8-channel 43-bit
  accumulator. Fix routes: serialise the divide (shift-and-subtract over several
  cycles) or pipeline accumulate vs. mean. Needs a **freeze exception** + a fresh
  pooling dual-sim matrix proving identical bytes, then an Image-B rebuild.
  Recorded in `build/merged-image/IMAGE_B_TIMING_FAILURE_20261111.md`.

- **Image-B rebuild attempt 4 aborted (process mistake, 2026-11-12 00:18)**: I
  launched it with `hold_foreign=0`, so the guard did not pause the ungoverned
  foreign Verilator/pytest chain in `/tmp/v3/ladder` (81 % CPU). Combined with
  my 50 %-quota Vivado that exceeded the laptop's degraded cooling, Tctl hit
  106 degC and the guard killed both at median 97.5 degC, 37 min into synthesis.
  **The foreign_hold matcher was already correct** (`*vortex/tinygpu*`,
  `*hw/unittest/*`) - I just never set `BENCH_HOLD_FOREIGN=1`. No checkpoint was
  produced; nothing else is lost, and `LUTLP` stayed **0** all through
  synthesis, confirming the combinational-loop fix holds. Record:
  *(old-host abort receipt, not present in this clone — superseded by the
  clean build on this host: `build/merged-image/IMAGE_B_BUILD_CLOSEOUT_20261112.md`).*
