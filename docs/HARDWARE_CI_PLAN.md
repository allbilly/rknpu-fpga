# Hardware CI plan: unified YPCB FPGA

This is the board infrastructure subplan for
[three-way FreeRKNPU hardware CI](LLAMA_CPP_HARDWARE_CI.md).
Start there for the shared GGML workload and three-target workflow.

Assessment: 2026-12-17, `rknpu-fpga` at `261d177`, local `llama.cpp` at
`8da63fac0`. **Ready to pilot supervised replay of a known image. Not ready
for unattended hardware CI or a required PR check.** This plan grants no
hardware access. The first useful milestone is a reproducible GitHub Actions
result for a reviewed image already in SRAM.

## Which CI are we joining?

`~/llama.cpp/ci/README.md` and `.github/workflows/ci-self-hosted-cuda.yml`
show the useful pattern: a locally runnable test entry point, device-specific
runner labels, explicit triggers and published results. The closer precedent,
`~/llama.cpp/docs/backend/FreeRKNPU.md`, links to [FreeRKNPU hardware CI
49779174358](https://github.com/allbilly/freerknpu/actions/runs/49779174358):
it pairs runtime `a803275` with adapter `aaf2175cf` on Orange Pi 5 under
`rknpu` and `rocket`. That is RK3588 silicon. Neither driver tests this FPGA.
The later three-way review verified the workflow at `be91d45`.

Own board regression in **rknpu-fpga** and the GGML integration workflow
in **allbilly/freerknpu**. Reuse the idea of pinning both
sides: test-runner commit plus FPGA image provenance. Do not reuse GPU
PR execution or cancel-in-progress on a shared cable.

## Evidence and limits

| Existing evidence (workspace-local, 2026-12-16 UTC) | What it establishes |
|---|---|
| `build/merged-image/synth-20261216T053300Z/inputs.json` | Unified `ypcb_unified_top`, mask `111111111`, WNS +0.684 ns, WHS +0.022 ns, 50 ps hold uncertainty, no routing/DRC errors. About six hours from render to finish. |
| `build/board-prep/20261216T115957Z-sixop-a64e2a27/report.json` | 114 s after staging; 41/41 checks, 4/4 comparisons. Includes EW FP16, FDIV rearm, EW integer, conv, pool, GEMM/repeat and RKOP refusal. |
| `build/board-prep/20261216T114947Z-corpus-a64e2a27/report.json` | 504 s after staging; 101/101 checks, 47/47 comparisons: 4 GEMM, 15 EW integer, 9 conv, 19 pool. Two INT8 conv are **inside** the nine. Seven declared skips. |
| Offline assessment at `261d177` | Both `--check` modes returned `PASS_CHECK`, `hardware_accessed=false`. A tracked-files-only staging tree failed with `no build/merged-image receipts found`; adding just `inputs.json` and `implementation/host-merged.bit` under the build directory made both pass, including 47 staged corpus entries. This was a local file isolation test, not a remote runner trial. |

**Important distinction:** a fresh hash comparison found 97/98 receipt paths
unchanged. `tools/merged/vivado_merged_image.py` changed after build
(`7c629d9`, finalize handling). `source_match=true` describes the build at
finalization; `--check` does not prove the checkout produced that image.
Keep the baseline valid for its original inputs. Do not mark `261d177` or a
later RTL commit hardware-qualified by running this image.

The available GitHub composite action `.github/actions/setup-native/action.yml`
installs simulation tools. There is no tracked Actions workflow here for
board jobs. The reviewed local branch was 106 commits ahead of `origin/main`;
verify the intended reviewed revision is actually fetchable before dispatch.

## Implementation sequence

### 1. Make the input package reproducible without JTAG

- [ ] Add `ci/hardware/unified-baseline.json` with versioned suite and corpus
  expectations, approved target, receipt digest, image digest and complete
  source manifest digest. Start with these values:

  ```text
  profile  host-jtag-unified
  part     xc7k480tffg1156-2 on YPCB_00338_1P1
  receipt  90f8473413c1f37bea04194000cdab9cd7ebada1eaff0a9dd627e70117851ca6
  bit      0aaa72a17b64c25e421e4b0f3574667fc621037ea5cf7e971a690e8fbb6a8562
  sources  a64e2a27714d3b7f5e4538f6589c0803739876a7f05074d5935b3ea69f122fdc
  USR_ACCESS a64e2a27
  ```

- [ ] Publish the original receipt and bitstream in a restricted, immutable
  artifact store. Retain timing, routing, DRC, source list, tool versions,
  audited volatile-load receipt and original reports alongside them. Never
  use a mutable `latest` or an untrusted PR cache. Recover and verify the
  original source revision against the manifest before claiming a Git SHA.
- [ ] Add `ci/hardware/run.py` as the local and CI entry point. Accept only
  reviewed profiles and enumerated modes. Restore into an isolated checkout
  at `build/merged-image/<id>/{inputs.json,implementation/host-merged.bit}`.
  Rehash both before invoking `tools/host/run_unified_hardware.py`; require
  unique receipt, expected top, part, profile, masks and manifest. Derive
  the tag from the approved record; reject `none` and the stale CLI default.
  Use distinct fresh output paths per run, attempt and mode.
- [ ] Run this existing offline interface in a fresh clone, including the
  tracked captures under `build/rk3588-example-captures/`. Avoid blanket
  exclusions of `build/`. After restoring the package:

  ```sh
  image=0aaa72a17b64c25e421e4b0f3574667fc621037ea5cf7e971a690e8fbb6a8562
  out=$(mktemp -d)
  python3 tools/host/run_unified_hardware.py --check --image "$image" \
    --source-tag a64e2a27 --out "$out/suite"
  python3 tools/host/run_unified_hardware.py --check --corpus --image "$image" \
    --source-tag a64e2a27 --out "$out/corpus"
  ```

**Exit:** a second host can stage both modes using only the reviewed checkout
and package. Missing or modified bytes, a wrong tag, duplicate receipts and
unknown cases fail before cable access. Offline status cannot satisfy a
physical check.

### 2. Define the result gate before connecting a runner

- [ ] Add `ci/hardware/verify.py` and host tests. Freeze exact case IDs,
  required checks, comparison names, oracle hashes, numerical policies and
  the seven skip IDs/reasons from the reviewed receipts. Track the five
  blocked conv and two zero-write pooling cases explicitly. Require reviewed
  manifest changes for additions, removals or changed expectations.
- [ ] Require fresh run ID, matching mode, exit 0, `status=PASS`,
  `hardware_accessed=true`, all stage exits zero, exact inventory with no
  duplicates, all checks/comparisons passing and expected dump hashes
  verified against the files. Apply the counts above as cross-checks.
  Keep raw final command words, complete BO/canary checks, declared lane
  masks and tolerances. No CPU arithmetic, repacking or substitute oracles.
- [ ] Validate live identity plus clean bridge quit, successful owned-server
  shutdown, no forced termination, no programming/reset/flash and released
  lease. The current runner sets PASS **before** cleanup; check cleanup
  independently. Handle preflight failures that produce no `report.json`.
- [ ] Exercise the verifier offline with good receipts and mutations: drop
  one comparison, replace one case without changing the count, add a skip,
  corrupt a dump, change the target, replay an old report, supply
  `PASS_CHECK`, or falsify cleanup. Test lock contention and interruption
  with a fake bridge. Every negative must fail without requiring the board.

**Exit:** publish distinct `PASS`, `TEST_FAILURE`, `INFRA_BLOCKED` and
`CANCELLED` outcomes. Only a verified physical PASS is green; no automatic
retry that hides a numerical failure.

### 3. Provision a protected, single-owner board runner

- [ ] Use a dedicated Linux service account and repository-restricted runner
  group with labels `self-hosted, Linux, ypcb-00338-1p1, jtag`. Restrict the
  group to the reviewed workflow/ref, or use an isolated trusted controller
  repository if that restriction is unavailable. Labels alone are not access
  control. No fork code, arbitrary refs, PR artifacts or RK3588 SSH keys.
- [ ] Pin the tested Python environment, Vivado/hw_server 2026.1, cable
  utilities and USB permissions. Verify license, paths, space and localhost
  ports 3125/3741. Disable automatic workspace cleaning on shared paths;
  use isolated job directories. Do not install dependencies during a lease.
- [ ] Require a protected environment and explicit replay authorization
  bound to operator, run, target, image and mode. Only the trusted controller
  supplies the runner's authorization flags and note. Confirm the separate
  authorized SRAM load receipt and uninterrupted custody. The short
  USR_ACCESS value alone cannot authenticate the full bitstream.
- [ ] Reuse `/home/fedora/ypcb/build/hardware-locks/ypcb-jtag.lock` across
  manual work and CI. Keep the existing exclusive nonblocking lease. Under
  it, recheck cable/ports and exact URI
  `localhost:3125/xilinx_tcf/Xilinx/80802026a77a01`, audited DNA, IDCODE
  `23751093`, INIT/DONE, programmed state and tag before submitting jobs.
  Each invocation owns its own lease and must revalidate. For a future
  continuous same-load claim, run both suites inside one leased session;
  do not wrap the existing lock acquisition in a second flock.
- [ ] On busy cable, wrong image, stuck engine, power loss or uncertain
  cleanup, stop and alert the operator. Close only owned processes; never
  kill unrelated cable users. Quarantine on uncertain state until audited
  recovery. No automatic reload, reset, flash or `--sequencer-failure`.

**Exit:** demonstrate a supervised success, a harmless lock refusal and a
simulated interruption with clean release. Document the operator and recovery
procedure before scheduling anything.

### 4. Roll out GitHub Actions incrementally

| Proposed check | Trigger and execution | Initial budget |
|---|---|---|
| `fpga-offline` | PR/push, isolated non-board worker: `make generated-check`, `make case-ledger-test`, host runner, corpus-oracle, map and verifier tests. Private package staging only on trusted refs. | 20 min |
| `fpga-baseline-smoke` | Manual `workflow_dispatch` on protected `main`, approved environment, already-loaded image, six-family suite. | 15 min |
| `fpga-baseline-corpus` | Manual first; nightly only after explicit recurring replay authorization. Run both smoke and corpus, with separate reports. | 35 min total |
| `fpga-candidate` | Reviewed build inputs changed; separate Vivado builder, then explicitly approved SRAM load and replay. | Start at 10 h build plus replay; verify runner limits. |

- [ ] Add `.github/workflows/fpga-offline.yml` and, if needed for standalone
  replay, `.github/workflows/fpga-hardware.yml`. Pin actions by SHA, use
  `contents: read`, disable persisted checkout credentials, enforce the
  protected ref and a single constant board concurrency group across modes
  with `cancel-in-progress: false`. Keep the host lease authoritative across
  repositories. Set internal deadlines shorter than job timeouts for cleanup.
- [ ] Always publish a summary with tested commit, image and source digests,
  suite counts, skips, first failure, elapsed time and cleanup status. Archive
  both check plans, reports, staging commands, tool versions, deterministic
  fixture hashes/seeds, logs and readbacks under a unique run/attempt ID.
  Keep raw board identifiers and dumps restricted. Preserve failed attempts;
  set storage budgets and obtain approval before removing existing artifacts.
- [ ] Pilot three consecutive supervised smoke passes and two full passes
  across separate sessions. Record actual queue/stage/run/cleanup durations.
  Then observe seven scheduled runs without unexplained failures, leaked
  leases or false greens before considering the lane stable. Keep baseline
  replay informational for RTL changes.

### 5. Qualify new RTL independently of baseline health

- [ ] Compute the current unified source set and hashes using
  `tools/merged/vivado_merged_image.py`, including additions and removals.
  On any mismatch, require new evidence. Run focused RTL tests, generated
  checks and full regression. Resolve the unified scaffold timeouts and prove
  hole SLVERR behavior before claiming full regression success; see
  [the audit](UNIFIED_IMAGE_AUDIT.md) and [plan](../plan.md). Keep failures
  visible during the baseline pilot.
- [ ] Build from an immutable reviewed revision on a non-JTAG worker.
  Preserve timing, hold uncertainty, electrical, CDC, DRC, routing and
  retained-page gates. Verify final source match and archive a new package.
  Keep long builds outside the board lease. Never silently promote a build.
- [ ] Require separate item-specific authorization for the exact candidate
  digest and audited board before an operator loads SRAM. Record load
  identity, run smoke and corpus, and review failures against the previous
  image. Recovery to the prior image also requires explicit authorization.
  Promote only after review. A required check must bind to the proposed
  revision, not merely the last passing card health run.

## What can wait, and what llama.cpp would additionally require

PCIe, tinygrad, new RK3588 captures, three vendor-conv profiles and complete
ledger execution are not prerequisites for a **bounded JTAG regression**.
Keep them open in the main plan. The 47 cases do not certify general RK3588
compatibility or llama.cpp inference.

For a future llama.cpp integration job, first define a supported GGML
operation and layout that fit the FPGA transport, provide an adapter through
the final encoder, and pin both adapter and runtime revisions. Run a
supported `test-backend-ops` case against a declared oracle and correlate it
with FPGA submit/completion evidence. Require failure on missing device,
zero offloaded operations or CPU fallback for the tested operation. Test
unsupported shapes explicitly. Only then add a distinct FPGA integration
row alongside the RK3588 driver jobs.
