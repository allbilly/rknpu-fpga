# Three-way llama.cpp hardware CI: rknpu, rocket, rknpu-fpga

**Goal:** extend the existing `allbilly/freerknpu` hardware workflow to
report **three physical tests of one FreeRKNPU revision and one llama.cpp
revision**. The FPGA is a third execution target for the same GGML
`FreeRKNPU` backend. No new upstream GGML backend or `ggml-org` runner
registration is required for this goal.

## GitHub-hosted RTL readiness (2026-12-27)

**Offline checks are available. Real llama.cpp inference through Verilator
is not wired up.** This review used `rknpu-fpga` `40cf6e2b` and FreeRKNPU
`3a3c805139ef2dcbb415a22410717e10f798e74d` locally on ARM64. No GitHub-hosted
job ran. The hardware results below cover a different execution path.

With both repositories checked out at those revisions, run from `rknpu-fpga`:

```sh
FREERKNPU_SRC=/path/to/freerknpu make llama-ci-test
python3 tools/ppu/run_pool_corpus.py --simulator verilator
```

The first command passed 46 tests locally with the headers present. Reject
missing-header skips in CI. Provider tests exercise a Python fake board or
loopback service. The second passed 19 pooling replays on Verilator 5.006 and
5.048. Neither command executes a llama.cpp graph. FreeRKNPU's hosted
`build.yml` runs `scripts/ci_llamacpp.sh --build-only`. That script accepts
`rknpu` and `rocket` only at the reviewed revision.

Choose the coverage goal before adding a runner:

* **GGML adapter and RTL:** connect the [provider](../tools/backend/fpga/README.md)
  to a persistent Verilator CMAC endpoint through the
  [service](../tools/host/fpga_service.py). Preserve the final 45+4 QWORD
  stream, BO bytes, descriptor, completion, readback and ACK. The existing
  [EW link](../tools/backend/rtl_link.py) cannot execute these GEMMs.
  This path substitutes the provider for FreeRKNPU's native runtime.
* **Native FreeRKNPU runtime:** support its actual stream and layouts in
  RTL. A local `emit_task` probe at `3a3c805` for M=1, N=32, K=32, vendor
  mode, FP32 output and BO addresses `0x1000/0x2000/0x3000` produced 108+4
  QWORDs. `ci/llama/stream_contract.py` rejected the body length, unknown
  and duplicate keys, fixed values and shape. Re-encoding through the
  compact provider would leave the native writer untested.

Start with one `test-backend-ops` `MUL_MAT` case and verify a nonzero RTL
submission count. Then run [stories.cpp](../tools/backend/fpga/stories.cpp)
with pinned llama.cpp, adapter, RTL and TinyStories F16 model hashes.
Compare CPU and RTL greedy tokens and logits for prefill and one decode
step. Check projection placement, reject CPU fallback for those projections,
and require every submitted task to complete and ACK. Measure build time,
simulation time and peak memory on the hosted runner before setting a job
budget. Publish simulation receipts separately from `three_way.py`.

