# Remaining work and qualification status

Generated from `verification/qualification/manifest.json` by
`tools/qualification/audit.py --render`. Reviewed 2026-12-23.
Do not hand-edit: `make qualification-doc-check` fails on drift.

Inventory of the supported and candidate RK3588 RTL path. Status describes evidence available in this checkout: `qualified_sim` means a checked simulation target covers the listed sources, not that the FPGA or RK silicon is qualified. `candidate` means source-backed but partial. `platform` is FPGA/DDR infrastructure, `experimental` is outside the supported path, and `vendor` is third-party source kept for cross-checking. Every row states what it does not establish.

This document separates what is established from what is only a
candidate or is blocked. It is an inventory with evidence pointers, not
a new execution result.

## Summary

- Families: 25 (candidate: 9, experimental: 1, platform: 2, qualified_sim: 12, vendor: 1)
- Oracle kinds: embedded_test: 1, none: 9, python_model: 15
- Simulator modes named: iverilog: 18, verilator: 23
- Hardware status: documented: 8, not_established: 17
- RTL inventory: 320/320 files claimed
- Capture families declared: 7
- Replay corpus entries: 8
- Blocked items: 3; cross-checks: 4; flows: 6

## Lessons reviewed from the ANE reference

| Lesson | Disposition | Artifact | Note |
|---|---|---|---|
| `unified-oracle` | implemented | `model/oracle.py`, `model/pool.py`, `model/cmac.py`, `model/conv.py`, `tests/test_oracle.py` | One registry fronts the EW models, integer and captured FP16 PPU reductions, CMAC product/CACC references and captured conv fixture oracles, with every entry bound to its RTL mirror. Control-only embedded tests remain test-local and are indexed by this matrix. |
| `oracle-rtl-coverage-gate` | implemented | `tools/qualification/audit.py`, `verification/qualification/manifest.json`, `tests/qualification/test_audit.py` | The gate fails on unowned RTL, a missing oracle path, a duplicate owner, an empty unverified list or a hardware claim without evidence; mutation tests prove each failure. |
| `numerical-contracts` | implemented | `docs/NUMERICAL_CONTRACT.md`, `docs/INTERFACE.md`, `docs/FDIV.md`, `model/oracle.py`, `tests/test_oracle.py`, `verification/runs/2026-12-23-numerics-replay/index.json`, `verification/runs/2026-12-23-numerics-replay/README.md` | The contract is consolidated, indexed and machine-checked: every model oracle is linked, each operation states its captured/candidate/unsupported status, and no policy is promoted beyond its evidence. The deterministic raw-bit corpus (seed 20261222) was replayed on the audited YPCB_00338_1P1 / xc7k480tffg1156-2 card using the dedicated pin-free numerics-replay image: 3116/3116 vectors matched with zero mismatches, bound to bitstream SHA-256 15f68fe4...041c2a, source tag f44ce192 and source revision b50e7f5. Verilator protocol-gate and cocotb leaf replays also pass; the evidence is in verification/runs/2026-12-23-numerics-replay/. This establishes the built image against the recorded oracle, not RK3588 silicon. |
| `uniform-sim-harness` | implemented | `verification/cocotb/Makefile`, `verification/cocotb/harness.py`, `verification/cocotb/test_ew_fp16_alu.py`, `verification/cocotb/test_cmac_product.py`, `verification/cocotb/test_ppu_pool_int.py`, `tools/qualification/run.py`, `tests/qualification/test_run.py` | A cocotb harness now mirrors the ANE sim/Makefile pattern: one shared utility module, per-top source lists and oracle-backed test modules for the EW FP16 ALU, CMAC product and integer PPU reducer, run under Verilator and Icarus by `make cocotb-test` / `cocotb-test-icarus`. The qualification runner keeps dispatching every family through one source-bound receipt schema; system-level SV benches remain authoritative until a family is migrated. |
| `record-replay-corpus` | implemented | `verification/qualification/manifest.json`, `tools/qualification/run.py`, `tools/qualification/differential.py`, `tools/merged/run_ew_page_corpus.py`, `tools/ppu/run_pool_corpus.py` | Every replay entry point is indexed with exact argv, capture dependencies, inputs and scope; the gate checks coverage and tools/qualification/run.py dispatches entries with source-bound receipts. Replayed here: ew-page (Verilator; Icarus cannot elaborate tb_ew_page.sv), image-a-plan, image-b-plan, ew-int-page, demo-software-model and pool-corpus PASS. dispatcher-corpus is a strict full-corpus sweep and stays red until documented blocked cases are supported (45/57 entries, 45/47 runnable, 10 skipped; the two INT8 conv cases fail closed at staging, docs/INT8_BIAS_CONTRACT.md). conv-simple-dma exceeds the tool's 900 s per-run cap on this host; completed modes are byte-exact. The FPGA-versus-Verilator benchmark remains a separate blocked item (fpga-vs-verilator-bulk-benchmark). |
| `fault-injection` | already_present | `tests/tb_dma.sv`, `tests/tb_host_axi.sv`, `tests/tb_job_control.sv`, `tests/test_oracle.py` | Existing benches inject bus errors, dropped replies and reset/reload phases; the oracle test adds sticky-fault coverage at the model boundary. |
| `independent-cross-check` | already_present | `verification/qualification/manifest.json`, `docs/CMAC_NVDLA_CORE_CANDIDATE.md`, `tests/conv/fixtures` | NVDLA donor source, frozen vendor GEMM/conv fixtures and RK3588 device captures are kept as separate cross-checks; donor agreement is never treated as RK3588 evidence. |
| `open-source-fpga-flow` | already_present | `tools/run_synth.py`, `tools/run_openxc7.py`, `Makefile` | Yosys and openXC7 remain fast sanity flows beside the Vivado target; neither substitutes for target timing. |
| `metric-hygiene` | implemented | `tools/qualification/audit.py`, `docs/REMAINING_WORK.md` | Every family must state what it does not establish, and a hardware-qualified row requires named evidence. Status and simulator modes are counted in the generated report. |
| `remaining-work-doc` | implemented | `docs/REMAINING_WORK.md`, `tools/qualification/audit.py` | The document is generated from the manifest and drift-checked, so the todo list cannot silently diverge from the matrix. |

