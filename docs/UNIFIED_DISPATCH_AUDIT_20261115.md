# Unified dispatch-path audit

Status: **source audit complete (bounded by the replay receipt below)**. This is a source/test audit of the
unified simulation image; it is not a synthesis, bitstream, FPGA or RK3588
qualification.

## Source identity and scope

The audit started from WIP commit
`8076c7aa849ebf4448cd8567c7fa3a0edc1b7a83`. During this audit,
`rtl/rk_op_dispatch.sv` was changed to reject descriptors missing `CMD_ADDR`;
the recorded passing mixed-top replay predates that one-line source change and
is not fresh evidence for the exact current dispatcher source. A fresh
current-source replay now binds the current dispatcher source (see the test
boundary section below).

Current SHA-256:

| Source | SHA-256 |
|---|---|
| `fpga/ypcb_unified_top.sv` | `2becf01851f97573ce5ba0deaf6b7a59e643ea91779a97a66e9f7b55334a6b7d` |
| `rtl/rk_op_dispatch.sv` | `ffa6bee959bcb66c1f50a7647fa743bd7bc67dec7f3a3c56be7d5f0a88198803` |
| `rtl/rk_op_dispatch_sequencer.sv` | `998d3c621c3283fa2ab58dc92f2724a07f2ad09aa7118af7e79b8067ee58d387` |
| `fpga/unified/unified_sources.json` | `e1921bdbf879b16400f52fda5a968740b4719fb60ae3cf12fbb7e8c8b5994560` |
| `tools/merged/vivado_merged_image.py` | `58e8f6d5bacafb39fa787180b7cb1238abb482aa669052daade33e5379bbb8c7` |

The unified synthesis profile reads the ordered `sources` list in
`fpga/unified/unified_sources.json` and elaborates `ypcb_unified_top`.
`run_unified_top_mixed.py` loads that same profile and adds only the mailbox
primitive stubs and its testbench, so its bench runs the actual top. In
contrast, `run_dispatcher_corpus.py` also compiles that RTL source list, but
each family bench is a separate composition of `rk_op_dispatch`,
`rk_op_dispatch_sequencer` and one family page; those runs are not whole-top
integration tests. The `build_inputs` in the renderer are source-hashed
integrity inputs, not Verilog compilation inputs.

## Descriptor-to-page matrix

Every descriptor carries the raw `CMD_ADDR`, `CMD_AMOUNT` and `TAG`, plus the
optional RKOP `PAGE_INDEX` register at `0x34` (OP_POOL only, 0..18). The
dispatcher forwards address/amount unchanged to the selected slot; the
sequencer writes ACK, address, amount, tag and launch to the selected engine
page. Page-specific decoders remain responsible for stricter alignment,
length, command grammar and BO bounds.