| Hardware test | Target | Selector | Current evidence |
|---|---|---|---|
| `rk3588 (rknpu)` | Orange Pi 5, vendor kernel | `FREERKNPU_DRIVER=rknpu` | [Passed](https://github.com/allbilly/freerknpu/actions/runs/49779174358) |
| `rk3588 (rocket)` | Orange Pi 5, mainline kernel | `FREERKNPU_DRIVER=rocket` | Same historical run |
| `rknpu-fpga` | YPCB_00338_1P1 / `xc7k480tffg1156-2` | `FREERKNPU_DRIVER=rknpu-fpga` | DDR `test-matmul` **13/13 PASS**; [expanded CH1 physical run](../verification/runs/2026-12-23-ch1-expanded-parity/README.md): TinyStories + **86/86 GGML PASS** |

The [board regression plan](HARDWARE_CI_PLAN.md) supplies FPGA infrastructure
and diagnostics. Its 47 replay cases are not llama.cpp tests.

## Physical hardware evidence

Review baseline: `rknpu-fpga` `451590b` plus the JTAG, cache and FP16
changes here, `freerknpu` `a7b8844`, `allbilly/llama.cpp` `b0300b99f`.
The [focused rerun](../build/fpga-ci/ggml-focus-v1/run.json) passed all
13 provider cases and GGML `m=100,n=9,k=16`, with a verified bridge QUIT
and clean exit. Vivado 2026.1, build 6511674, on the loaded full512 image.

| Image or source | Evidence | Status |
|---|---|---|
| Full512 CH1 DDR (`ypcb_ddr_dual_top`, bitstream `d627b715…`, tag `5e99f881`) | [2026-12-23 physical bundle](../verification/runs/2026-12-23-ch1-expanded-parity/README.md): TinyStories prefill/decode (126 ACKs), 13/13 provider and 86/86 GGML `MUL_MAT` cases (3,576 ACKs across the provider and GGML run). | Physical suite passed. Three-way receipt qualification remains open. |
| Single-task unified image (`a64e2a27`, bitstream `0aaa72a1…`) | [Provider run](../build/fpga-ci/hardware-20261217T031352Z-retry/client.log): five submissions, seven page identities, clean exit | Compact-profile replay only. Its 64 KiB window cannot stage a padded `N=32,K=4096` weight tile (256 KiB). |
| [DDR framework RTL](../rtl/ddr/framework/sources.json) | Explicit RKCD/RKAD candidate with its own unqualified top | Not used. The physically qualified full512 image already provides the required 45-word CMAC path. |

### Implemented path

Details and the exact ABI are in [FPGA DDR provider](FPGA_DDR_PROVIDER.md).

1. **Output ABI resolved without an RTL rebuild.** The qualified full512
   image selects `rk_cmac_array_dma`/`rk_cmac_profile` with native FP16
   output. The provider reads the documented atom layout and widens each
   halfword exactly. This is a fixed device-layout read, not result
   arithmetic: the GEMM itself remains entirely in the FPGA.
2. **Provider tiling.** `ai=align32(K)`; N tiles are at most
   `min(ai, floor(180224/ai))` and 32-aligned; M tiles respect the 320 KiB
   input, 12-bank and live-aperture bounds. K is never split, so there is no
   cross-task accumulation. Prepared weights keep the full native packing
   in host memory and upload one tile at a time.
3. **DDR service.** Full 2 GiB CH1 window at address zero, first-fit
   reclaiming allocator, `RKCD`/`RKAD` identity checks, readback-before-ACK,
   and successive provider clients under one lease and bridge.
4. **Gate removed.** `freerknpu_limits` is deleted from the provider and
   the `ggml-freerknpu` adapter. `RKFPGA_MIN_CASES` is deleted; the FPGA
   path uses the shared 86-case floor. The adapter's base predicate
   (`M≤512`, `K≤4096`, contiguous F16 weights/F32 activations) is now the
   only shape gate.
5. **Writer corrected from the RTL for large logical shapes.**
   `rk_cmac_profile` clamps `stride` to 52 for `ai>416` and the atom notch
   to 103 for `ao>416`; the C provider and `compact_writer.py` now emit
   those values. The 11 production streams remain byte-exact.

### JTAG, TinyStories and parity

**2026-12-17 physical results:** bridge-local USER2 polling reduced median
4 KiB round-trip time by 29%. The [paired llama.cpp run](../build/fpga-ci/stories-hw-v1/run.json)
matched CPU greedy IDs 432 and 383. Each phase placed all 36 expected
projections on FreeRKNPU and completed 63 DDR tiles; prefill and decode
logit NMSE were 3.70e-7 and 5.30e-7. Both phases used the same 63 weight
addresses. See [settings and methodology](FPGA_DDR_PROVIDER.md#transport-and-model-checks-2026-12-17).
That run predates the explicit bridge QUIT receipt; a zero service exit
alone does not certify orderly shutdown.

The [stopped suite](../build/fpga-ci/ddr-hardware-20261217T045354Z/run.json)
recorded `suite_rc=-15`, `service_exit=1`, `mul_mat_ok=0` and 20 logged
numerical errors. The old FP16 widener returned an unsigned integer,
corrupting negative and fractional results. The corrected provider returns
`float`; the signed fractional identity case guards against recurrence. A tile ACK
confirms readback, not a passing GGML comparison.

**2026-12-23 expanded CH1 physical results:** the reviewed image was loaded
volatilely once (DNA `004E544714C705C`, IDCODE `23751093`, tag `5e99f881`,
flash untouched) and the expanded 2 GiB CH1 service was exercised in
direct-USB mode through one clean bridge lifecycle per service:

- TinyStories-260K F16 matched CPU greedy tokens 432 and 383 in prefill and
  decode (logit NMSE 3.70e-7 and 5.30e-7; 36 projections and 63 tiles per
  phase; 126/126 submissions ACKed at status 1812).
- Provider `test-matmul` passed 13/13 cases and `test-backend-ops
  -b FreeRKNPU -o MUL_MAT` passed **86/86** (`Backend FreeRKNPU: OK`,
  `suite_rc=0`). All 3,576 submissions completed at status 1812 with
  `tasks=1` and `ack=true`; direct USB recorded 2,169,401 transfers,
  `failed=false`, `closed=true`, with bridge QUIT ACK and clean exit.
- Evidence, source hashes (`3dd769f`), load receipt, service receipts and
  post-run preflight: [verification/runs/2026-12-23-ch1-expanded-parity](../verification/runs/2026-12-23-ch1-expanded-parity/README.md).

1. **Measure JTAG at the mailbox.** The [baseline](../build/fpga-ci/transport-bench-20261217T055812Z/result.json)
   needed 2.30 s to write and 2.20 s to read 4 KiB, with exact readback.
   [Socket batching](../build/fpga-ci/batch-bench-20261217T060108Z/result.json)
   took 0.545 vs 0.568 s for 100 scans. Different runs had different
   scan times; do not divide timings across runs to infer poll counts.
   Save per-command request/poll counts, sequence, Tcl scan time and
   wall time together. Separate status checks from payload beats.
2. **Reduce round trips and bytes.** Benchmark bridge-local polling against
   the current path on the same image, alternating repeated aligned 4 KiB
   transfers and unaligned writes with neighbor canaries. Keep a change only
   if median end-to-end time improves with exact bytes, matching completion
   sequences and unchanged deadlines. Test stale replies, errors, timeout
   and disconnect offline; never retry an ambiguous write. Recheck all 13
   provider cases including full readback before ACK and clean release.
   Measure weight uploads across M tiles. For repeated decode, test bounded
   prepared-weight residency with eviction, changed weights, free and
   reconnect; reserve space for live input, output and command BOs.
3. **Run TinyStories first.** Convert `stories260K.gguf` (F32) to F16
   offline, record both hashes and converter revision, and verify eligible
   matrix types. Use the same F16 file for CPU and FreeRKNPU. Pin the
   settings and logit budget in step 3 before running; capture placement,
   submissions, logits and greedy token IDs for prefill and at least one
   decode step. Require successful FPGA work in both phases.
4. **Schedule parity separately.** TinyStories is an inference smoke test;
   it cannot satisfy the shared 86-case floor.

Regression follow-up: [make test](../build/fpga-ci/plan-review-20261217T033956Z.log)
failed at `unified-top-scaffold-test` with eight `vvp` timeouts. Reproduce
that target separately and investigate before reporting a green regression.

### Remaining gates

- Collect fresh receipts for all three physical targets at identical pins
  and compare per-case results with `ci/llama/three_way.py`. The December
  physical bundle lacks the full candidate FreeRKNPU and llama.cpp commit
  fields required by that gate.
- Runner provisioning: token/group, `hardware` / `fpga-hardware`
  environments and required reviewers.
- Retention: preserve the expanded CH1 build outputs and the indexed bundle as
  listed in [Retention for the CH1 boundary run](FPGA_DDR_PROVIDER.md#retention-for-the-ch1-boundary-run).

## Original workflow baseline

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

The [C provider](../tools/backend/fpga/provider.c) uses that writer for two
service profiles: the compact single-task image (FP32 row-major output) and
the qualified full512 DDR image (native FP16 atom output, widened exactly by
the provider). It pads N to 32-channel blocks, tiles M/N without splitting K,
packs row-major input and reads each tile back before ACK. The 11-stream
equality check applies to the reference encoder. The host suite
(`make llama-ci-test`, 42 tests at review) also covers provider tiling,
allocator reuse, the supervised service, receipt collector and three-target
verifier. These checks do not establish RTL or GGML parity.

## 0. Freeze the shared test contract first

- [ ] Export passing case IDs and parameters from both silicon logs.
  Historical artifacts returned HTTP 401; retrieve with authorized access
  or collect fresh paired logs at the candidate pins. Freeze deterministic
  operands and a CPU oracle; archive input hashes across architectures.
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
  FreeRKNPU writer is rejected; the FPGA path has its own encoder.
- [ ] Feed the compact writer's words and mapped BOs into simulation
  first. Validate every field, alignment, descriptor, bank bounds and
  completion/ACK. Reject unsupported fields and shapes explicitly. A passing
  standalone EW ADD or a prerecorded RK3588 GEMM cannot satisfy this gate.
  The existing four GEMM fixtures remain the hardware reference; a new
  GGML-shaped fixture must be generated from real operands, not replayed.
- [x] Expose a versioned runtime package (`freerknpu 0.2.1`) with a narrow C ABI. The adapter
  invokes encoding; the transport accepts only validated final words, BO
  bytes and submission metadata. A supervised local service owns the lease,
  checks board/image and limits access to approved windows. No direct
  tensor-op RPC to hardware, shell input, CPU arithmetic or layout repair.
- [ ] Test nonuniform operands, changed activations with reused weights,
  changed weights, complete output BO, input immutability, canaries and rearm.
  Compare each target independently to CPU under the shared GGML criterion;
  publish pairwise deltas without assuming bit-identical accumulators.

## 2. Extend FreeRKNPU without duplicating the GGML adapter

- [ ] Add explicit `scripts/ci_llamacpp.sh --driver rknpu-fpga` selection
  via `FREERKNPU_FPGA_PREFIX` and the provider's `test-matmul`. The adapter
  uses the shared predicate. The DDR provider must tile admitted shapes or
  fail explicitly; the compact image is replay-only.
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

Runner provisioning requires a runner token/group, the `hardware` and
`fpga-hardware` environments, and required reviewers. These are dependencies
for hosted dispatch; offline ABI, tiling and service work can proceed now.