## Family matrix

| Family | Status | Oracle | Simulation | Captures | Hardware |
|---|---|---|---|---|---|
| `ew-fp16-alu` | qualified_sim | python_model (`alu`) | verilator, iverilog | fdiv-systematic | documented |
| `ew-core-dma` | qualified_sim | python_model (`RKEmulator`) | verilator, iverilog | ew-fp16 | documented |
| `ew-int` | qualified_sim | python_model (`IntEmulator`) | verilator, iverilog | ew-int | not_established |
| `ew-demo-bram` | qualified_sim | none | verilator, iverilog | none | not_established |
| `host-axil` | qualified_sim | none | verilator, iverilog | none | not_established |
| `op-dispatch` | qualified_sim | embedded_test | verilator, iverilog | none | documented |
| `cmac-front` | qualified_sim | python_model (`fp16_product_bits`) | verilator, iverilog | none | not_established |
| `cmac-int8-array` | candidate | python_model (`dot`) | verilator, iverilog | none | not_established |
| `cmac-array` | candidate | python_model (`add`) | verilator, iverilog | none | not_established |
| `cmac-output` | candidate | python_model (`final`) | verilator | none | not_established |
| `cmac-nvdla` | candidate | python_model (`add`) | verilator, iverilog | none | not_established |
| `cmac-demo` | candidate | none | verilator | none | not_established |
| `shared-cacc` | candidate | python_model (`add`) | verilator, iverilog | none | not_established |
| `conv-simple` | qualified_sim | python_model (`simple_oracle`) | verilator, iverilog | conv-simple | documented |
| `conv-3x3` | qualified_sim | python_model (`vendor_oracle`) | verilator, iverilog | conv-gemm-vendor | not_established |
| `conv-array` | candidate | none | verilator, iverilog | conv-fp16 | not_established |
| `conv-runtime` | candidate | python_model (`decode`) | verilator | none | not_established |
| `ppu-pool` | qualified_sim | python_model (`reduce_2x2_stride2`) | verilator, iverilog | pooling | not_established |
| `host-transport` | qualified_sim | none | verilator, iverilog | none | documented |
| `backend-layout` | qualified_sim | python_model (`encode`) | verilator | none | not_established |
| `tinystories` | candidate | none | verilator | none | documented |
| `ddr-platform` | platform | none | verilator, iverilog | none | documented |
| `fpga-board` | platform | none | verilator, iverilog | none | documented |
| `vendor-opentpu` | vendor | none | none | none | not_established |
| `cmac-experimental` | experimental | python_model (`verify`) | none | none | not_established |