| OP / slot | Page and base | Raw command/data memory | Completion, error and task count |
|---|---|---|---|
| `0` CONV / 0 | Runtime conv control page `0x0001_0000` | Command BO and operands in shared BRAM `0x0000_0000..0x0000_FFFF`. The accepted raw families are 52-QWORD conv-simple and 54-QWORD vendor streams; 70 is only the fetch-capacity ceiling, not an admitted INT8 format. Address must be 8-byte aligned and fit the page's low-address limit. | `page_done`, `page_error`, `page_error_code`; count comes from the held result QWORD. The page's COMMAND=2 is an idle-valued write, not a sticky result ACK; the final COMMAND=1 pulse releases DONE/ERR for the next launch. |
| `1` POOL / 4 | Pool band at `0x0004_0000`, 19 × 4 KiB | Command BO and operands in shared BRAM (the proven runners use command `0`, input `0x1000`, output `0x2000`; amounts are 26 or 28 QWORDs). The RKOP `PAGE_INDEX` register (`0x34`) selects 0..18; `CMD_ADDR` remains the raw command-BO address and is **not** a page selector. The sequencer base is `0x0004_0000 + page*4096`. | The band snapshots the dispatcher's latched `job_page_index` at start, then forwards that child's IRQ/error/code/task count. Host AW/AR selection is independent. Out-of-range pages are refused with code `0x09`; a nonzero page on a non-pool OP is refused with `0x0a`. |
| `2` GEMM / 1 | GEMM page `0x0001_1000` | Shared BRAM. `START_AMOUNT=45` is the body count, not the 50-QWORD/400-byte BO extent. The DMA fetches body plus four tail QWORDs (0–48); QWORD 49 is zero padding. It checks the stricter 16-byte command alignment and bound. | Completion uses held page IRQ; real latched error/code and held result-task count are wired to the dispatcher. |
| `3` EW-FP16 / 2 | EW page `0x0002_3000`; sparse EW aperture `0x1000_0000..0x100F_FFFF` | Raw command BO and operands use the sparse aperture (stager banks include A `0x1000_1000`, B `0x1002_0000`, output `0x1004_0000`, command `0x100E_0000`). Initial amount includes the terminal framing; linked-task semantics are decoded by `rk_ew_dma`. | EW page busy is forwarded directly to slot 2 even though the aggregate `page_busy[PG_EW]` is deliberately tied low. Held page IRQ, error/code and completed-task count are used. |
| `4` EW-INT / 3 | EW-INT page `0x0002_4000`; sparse aperture `0x1100_0000..0x110F_FFFF` | Stager banks include A `0x1100_1000`, B `0x1100_2000`, output `0x1100_3000`, command `0x1100_4000`. Page admits only its captured 18/31/44-QWORD forms and bounds the command BO. | Real page busy/done/error/code and success-only task count are wired. |
| `5` FDIV / 5 | Same EW page and aperture as OP 3 | Same raw EW DMA framing/bounds; the unchanged EW command stream selects FDIV through its encoded operation/configuration. | Same page IRQ/error/code/task count as OP 3; real EW busy is also forwarded to slot 5. |

The base of the sequencer launch writes is selected by the slot-to-page table.
For pool slot 4 the base is `POOL_BAND_BASE + job_page_index*4096`; the same
latched index drives the band's result selector. `docs/POOL_PAGE_SELECTOR.md`
records the register/range contract and the 19-page mapping. GEMM's amount/BO
distinction is deliberate and source checked by
`docs/GEMM_FP32_AXI_PAGE.md` and the runner.

## Page map and bus wiring

The top and spec agree on nine allocated PAGE_MASK bits:

| Bit | Decoded window | Target / instance |
|---:|---|---|
| 0 | `0x0000_0000..0x0000_FFFF` | shared `rk_bram` |
| 1 | `0x0001_0000..0x0001_0FFF` | conv |
| 2 | `0x0001_1000..0x0001_1FFF` | GEMM |
| 3 | `0x0004_0000..0x0005_2FFF` | 19-page pool band |
| 4 | `0x0002_3000..0x0002_3FFF` | EW |
| 5 | sparse banks in `0x1000_0000..0x100F_FFFF` | EW aperture |
| 6 | `0x0002_4000..0x0002_4FFF` | EW-INT |
| 7 | sparse banks in `0x1100_0000..0x110F_FFFF` | EW-INT aperture |
| 8 | `0x0002_0000..0x0002_0FFF` | RKOP dispatcher |

All nine pages are required in the unified profile and the RTL has no reserved
bits today. The control windows and apertures are disjoint. The deliberate
low-window holes include `0x0001_2000`, `0x0002_1000..0x0002_2FFF`,
`0x0003_0000`, and `0x0005_3000..0x0FFF_FFFF`; sparse aperture holes are
separately rejected. Unmapped and disabled windows route to the explicit AXI
error slave, not a neighboring page. The actual-top decode probe tests the renderer's
nine-bit mask, including RKOP at bit 8, rather than relying on RTL defaults.

