# Three-way llama.cpp hardware CI: rknpu, rocket, rknpu-fpga

**Goal:** extend the existing `allbilly/freerknpu` hardware workflow to
report **three physical tests of one FreeRKNPU revision and one llama.cpp
revision**. The FPGA is a third execution target for the same GGML
`FreeRKNPU` backend. No new upstream GGML backend or `ggml-org` runner
registration is required for this goal.

| Hardware test | Target | Selector | Current evidence |
|---|---|---|---|
| `rk3588 (rknpu)` | Orange Pi 5, vendor kernel | `FREERKNPU_DRIVER=rknpu` | [Passed](https://github.com/allbilly/freerknpu/actions/runs/49779174358) |
| `rk3588 (rocket)` | Orange Pi 5, mainline kernel | `FREERKNPU_DRIVER=rocket` | Same historical run |
| `rknpu-fpga` | YPCB_00338_1P1 / `xc7k480tffg1156-2` | proposed `FREERKNPU_DRIVER=rknpu-fpga` | Board replay only; **no GGML pass yet** |

The [board regression plan](HARDWARE_CI_PLAN.md) supplies FPGA infrastructure
and diagnostics. Its 47 replay cases are not llama.cpp tests.

## Decision and starting point

Reviewed 2026-12-17: `rknpu-fpga` at `261d177` and the **allbilly fork**
of llama.cpp at [`8da63fac`](https://github.com/allbilly/llama.cpp/tree/8da63fac06afe28ae86ea7500cf192c054f4eaca).
The FPGA selector and third job are proposed, not working options.

Verified the [hardware workflow](https://github.com/allbilly/freerknpu/blob/be91d45487c7941a61db634d2558efe6870cdfcf/.github/workflows/hardware.yml),
[caller](https://github.com/allbilly/freerknpu/blob/be91d45487c7941a61db634d2558efe6870cdfcf/.github/workflows/build.yml)
and [integration script](https://github.com/allbilly/freerknpu/blob/be91d45487c7941a61db634d2558efe6870cdfcf/scripts/ci_llamacpp.sh)
at `be91d45`. The caller passes `llama_commit` from the build job.
`candidate → approve → rk3588 [rknpu, rocket] → result` is the existing flow.
The two successful jobs in run `49779174358` tested `a803275` with llama.cpp
`aaf2175cf`, not the newer reviewed sources.

Keep the adapter in `allbilly/llama.cpp`, add explicit opt-in target selection
and CI orchestration in `allbilly/freerknpu`, and own the FPGA transport,
image and evidence in `rknpu-fpga`. The adapter's contract is
`MUL_MAT` with F16 weights, F32 activations and F32 output under the `rknpu`
or `rocket` driver. Supporting that contract on FPGA requires proving types,
tiling and layout handling. Keep the FPGA out of automatic driver discovery.

There are two acceptance levels:

1. **Three-target pilot:** a shared, nonempty subset of unmodified GGML
   `MUL_MAT` tests runs on all three targets with the same inputs. Report
   this separately as subset coverage. Keep both original silicon jobs intact.
2. **Parity:** run the existing integration suite (at least 86 passing
   `MUL_MAT` cases at `be91d45`) and paired CPU/device F16 model smoke on
   all three. Require per-case coverage, not just totals. Only this level
   earns an unqualified three-target pass.

## Audit result (2026-12-17): the two writers are not interchangeable

This is the first blocking fact, established without a board:

- FreeRKNPU `emit_task` at `be91d45`, for the smallest captured GEMM shape
  `M=1 N=16 K=32`, emits **108 body QWORDs + 4 tail QWORDs**.
- The accepted `a64e2a27` image's GEMM page
  (`rtl/cmac/rk_cmac_nvdla_dma.sv`) fetches exactly **45 body + 4 tail**
  QWORDs, requires `START_AMOUNT == 45`, and its decoder
  (`rtl/rk_cmac_profile.sv`) checks 45 exact keys and fixed values.
- A host-only dump of the FreeRKNPU writer is preserved at
  `ci/llama/fixtures/freerknpu-be91d45-m1_n16_k32.hex`. The contract checker
  rejects it with `body-qwords`, `unknown-key`, `duplicate-key`,
  `fixed-value` and shape violations. FreeRKNPU also pads N to 16 while the
  image's smallest accepted block is 32 channels.
- The image's compact writer **is** fully parameterised. A reference encoder
  derived from the production captures reproduces all **11 of 11** known
  streams byte-for-byte: seven pinned-backend captures
  (`tests/backend_cmac_captures.json`, commit `078eee94`) and four physically
  executed GEMM fixtures. `ci/llama/compact_writer.py` is that encoder;
  `make llama-ci-test` enforces the equality.

Consequence: do not rebuild the image or weaken the page. Add a
target-specific compact writer (and N=32 padding, row-major input, output
stride extraction) inside the FreeRKNPU FPGA path, validated against these
11 streams. The silicon paths stay untouched. This replaces the earlier
"M1 N16 K32 if compatible" assumption, which is now false.

The CI evidence machinery is implemented and host-tested: stream contract,
compact writer, receipt collector and three-target verifier
(`make llama-ci-test`, 33 tests). The remaining work is the C provider,
board service and the physical run.

## 0. Freeze the shared test contract first

- [ ] Export the passing case IDs and parameters from both silicon logs.
  Audit the FreeRKNPU final writer's actual raw commands, offsets, task
  links, BO sizes and output format for a small case. Compare with the
  unified GEMM profiles `M2 N2 K1`, `M1 N16 K32`, `M2 N16 K32`, `M4 N32 K64`.
  Start with `M1 N16 K32` if compatible; if absent in GGML, add a shared
  case to the fork for all three. Freeze deterministic operands and a CPU
  oracle; archive input hashes to prove equality between architectures.
  **Audit done:** the writer is not compatible; the compact reference
  writer is exact for 11/11 streams. Case-ID export is blocked on the
  historical run artifacts (GitHub returned 401 without credentials).
- [ ] Pin the existing CI F16 GGUF by URL, license and SHA-256. On CPU,
  capture the actual prefill and single-token decode graphs using
  `test-export-graph-ops` and a scheduler trace. Record op, input/output
  types, `ne`, `nb`, aliasing, counts and bytes. Intersect these with
  reviewed device profiles. Publish matching node counts for each phase.
  Do not assume an F16 model uses F16 activations.
- [ ] If coverage is zero, keep the microtest as bring-up only. Select a
  real hot node from the trace, preferably a repeated decode `MUL_MAT`.
  Specify GGML `[K,N] × [K,M] → [N,M]`, actual strides, precision,
  accumulation, memory capacity and device-side format handling before RTL
  work. Compare against the [CMAC contract](CMAC_ENCODER_CONTRACT.md).
  The four replayed GEMMs do not prove this ABI. If a new image is needed,
  follow [candidate qualification](HARDWARE_CI_PLAN.md#5-qualify-new-rtl-independently-of-baseline-health).

## 1. Prove a compatible raw GEMM submission

- [x] Trace `freerknpu_matmul` and prepared weights from the existing
  GGML adapter through the runtime. Identify every CPU cast, pack, transpose,
  pad and output conversion. Fork the path before any incompatible host
  transformations. Require hardware handling for needed transformations;
  if missing, qualify new RTL before admitting that shape. Preserve the
  silicon paths and existing numerical tolerances. **Result:** the
  FreeRKNPU writer is rejected; implement the compact writer inside the
  FPGA path. Its reference is byte-exact against 11 production streams.
- [ ] Feed the compact writer's words and mapped BOs into simulation
  first. Validate every field, alignment, descriptor, bank bounds and
  completion/ACK. Reject unsupported fields and shapes explicitly. A passing
  standalone EW ADD or a prerecorded RK3588 GEMM cannot satisfy this gate.
  The existing four GEMM fixtures remain the hardware reference; a new
  GGML-shaped fixture must be generated from real operands, not replayed.
- [ ] Expose a versioned runtime package with a narrow C ABI. The adapter
  invokes encoding; the transport accepts only validated final words, BO
  bytes and submission metadata. A supervised local service owns the lease,
  checks board/image and limits access to approved windows. No direct
  tensor-op RPC to hardware, shell input, CPU arithmetic or layout repair.
- [ ] Test nonuniform operands, changed activations with reused weights,
  changed weights, complete output BO, input immutability, canaries and rearm.
  Compare each target independently to CPU under the shared GGML criterion;
  publish pairwise deltas without assuming bit-identical accumulators.

## 2. Extend FreeRKNPU without duplicating the GGML adapter

- [ ] Add a default-off FPGA transport build option in `freerknpu`, driver
  parsing, open/close, BO lifecycle, submission and completion. Extend
  `test-matmul` and `scripts/ci_llamacpp.sh` (currently accepts only
  `rknpu|rocket`). Expose runtime capabilities to `ggml-freerknpu` so
  `supports_op` never advertises unsupported FPGA shapes. Keep the exact
  runtime package version check synchronized in both repositories.
  **Done:** `freerknpu_limits` is a weak optional symbol; the adapter
  enforces M/N/K, K_padded >= N_padded, row width, byte limits and CBUF
  banks. Silicon builds are unchanged. Compiled against the installed
  provider package.
- [ ] Build with the option off and on; exercise registration, missing
  runtime, absent board, wrong image, busy lease, unsupported nodes, timeout
  and interrupted cleanup offline with a test transport. Keep mock results
  distinct from physical runs. Proposed physical build after implementation:

  ```sh
  # One invocation per assigned runner, after the FPGA extension.
  bash scripts/ci_llamacpp.sh --driver "$TARGET" --paired --model "$MODEL"
  # Common GGML operation exercised inside the script:
  FREERKNPU_DRIVER="$TARGET" build/bin/test-backend-ops test -b FreeRKNPU -o MUL_MAT
  ```

- [ ] Fail unless the expected backend is selected, the exact case ran
  and passed, and a fresh run ID links the GGML node to the encoded stream
  hash, actual input hashes, hardware submit tag, corresponding successful
  completion, output hash and independent comparison. Reject skips, zero
  tests, CPU substitution, stale reports and cleanup failures even on exit
  zero. Mutate each evidence field in offline tests. `support` CSV and
  `Backend ...: OK` alone cannot pass.

## 3. Demonstrate inference and publish the evidence

- [ ] Implement the profile selected in step 0. Add focused operator cases
  and unsupported neighbors. Run the full applicable `test-backend-ops`
  suite and report tested, unsupported and failed counts separately.
- [ ] Run the pinned GGUF with fixed prompt, batch, context, seed and
  thread count. Compare prefill and decode logits with CPU under a reviewed
  numerical budget fixed before testing. Trace scheduler placement and
  successful FPGA completions per phase. Require the expected nodes to run
  on FPGA; report CPU-only nodes separately. Disconnecting the service must
  fail the hardware job. A previous standalone TinyStories run cannot count.
- [ ] Publish `llama-bench` CPU vs mixed results (prompt/decode tokens/s,
  transfer and execution time, offload fraction). Label JTAG as correctness
  transport. Use these measurements to decide whether PCIe or larger
  device-resident buffers are necessary for the full model smoke budget.
  Update `docs/backend/FreeRKNPU.md` with three separate rows, supported
  shapes, image digest and the common CI run link.

## 4. Extend `allbilly/freerknpu/.github/workflows/hardware.yml`

| Lane | Trigger | Required evidence |
|---|---|---|
| `candidate` / `approve` | Existing reviewed proposal | Bind `TEST_SHA`, `LLAMA_COMMIT`, FPGA runtime SHA, image digest, model and case manifest |
| `rk3588` | Existing two-driver matrix | Retain both full correctness, performance, model and sanitizer jobs |
| `rknpu-fpga` | Separate protected approval, manual pilot | Same GGML inputs; verified FPGA completions, custody and clean release |
| `result` | Always summarize all requested targets | Three named results, coverage differences, links and aggregate |
| Board regression | Separately authorized in `rknpu-fpga` | Known-image smoke/corpus and independent candidate qualification |

- [ ] Keep `rk3588.strategy.matrix.driver: [rknpu, rocket]`. Add a sibling
  job on `[self-hosted, Linux, ypcb-00338-1p1, jtag]`, not a third RK3588
  label. Use the same candidate SHAs. Do not inherit ARM `taskset -c 4-7`,
  DRM probes or silicon performance thresholds. Establish a separate FPGA
  baseline. Use deterministic target-specific artifact names.
- [ ] Add an explicit three-way dispatch option. The current `result` job
  excludes manual dispatch; add an always-run manual summary and preserve
  the existing push status during pilot. Require three distinct verified
  receipts with identical candidate pins and shared input hashes. A skipped,
  cancelled, unavailable or failed target cannot give a three-way PASS.
  At parity add the sibling job to `result.needs` and update the approval
  text and commit status to name all three. Never infer a physical pass
  from the build-only job or a driver-unavailable exit 77.
- [ ] Apply the [single-owner runner rules](HARDWARE_CI_PLAN.md#3-provision-a-protected-single-owner-board-runner).
  Pin actions, runtime, encoder, toolchain and bitstream receipt. Use one
  constant board concurrency group, no cancellation, and the shared host
  lease across repositories. Only reviewed code and approved replay of an
  audited, separately loaded image. Never program, reset or flash from CI.
  Do not run untrusted PR or arbitrary branch code on the board host.
- [ ] Publish sanitized summaries with llama.cpp SHA, runtime SHA, image
  and source digests, model hash, executed cases, placements, timings and
  cleanup. Restrict raw logs and identifiers. Demonstrate three fresh
  operator passes and two model runs across separate sessions, plus lock
  refusal and interruption recovery. Measure timeouts before scheduling.
- [ ] Provision the restricted runner in `allbilly/freerknpu`. Obtain
  recurring approval separately before enabling push-triggered FPGA runs.
  Record the first three-way run URL and tested SHAs here.

## State at commit `7aea72e` (2026-12-17)

Implemented and host-tested (`make llama-ci-test`, 33 tests, no board):

- the exact RTL-derived stream contract, with the rejected FreeRKNPU
  fixture preserved;
- the compact reference writer, byte-exact against 11 production streams;
- the receipt collector and the three-target verifier, including stale-run,
  skip, extra-case, missing-target, cleanup and pin-mismatch mutations;
- the `llama-ci-test` target and the evidence README.

Not implemented yet:

- the full-DDR board path and the real-NPU shape contract. The compact
  `MailboxBoard` path is now hardware-validated (2026-12-17): five cases
  passed through the real provider and service on the loaded `a64e2a27`
  image, all seven page identities checked, 5 submissions at amount 45,
  `hardware_accessed=true`, clean exit and released lease. Log:
  `build/fpga-ci/hardware-20261217T031352Z-retry`. This is compact-profile
  coverage only, not the 86-case suite;
- a GGML-shaped operand fixture and simulation;
- the third Actions job and the protected runner;
- the full-DDR image load and qualification needed to remove
  `freerknpu_limits` and accept the real-NPU M/N/K contract.

Blocked on user-only input:

- historical `rknpu`/`rocket` artifacts: GitHub returned 401 without
  credentials, so the exact case IDs cannot be exported yet;
- a runner token/group, the `hardware` / `fpga-hardware` environments and
  required reviewers;
- explicit authorization for the first supervised FPGA qualification run,
  including the separately audited SRAM load.

The provider now exists at `tools/backend/fpga/`: compact writer, N=32
weight padding, row-major input, output-stride extraction and a Unix-socket
transport carrying only validated final words plus BO bytes. The next
engineering step is the supervised service that maps those BOs into the
accepted image's 64 KiB window, reuses the existing lease/image/bridge
gates, and executes op=2. It must pass an audited offline staging check
before any authorized board run.