## What is established

| Family | Established evidence |
|---|---|
| `ew-fp16-alu` | oracle: `model/half.py`; simulation: `rtl-test`, `four-state-test`; hardware evidence: `docs/INTERFACE.md`, `docs/FDIV.md` |
| `ew-core-dma` | oracle: `model/profile.py`, `model/sim.py`, `model/dma.py`; simulation: `rtl-test`, `four-state-test`, `dual-endpoint-test`, `dual-endpoint-four-state-test`, `dual-endpoint-contract-test`, `host-frame-mailbox-test`, `host-frame-owner-test`; hardware evidence: `docs/INTERFACE.md`, `docs/LLAMA_CPP_HARDWARE_CI.md` |
| `ew-int` | oracle: `model/int_alu.py`, `model/int_sim.py`, `model/int_profile.py`; simulation: `rtl-test`, `four-state-test` |
| `ew-demo-bram` | no numerical oracle (control/memory row); simulation: `rtl-test`, `four-state-test` |
| `host-axil` | no numerical oracle (control/memory row); simulation: `axil-mem-bridge-test`, `axi-mem-slave-test`, `jtag-axil-bridge-test`, `dual-endpoint-contract-test` |
| `op-dispatch` | oracle: `tests/merged/test_op_dispatch.py`; simulation: `rtl-test`, `four-state-test`, `unified-top-scaffold-test`, `unified-top-conv-test`, `unified-top-pool-test`, `unified-top-gemm-test`, `unified-top-mixed-test`, `corpus-oracle-test`, `case-ledger-test`; hardware evidence: `docs/LLAMA_CPP_HARDWARE_CI.md` |
| `cmac-front` | oracle: `model/cmac.py`, `tools/gen_fp16_product_vectors.py`, `tools/gen_cmac_vectors.py`; simulation: `cmac-test`, `cmac-four-state-test` |
| `conv-simple` | oracle: `model/conv.py`, `tools/conv/freeze_simple_fixtures.py`; simulation: `conv-simple-test`, `conv-simple-four-state-test`, `conv-simple-contract-test`, `conv-simple-dma-test`, `conv-simple-dma-four-state-test`, `conv-simple-fixture-test`, `conv-simple-fp32-test`, `conv-simple-lint`; hardware evidence: `docs/CONV_SIMPLE_FIXTURES.md`, `docs/LLAMA_CPP_HARDWARE_CI.md` |
| `conv-3x3` | oracle: `model/conv.py`, `tests/conv/test_3x3_valid_c4_contract.py`, `tools/conv/freeze_vendor_fixtures.py`; simulation: `conv-3x3-valid-c4-test`, `conv-3x3-stride2-c4-test`, `conv-3x3-pad1-zero-frame-c4-test`, `conv-3x3-c4-dma-test`, `conv-3x3-grouped-c2-test`, `conv-3x3-splitoc-c16-test`, `conv-3x3-depthwise-c3-test`, `conv-gemm-vendor-fixture-test` |
| `ppu-pool` | oracle: `model/pool.py`, `tests/ppu_pooling/test_pool_fixture_set_contract.py`; simulation: `ppu-fixture-set-contract-test`, `ppu-max-test`, `ppu-max-four-state-test`, `ppu-max-pad1-test`, `ppu-max-pad1-four-state-test`, `ppu-avg-test`, `ppu-avg-four-state-test`, `ppu-min-test`, `ppu-min-four-state-test`, `ppu-index-test`, `ppu-index-four-state-test`, `ppu-c3-tail-test`, `ppu-c3-tail-four-state-test`, `ppu-global-raw-dma-test`, `ppu-global-raw-dma-four-state-test`, `ppu-avg-global3x5-test`, `ppu-avg-global3x5-four-state-test`, `ppu-global-avg-raw-dma-test`, `ppu-global-avg-raw-dma-four-state-test`, `ppu-int-k2s2-test`, `ppu-int-k2s2-four-state-test`, `ppu-i8-dma-contract-test`, `ppu-board-test`, `ppu-board-four-state-test`, `ppu-board-lint` |
| `host-transport` | no numerical oracle (control/memory row); simulation: `host-jtag-test`, `host-jtag-four-state-test`, `host-jtag-preparation-test`, `host-frame-mailbox-test`, `host-frame-mailbox-admission-test`, `host-frame-owner-test`, `host-frame-frontend-test`, `host-transport-epoch-test`, `host-retained-mailbox-test`, `host-pcie-bridge-reset-test`, `host-pcie-components-test`; hardware evidence: `docs/LLAMA_CPP_HARDWARE_CI.md`, `docs/PC_HANDOFF.md` |
| `backend-layout` | oracle: `tools/backend/layout.py`; simulation: `backend-layout-test` |