For shared BRAM, host, conv, GEMM and pool share one serialized request port;
the owner is captured on request acceptance and response-ready/data/error are
returned to that owner. Arbitration is fixed priority host > conv > GEMM > pool.
EW and EW-INT use their separate apertures, not this low-window arbiter.

## Launch, result, error and rearm findings

* Dispatch slots are CONV 0, GEMM 1, EW 2, EW-INT 3, POOL 4 and FDIV 5.
  The dispatcher is single-job-at-a-time, starts one slot, and checks the
  selected slot's real busy/error/done/task-count lanes. Engine error is tested
  before done, so simultaneous error/done is not reported as clean success.
* The sequencer emits COMMAND=2, raw address, raw amount, tag and COMMAND=1.
  It allows only the documented COMMAND=2 refusal (no old result to clear);
  refusals on steps 1–4 and write timeout are sequencer errors. Successful
  sticky-result pages are ACKed before the next descriptor.
* Conv has its own pulse-style result release. GEMM, EW, EW-INT and the pool
  child use sticky job-control result slots. Their page-specific status is
  wired into dispatcher result lanes. The dispatcher reports code 7 plus the
  page's engine code when a selected engine error is visible; result-task counts
  are sourced from page-held values, not constants.
* Sequencer launch errors were initially consumed only by the board fault/LED
  aggregate, leaving RKOP to report watchdog code 8. The top now snapshots the
  selected slot, gates stale page IRQ/error status until the sequencer reports
  successful launch, and routes its one-cycle failure event through that slot's
  error lane. RKOP therefore reports operation error `0x07`, the exact sequencer
  step/timeout code in `ENG_CODE`, the submitted tag and zero completed tasks.
  This also prevents a prior page result from completing a new descriptor while
  its ACK/address/amount/tag/launch writes are still in flight.
* The actual-top bench now tests this path with the real EW page: a nonzero
  unsupported amount causes a page error; after that sticky error result, a
  second descriptor causes the sequencer's ACK refusal followed by a real
  START_ADDRESS refusal (`0x11`). The bench requires RKOP code `0x07`, engine
  code `0x11`, the second tag, slot 2 and zero tasks. The targeted top simulation
  passed in the recorded focused batch (both actual-top scaffold tests passed,
  including the sequencer-refusal marker; recorded at plan.md Task C — the batch
  log `sh_1db9195be001Gy6cl7fdpJoLZb.out` is no longer on disk, so the committed
  plan record is the evidence of reference). The fresh current-source
  same-instance replay also passed the restart-card acceptance checklist at
  `build/unified-image/mixed-qwen-20261114T212208Z/report.json` (report SHA-256
  `e9f0da5446b0b9ec8621f1c1a82b62ff14a5550b661fba37ba5d5a7e9fa3f56d`; exit 0,
  `PASS_BOUNDED_SIX_FAMILY_MIXED_TOP`, no missing pass markers,
  `conv`/`pooling_page0`/`gemm`/`gemm_repeat` passed, all 95 recorded source
  hashes equal to the current files, 17,231.575 s, Icarus/vvp 14.0-devel
  (`s20260301-964-g3c970ad81-dirty`), Python 3.12.3, source revision
  `0039c88b93ec37c2bfc4778e33c2989b234b8bbd`). This finding is closed.
* A concrete descriptor validation defect was fixed: submit checked
  `have_op_q` and `have_amount_q` but not `have_addr_q`. Since address zero is
  valid for command BOs, an omitted address could be mistaken for an explicit
  zero. Submit now refuses an absent address with incomplete-descriptor code
  `0x01`; the dispatcher test omits only CMD_ADDR and asserts no slot starts.

## Test boundary and evidence