## Not established

### `ew-fp16-alu` - FP16 EW arithmetic leaf (ADD/SUB/MUL/MAX/FDIV)

Status: **qualified_sim**; hardware: **documented**.

- Special-value results are bound to captured cases, not a complete silicon specification.
- NaN payloads and IEEE exception flags are neither preserved nor exposed.
- No hardware differential test covers generated vector sets or a changed RTL revision.

The Python oracle is independent of both the C++ integer datapath and the SystemVerilog. FDIV is the captured RK_FDIV_3G_RNE candidate, not IEEE RNE.

### `ew-core-dma` - EW raw-command core, DMA and AXI host endpoint

Status: **qualified_sim**; hardware: **documented**.

- This is a narrow supported FP16 command profile, not complete RK3588 register coverage.
- Nonzero linked PC fields are accepted only on the separate DMA top, not the raw-word core.
- The AXI endpoint is not an implemented PCIe BAR.
- Hardware results are configuration-specific and do not transfer to a changed bitstream.

Unsupported fields remain explicit errors; an invalid register write is sticky until reset even if followed by a valid value.

### `ew-int` - Integer EW page, aperture and DMA

Status: **qualified_sim**; hardware: **not_established**.

- The integer dtype and saturation set is the supported subset, not every RK3588 integer mode.
- No physical FPGA or RK3588 run is bound to this row in this audit.
- The captured page is one device case, not a full operator corpus.

Integer ALU semantics are mirrored by model/int_alu.py and exercised beside the RTL page replay.

### `ew-demo-bram` - BRAM demo, startup reset and EW demonstration tops

Status: **qualified_sim**; hardware: **not_established**.

- The BRAM demo is a fixed demonstration image, not a general host memory path.
- Cross-port collisions are undefined by this project.
- No numerical oracle applies: this row verifies control and memory behavior only.

Four-state simulation treats unknown readback as a mismatch; that is not an electrical metastability detector.

### `host-axil` - AXI-Lite bridges, error slave and memory slave

Status: **qualified_sim**; hardware: **not_established**.

- Protocol simulation does not establish electrical timing or PCIe transport.
- The error slave is a test device, not a production memory controller.

These bridges are transport infrastructure; their tests are protocol-level.

### `op-dispatch` - Operation dispatcher and sequencer

Status: **qualified_sim**; hardware: **documented**.

- The merged unified top is a scaffold for the tested lanes, not a complete RK3588 operation set.
- Corpus comparison uses the device BO, not the logical host repack; a host-repack comparison would be a defect.
- Hardware results are configuration-specific.

The dispatcher corpus gate exists because comparing a row-scattered surface against a logical repack once produced false row-placement failures.

### `cmac-front` - CMAC profile/address/reader and exact FP16 product front

Status: **qualified_sim**; hardware: **not_established**.

- The product front has no accumulation, output conversion or memory write.
- There is no established RK-compatible reduction order or exceptional-value policy.
- The address-only leaf is not connected to the raw-command execution path.

The exact finite FP16-to-FP32 product is proven for the synthetic vectors; special values remain candidate behavior.

### `cmac-int8-array` - Standalone C32xK8 INT8 dot products

Status: **candidate**; hardware: **not_established**.

- Raw command execution and FPGA operation remain unverified.

The standalone arithmetic tests are described in docs/INT8_CMAC.md.

### `cmac-array` - CMAC array, frame output, GEMM AXI and job control

Status: **candidate**; hardware: **not_established**.

- The array is a partial GEMM path, not a completed RK3588 tensor engine.
- Reduction order and exceptional-value policy are not established against silicon.
- No end-to-end application workload is bound to this row.

The NVDLA donor is used for comparable MAC/accumulation structure, not as an RK3588 specification.

### `cmac-output` - CMAC output conversion and FP32 writer

Status: **candidate**; hardware: **not_established**.

- Output rounding and saturation are candidate behavior without silicon differential tests.
- The writer is not qualified as a complete accumulator-to-memory path.

Separate from the exact-product front: this row converts accumulated values.

### `cmac-nvdla` - NVDLA-derived CMAC/CACC donor wrappers

Status: **candidate**; hardware: **not_established**.

- NVDLA semantics are a donor reference, not RK3588 behavior.
- The wrapper is not a complete NPU and has no application-level replay.

Vendor source is retained under rtl/vendor/nvdla; the wrappers are ours.

### `cmac-demo` - CMAC BRAM demonstration tops

Status: **candidate**; hardware: **not_established**.

- Demonstration ROM images are fixed and not a general workload input.
- No Makefile target binds these benches to the default test gate.

Kept for board bring-up demonstrations.

### `shared-cacc` - Shared FP16 CACC array

Status: **candidate**; hardware: **not_established**.

- Accumulator width, rounding and saturation are not established against RK3588 captures.
- No application-level GEMM result depends on this row yet.

Shared by the NVDLA-derived and native array fronts.

### `conv-simple` - Conv-simple AXI/DMA path

Status: **qualified_sim**; hardware: **documented**.

- The frozen profiles are four captured shapes, not general convolution.
- Numerical agreement is bounded by the fixture comparison mode and tolerance recorded per case.
- Hardware results are configuration-specific.

Whole-device-BO comparison is preferred over logical host repacks.

### `conv-3x3` - Captured 3x3 convolution profiles (stride/pad/group/split-OC/depthwise)

Status: **qualified_sim**; hardware: **not_established**.

- Each profile is one captured geometry; general 3x3 convolution remains unsupported.
- Vendor GEMM/conv fixtures are frozen captures, not a silicon specification.
- Padding and special-value policy remain candidate behavior.

The vendor fixture test rejects cases that cannot be oracle-recomputed rather than silently repacking them.

### `conv-array` - Conv array front, output atom and frame stage

Status: **candidate**; hardware: **not_established**.

- The first-case runtime equivalence is one captured case.
- No independent numerical oracle covers every output-atom mode.
- FP32 output conversion is not established against silicon.

The capture is diagnostic evidence; it does not qualify the whole conv runtime.

### `conv-runtime` - Conv runtime FP16/INT8 core and page AXI

Status: **candidate**; hardware: **not_established**.

- The runtime core is experimental and not on the merged supported top.
- Pack and pixel-bound contracts are host-side; they do not prove RTL numerics.
- No device capture is bound to this row.

The directory is named experimental by the project; this inventory does not promote it.

### `ppu-pool` - PPU pooling leaves, raw profiles and raw DMA

Status: **qualified_sim**; hardware: **not_established**.

- Each leaf covers a captured geometry; general pooling is not established.
- NaN, negative zero and non-finite inputs are refused by several oracles rather than modelled.
- Average-pooling reciprocal and rounding remain candidate behavior.
- The board image is not a measured FPGA result in this audit.

Seven source-backed RK3588 cases plus separate global/int leaves; the oracle is embedded in the fixture-set contract test.

### `host-transport` - JTAG/USB host mailboxes, frame ownership and PCIe reset logic