The earlier same-instance top replay is
`build/unified-image/unified-top-mixed-pool-selector-final-20261114/report.json`.
It passed six operation families across seven jobs (EW ADD, FDIV, EW-INT, CONV,
fixed pool page 0, GEMM, repeated GEMM), with full output BO reads for conv,
pool, and GEMM. It used Icarus Verilog 14.0 devel, Python 3.12.3 and source
revision `054a3a3b4043556515773ed8afe6e747c0f8522b`, with no hardware or Vivado.
The earlier receipt's recorded hashes no longer bind the current source for
`fpga/ypcb_unified_top.sv` (`2f9cff04…` recorded vs `2becf018…` on disk) or
`rtl/rk_op_dispatch.sv` (`15aee4b6…` vs `ffa6bee9…`); the sequencer
(`998d3c62…`), source manifest (`e1921bdb…`) and renderer (`58e8f6d5…`) still
match it. The short regression gates were run first (the focused suites and
`make generated-check` listed below passed), and the fresh current-source
actual-top replay then completed at
`build/unified-image/mixed-qwen-20261114T212208Z/report.json` (report SHA-256
`e9f0da5446b0b9ec8621f1c1a82b62ff14a5550b661fba37ba5d5a7e9fa3f56d`): exit 0,
`PASS_BOUNDED_SIX_FAMILY_MIXED_TOP`, no missing pass markers,
`conv`/`pooling_page0`/`gemm`/`gemm_repeat` comparisons all passed, and every
one of the 95 recorded source hashes equals the current file on disk;
17,231.575 s, Icarus/vvp 14.0-devel (`s20260301-964-g3c970ad81-dirty`),
Python 3.12.3, source revision `0039c88b93ec37c2bfc4778e33c2989b234b8bbd`,
`seeds: null`, `hardware_accessed: false`. Current-source integration is
established by that receipt, within the same bounded scope as the earlier one:
bounded EW/FDIV/EW-int checks, `pool_selector_claim=none`, and no synthesis,
bitstream, FPGA or RK3588 qualification.

For the current change:

* `PATH=/home/a/tools/oss-cad-suite/bin:$PATH python3 -m unittest tests.merged.test_op_dispatch -v` passed 5/5, including Icarus and Verilator behavioral routing/error tests and clean dispatcher lint. The bench now runs 64 assertions, including missing-address rejection.
* `PATH=/home/a/tools/oss-cad-suite/bin:$PATH python3 -m unittest tests.merged.test_unified_dispatch_lanes tests.merged.test_result_tasks_count tests.merged.test_unified_page_mask_width tests.merged.test_unified_top_decode_probes tests.merged.test_op_dispatch_pool -v` passed 32/32 in 77.706 s. This includes renderer-mask decode on the real top source and pool-path replay in Icarus and Verilator; the pool replay is its dedicated family composition, not the full unified top.
* `PATH=/home/a/tools/oss-cad-suite/bin:$PATH make generated-check` passed all generated-source checks.
* `PATH=/home/a/tools/oss-cad-suite/bin:$PATH python3 tools/merged/vivado_merged_image.py check --profile unified --out build/unified-image/task-c-profile-check-20261115-r1` returned `VERIFIED_RENDER_ONLY`, `page_mask=111111111`, `bitstream_emitted=false`, `vivado_executed=false`, `hardware_accessed=false`; rendered Tcl SHA-256 `728429a04653340267a768827d0bf4787681be17ae943c7de9114b898939d62d`, manifest SHA-256 `bb90932686318143ad38bf62dae81d23cd6b8202733f5b6e6aaff71ed62be38c`.
* Icarus version: `14.0 (devel) (s20260301-964-g3c970ad81-dirty)`; Verilator: `5.020 2024-01-01 rev (Debian 5.020-1)`; Python: `3.12.3`.

No synthesis, bitstream emission, FPGA access, RK3588 access or hardware action
was performed. The launch-error reporting gap above is closed: the focused
actual-top scaffold tests and the fresh current-source mixed replay
(`build/unified-image/mixed-qwen-20261114T212208Z/report.json`, SHA-256
`e9f0da5446b0b9ec8621f1c1a82b62ff14a5550b661fba37ba5d5a7e9fa3f56d`) cover it.