Status: **qualified_sim**; hardware: **documented**.

- The host-side transport is not an implemented PCIe BAR.
- Physical transfer latency and DMA burst benefits remain open.
- Hardware results are configuration-specific.

Mailbox ownership and epoch guards exist to prevent stale-frame reuse across submissions.

### `backend-layout` - Backend tensor layout and encoder boundary

Status: **qualified_sim**; hardware: **not_established**.

- Only the tested layouts are supported; an unknown layout must remain an error.
- The backend is pinned; another revision is not covered.

The FPGA path must not adopt CPU arithmetic or layout repair from the host runtime.

### `tinystories` - TinyStories shared BRAM and JTAG dual path

Status: **candidate**; hardware: **documented**.

- TinyStories-260K is one small model, not a general llama.cpp qualification.
- The 2026-12-23 physical pass is the FPGA TinyStories smoke only; the three-way RK3588 rknpu/rocket arms remain unrun.

Application bring-up path; numerical correctness still comes from the executor rows above.

### `ddr-platform` - DDR endpoints, MIG coordination, capacity and fault-injection framework

Status: **platform**; hardware: **documented**.

- The PCIe snapshot subtree is a published vendor snapshot, not our design.
- Injected ECC and recovery behavior is not fully qualified on physical hardware.
- Capacity simulation is not physical capacity.
- A DDR result for one bitstream does not transfer to another.

The DDR framework is large; this row intentionally treats it as platform infrastructure with bounded evidence.

### `fpga-board` - YPCB_00338_1P1 board and merged FPGA tops

Status: **platform**; hardware: **documented**.

- The target is the YPCB_00338_1P1 carrier with Kintex-7 xc7k480tffg1156-2; 'K8' is a codename, not a part number.
- The Orange Pi 5 RK3588 is a separate read-only diagnostic target and does not qualify FPGA execution.
- Board results are bound to a bitstream hash and configuration; they do not transfer to changed RTL.
- Physical timing, power and thermal results are not asserted by this matrix.

Portable receipts live under verification/runs; build/ receipts are workspace-local and excluded from a source checkout.

### `vendor-opentpu` - OpenTPU JTAG mailbox donor

Status: **vendor**; hardware: **not_established**.

- Third-party source; this matrix makes no claim about its correctness or provenance beyond the checkout.

Retained donor code, not part of the supported execution path.

### `cmac-experimental` - Experimental CMAC arithmetic variants

Status: **experimental**; hardware: **not_established**.

- These variants are experiments, not the supported path.
- No Makefile gate binds them to the default test target.

Kept for arithmetic exploration; promotion requires source evidence, contracts and tests.

## Replay corpus

| Entry | Family | Kind | Command | Captures | Scope |
|---|---|---|---|---|---|
| `ew-page` | `ew-core-dma` | rtl_simulation | `python3 tools/merged/run_ew_page_corpus.py --family ew-fp16 --sim verilator` | ew-fp16 | EW FP16 page-level replay under Verilator; not hardware. Icarus 13 cannot elaborate tb_ew_page.sv (unpacked-array task ports), so four-state coverage is not claimed for this entry. |
| `image-a-plan` | `ew-core-dma` | offline_plan | `python3 tools/merged/run_image_a_replay.py --mode fixtures` | conv-simple, conv-gemm-vendor | Complete-BO staging plan for the Image-A conv window; does not execute RTL. |
| `image-b-plan` | `ew-core-dma` | offline_plan | `python3 tools/merged/run_image_b_replay.py --mode fixtures` | pooling, ew-fp16, fdiv-systematic, ew-int | Complete-BO staging plan for the Image-B pooling/EW window; does not execute RTL. |
| `ew-int-page` | `ew-int` | rtl_simulation | `python3 tools/merged/run_ew_int_page_replay.py --simulator both` | ew-int | EW integer page-level replay in both simulators; not hardware. |
| `demo-software-model` | `ew-demo-bram` | software_model | `python3 tools/replay_demo.py` | none | Fixed demo ROM workload through the Python EW/DMA emulators only. |
| `dispatcher-corpus` | `op-dispatch` | rtl_simulation | `python3 tools/merged/run_dispatcher_corpus.py --all` | conv-simple, conv-gemm-vendor, pooling, ew-int | Dispatcher sweep for conv-simple, GEMM, pooling and ew-int; Verilator only. This is a strict full-corpus sweep: the runner exits nonzero while any manifest case is documented-blocked, and its report separates runnable passes from skips. The two INT8 conv cases fail closed at staging (no bias bank; docs/INT8_BIAS_CONTRACT.md). |
| `conv-simple-dma` | `conv-simple` | rtl_simulation | `python3 tools/conv/run_conv_simple_dma.py --simulator both` | conv-simple | Conv-simple descriptor endpoint replay in both simulators; not hardware. |
| `pool-corpus` | `ppu-pool` | rtl_simulation | `python3 tools/ppu/run_pool_corpus.py --simulator both` | pooling | Frozen pooling corpus through the AXI4-Lite page in both simulators; not hardware. |

## Blocked

### `fpga-vs-verilator-bulk-benchmark`

- Requires: YPCB card plus a built bitstream and host transport
- Reason: The FPGA is a verification accelerator only if an identical workload is measured end to end against Verilator, including host transfer and checking overhead.
- Plan: Record one workload archive, replay it under Verilator and on the FPGA, report simulation cycles, wall time, transfer time and checking time separately, and claim no speedup without the measurement.

### `expanded-ch1-hardware-parity`

- Requires: RK3588 Orange Pi 5 devices/runners for the rknpu and rocket arms plus hosted runner provisioning; the FPGA arm is closed by the 2026-12-23 physical run.
- Reason: The FPGA arm passed TinyStories and 86/86 GGML MUL_MAT on the expanded 2 GiB CH1 image on 2026-12-23 (verification/runs/2026-12-23-ch1-expanded-parity/), but the documented three-way hardware CI also requires fresh RK3588 rknpu and rocket arms bound to the same candidate pins; those were not run on this FPGA-only setup.
- Plan: Run the RK3588 rknpu and rocket hardware CI arms at the same freerknpu and llama.cpp revisions and shared inputs, compare per-case coverage, and join them with the preserved FPGA receipts through ci/llama/three_way.py.

### `pcie-bringup`

- Requires: YPCB card with PCIe host setup and a driver-side contract
- Reason: The AXI endpoint is not an implemented PCIe BAR; PCIe transport remains a plan.
- Plan: Define the BAR/address map, bind it to the host driver contract, and validate with real DMA on the card before claiming PCIe.

## Cross-checks

| Check | Status | Evidence |
|---|---|---|
| `nvdla-vendor-source` | vendor_source | `rtl/vendor/nvdla`, `docs/CMAC_NVDLA_CORE_CANDIDATE.md` |
| `conv-gemm-vendor-fixtures` | captured_fixture | `tests/conv/fixtures`, `docs/CONV_GEMM_VENDOR_FIXTURES.md` |
| `rk3588-device-captures` | captured_fixture | `tests/backend_ew_captures.json`, `tests/backend_cmac_captures.json` |
| `fdiv-capture-vectors` | captured_fixture | `tests/fdiv_capture_vectors.json`, `docs/FDIV.md` |

## Tool flows

| Flow | Status | Targets | Note |
|---|---|---|---|
| `cocotb-harness` | available | `cocotb-test`, `cocotb-test-icarus` | Uniform Python-driven harness for leaf numerics; Verilator by default, SIM=icarus supported. Needs cocotb on PATH (verification/cocotb/README.md). |
| `verilator-sim` | available | `rtl-test` | Primary fast simulator; -Wall warnings are fatal in the runner. |
| `iverilog-four-state` | available | `four-state-test` | Four-state replay complement, not a replacement for Verilator. |
| `yosys-synthesis` | available | `synth-check`, `host-synth-check` | Fast sanity synthesis only; not the Vivado target flow. |
| `openxc7` | available | `openxc7-check` | Open-source mapping check. This audit did not run it. |
| `vivado-target` | not_run | `fpga` | Authoritative timing/bitstream flow; requires licensed Vivado and was not run here. |
