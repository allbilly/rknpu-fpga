# Plan: one unified RKNPU FPGA image

**2026-12-17:** [Three-way llama.cpp hardware CI: rknpu, rocket, rknpu-fpga](docs/LLAMA_CPP_HARDWARE_CI.md)
is the integration goal. [Board regression and image qualification](docs/HARDWARE_CI_PLAN.md)
support that work.

Continuation plan reviewed 2026-11-15 against commit
`4be99dad8f362b20b41bff5cc8a9ad3419614c44` (clean worktree before this
documentation update). Historical runs below retain their original revisions.

## Start here: current continuation handoff

**Prior session complete 2026-11-15 — Task C closed (bounded); Task D remains
open.** Full-regression execution and reporting are complete, but Task D's
required passing-regression/evidence gate is not.
Task C is ACCEPT (commit `ee883bfb`, receipt
`build/unified-image/mixed-qwen-20261114T212208Z/report.json`, SHA-256
`e9f0da5446b0b9ec8621f1c1a82b62ff14a5550b661fba37ba5d5a7e9fa3f56d`; bounded
dispatcher/sequencer fixes and focused tests complete). The Task D full
regression ran to completion as run 2 (`make -k -j24 test`, job
`sh_1dd4d9066001BVevN2As0nhx8x`, log
`build/full-regression/20261115T034330Z/make-test-k.log`, 5643 s, exit 2,
whole 135-target DAG): 22 make-target failures, all diagnosed and recorded in
the Task C checkpoint below — the expected/external board-electrical family
and the `model-test` aggregate (`Ran 426 tests in 5641.861s, FAILED
(failures=1, errors=4, skipped=1)`, every entry baseline-expected) plus 20
first-observation failing targets across six diagnostic families
(Verilator 5.055-vs-pinned-5.048 drift; `-j24` jobserver artifacts in 12
targets; one load-induced 60 s vvp timeout; missing external jtag artifacts;
stale committed DDR manifest pins; one genuine Verilator PERST-assertion
divergence in `host-pcie-components-test`). `tools/test_numeric.py` completed
in the foreground after the run (PASS, 1,813,617 comparisons, report
`build/numeric_report.json`). The recorded source-footprint review found no
direct attribution to this workstream; that is not a controlled baseline
comparison and does not exclude indirect dependencies or establish that every
failure is pre-existing. No failure was waived. Run 2 is the first recorded
complete-DAG regression in this workstream, and its exit 2 remains a failure.
Continue with the single next action below, one diagnostic family at a time.
Task C is closed at `build/unified-image/mixed-qwen-20261114T212208Z/report.json`
(report SHA-256 `e9f0da5446b0b9ec8621f1c1a82b62ff14a5550b661fba37ba5d5a7e9fa3f56d`, PASS). The bounded
dispatcher/sequencer fixes and focused tests are already complete.
Tasks A and B2 are
complete as inventory/source reviews only; neither completion means every case
is supported. Finish one task or one named case per session. The detailed
sections after this handoff retain design contracts and evidence history; they
are not a list of jobs to restart.

### Read and prepare

1. Read `AGENTS.md`, `README.md`, `docs/INTERFACE.md` and
   `docs/REVIEW_AND_PLAN.md`, then this handoff. The older inference/maintenance
   work in `docs/REVIEW_AND_PLAN.md` is a separate track.
2. Run `git status --short` and `git rev-parse HEAD`. All prior source changes,
   the INT8/audit documents and the Task B PPU runner edits are in WIP commit
   `06b755f9`; later plan updates may be uncommitted. Preserve any new user
   edits. A commit ID alone does not identify modified sources.
3. Check that the receipt paths below exist. Most `build/` files are local and
   will not exist in a clean checkout. A missing receipt means evidence is
   unavailable; it does not mean the test passed.
4. Use `export PATH=/home/a/tools/oss-cad-suite/bin:$PATH` when that installation
   exists. Record actual tool versions. Run jobs expected to take over 30 seconds
   with the shell tool's `background: true`; keep logs and wait for completion
    notifications. Use a fresh output directory for each evidence run.

### Current next action — section 5 COMPLETE 2026-11-16: fresh accepted source-bound unified bitstream (C32/K8); section 6 (volatile card load) awaits explicit authorization + target audit

The conv_1x1 unit is closed; full record in the "conv_1x1 model-sync unit —
COMPLETE" checkpoint at the end of this file (decision, evidence chain,
changed files, verification receipts). No expectation was changed to force a
green run: the sync decision rests on the donor-source + frozen-device-capture
evidence recorded there.

**Remaining items (honest state, in priority order):**

0. **Section 5 unified build — COMPLETE (section-5 exit achieved).** The first
   attempt (C32/**K16**, revision `2e8e5902`) MEASURED FAILed (UTLZ-1 at
   `place_design`: 408,705 LUT-as-logic required vs 298,600 available;
   post-synth 411,522 = 137.82%; receipt
   `build/merged-image/synth-20261115T233011Z/`). The geometry fix to
   C32/**K8** (commit `e01d9e9d`) is numerically lossless (both output stages
   consume exactly 8 CACC groups; K-lanes independent; `d_kernels ≤ 8`; donor
   legalises K∈{8,16}) and keeps the IC=32 corpus case executable (a C16 page
   would silently truncate it). Both SHA-bound sim gates PASSed on the
   committed tree (corpus 45/57, per-case identical to the Task E baseline;
   mixed-top `PASS_BOUNDED_SIX_FAMILY_MIXED_TOP`). The fresh build
   `build/merged-image/synth-20261116T134515Z/` (source manifest `b7aaa8cf…`,
   source-bound to settled revision `a5150c58`) is **status PASS**: WNS
   +0.466 ns / WHS +0.046 ns, 0 DRC Error rows, fully routed
   (339,711/339,711), **255,776 Slice LUTs (85.66%)**, `source_match: true`,
   bitstream `host-merged.bit` SHA-256
   `783efde38902627bbf5d9c120acc983fe896930b1ca34cc9e48afe8d942832cf`
   (18,735,213 bytes, on-disk SHA verified), `hardware_accessed: false`.
   **This is the section-5 exit and the section-6 load candidate.** It
   supersedes the earlier `synth-20261116T033122Z` build (source manifest
   `38eb3f75…`, bit `616df4bb…`), which was stale by source revision — full
   record, measured envelope comparison and the duplicate-run disclosure
   (141211Z/141239Z) are in the section-5 entry below. A bitstream alone does
   not establish FPGA execution — that is section 6, which additionally
   requires explicit authorization + target audit.
1. **Task D — OPEN solely on the documented missing external artifacts**
   (blockers, not waivers; re-verified 2026-11-17, all still MISSING; no
   in-repo producer):
   `/home/a/openTPU/bitstreams/ch1-pcie-2gb/evidence/flash-programming-audit.json`,
   `/home/a/openTPU/bitstreams/ch1-pcie-2gb/otpu.bit`,
   `/home/a/openTPU/boards/ypcb-00338/ramtest/ramtest.xdc` (block
   `board-electrical-evidence-test`); `build/verif/frozen_hashes.json` (no
   producer in repo; part of model-test's 4-ERROR set);
   `build/jtag-dual-image/20261109T160627Z/implementation/rk_jtag_dual.bit`
   (+ missing `P1-SUMMARY.md`, `dna_port None`; blocks
   `host-jtag-preparation-test`). Recovery requires authentic pinned sources —
   do not fabricate artifacts or remove checks.
2. **Vendor-bundle contract extensions — COMPLETE (all four units,
   2026-11-16).** grouped-spatial decode (`9da1ae51`, wmode 3) and legacy
   kh-major decode (`a5150c58`, wmode 4) added source-backed contracts with
   positive/negative tests; depthwise-spatial (`55c85dfb`, `663036e7`) and
   full-setup (`1f8ec2ae`) kept the documented framing/code-3 rejections with
   stream-verified donor evidence. Sim gates re-passed on the settled revision
   (corpus 45/57 per-case identical; mixed-top PASS). `conv_py_3x3_c32_oc128_h14w14_fullsetup`
   remains a documented code-3 framing rejection; extending the `cmd_last`
   protocol for the 112 > 54 QWORD stream stays a separate change. Records:
   the vendor-conv disposition entry and the decode-unit receipts cited there.
3. **Task F — hardware:** only on explicit authorization of a specific
   operation; no card programming, flashing, or RK3588 accelerator work as
   part of an offline task.

### conv_1x1 model/RTL divergence card — COMPLETED 2026-11-16; do not relaunch

**RESOLVED:** the Python golden model was the stale side and was synced to
the RTL's documented IC==1/oc-major contract (zero RTL changes; 16/16
positive + 4 PASS/1 SKIP negative; report SHAs and tool versions in the
end-of-file checkpoint). The original card is retained for audit:

The divergence was recorded in the Task E checkpoint (vendor-conv RTL
negative replays): `conv_1x1_c1_oc6_h4w4` decodes OK in the RTL (IC==1 NHWC
oc-major path, which carries the `conv_gemm.py` source citations) while the
golden model rejects it (code 2, `CVT_CON5 does not select a captured pack
mode`) — the Python model is the stale side. Bounded unit, one decision with
evidence:

1. Read the frozen fixture's manifest and load path first:
   `tests/conv/fixtures/conv_1x1_c1_oc6_h4w4/` uses `input.bin`/`weight.bin`
   naming (freezer format), which the model's `load_case` conv-fp16 path does
   not load as-is. Establish what the fixture pins (`capture.json`,
   `job.json`, `expected.bin`, `device_out.bin`, `oracle_recomputed.bin`)
   before touching the model.
2. Gather the source evidence for the IC==1/oc-major contract from
   `conv_gemm.py` (as cited in `rk_conv_runtime_decode.sv`:
   `_conv_input_pack_c2` :248-250, `should_use_nhwc_pack` :240-241,
   `use_nhwc` :275-276, CONV_CON1 emission :486-490) plus the frozen device
   capture, and write the numeric/shape contract (ic=1, oc-major packing,
   in/w/out 32/96/512 B, real_mask=1) as documented checks.
3. Decide with that evidence: sync the Python model to the RTL's documented
   contract, or narrow the RTL if the evidence says the RTL is wrong — not by
   preference. The bundle flips from the negative set to a positive
   expectation only with its own verification loop against the 15/15-verified
   baseline.
4. Re-run the `run_decode_unit.py` positive set (the 15/15 baseline must stay
   green), the vendor-negative set, and `make generated-check`; record the new
   report SHAs in the checkpoint. Do not change error expectations to force a
   green run.

### Historical jobserver card — completed; do not relaunch by default

The jobserver-propagation family is CLOSED (run-5 gate at -j8 PASS; see the
Jobserver repair / v2 / run-3 / run-4 / run-5 checkpoints below). The
original card is retained for audit only:

Trace the affected Makefile recipes and their Python/subprocess/Verilator
launch chain, then repair jobserver propagation for this family only. Start
with the twelve targets listed in the run-2 inventory below.

1. Confirm how GNU Make's jobserver descriptors reach each nested make.
   A recursive recipe marker (`+`) may be necessary, but Python subprocess
   descriptor closing can still break propagation. Do not assume adding `+`
   alone fixes every target; account for recipe behavior under dry-run too.
2. Reproduce one affected target under a parallel parent make, record the
   diagnostic, then verify the minimal repair under the same conditions.
   Keep strict stderr/warning checks intact; do not filter the warning or
   merely unset jobserver metadata to hide the defect.
3. Run the affected targets with bounded parallelism, one memory-heavy job
   at a time, in background jobs with fresh evidence directories where
   supported. Require actual build and simulation success, not just absence
   of the jobserver warning. Record any newly exposed failure separately.
4. Run `make generated-check` after edits. After focused verification, run
   `make -k test` with an explicitly recorded, resource-appropriate job count
   in the background. `-k` preserves failures while allowing independent
   prerequisites to run; inspect multi-line recipes for commands skipped
   after a failure and run necessary omitted checks separately.
5. Update this checkpoint with changed files, exact commands, source/tool
   identities, logs, exits and unresolved failures. Stop at this family's
   checkpoint before changing RTL, source pins or warning baselines.

**Model choice:** this review supplies no comparative evidence for preferring
Luna over Qwen and does not establish which model authored each finding.
Acceptance depends on source review and reproducible evidence, regardless of
model. The earlier model-preference recommendation is withdrawn.

### Historical Task C restart card — completed; do not relaunch by default

The instructions below describe the completed Task C replay. They are retained
as its acceptance procedure, not the current next action. Rerun only when
relevant source changes require fresh evidence.

1. Verify the three dirty-source hashes in Task C before running. Preserve the
   existing edits and untracked files. If sources differ, record the difference
   and rerun affected checks rather than attributing old results to new sources.
2. Launch the following command with the shell tool's `background: true` from
   `/home/a/rknpu-fpga`. Replace `<unique-id>` with a fresh timestamp; the directory
   must not already exist. Historical runtime is about 4.6 hours; the runner's
   simulation allowance is 28,800 seconds.

   ```sh
   PATH=/home/a/tools/oss-cad-suite/bin:$PATH python3 tools/merged/run_unified_top_mixed.py --out build/unified-image/mixed-qwen-<unique-id>
   ```

3. Record the background job reference and output directory here. Keep RTL,
   runner and fixture inputs unchanged during the run. On completion, inspect
   `report.json` and logs: require exit 0,
   `PASS_BOUNDED_SIX_FAMILY_MIXED_TOP`, no missing pass markers, and passing
   `conv`, `pooling_page0`, `gemm`, and `gemm_repeat` comparisons. Verify recorded
   source hashes against current files and retain tool versions, commands,
   fixture hashes and `seeds: null` (deterministic inputs).
4. This replay covers seven dispatches across six families, with complete BO
   comparisons for conv/pool/GEMM/repeat-GEMM. EW/FDIV/EW-int checks are bounded;
   EW-int uses 16 asserted masked bytes, not a full-BO oracle check in this
   runner. A pass closes the pending replay finding, not all-case coverage or
   section 4. On failure, preserve artifacts and diagnose the first failure.
5. Update Task C and reconcile the linked audit's stale status before closing
   the audit. Then proceed to Task D's EW-int receipt regeneration and pin
   validation, followed by the required regression. Broader Task B3 support
   gaps remain open.

**Documentation review, 2026-11-15:** HEAD and the three Task C hashes were
rechecked and match the handoff. The completed mixed receipt, partial corpus
receipt, reconciliation and Task C render-check directory exist locally.
The interrupted replay still has no `report.json`. Test counts below are
retained prior results; this review is not a fresh simulation run.

**Replay launched, 2026-11-15 (session of this review):** all prior work was
committed as WIP commit `06b755f9a0c256a17eb028776f7ece17c7118db7` (worktree
clean). The three Task C hashes were re-verified immediately before launch and
match: unified top `2becf018…6b7d`, dispatcher `ffa6bee9…803` (full values in
Task C below), actual-top bench `17cad9e1…7f6c0`. The fresh current-source
replay was launched in background shell `sh_1dbf07c5d001hX8KDQU8FrKCL2`
(PID 311099), started 2026-11-14 21:22 UTC, completed 2026-11-15 02:09 UTC, output directory
`build/unified-image/mixed-qwen-20261114T212208Z/`, command
`PATH=/home/a/tools/oss-cad-suite/bin:$PATH python3 tools/merged/run_unified_top_mixed.py --out build/unified-image/mixed-qwen-20261114T212208Z`.
Historical runtime is about 4.6 hours. The replay completed 2026-11-15 02:09
UTC (exit 0, 17,231.575 s); the restart-card acceptance checklist passed — all
seven pass markers present, `conv`/`pooling_page0`/`gemm`/`gemm_repeat`
comparisons passed, all 95 recorded source hashes equal to the current files —
and the result is recorded in Task C (report SHA-256
`e9f0da5446b0b9ec8621f1c1a82b62ff14a5550b661fba37ba5d5a7e9fa3f56d`).

### Current state in plain language

| Result | What it proves | What is still missing |
|---|---|---|
| Selector-bound mixed-top simulation passed earlier: 7 jobs, 6 families | One actual unified top ran the selected jobs and repeated GEMM on its recorded source; the fresh current-source replay also passed at the current revision (`build/unified-image/mixed-20261115T172946Z/report.json`, SHA `469941ad881782de1d3c1b989178ad348d9c8bec81b1c9d4c755dddcc213dfd3`; prior receipt `mixed-qwen-20261114T212208Z` superseded as the latest: SHA `e9f0da5446b0b9ec8621f1c1a82b62ff14a5550b661fba37ba5d5a7e9fa3f56d`) | All-case coverage and section 4 remain open |
| Dispatcher corpus: 45/57 passed | 45 cases passed the configured dispatcher benches | 2 staging failures and 10 skips; this is not all 142 ledger entries or full unified-top coverage |
| Focused Task C checks: 39/39 passed; both actual-top scaffold tests passed in a broader run | Corrected wiring assertions and actual-top page/error/rearm probes pass | PASS: same-instance mixed replay against current source is recorded at `build/unified-image/mixed-qwen-20261114T212208Z/report.json` (SHA `e9f0da5446b0b9ec8621f1c1a82b62ff14a5550b661fba37ba5d5a7e9fa3f56d`) |
| Pooling selector regression passed | Host address writes cannot change the selected pool result during a job | Unified dispatch selects only page 0; pages 1–18 need an evidenced selection contract |
| Unified profile check passed | Nine-page source/render configuration is consistent | Synthesis, place-and-route, accepted bitstream and physical qualification |
| Full regression remains unqualified/failing; Task D OPEN | Run 1 was truncated after a failure. Run 2 (`make -k -j24 test`, log `build/full-regression/20261115T034330Z/make-test-k.log`, 5643 s, exit 2) exercised the independent target graph and recorded 22 failing targets: board-electrical + model-test aggregate + 20 first-observation targets across six diagnostic families. Model discovery: 426 tests, 1 failure, 4 errors, 1 skip. Separately completed numeric check: PASS, 1,813,617 comparisons. The footprint review establishes no direct attribution, not proven pre-existence | Validate repairs under the current continuation card and checkpoint follow-up list. Missing authentic artifacts remain blockers. EW-int pin repair and PPU donor-path validation are completed subtasks; neither closes Task D |
| Runtime conv decode unit: 16/16 positive + 4/5 vendor-negative (1 SKIP) | The frozen IC==1 NHWC oc-major device profile (`conv_1x1_c1_oc6_h4w4`) now decodes identically in the RTL and the synced golden model (42/42 fields); the five remaining no-runner bundles still fail closed at model code 2 (grouped/legacy/depthwise×2) or are bench-capacity bound (fullsetup, 112 > 54 QWORD). Zero RTL changes (RTL/tb hashes byte-identical to the 15/15 baseline) | Decoder-only evidence (no output-byte comparison, by design); simulation does not qualify FPGA/RK3588. The four remaining bundles stay `UNSUPPORTED_BY_DECODER_CONTRACT` pending their per-case source-backed contract units |

The latest completed mixed receipt is
`build/unified-image/mixed-20261115T172946Z/report.json` (SHA-256
`469941ad881782de1d3c1b989178ad348d9c8bec81b1c9d4c755dddcc213dfd3`), the
Task E current-source replay (status `PASS_BOUNDED_SIX_FAMILY_MIXED_TOP`,
completed 2026-11-15T22:11Z; all 95 source and 51 fixture hashes re-verified
against the current tree after completion — see the Task E checkpoint).
The prior current-source replay
`build/unified-image/mixed-qwen-20261114T212208Z/report.json` (SHA-256
`e9f0da5446b0b9ec8621f1c1a82b62ff14a5550b661fba37ba5d5a7e9fa3f56d`) is
superseded as the latest. The selector-bound receipt
`build/unified-image/unified-top-mixed-pool-selector-final-20261114/report.json`
remains valid for its recorded source hashes. An earlier current-source attempt
was interrupted at the user's handoff request; its partial compile/staging
artifacts are in
`build/unified-image/unified-top-mixed-sequencer-result-20261115/` and contain no
passing report or output comparison (historical non-result).
The latest partial corpus receipt is
`build/unified-image/dispatcher-corpus-pool-selector-final-20261114/corpus-report.json`.
The profile-check directory is
`build/unified-image/check-pool-selector-final-20261115/`.
These are saved results, not new tests run by this documentation review.

### Task A — Give every case a clear next action (DONE: triage only)

**Status: DONE for inventory/reconciliation only. This does not mean all cases
pass or are supported.** The generated report is
`build/unified-image/handoff-ledger-20261115T01/reconciliation.md`; its
machine-readable ledger is in the same directory.

**Start with:** `tools/merged/build_case_ledger.py`,
`tests/merged/test_case_ledger.py`, and the seven manifests referenced by the
generator. See section 1 and the baseline table below for existing counts.

1. Generate a fresh inventory:
   `python3 tools/merged/build_case_ledger.py --out build/unified-image/handoff-ledger-<unique-id>/case-ledger.json`.
   Replace `<unique-id>` with a new timestamp or run name in every command here.
2. Inspect the six vendor-convolution cases with no runner. For each, identify
   its exact raw command, descriptors, input/output BOs, oracle and candidate
   runner. Similar case names are not proof that a runner supports it.
3. Inspect the four cross-bundle `job.json` declaration divergences. Record both
   declared hashes, the actual file hash, and which bundle owns each record.
   Preserve original captures; explain differences before changing metadata.
4. Record the two INT8 staging failures and every one of the ten sweep skips by
   case ID and reason. Map these back to the larger ledger. Also retain the
   example scripts with no manifest mapping and missing device-oracle cases.
5. Give each unresolved case a concrete next action: map a proven runner,
   investigate a contract, repair a defect, or obtain missing evidence. Record
   the file/receipt supporting that decision. Keep all cases in the inventory.
6. Run `make case-ledger-test` after ledger changes. Save the reconciliation
   table under a fresh `build/unified-image/` directory and link it here.

**Done when:** each gap has a case ID, reason, evidence path and next action;
ledger tests pass. This closes inventory work only. A documented unsupported
required case still blocks final acceptance.

The fresh inventory contains 142 entries (123 READY, 18 BLOCKED, one
engine-refused), 116 numeric-comparable and 8 execution-only. `make
case-ledger-test` passed 8/8. Six READY vendor-convolution cases have no runner:
three have hash-bound one-case fixtures and `device_out.bin`, while two
depthwise task fixtures and one full-setup case lack admitted fixtures and
device outputs. Four grouped/split `job.json` hash differences are now explained
as per-task fixture metadata normalization: source and fixture copies of each
selected `regcmd.bin` are byte-identical, as are the selected task inputs and
weights. Preserve the different manifests and do not claim the blocked parents
pass. The final sweep has two explicit INT8 bias-aperture staging failures and
ten manifest skips; the report lists every case and its reason. The example
inventory still has 12 scripts with no manifest entry. These are next actions,
not support or acceptance.

### Task B — Resolve one missing contract at a time

**B1: Pooling selection — disposition already recorded.** No source-backed raw
descriptor field selects among pooling pages. Unified dispatch stays fixed to
page 0; pages 1–18 remain unsupported. The band snapshots an explicit page
index at slot start, independently of mutable host AW routing. This internal
selector is not a new raw command field. Do not infer selection from TAG,
command address or amount. Reopen this only if original backend/descriptor
evidence establishes a selector contract.

**B2: INT8 convolution — review complete; unsupported.** See
`docs/INT8_CONV_CANDIDATE.md` and
`tests/merged/test_int8_conv_staging_contract.py`. The pinned donor establishes
software packing, command relocations, declared BO sizes and host-oracle
formula. Existing full raw RK3588 output BO captures were found in
`build/rk3588-example-captures/results/conv-simple-20261105T215921Z/`; they
compare to the host oracle with 7 and 13 sparse +1-LSB mismatches respectively.
At the user's request, both exact bundles were rerun under the exclusive
RK3588 lock. Receipt:
`build/rk3588-example-captures/results/20261114T195838Z-rk3588-int8-2cases/`.
Preflight validation and bundle hashes passed; each fresh full output BO is
byte-identical (0 differing bytes) to Nov 5. Neither capture defines the exact
silicon arithmetic/rounding contract.
The FP16 runtime decoder rejects both captured streams at QWORD 1; the current
core lacks INT8/bias/requant/output support. The stager therefore continues to
refuse the unmapped `bias` buffer, and the focused four-test contract passes.
Captures improve the device-output evidence, not RTL support; keep both cases
explicitly unsupported until the missing arithmetic/layout contracts are
established and tested.

**B3: Other cases.** Take one Task A row at a time. Distinguish missing evidence
from an RTL defect. A task-only pass cannot qualify a grouped/split parent job.

**Done per case when:** a supported contract and fresh positive/negative RTL
results exist, or the exact evidence blocker is recorded. Blocked cases remain
open for delivery. Hardware captures require separate specific authorization.

### Task C — Audit the real unified path

**Start with:** `fpga/ypcb_unified_top.sv`,
`fpga/unified/unified_sources.json`, `rtl/rk_op_dispatch.sv`, and
`tools/merged/vivado_merged_image.py`.

**Status: DONE (bounded); the current-source same-instance mixed replay passed
the restart-card acceptance checklist.** Source tracing found that
`have_addr_q` was tracked but omitted from the submit completeness check; the
dispatcher now rejects an omitted `CMD_ADDR` as incomplete descriptor code
`0x01`, and its negative test asserts that no engine starts. The sequencer path
now gates stale page status until launch sequencing completes and reports
selected-slot sequencer failures through RKOP code `0x07`, forwarding the
sequencer result in `ENG_CODE`. The source-bound matrix is
`docs/UNIFIED_DISPATCH_AUDIT_20261115.md`.
Receipt: `build/unified-image/mixed-qwen-20261114T212208Z/report.json`
(report SHA-256 `e9f0da5446b0b9ec8621f1c1a82b62ff14a5550b661fba37ba5d5a7e9fa3f56d`).
Acceptance checklist: exit 0 — pass; status
`PASS_BOUNDED_SIX_FAMILY_MIXED_TOP` — pass; missing pass markers: none
(7/7 present) — pass; `conv`, `pooling_page0`, `gemm`, `gemm_repeat`
comparisons all passed — pass; every recorded source hash (95 files) equals the
current file on disk — pass. Run 17,231.575 seconds; tools: Icarus/vvp
14.0-devel (`s20260301-964-g3c970ad81-dirty`), Python 3.12.3; source revision
`0039c88b93ec37c2bfc4778e33c2989b234b8bbd`; `seeds: null`;
`hardware_accessed: false`. Scope is bounded as recorded in the restart card:
seven dispatches across six families, complete BO comparisons for
conv/pool/GEMM/repeat-GEMM, bounded EW/FDIV/EW-int checks, EW-int 16 asserted
masked bytes. This closes the pending replay finding, not all-case coverage or
section 4.

The 25-test command
`PATH=/home/a/tools/oss-cad-suite/bin:$PATH python3 -m unittest tests.merged.test_unified_dispatch_lanes tests.merged.test_result_tasks_count tests.merged.test_unified_top_mixed_contract tests.merged.test_unified_scaffold_bench -v`
ran 4,559.392 seconds and failed six source-text assertions:
`test_gemm_and_band_bind_through_irq_specifically`,
`test_gemm_error_and_code_lanes_are_real`,
`test_band_exports_and_top_forwards_selected_page_task_count`,
`test_the_top_reads_the_pages`,
`test_top_forwards_gemm_error_status_instead_of_tying_it_off`, and
`test_descriptor_tag_and_page_fault_status_reach_rkop`. These assertions were
stale against the wiring changes, not RTL simulation failures. Both actual-top
scaffold tests in that batch passed:
`test_each_slverr_hole_and_unified_page_reach` (including the sequencer refusal
marker) and `test_fdiv_and_ewint_descriptors_rearm_on_the_real_unified_top`.
The batch log is
`/home/a/.local/share/opencode/shell/c66387cd29a6151bac334a5aac13a09fb1d509f2/sh_1db9195be001Gy6cl7fdpJoLZb.out`.
A separate duplicate scaffold invocation was interrupted with SIGINT; it is not
additional passing evidence.

After correcting the source assertions, this focused command passed **39/39**
in 4.114 seconds:
`PATH=/home/a/tools/oss-cad-suite/bin:$PATH python3 -m unittest tests.merged.test_unified_dispatch_lanes tests.merged.test_result_tasks_count tests.merged.test_unified_top_mixed_contract tests.merged.test_unified_top_gemm tests.merged.test_op_dispatch -v`.
`PATH=/home/a/tools/oss-cad-suite/bin:$PATH make generated-check` also passed.
Tools for that check: Icarus 14.0-devel
(`s20260301-964-g3c970ad81-dirty`), Verilator 5.020, Python 3.12.3.

A fresh replay was started with
`PATH=/home/a/tools/oss-cad-suite/bin:$PATH python3 tools/merged/run_unified_top_mixed.py --out build/unified-image/unified-top-mixed-sequencer-result-20261115`
but deliberately interrupted at the handoff request (exit 130/SIGINT) while
`vvp` was running. Its `compile.log`, `sim.vvp`, and staged inputs are retained
in the output directory; there is no final report, pass marker or complete-BO
comparison. No simulator process remained after interruption. Do not treat this
as a mixed replay result. The follow-up should use a fresh output directory and
unchanged sources (done: the follow-up replay passed and is recorded at
`build/unified-image/mixed-qwen-20261114T212208Z/report.json`, SHA-256
`e9f0da5446b0b9ec8621f1c1a82b62ff14a5550b661fba37ba5d5a7e9fa3f56d`).

At checkpoint, HEAD is WIP commit
`0039c88b93ec37c2bfc4778e33c2989b234b8bbd` (`main`, ahead of `origin/main` by
13; the two commits after `06b755f9` are the EW-int pin update `2357f8a2` and
its plan record `0039c88b`) and the worktree is clean; all prior dirty sources,
the Task B PPU runner edits and the INT8/audit/test files are committed in
`06b755f9`, and the EW-int pin update in `2357f8a2`. Key source hashes are
unified top `2becf01851f97573ce5ba0deaf6b7a59e643ea91779a97a66e9f7b55334a6b7d`,
dispatcher `ffa6bee959bcb66c1f50a7647fa743bd7bc67dec7f3a3c56be7d5f0a88198803`,
and actual-top bench `17cad9e190cda539faefbb1ac54d29cdebd80db7ad47122fa7995db9e767f6c0`;
these were re-verified against the committed files immediately before the fresh
replay launched and again at closeout. The fresh same-instance replay
completed 2026-11-15 02:09 UTC in background shell
`sh_1dbf07c5d001hX8KDQU8FrKCL2` into
`build/unified-image/mixed-qwen-20261114T212208Z/`; the restart-card acceptance
checklist passed (exit 0, 17,231.575 s, report SHA-256
`e9f0da5446b0b9ec8621f1c1a82b62ff14a5550b661fba37ba5d5a7e9fa3f56d`, Icarus/vvp
14.0-devel (`s20260301-964-g3c970ad81-dirty`), Python 3.12.3, all 95 recorded
source hashes equal to the current files).

**Session checkpoint, 2026-11-15 UTC (Task C closeout):**

- **Task/case worked on:** Task C — audit the real unified path. The fresh
  current-source same-instance mixed replay in
  `build/unified-image/mixed-qwen-20261114T212208Z/` (background shell
  `sh_1dbf07c5d001hX8KDQU8FrKCL2`, PID 311099, started 2026-11-14 21:22 UTC,
  completed 2026-11-15 02:09 UTC) passed the restart-card acceptance
  checklist. No RTL, runner, fixture or generator source was changed in this
  session.
- **Changed files:** `plan.md` (Task C status, handoff next action,
  stale-status reconciliation, this checkpoint) and
  `docs/UNIFIED_DISPATCH_AUDIT_20261115.md` (status line, finding status,
  test-boundary paragraph, closing line, dispatcher-change annotation).
- **Exact commands:** replay command
  `PATH=/home/a/tools/oss-cad-suite/bin:$PATH python3 tools/merged/run_unified_top_mixed.py --out build/unified-image/mixed-qwen-20261114T212208Z`
  (launched in a prior session, not relaunched); closeout inspection:
  `python3 /tmp/opencode/task_c_acceptance.py build/unified-image/mixed-qwen-20261114T212208Z/report.json`
  (verdict ACCEPT) plus `sha256sum` of the report and of all 95 files named in
  its `source_hashes` against the current worktree.
- **Receipt/log paths:** replay receipt
  `build/unified-image/mixed-qwen-20261114T212208Z/report.json` (SHA-256
  `e9f0da5446b0b9ec8621f1c1a82b62ff14a5550b661fba37ba5d5a7e9fa3f56d`), with
  `compile.log`, `sim.vvp`, `stage/` and `stage-*.log` in the same directory;
  reference (pre-dispatcher-change) receipt
  `build/unified-image/unified-top-mixed-pool-selector-final-20261114/report.json`
  (SHA-256 `13b73eda54c9eecc67432c671f94691428c02647f24661ef5c0b4bdb50356cef`);
  focused-batch log
  `/home/a/.local/share/opencode/shell/c66387cd29a6151bac334a5aac13a09fb1d509f2/sh_1db9195be001Gy6cl7fdpJoLZb.out`
  (no longer on disk at closeout; the batch result is recorded in Task C above
  and is not re-verified).
- **Pass/fail/skip counts:** replay PASS — exit 0; 7/7 pass markers present;
  4/4 comparisons passed (`conv` 4096 bytes/0 failures, `pooling_page0`
  4096 bytes/0 failures, `gemm` 256-byte device surface, `gemm_repeat`
  256-byte device surface); 0 missing markers; 7 dispatched jobs across 6
  families; 0 failures; run_seconds 17231.574506502977, compile_seconds
  2.1561565719894134; tools Icarus/vvp 14.0-devel
  (`s20260301-964-g3c970ad81-dirty`), Python 3.12.3; `seeds: null`;
  `hardware_accessed: false`. Full-regression run 1 `make -j24 test`: launched in the background at closeout
  (job `sh_1dcfe4554001gljtg7MKj4jTKR`, PID 342693, started 2026-11-15 02:16 UTC,
  log `build/full-regression/20261115T021647Z/make-test.log`), finished 03:33 UTC
  after ~4572 s, exit 2. Run 1 result: the only make-target failure was
  `board-electrical-evidence-test` (1 FAIL + 3 ERROR — the absent OpenTPU donor
  files `ramtest.xdc`/`otpu.bit`/`flash-programming-audit.json`; expected/
  external, matches the baseline); every in-flight target passed, including the
  six global-average targets that failed the last recorded run (relocated donor
  now resolves, exact source-hash checks retained), all 19 contract modules
  (196 unittest cases, 0 failures, 0 errors, 0 skips among them),
  conv-first-case, conv-board, conv-simple-dma (3 cases x 8 modes),
  conv-simple-fp32 (both sims), the five iverilog bridge/tb benches, all PPU
  pooling runners in both sims, and the scaffold bench (2/2 in 4564.871 s).
  BUT run 1 is truncated, not a full regression: GNU make stops scheduling new
  jobs after a job failure under `-j` (verified empirically with a minimal
  Makefile), and board-electrical failed seconds in, so the remaining
  prerequisites never started — including `model-test` (full
  `unittest discover -s tests` + `tools/test_numeric.py`), `lint`, `rtl-test`,
  `four-state-test`, `cmac-test`/`cmac-four-state-test`, the seven conv-3x3
  targets, the ppu-max/min/avg/index families, and the
  ddr/host-frame/tinystories/backend/process-controls families; the expected
  `test_image_b_contract` flip and `test_ew_int` ERROR/SKIP were therefore
  never observed in run 1. Run 2 `make -k -j24 test` (whole DAG, same failure
  preserved, nonzero exit) was launched in the background (job
  `sh_1dd4d9066001BVevN2As0nhx8x`, PID 352376, started 2026-11-15 03:43 UTC),
  log `build/full-regression/20261115T034330Z/make-test-k.log` (3519 lines);
  it completed 2026-11-15 05:17 UTC after 5643 s, exit 2 — the first
  complete-DAG regression in this workspace. Make-target failures: 22, all
  diagnosed (make error lines 384, 639, 1018, 1102, 1949, 2227, 2319, 2379,
  2396, 2409, 2421, 2471, 2487, 2557, 2581, 2712, 2725, 2758, 2784, 2798, 2809,
  3518):
  (a) baseline-expected: `board-electrical-evidence-test` (1 FAIL + 3 ERROR,
  absent OpenTPU donors; same shape as run 1 and the baseline) and the
  `model-test` aggregate — log lines 3515–3518, `Ran 426 tests in
  5641.861s`, `FAILED (failures=1, errors=4, skipped=1)`: the 1 FAIL + 3
  ERROR are the four board-electrical methods, the 4th ERROR is
  `test_frozen_ew_files_untouched` (`build/verif/frozen_hashes.json` absent)
  and the 1 SKIP is `test_latest_receipt_is_fresh_and_green` (`build/ew-int/`
  absent) — the two expected `test_ew_int` artifact/receipt guards; the
  expected flip `test_ew_int_comment_only_refresh_and_receipt_policy` is ok
  (log line 2930), and the six global-average targets pass. make aborts a
  multi-line recipe after the failed `discover` line, so
  `tools/test_numeric.py` never ran in-run; it was completed in the
  foreground immediately after: PASS, 1,813,617 comparisons, seed=0x3588,
  2.588 s (report `build/numeric_report.json`).
  (b) first-observation failures (20 targets; a per-family footprint check of the `origin/main..HEAD` diff
  matched only `tools/host/run_jtag_ew_hardware.py`, whose failure is the
  artifact-missing guard below). This supports no direct source attribution;
  without a controlled baseline it does not prove pre-existence or rule out
  indirect effects. The following are diagnostic findings, with proposed
  repairs still requiring focused validation:
  1. Verilator 5.055-devel vs pinned 5.048 drift: `lint` (3
  %Warning-MULTIDRIVEN: `heartbeat` fpga/ypcb_ew_startup_top.sv:21,
  `release_pipe`/`rst_n` rtl/rk_startup_reset.sv:26–27), `rtl-test`
  (`watchdog` rtl/rk_ew_dma_demo.sv:50 vs tests/tb_dma_demo.sv:89),
  `host-retained-mailbox-test` (explicit version pin: expected
  'Verilator 5.048 2026-04-26 rev vUNKNOWN-built20260426', got 'Verilator
  5.055 devel rev v5.054-205-gf536f24e7 (mod)').
  2. `-j24` jobserver propagation failures (affected Makefile rules lack `+`; nested
  make prints `make[1]: warning: jobserver unavailable: using -j1`, which
  the strict diagnostic gates reject): `cmac-test` (the build itself
  succeeded, Walltime 21.038 s; the warning is line 1 of
  `build/cmac_verilator/tb_fp16_product_build.log`), `tinystories-memory-test`
  (build succeeded 11.836 s), `ddr-dual-controls` (the saved stderr is exactly
  that warning: `build/ddr-dual-controls/20261115T034431336031Z/csr_verilator_compile.stderr.log`),
  `ddr-capacity-parent-controls`, `ddr-session-quiet-test`,
  `host-transport-epoch-test` (verilator_fresh4),
  `host-pcie-bridge-reset-test`, `host-frame-mailbox-admission-test`,
  `host-frame-owner-test`, `host-frame-frontend-test`, `host-frame-mailbox-test`
  (four `tools/host/run_frame_mailbox.py` runs), `backend-layout-test`.
  3. Suspected load-induced timeout: `conv-first-case-test` — 60 s `TimeoutExpired` on vvp under
  `-j24` (the 60 s cap is hardcoded in `tools/conv/test_first_case.py`); an
  idle-machine rerun of the same compiled vvp (`build/convolution-first-case/iverilog-1794714210467438008/sim_conv`
  +FIXTURE, MODE=0) PASSes in 17.3 s. This supports a load-related explanation
  but is not a full-matrix rerun or proof that timeout is the only issue.
  4. Missing external artifacts: `host-jtag-preparation-test` (198 tests,
  failures=3, skipped=1): `P1-SUMMARY.md` missing under
  `build/rk3588-live-verify/`, `build/jtag-dual-image/20261109T160627Z/implementation/rk_jtag_dual.bit`
  missing, prior-board `dna_port` identity None; the skip is the
  `OfflineCliTests` setUpClass 'EW emitted artifact/package is not present'
  guard.
  5. Stale committed pins: `ddr-dual-host-npu-test` (`ProfileError: Changed
  HDL input: rtl/rk_cmac_profile.sv` — manifest digest `01e1e443…` ≠ disk
  `eebcda0a…`; file and manifest were last touched together at `cdef9f9f`)
  and `ddr-host-controls` (7 tests, 2F+2E — `rtl/ddr/framework/sources.json`
  lists 85 framework sources vs the test's max 83, `Expected 83 ordered
  framework HDL inputs`).
  6. Genuine Verilator divergence (first observation):
  `host-pcie-components-test` — all four iverilog health runs PASS, the
  Verilator build PASSes, but the Verilator binary fails in 0.15 s: `%Fatal:
  tb_pcie_source_health.sv:63: CHECK_FAIL PERST assertion invalidates health
  while UI clock stopped` (out dir
  `build/pcie-components-native-20261115T034454826894Z/`,
  `health/verilator/125mhz_50mhz/run.stdout.log`; its report's
  `workspace_dirty: true` only reflects the uncommitted plan.md edit at that
  instant — `sources_unchanged: true`).
  Tools: Verilator 5.055 devel rev v5.054-205-gf536f24e7 (mod), Icarus/vvp
  14.0-devel (`s20260301-964-g3c970ad81-dirty`), GNU Make 4.3, Python 3.12.3,
  g++ (Ubuntu 13.3.0-6ubuntu2~24.04.1) 13.3.0; run at HEAD `e4b94f10`.
  Critical path: model-test discover 5641.861 s of 5643 s (the 2-test
  scaffold bench ~4565 s re-run inside discover). No failure was waived or
  re-baselined; the expected-failure baseline
  `/tmp/opencode/regression_baseline_20261115.md` comparison rules are
  satisfied (the only expected deltas, 2b donor resolution and the 2c flip,
  were both observed as expected).
- **Source revision and hashes:** HEAD at checkpoint
  `0039c88b93ec37c2bfc4778e33c2989b234b8bbd` (13 ahead of `origin/main`);
  worktree clean apart from the plan/audit edits in this checkpoint; the Task C
  trio re-verified at closeout — unified top `2becf018…6b7d`, dispatcher
  `ffa6bee9…803`, actual-top bench `17cad9e1…7f6c0`; the receipt's 95
  `source_hashes` entries all equal the on-disk files (0 mismatches, 0 missing).
  Run 2 executed at HEAD `e4b94f10` (15 ahead of `origin/main`); this
  closeout commits only `plan.md` on top of it.
- **Remaining blocker:** run 2 completed the independent target graph with
  exit 2 and 22 failing targets; Task D remains open. Follow up one family at
  a time without weakening checks:
  1. Trace and repair jobserver propagation through Makefile and subprocess
     boundaries; validate all twelve affected targets before claiming closure.
  2. `tb_pcie_source_health` PERST divergence: root-caused to a Verilator
     5.055-devel codegen defect (declared initial values compiled as permanent
     net drivers masking TB writes); workaround validated 43/43 Icarus and
     34/34 Verilator across all four ratios. See the PERST root-cause
     checkpoint below; application to the pinned bench plus crosswalk re-pin
     and full-target rerun is still required.
  3. MULTIDRIVEN/watchdog: classified as 5.055-devel new-lint false positives
     on qualified sources; minimal repros prove both trigger patterns
     (initial+always_ff, TB force/release). A newer warning was not treated
     as harmless: the resolution is restoring the pinned Verilator 5.048
     (v5.048 tag build at /home/a/tools/verilator-5048), not suppression or
     re-baselining the non-pinned tool. See the MULTIDRIVEN tool-drift
     checkpoint at the end of this file.
  4. Reconcile the DDR manifest's 85 inputs, the test's 83-input contract and
     changed CMAC digest against source history and intended composition.
     Only update source pins/count assertions after validating the replacement
     contract and fresh affected evidence.
  5. Reproduce conv-first-case with controlled load and review its host timeout.
     If a host allowance change is justified, preserve RTL watchdogs and every
     numerical/negative check, and rerun the full affected matrix.
  6. Recover missing external artifacts only from authentic pinned sources or
     proven path corrections; otherwise keep the affected gates blocked. The
  OpenTPU donor files `ramtest.xdc`, `otpu.bit` and
  `flash-programming-audit.json` remain absent under `/home/a/openTPU`;
  the jtag dual-image bitstream and P1-SUMMARY.md artifacts are missing;
  sections 4–6 gates, Task B3 support gaps and the six no-runner vendor cases
  remain open.
- **Next action (exactly one):** diagnose and repair the jobserver-propagation
  family using the current continuation card above. The previous session's
  regression checkpoint is committed at `4be99dad`; this documentation review
  does not add fresh simulation evidence.

1. Make one row per family: descriptor op/slot, engine instance, start/amount,
   memory aperture, busy/done/error/code/task-count wires, and ACK/rearm path.
2. Trace each row in RTL. Check all nine page-mask bits, address overlaps and
   unmapped holes. Check that an engine error cannot appear as clean completion.
   Include fixed-page-0 pooling and the GEMM raw-BO/start-amount distinction.
3. Compare `tools/merged/run_dispatcher_corpus.py` and
   `tools/merged/run_unified_top_mixed.py` with the synthesis source list.
   List which tests use the actual top and which use separate engine benches.
4. For each finding, make one bounded fix and run the relevant tests, starting
   with `tests/merged/test_unified_dispatch_lanes.py`,
   `test_result_tasks_count.py`, `test_unified_page_mask_width.py` and
   `test_op_dispatch_pool.py` as applicable. Review the changed RTL before
    marking a finding closed.

**Linked-audit status:** the earlier running-test/older-receipt statements were
reconciled at Task C close (2026-11-15). The document
`docs/UNIFIED_DISPATCH_AUDIT_20261115.md` now records the replay
verdict PASS and the receipt
`build/unified-image/mixed-qwen-20261114T212208Z/report.json` (SHA-256
`e9f0da5446b0b9ec8621f1c1a82b62ff14a5550b661fba37ba5d5a7e9fa3f56d`).

**Done when:** every enabled family has a traced path and required audit findings
are closed with source-bound checks. A render-only check is not RTL execution.

### Task D — Close regression and evidence failures

**Status: OPEN.** The jobserver-propagation family is repaired and validated at
`-j2` (18-target driver, pinned 5.048 prefix; 15 rc=0 + 2 post-fix re-runs PASS
+ 1 out-of-gate Vivado-dependency target; zero `jobserver unavailable` warnings),
the DDR manifest re-pin and the host-retained-mailbox 5.048 re-pin are validated
with fresh PASS receipts, the run-3 serial baseline is recorded, and the
conv-first-case timeout is measured (steady state ~18 s/mode vs the 60 s cap).
The required passing-regression acceptance condition is not yet met: run 4
(`make -k -j24 test`, pinned 5.048 PATH prefix) is the gate, with the
missing-artifact targets (`board-electrical-evidence-test`,
`host-jtag-preparation-test`, `model-test` artifact subset) as documented
blockers. The EW-int pin repair and PPU donor-path validation are complete
subtasks; the original investigation steps below retain their history.

1. Investigate `tests/merged/test_image_b_contract.py` and its EW-int replay
   receipt. The recorded mismatch is expected `71d716…` versus current
   `141548…`. Establish why it changed, verify source/fixture bindings and rerun
   the receipt producer when needed. Update a pinned hash only after validating
   the replacement evidence; never copy the observed hash just to pass.
2. Validate the four already-fixed PPU donor paths in the fresh regression;
   the pinned donor is now resolved at `/home/a/rk3588/examples/expt/pooling.py`.
   Resolve the still-missing OpenTPU `ramtest.xdc`, `otpu.bit`, and
   `flash-programming-audit.json` under `/home/a/openTPU` using authentic pinned
   inputs or a proven path correction. Do not fabricate artifacts or remove
   checks. Record unavailable inputs as blockers.
3. Run `make generated-check` after edits; edit generators rather than generated
   outputs. Run affected focused tests, then `make test` in the background with
   the qualified PATH. Preserve every failure and skip.

**Done when:** required tests pass with valid evidence and dependencies. A
focused pass does not convert the recorded failed full suite into a pass.

**Historical EW-int finding (subsequently closed below):** the EW-int file change is accounted for by
WIP commit `cf0688be`: compared with the exact prior source in `cdef9f9f`
(SHA-256 `71d716f1…`), it adds the real `completed_tasks` output and assignment;
the current file is SHA-256 `141548d6…`. This is not a hash-only discrepancy.
**EW-int pin closed 2026-11-15 (commit `2357f8a2`):** the missing
current-source receipt is regenerated as
`build/ew-int-page/20261114T214111Z/report.json` (sha `606cb03b…`, report.txt
sha `76d4bcf8…`): both-sim PASS (Verilator 5.055 devel + Icarus 14.0 devel),
15/15 READY, 8/8 fail-closed negatives, back-to-back reset-per-job PASS, with
source hashes binding the current page RTL `141548d6…` and the updated page
bench `tests/tb_ew_int_page.sv` (`0bc7e06a…` → `78016710…`, which connects the
FINDING 6 port and verifies the single-cycle FINISH_OK pulse: one pulse per
successful job, none on error). `image_b_sources.json` pin updated (delivered
page RTL → `141548d6…`, page bench → `78016710…`, plus the stale
`test_ew_int_aperture_audit.py` pin → `8745bc0f…`), with a
`finding6_completed_tasks_export` change record citing `cf0688be`; the
pre-change `20261110T151749Z` receipt and the comment-only proof artifact are
recorded as removed from local `build/` (recorded, not re-verified from disk;
the pre-refresh file `fcc88d94…` is not in git history).
`test_image_b_contract` + `test_image_b_ew_int_contract` pass 25/25 and
`make generated-check` passes. The captured pooling donor also exists at
`/home/a/rk3588/examples/expt/pooling.py`, checkout
`273d015e08af40c81d2cd9ab84198486b03a17f1`, SHA-256
`2ba6c5ae…`, exactly matching its recorded source pin. Four PPU runners now
resolve the relocated checkout while retaining their existing exact source
hash checks; the focused five-module contract group passes 16/16. The three
OpenTPU inputs remain unavailable. A fresh full regression has now run after
these changes: run 2 (`make -k -j24 test`, 2026-11-15, whole DAG, exit 2)
is inventoried in the Task C checkpoint above. The footprint review found no
direct attribution to these changes; indirect effects have not been excluded
by a controlled baseline run.

### Task E — Refresh final simulation evidence

Start after required case support and audit fixes are complete. Use fresh
directories and keep sources unchanged while each run is active:

```sh
python3 tools/merged/run_dispatcher_corpus.py --all --out build/unified-image/corpus-<unique-id>
python3 tools/merged/run_unified_top_mixed.py --out build/unified-image/mixed-<unique-id>
python3 tools/merged/vivado_merged_image.py check --profile unified --out build/unified-image/check-<unique-id>
```

The existing mixed runner took about 4.6 hours. Launch it in the background.
These commands reproduce existing coverage; extend actual-top coverage where
Task C finds missing cases. The dispatcher sweep alone cannot close section 4.
Record command lines, tools, seeds (or no seed), source/fixture hashes, exits,
complete BO comparisons and unsupported cases. Check hashes against current
files before reusing earlier results. Any affected source change requires fresh
evidence for that scope.

**Done when:** section 4's exit condition is met, including every required case
on the unified path and a passing required regression. Until then, retain
`INCOMPLETE_OR_FAILED_SWEEP` or the actual failure status.

### Task F — Build, then qualify hardware

Only proceed once Tasks A–E close the required simulation gates. Follow section
5 for a fresh unified Vivado build and unchanged timing/DRC/electrical gates.
Then follow section 6 for explicitly authorized, audited volatile loading and
same-image execution. Simulation does not qualify FPGA hardware. Do not program
the card, run RK3588 accelerator work, or flash as part of an offline task.

### End every session with this checkpoint

Update this plan with: task/case worked on; changed files; exact commands;
receipt/log paths; pass/fail/skip counts; source revision plus dirty-file hashes
where relevant; remaining blocker; and **one next action**. Distinguish an
inventory task being done from the required case actually passing. If work is
still running, record its output directory and background job reference.

## Goal and acceptance

Deliver **one YPCB FPGA bitstream** whose command processor accepts raw task
descriptors and dispatches conv, pooling, GEMM, EW-FP16, ew-int and FDIV. Execute
the examples under `~/rk3588/examples` through that image, without changing
images between operation families.

Small A/B, six-page, pooling and EW images are development scaffolds. Close
engine defects there, qualify the complete unified RTL, build the unified
bitstream, then qualify that exact image on the audited board after explicit
volatile-load authorization.

Raw final command words, descriptors and BOs remain the execution boundary.
Address relocation must be declared and checked. No bypass of the backend
encoder, runtime CPU arithmetic/layout repair, or software execution fallback.
Unsupported fields remain explicit failures until source evidence, contracts
and tests justify implementation. Passing the example corpus establishes its
bounded compatibility, not full RK3588 equivalence.

## Reviewed TODO baseline

| Item | Current state | Required closure |
|---|---|---|
| Unified top and dispatcher | Already implemented; unified renderer checks **nine-bit** `PAGE_MASK` against the top | Audit all enabled engines, address decoding and synthesis retention on final sources |
| C32 1x1 FP32 convolution | Absolute `SURFACE_ADD` placement implemented; decoder replay 15/15; unified dispatcher compares 2048 FP32 values to the pinned device BO within 0.001 and checks the untouched tail byte-exactly | Final-source all-conv and unified corpus reruns remain |
| C16 18x18 convolution | Input-store/decoder/model bound widened to 324 pixels; decoder and unified dispatcher pass; all 4096 output halfwords bit-exact | Retain the 325-pixel rejection control in regression |
| C32 3x3 convolution | Front parameter propagation fixed; recorded dispatcher case passes tolerance | Include in fresh final-source regression |
| INT8 convolution | Two READY captures declare an int32 bias buffer and have archived full RK3588 output BOs; two locked device runs are byte-identical, while each differs from its host-oracle prefix at 7 or 13 sparse +1-LSB bytes. The runtime engine still has no bias input or uint8 requant/output path; one command is 70 QWORDs and one output base is outside the 64 KiB window | Establish exact register/bias/requant/address and arithmetic/rounding contracts, then test before deciding supported scope; do not implement by adding only an aperture bank |
| Other convolution coverage | Manifests identify blocked stride-2, SAME-pad, unpadded C8, grouped/multitask and split-K proposals; separate vendor cases also have unsupported weight seams or incomplete device-oracle agreement | Preserve each manifest disposition; resolve only with source evidence, explicit BO/descriptor contracts and tests |
| Pooling dispatch selection | Unified dispatch remains explicitly fixed to generated READY page 0; no raw-descriptor page-selection field is evidenced. The band snapshots an explicit page index on the pool-slot start pulse, independent of mutable host AW routing. The unified top supplies 0; the corpus bench supplies its selected case page | Keep pages 1–18 unsupported until an actual descriptor/backend selection contract is evidenced. The current integration selector is not a new raw descriptor field; do not infer one from TAG, amount or command address |
| Board/conv source lists | `conv-board-lint` passes after adding `rk_frame_stage`; FP32 runner passes both simulators; board runner passes after source-list correction; simple/DMA runner lists and simple lint now include the same dependency | Full regression was attempted and remains failing as recorded below; keep warnings visible and gates intact |
| Conv DMA oracle comparison | The old `0x3000` comparison was inside the larger weight BOs; manifests place 5x5 output at `0x4000` and C16 output at `0x5000`. The bench/runner now bind the captured output base and forward the actual geometry/packing parameters to the DUT. Icarus 14.0-devel passes mode 0 and repeat mode 7 for 5x5 C4; C16 mode 0 passes with full BO exactness and traffic counts. The earlier C16 mode-7 run exceeded the 900-second host timeout; its mode-0 run took 633 seconds, so mode 7 now has a 2400-second host allowance while the RTL watchdog, raw command, expected output, per-job comparison and doubled-traffic checks remain unchanged. Fresh C16 mode 7 passes: `build/conv-dma/iverilog-20261113T201103Z-2/mode-7/report.json`, complete output BO exact. |
| Default regression | Latest recorded complete-DAG run: `make -k -j24 test`, 2026-11-15, 5643 s, exit 2, 22 failing targets; log `build/full-regression/20261115T034330Z/make-test-k.log`. PPU donor paths passed after correction; EW-int receipt pin is closed at `2357f8a2`. Earlier non-`-k` attempts were truncated and are historical partial evidence | Task D remains open; diagnose and validate the six failure families and resolve authentic dependencies. Preserve nonzero results until required tests pass |
| Case ledger | Fresh inventory at `build/unified-image/handoff-ledger-20261115T01/case-ledger.json` preserves 142 entries (123 READY, 18 BLOCKED, one engine-refused), 116 numeric-comparable and 8 execution-only; `make case-ledger-test` passes 8/8. The accompanying `reconciliation.md` identifies all six READY vendor cases without runners, the two INT8 staging failures, ten skips and twelve example files without manifest entries. It also explains the four grouped/split `job.json` declaration differences as expected metadata normalization in one-task fixtures: selected raw command/input/weight payloads match byte-for-byte, but parent jobs remain unqualified. Existing whole-manifest scan: 1,096 observed files, 1,045 declared matches, zero same-bundle mismatches, 51 files without declarations. | Inventory triage is done; support gaps remain. Establish source-backed bias and INT8 arithmetic/layout contracts before changing RTL. Do not promote one-task grouped/split cases to parent-job support |
| Unified source/profile audit | Top, page manifest and renderer agree on nine pages, `PAGE_MASK=111111111`, RKOP at `0x20000`, connected EW aperture and explicit unmapped holes. Recorded `check --profile unified` is `VERIFIED_RENDER_ONLY` at `build/unified-image/task-c-profile-check-20261115-r1`, manifest SHA `bb90932686318143ad38bf62dae81d23cd6b8202733f5b6e6aaff71ed62be38c`, Tcl SHA `728429a04653340267a768827d0bf4787681be17ae943c7de9114b898939d62d`; no Vivado/hardware. Current-source actual-top scaffold tests passed as recorded in Task C | The sequencer-result-path change now has a completed current-source same-instance mixed replay (`build/unified-image/mixed-qwen-20261114T212208Z/report.json`, SHA `e9f0da5446b0b9ec8621f1c1a82b62ff14a5550b661fba37ba5d5a7e9fa3f56d`); synthesis/P&R and physical qualification remain open. Pool selection remains fixed to page 0 |
| Corpus reporting | Final-source Verilator sweep `build/unified-image/dispatcher-corpus-pool-selector-final-20261114/corpus-report.json` finishes 45/57 manifest entries (45/47 runnable, 10 skipped); status `INCOMPLETE_OR_FAILED_SWEEP`. All runnable conv-simple FP16 cases, 15 EW-int, 4 GEMM and 19 pooling cases pass. Two READY INT8 cases explicitly fail staging because bias has no aperture mapping; ten entries remain skipped/blocked. The report records source revision `054a3a3b4043556515773ed8afe6e747c0f8522b`, Verilator 5.055 devel, Python 3.12.3, source hashes, per-case seed 42 where applicable, and no source changes during the run. This sweep does not cover all 116 ledger cases; corpus acceptance remains false |
| Unified bitstream | Prior disp9 package exists but predates current fixes | Fresh build and timing/DRC/route evidence for final sources |
| FPGA execution | No final-image corpus qualification | Authorized volatile load and complete corpus run on the same image |
| PCIe / tinygrad backend | **M1 CONTRACT + M2 HOST BAR + M3 OFFLINE FRONTEND SCAFFOLD (long-term; actual endpoint/IP/CDC/DDR, driver and backend open).** Contract: `docs/PCIE_TINYGRAD_CONTRACT.md`; host prototype: `tools/host/pcie_bar.py` + `tests/host/test_pcie_bar.py`. PCIe RTL pieces exist (`rtl/host/rk_axil_frame_mailbox.sv`, `rk_pcie_jtag_frame_frontend.sv`, reset/epoch/owner mux, `fpga/ypcb_pcie.xdc`) and a native RTL replay of JTAG-stage/PCIe-execute retained BOs passed, but `ypcb_unified_top` is JTAG-only: no XDMA/hard PCIe endpoint, qualified CDC/reset, MIG/DDR, host driver or tinygrad backend. `~/tinygrad/tinygrad/runtime/ops_rockchip.py` targets the RK3588 DRM/IOMMU/CNA-DPU ABI, not the FPGA raw-frame mailbox | Define PCIe memory/queue/IRQ/ownership; integrate endpoint+BAR+DMA into a PCIe/JTAG unified image; qualify CDC/reset/link; add DDR/MIG for >64 KiB; implement a tinygrad `Device`/`Allocator`/`Program` against the FPGA raw-frame/RKOP ABI; validate one op end-to-end, then the supported subset. Do not emulate the RKNPU DRM ABI unless separately justified |

Evidence starting points: `docs/CONV_RUNTIME_ENGINE.md`,
`tests/conv/test_conv_runtime_fp32_pack_contract.py`,
`build/dispatcher-corpus/corpus-report.json`, and
`build/unified-image/unified-disp9-20261113T065000Z/`.
The refreshed example map (`build/unified-image/EXAMPLE_TO_CORPUS_COVERAGE_20261114.md`)
counts 25 Python files: 13 have mapped manifest entries and 12 have none; this
is inventory, not execution coverage. Its seven
capture manifests total 142 current case entries (123 READY, 18 BLOCKED, one
`READY_DEVICE_CAPTURED_ENGINE_REFUSED`); that is distinct from the older 114-case
unified corpus denominator. These are inventory/status facts, not acceptance.
The generated ledger specifically confirms six READY `conv-gemm-vendor` cases
with `coverage_status=no-runner-mapped` and scope
`vendor-convolution-not-in-current-sweep`: `conv_1x1_c1_oc6_h4w4`,
`conv_grouped_3x3_c4_oc4_g2_h5w5`, `conv_legacy_3x3_c4_oc4_h9w9`,
`conv_depthwise_3x3_c3_oc3_h11w28_task0`,
`conv_depthwise_3x3_c3_oc3_h11w28_task1`, and
`conv_py_3x3_c32_oc128_h14w14_fullsetup`. They remain unqualified; no runner or
support was inferred from similarly named profiles.
The historical 104/114 result is not current acceptance. Older statements in
`docs/MERGED_IMAGE_PLAN.md`, `docs/MERGED_INTEGRATION_NOTES.md` and
`tools/merged/README.md` describe earlier stages; reconcile them with current
sources as milestones close. `docs/REVIEW_AND_PLAN.md` also contains a separate
older inference/maintenance program; it does not replace this delivery goal.

### PCIe / tinygrad RTL — tracked TODO (long-term; not blocking section 6)

This is a recorded work package, not a current acceptance gate. The conv rearm
fix and the section-6 hardware suite do not depend on it.

- [x] **Contract (M1, draft):** `docs/PCIE_TINYGRAD_CONTRACT.md` — packet mailbox vs bulk DMA, BAR/ownership/epoch, IRQ/ACK, DDR/MIG memory policy, tinygrad `Device`/`Allocator`/`Program`, non-goals; review pending.
- [x] **Host BAR prototype (M2, offline):** `tools/host/pcie_bar.py` (`PciBar` resource mmap, 32-bit LE, bounds/alignment/read-only checks, `sysfs_bar_path`, `pcie_mailbox` wiring) + `tests/host/test_pcie_bar.py` (5/5 PASS). No PCIe resource/device, DMA, IRQ or hardware touched.
- [x] **M3 offline frontend scaffold:** existing `tests/host/frame_frontend/tb_pcie_jtag_frame_frontend.sv` + `tools/host/run_frame_mailbox.py --component frontend`; fresh receipt `build/host-frame-mailbox/20261211T151958Z723192368-pcie-frontend/report.json` (`d8f7757f…`), **2090 checks** in Icarus 13.0 and Verilator 5.048, all compile/run commands PASS; AXI host/backend responder/reset/epoch/ownership/link-loss coverage. Single-clock component only — no PCIe IP/XDMA/CDC/DDR.
- [ ] **PCIe endpoint RTL:** integrate 7-series PCIe hard IP/XDMA + BAR + DMA + asynchronous PCIe↔UI crossing into a unified top; actual IP/CDC/reset qualification, not just the native replay.
- [ ] **Memory:** DDR/MIG (or a larger on-card buffer) so BOs exceed the 64 KiB BRAM window; allocator/address translation.
- [ ] **Host runtime:** device node, mmap/DMA, doorbell/queue, IRQ; do not claim the raw-frame mailbox is a complete runtime.
- [ ] **tinygrad backend:** a new `Device`/`Allocator`/`Buffer`/`Program` path (e.g. `RKNPU_FPGA`) that stages raw command QWORDs + BOs, submits RKOP descriptors, polls/reads back, and fails closed on unsupported shapes.
- [ ] **Qualification:** one op (GEMM or conv) with complete-BO comparison over PCIe on hardware, then the supported six-family subset; record timing/thermal/perf.
- [ ] **Explicit non-goal for now:** emulating `/dev/dri/card1` + `DRM_IOCTL_RKNPU_SUBMIT` + IOMMU domains; only revisit if a concrete compatibility requirement justifies the shim.

## 1. Freeze the actual coverage target

- [x] Inventory example entry points and their case generators, including
  `kernel_6_18/` and `expt/`; map each executable case to one of the six families.
  Identify duplicate entry points and non-executable notes explicitly. Refreshed
  map: 25 scripts, 13 with mapped manifest entries and 12 with none; see
  `build/unified-image/EXAMPLE_TO_CORPUS_COVERAGE_20261114.md`. READY entries are
  not marked covered absent execution evidence.
- [x] Create a case ledger recording source hashes, seed, descriptor/command
  hashes, BO sizes/initial contents, relocations, oracle provenance, comparison
  policy, engine, and latest result/receipt. Generator/test:
  `tools/merged/build_case_ledger.py`, `tests/merged/test_case_ledger.py`;
  current artifact `build/unified-image/case-ledger.json`.
- [ ] Reconcile every capture manifest with its runnable command. **2026-12-16:**
  all six READY vendor cases are now classified with evidence
  (`build/unified-image/handoff-ledger-20261216T054625Z/reconciliation.json`).
  Three are registered decoder **negatives** (`VENDOR_NEGATIVE_BUNDLES`,
  `tests/conv/runtime/conv_runtime_model.py:742`): both depthwise tasks and
  `conv_py_..._fullsetup` must be rejected, and they are. The other three
  *decode cleanly* as `conv_simple` and are missing only profiles and a runner:
  `conv_1x1_c1_oc6_h4w4` (C1/OC6 1x1 4x4, 512 B out), 
  `conv_grouped_3x3_c4_oc4_g2_h5w5` (C4/OC4 3x3 g2 5x5, 384 B out) and
  `conv_legacy_3x3_c4_oc4_h9w9` (C4/OC4 3x3 9x9, 1664 B out). The page has four
  elaboration-time profiles (`rtl/cmac/rk_conv_simple_profiles.svh:9-12`), none
  matching those shapes, so closing them needs new generated profiles, a page
  instance choice, a runner, a fresh bitstream and a hardware replay.
  OPEN — scope decision required.
- [x] Classify device-captured BOs, source/model references, blocked and
  execution-only cases separately in the ledger. Missing device outputs remain
  explicitly listed and unresolved; model agreement is not hardware differential
  evidence.

**Exit:** every example case has a disposition and reproducible command. No
case disappears from the denominator to make the corpus green. Any unresolved
required case blocks the final claim that all examples run.

## 2. Close known engine and verification defects

### First: C32 FP32 placement

- [x] Export decoded `cfg_surface_add` from `rk_conv_runtime_decode.sv`, wire it
  through `rk_conv_runtime_core.sv`, and consume it in
  `rk_conv_runtime_fp32_output.sv`.
- [x] Replace fixed FP32 block advancement with the absolute device-observed
  channel placement. For the captured case, verify byte offsets:

  ```text
  (ch / 16) * SURFACE_ADD
    + ((ch % 16) / 4) * (atoms * 16) + pixel * 16 + (ch % 4) * 4
  ```

  Divisions above are integer divisions. With `SURFACE_ADD=2048` and 64 atoms,
  preserve block order 0→3: later channels overwrite aliased earlier writes.
  Final chunks are `[0,1,4,5,6,7]`, with initialized bytes 6144–8191 untouched.
- [x] Keep the FP16 atom writer's behavior; review FP32 address widths, output
  span checks, backpressure and write-ack ordering for the changed schedule.
  Permanent tests exhaust every registered FP32 lane/pixel against its decoded
  output-BO span and guard valid/ready, response and acknowledgment wiring. The
  C32 simulator replay also exercises the writer through device-captured
  placement. These gates remain bounded to the accepted runtime profiles.
- [x] Update decoder TB outputs and runner `FIELDS`; add permanent layout,
  alias-order, untouched-tail and oracle-selection regressions.
- [x] Replay all 15 registered decoder streams and the C32 dispatcher case;
  compare all 8192 bytes with the pinned device BO using the documented numeric
  tolerance (0.001 for computed FP32 values), exact placement and exact untouched
  bytes. The saved host-repacked oracle still fails the independent contract
  test. Evidence: `build/runtime-conv-lab/decode-unit/iverilog-20261113T165649Z/report.json`
  and `/tmp/opencode/conv-c32-surface-add-exact-tail/corpus-report.json`
  (Verilator 5.020; exact-tail mismatch count 0).

### Then: pending shape and infrastructure checks

- [x] Replay the 18x18 case through RTL and dispatcher; verify successful writes
  and all 8192 output bytes. Keep the 325-pixel rejection control.
- [x] Fix `Makefile`'s board-lint source list and run `make conv-board-lint`.
- [x] Generate the real passing mode-6 receipt through its dual-endpoint bench;
  inspect source/tool bindings and completion checks. Do not fabricate a report
  or weaken `test_conv_fp32_page_has_a_passing_mode_6_receipt`.
- [x] Run `make generated-check`, focused runtime/merged/oracle regressions and
  the case-ledger test; preserve failures and record unavailable tools honestly.
- [ ] Complete the PATH-qualified `make test`; preserve failures and record
  unavailable tools honestly. **2026-12-16 update:** Verilator 5.048 compiles the
  unified scaffold bench (`--binary --timing`, rc 0, 3032 s wall) but the binary
  did not reach a completion marker in 600 s (a further 120 s run printed nothing
  and was killed), so a simulator swap does not fix the runtime. Both Icarus 13.0
  (>1800 s per hole) and Verilator are dominated by the modeled 640-bit,
  6 MHz mailbox scan (about 107 us per frame), not by tool speed. The item stays
  blocked pending Icarus 14 or a deliberate, reviewed bench-cost reduction. Execution/reporting is complete for run 2
  (`make -k -j24 test`), but acceptance is still open: exit 2, 22 failing targets
  across the documented families, not only absent donor files. The default-PATH
  attempt remains a tool-discovery failure, not a regression pass. Use the
  current continuation card for the next bounded repair.

**Exit:** known defects have fresh RTL evidence, including negative controls;
the full default regression passes with legitimate receipts.

### Current implementation evidence (2026-11-14)

- C32 decoder + config export: Icarus 14.0-devel, 15/15 streams, report
  `build/runtime-conv-lab/decode-unit/iverilog-20261113T165649Z/report.json`.
- C32 unified dispatcher: Verilator 5.020, 2048 FP32 values checked against
  the pinned device BO, zero failures at 0.001 and zero exact-tail byte
  mismatches, report
  `/tmp/opencode/conv-c32-surface-add-exact-tail/corpus-report.json`.
- 18x18 unified dispatcher: Verilator 5.020, 4096/4096 halfwords bit-exact,
  report `/tmp/opencode/conv-18x18-replay/corpus-report.json`.
- Board lint: `PATH=/home/a/tools/oss-cad-suite/bin:$PATH make conv-board-lint`
  exits 0 under Verilator 5.055 after adding the missing frame-stage source;
  pre-existing warnings remain visible.
- FP32 standalone + board smoke: `tools/conv/run_conv_simple_fp32.py --simulator both`
  passes under Icarus and Verilator with complete 4096-byte BO checks; focused
  `make conv-board-test` passes the self-test and both LED polarities.
- Corpus denominator: `corpus_inventory_summary()` reads all seven manifests;
  142 entries = 123 READY + 18 BLOCKED + one engine-refused capture, of which
  116 are numeric-comparable and 8 are execution-only. The denominator regression
  compares those fields against the manifests rather than a constant.
- DMA testbench correction: the failing fixtures pin output bases `0x4000` and
  `0x5000`, while `tb_conv_simple_dma.sv` compared at `0x3000`, inside the weight
  BOs. After correcting that comparator, 5x5 still mismatched (`c45e` vs
  `c216`): trace showed the standalone front selected pixel 3 at tap 3 while
  the DMA front selected pixel 8. The fixture's pixel-3 data was present in the
  DMA input store, and source inspection found the cause: the DMA bench's
  geometry parameters were not forwarded into its DUT. The 5x5 core therefore
  used default `KW=3` and advanced from tap 2 to input pixel 8; the C16 core also
  silently used the default C4 packing. All geometry/packing parameters are now
  forwarded. Icarus 14.0-devel mode-0 focused replays now pass both captures:
  5x5 C4 at `0x4000` reads 256 input/3,200 weight halfwords and writes all 256
  output halfwords; 3x3 C16 at `0x5000` reads 1,024 input/4,608 weight
  halfwords and writes all 1,152 output halfwords. Both compare complete output
  BOs, error code 0, and use the fixture-patched command SHA recorded in
   `build/conv-dma-focused/`. The full negative/repeat matrix was running at this
   historical checkpoint; this is not a current process-status claim. The later
   C16 mode-7 pass is recorded in the baseline table. No RTL or oracle was changed
   for the bench correction.
- Case ledger: generated from all seven manifests; current unit tests confirm
  142 entries, 18 BLOCKED, 116 numeric-comparable and 8 execution-only, including
  the engine-refused entry. Captured command metadata distinguishes the 51
  declared executed QWORDs from 52 fetched QWORDs (one fetch-padding QWORD).
  Bundle-aware integrity accounting currently reports 1,096 observations, 1,045
  declared-hash/size matches, no within-bundle mismatches, and four
  cross-bundle `job.json` declaration divergences (two grouped tasks and two
  split-OC tasks); these remain explicit for reconciliation, not silently
  selected or overwritten.
- Unified render audit: the nine-page source profile passes the renderer's
  offline `check` with `PAGE_MASK=111111111` and RKOP included; receipt is
  `build/unified-image/check-post-sim-progress-20261114` (`VERIFIED_RENDER_ONLY`,
  source manifest SHA `83585a07210e516d06c4acbaf276817ecd5743118f4a3fa36dce14f20eaf4a29`,
  no Vivado, no bitstream, no hardware). Updated stale top comments to match the
  implemented RKOP page and nine-bit mask; this does not substitute for unified
  top dispatch/corpus simulation.
- Unified decode probes: the first run timed out because the probe-only RTL
  initial block printed PASS but never ended its free-running top simulation.
  Added `$finish` inside the `UNIFIED_TOP_PROBES` conditional only. Fresh
  page-mask plus probe tests pass: 8 tests under Verilator 5.055, 54.869 s.
  The unified mailbox scaffold test was not included in that rerun yet; it
  previously skipped under the default PATH because Icarus was not found.
- Mode 6: the real dual-endpoint runner passes under Verilator 5.055; report
  `build/dual-endpoint/verilator-20261113T170711Z/mode-6/report.json` binds the
  source/fixture hashes and records `hardware_accessed=false`; the current-top
  receipt-gate unit test passes.
- The source checkout has no `build/verif/host_guard/safe_run.sh`. The two
  Verilator dispatch replays and decoder replay were executed directly; they
  are not represented as guarded runs. No FPGA hardware was accessed.
- New FP32 contract regressions cover both registered output profiles, the
  per-channel/pixel surface span, output-BO size agreement and writer handshake
  wiring. This is focused source/RTL replay evidence, not complete unified-top
  qualification.
- Dispatcher output dumping now follows the stager's declared `out` buffer
  length. The fresh Verilator 5.055 sweep (`dispatcher-corpus-post-fix-20261114`)
   confirms complete-BO comparisons for all 7 runnable conv-simple cases; all
  pass, including the C32 FP32 untouched tail, C16 18x18 and C32 3x3 cases. The
  corrected 3x3 C4 case compares all 1,152 bytes and passes 576/576 halfwords
  exactly. Two READY INT8 cases remain explicit staging failures because the
  bias bank is unsupported; ten BLOCKED entries remain in the denominator.
  Report records source `054a3a3b`, Verilator 5.055, all seven manifest hashes,
  seeds, fixture hashes, commands and complete output lengths. It is not actual
  unified-top qualification.
- Actual unified-top Icarus gate passes: after EW ADD, ACK and rearm, the real
  top dispatches FDIV op 5 through slot 5 to the same EW page; eight directed
  `1.0/8.0` lanes equal binary16 `0x3000`, and both input blocks remain unchanged.
  It then ACKs/rearms and dispatches the captured INT16 ADD descriptor through
  slot 3. The first output line matches all 16 asserted source-oracle bytes and
  the initialized first input lines remain unchanged; this is a bounded masked
  top-level smoke, not a complete BO/family replay (the dispatcher sweep remains
  the full-BO test). Test:
  `tests.merged.test_unified_scaffold_bench.UnifiedScaffoldBenchTests.test_fdiv_and_ewint_descriptors_rearm_on_the_real_unified_top`,
  619.331 s, Icarus/vvp 14.0-devel (`s20260301-964-g3c970ad81-dirty`), source
  HEAD `054a3a3b4043556515773ed8afe6e747c0f8522b`. Staged inputs are READY
  fixtures `ew-fp16/fdiv_p1_n8` (bundle SHA
  `13b57f69c84cf3dbde59c27d5546220e683362f21abbe3595a2b4ab241767baf`) and
  `ew-int/int16_add_c8_w1`; no random seed is used. Neither smoke is a full
  six-family unified replay or physical/device differential.
- The focused Icarus first-case matrix's prior `rk_conv_array_core.sv` warning
  was implicit pruning of CACC lanes 8..15 at the fixed eight-lane FP16 output
  atom. The instance now declares `ATOMIC_K=8` and explicitly connects
  `arithmetic_values[255:0]`; this preserves the prior low-lane behavior and
  makes the truncation intentional. Fresh
  `PATH=/home/a/tools/oss-cad-suite/bin:$PATH python3 tools/conv/test_first_case.py
  --simulator iverilog` passes all 30 directed modes and the bus stability
  contract under Icarus/vvp 14.0-devel (`s20260301-964-g3c970ad81-dirty`), seed
  `0xc08c8a25`, source revision `054a3a3b4043556515773ed8afe6e747c0f8522b`;
  its compile log is warning-free. The companion source contract suite passes
  17 tests. A separate Verilator 5.055 devel run passes its 24 two-state modes
  (modes 11–16 are intentionally omitted) and bus stability contract with the
  same seed/source revision; its 88 recorded compile warnings remain visible,
  including the documented unused upper CACC lanes. The runner overwrites its
  top-level report when invoked once per simulator, but retains each dated run
  directory/logs. Neither focused run replaces the full regression.
- GEMM actual-top preflight is now bound to the capture manifest's actual schema:
  output BO allocation lives under `sizes.output_buffer_bytes`, while the
  source-declared written surface lives under `gemm_layout.output_bytes`. Both
  standalone and mixed runners previously addressed the BO extent under the
  wrong object; fixed before simulation and covered by a fixture-schema test.
  The admitted fixture declares exact comparison, so the top-level GEMM
  comparator now requires bit-identical FP32 bytes at zero tolerance (including
  signed-zero representation) and retains whole-BO tail-canary checks. Positive
  and negative controls cover surface mismatch, signed zero, unknown surface or
  tail bytes, and tail-canary changes. The standalone GEMM host timeout is 14,400
  seconds, above the measured 2,729-second unified-top conv mailbox replay; no
  RTL watchdog or numerical threshold was relaxed. Thirteen GEMM/mixed contract
  tests pass. The first standalone unified-top GEMM execution compiled, staged
  and completed its descriptor/engine work but failed the post-completion
  `RESULT_TASKS` check: `0x00020024` returned 0 instead of 1 after 2,204.004 s,
  before output dumping; failing receipt is
  `build/unified-image/unified-top-gemm-gemm_m2_n2_k1-20261113T230057Z/report.json`.
  A proposed fix changed the GEMM page to export the job controller's latched
  `result_tasks` instead of the one-cycle `core_done` count. The second actual-top
  replay still failed identically (`got=0`, `expected=1`) after 2,283.029 s;
  receipt `build/unified-image/unified-top-gemm-gemm_m2_n2_k1-20261113T234110Z/report.json`.
  Root cause is now isolated to two independent contract mistakes. The unified
  submission used START_AMOUNT=50, although `rk_cmac_nvdla_dma.sv` validates the
  GEMM body as 45 and fetches QWORDs 0..48; the complete raw captured BO remains
  50 QWORDs, with QWORD 49 zero padding. That caused DMA page error 0x07. The
  top also tied off GEMM's error/code lanes, so RKOP saw only the page's held IRQ
  and reported a false clean completion with zero tasks. GEMM now exposes the
  controller's latched error/code, and the unified top forwards them to RKOP.
  Staging metadata separately records `raw_bo_qwords=50` and
  `start_amount_qwords=45`; all 50 QWORDs are still staged and checked.
  Focused Icarus dispatcher tests pass: amount 45 gives task count 1 and the
  1,024-value numeric comparison passes (1,013 bit-exact; worst delta
  `1.907e-06`); malformed amount 50 against the same intact 50-QWORD BO produces
  dispatcher RESULT_CODE 7, ENGINE_ERROR_CODE 7 and RESULT_TASKS 0 with no DMA
  requests/writes. A reduced-cost actual-top run also passes amount 45 with
  page/bus/dispatcher counts all 1 at slot 1 after 13,150 cycles. The corrected
  amount-50 negative control also passes: page code 7, dispatcher code 7,
  forwarded ENGINE_ERROR_CODE 7 and task count 0 in 29 cycles. Hash-bearing
  receipt: `/tmp/opencode/unified-gemm-status-proof-20261114T010504Z/receipt.json`.
  The repeat-GEMM Icarus replay passes two same-page descriptors with the actual
  held page task/error outputs: two tests pass in 3.158 s. The focused GEMM test
  module passes all 13 tests; M1 and M2 numeric cases pass under available
  simulators. An initial M2 attempt reused a stale corpus binary built against
  the old amount ABI and failed; the test now compiles a fresh Icarus binary and
  passes the 1,024-value surface comparison at `1.907e-06` worst delta. The
  full-BO mailbox replay now passes at
  `build/unified-image/unified-top-gemm-gemm_m2_n2_k1-20261114T010048Z/report.json`:
  Icarus/VVP 14.0-devel, source revision `054a3a3b`, dirty-source hashes in the
  receipt, deterministic captured input, no hardware access, 50 raw command
  QWORDs and `START_AMOUNT=45`. It checked all 64 FP32 values in the
  256-byte device-captured output surface bit-exactly (zero delta) and verified
  all remaining 3,840 bytes of the 4,096-byte BO retain the canary; 626 checks,
  2,454 cycles, 3,968.948 s, exit 0. The first same-instance mixed-family run
  compiled but ended at the bench-wide 80 ms watchdog after 3,816.565 s wall
  time, with 293 checks. Its log shows EW, FDIV, ew-int, and conv pass markers;
  no pool pass/error marker appeared, and the pool/GEMM output dumps were not
  produced. Receipt:
  `build/unified-image/unified-top-mixed-six-family-20261114T020809Z/report.json`.
  This is a testbench aggregate-timeout failure, not evidence that the pool
  engine completed or failed. The corrected pre-selector mixed replay passed at
  `build/unified-image/unified-top-mixed-status-tag-20261114/report.json`:
  Icarus/vvp 14.0-devel, source revision `054a3a3b4043556515773ed8afe6e747c0f8522b`,
  16,215.034 s simulation time, no seed, and no hardware access. It ran seven
  jobs across six families on one top, including same-page GEMM rearm; all pass
  markers were present. Complete 4096-byte conv/pool/GEMM BOs were read. Conv
  had zero failures against the captured device BO at 0.001 tolerance and an
  exact untouched tail; pool had zero failures at its declared 0.0625 tolerance
  with exact tail (oracle provenance unspecified, not a device capture); GEMM
  and repeat each matched the 64-value/256-byte device surface bit-exactly and
  preserved the remaining 3,840 canary bytes. The receipt explicitly says
  `pool_selector_claim=none`, so it is pre-hardening evidence only.
  The band now captures an explicit page index on the RKOP pool-slot start
  pulse. Unified hardware binds page 0; the corpus bench binds its selected page.
  A sibling-page host-AW probe verifies AXI response routing can move while
  dispatch IRQ/error/code/task status remains selected. The focused selector
  suite passes 7/7 under Icarus and Verilator, including pooling numerics and
  malformed-amount negative control. The final-source corpus report is now
  complete at `build/unified-image/dispatcher-corpus-pool-selector-final-20261114/corpus-report.json`:
  45/57 manifest entries pass, but the configured sweep is explicitly incomplete
  (45/47 runnable, 10 skipped) and acceptance is false. It ran 2026-11-14
  12:51:47–12:54:29 UTC with Verilator 5.055 devel, Python 3.12.3, source
  revision `054a3a3b4043556515773ed8afe6e747c0f8522b`, and no source changes
  during execution. The report hashes the selector-bound sources, including
  unified top `2f9cff048357cce9327dc22b55a56996ea062e5e2ebc422f3491f19863848062`,
  pool band `7deb7be2ee2aa86c7bf04b43f292bc3a801a85ea7609bfa13f9d082390ae9e8c`,
  and pooling bench `d134d4f03521711cb0f3a124d47f98fb16cfec6223bf144cd443470aa547f016`.
  A fresh unified renderer check at `build/unified-image/check-pool-selector-final-20261115`
  also passes as `VERIFIED_RENDER_ONLY`: nine pages, `PAGE_MASK=111111111`,
  source manifest SHA `bbcf6c1458fdd3da81a5ec13a5bb8cdff804436a79ff214f64d21683ecf0b4f5`,
  Tcl SHA `e35f1723da1e2a7540582d06c0faa7b3394a603a4cfcefda2d150fa5cdd09663`;
  Vivado was not executed.
  The Image-B source list also elaborates with Icarus 14.0-devel using `-i`;
  that option leaves its board primitives (IBUF/BUFG/BSCANE2) unresolved, so this
  is syntax/elaboration evidence only. Ten Image-B profile/RTL contracts pass;
  the full 11-test module still has its known unrelated EW-int receipt-hash
  mismatch (`71d716…` expected versus current `141548…`), not silently refreshed.
  The selector-bound same-instance mixed replay has now passed at
  `build/unified-image/unified-top-mixed-pool-selector-final-20261114/report.json`.
  Icarus/vvp 14.0-devel, source revision `054a3a3b4043556515773ed8afe6e747c0f8522b`,
  dirty worktree, no seed, no hardware access, 16,400.443 seconds. All seven
  jobs across six families passed, including a second same-page GEMM submission;
  full 4096-byte conv, pooling, GEMM and repeat-GEMM BOs were read. Conv matched
  the device capture with zero failures at 0.001 and exact untouched tail;
  pooling had zero failures at 0.0625 with exact tail, but its oracle provenance
  remains unspecified; both GEMM output surfaces matched all 64 device-captured
  FP32 values bit-exactly and preserved 3,840 canary bytes. All pass markers are
  present, exit 0. Its explicit `pool_selector_claim=none` means it does not
  establish a raw-descriptor selector across pool pages: unified dispatch is
  fixed to page 0. The independent focused selector test covers sibling host-AW
  interference. Synthesis and hardware qualification remain open.
- A fresh PATH-qualified `make -j24 test` against the corrected worktree finished
  with exit 2 after 3,386.092 s. The unified-top scaffold EW/FDIV/ew-int rearm
  simulation passed; its independent conv first-case matrix, generated checks,
  and the other reported component tests passed. Remaining failures are external
  dependencies, not waived expectations: board-electrical evidence lacks the
  OpenTPU `ramtest.xdc`, `otpu.bit`, and `flash-programming-audit.json` under
  `/home/a/openTPU`; global-average raw-profile tests/runners lack
  `/home/fedora/rk3588/examples/expt/pooling.py`. The board tests reported three
  errors and one missing-file hash failure; five make targets involving the
  global-average donor failed. Full output:
  `/home/a/.local/share/opencode/shell/c66387cd29a6151bac334a5aac13a09fb1d509f2/sh_1d79e4ff7001dPsoWAeVeCFuZT.out`.
- Fixed generated page-0 pooling passed through the actual unified top:
  `build/unified-image/unified-top-pool-page0-20261113T221445Z/report.json`.
  Icarus/vvp 14.0-devel completed the captured raw 28-QWORD descriptor with
  ACK/rearm path, checked the complete 4,096-byte output BO, reported eight
  lanes, zero numeric delta at the declared `0.0625` tolerance, zero failures,
  and an exact untouched tail. The fixture manifest has `expected.bin` equal to
  `device_out.bin`, but labels the oracle provenance unspecified; the runner
  reports `oracle_is_device_capture=false`. Treat this as the pinned fixture
  replay, not independent device-oracle differential evidence. No raw-descriptor
  selector for pooling pages 1–18 is claimed; unified dispatch remains bound to
  page 0. Compile log retains Icarus `sorry` diagnostics; the simulation result
  itself passed.
- The first fixed-page-0 actual-top pooling attempt staged and compiled correctly
  (Icarus 14.0-devel) but its host runner killed `vvp` at exactly 1,800 seconds;
  the log contains only `TIMEOUT after 1800 seconds`, no simulator fatal, pass
  marker or output dump. This is an inconclusive timed-out simulation, not a
  pooling pass or demonstrated RTL failure; receipt:
  `build/unified-image/unified-top-pool-page0-20261113T214304Z/report.json`.
  Its full-BO mailbox workload stages and checks two 4 KiB BOs, so the runner's
  host allowance is now 14,400 seconds (the RTL watchdog and comparison policy
  are unchanged); the extended run above completed successfully in 2,683.742 s.

## 3. Close the remaining corpus gaps in development builds

- [ ] For each blocked conv case, distinguish malformed/incomplete submission,
  missing oracle, unsupported geometry, multi-task scheduling, and arithmetic
  or memory-layout defects. Pin the exact required work in the case ledger.
- [ ] Implement the two INT8 bias paths only after documenting register fields,
  signedness, accumulation/conversion, overflow behavior and bias BO access.
- [ ] Implement required grouped/split/linked-task behavior from original
  descriptors where the ledger requires it; isolated task passes do not qualify
  a multi-task parent job.
- [ ] Resolve pooling skips and any remaining EW/GEMM/FDIV coverage gaps under
  the same rules. Establish actual reasons rather than treating skips as passes.
- [ ] Use focused engine simulation and small builds to repair each defect;
  retain meaningful malformed-command, memory-fault and bounds controls.

**Exit:** every required case passes its engine path with a justified oracle.
Missing RK3588 captures requiring accelerator execution need separate specific
authorization; the diagnostic SSH target is read-only by default.

## 4. Prove the complete unified design before place-and-route

- [x] Audit `fpga/unified/` and the unified source profile: nine-bit page mask,
  non-overlapping address map, real retained engine instances, descriptor fetch,
  operation dispatch, all BO apertures (including bias), pooling page selection
  and status/error paths. Evidence: `docs/UNIFIED_IMAGE_AUDIT.md`; the hole
  SLVERR path stays unproven until the Icarus scaffold bench can finish.
- [x] Ensure the corpus bench exercises the same unified top/source selection
  and command-processor path used for synthesis. Extend separate EW/FDIV runners
  into this path if their current benches bypass it. Evidence: the 47-case
  corpus and the EW/FDIV/ew-int cases were replayed on the synthesized
  `0aaa72a1…` image through the unified RKOP path, not on page-local benchtops.
  The Icarus unified scaffold bench remains the only skipped path (timeouts).
- [x] Compare complete BOs, including padding, gaps, aliases and untouched bytes;
  use declared masks only where the contract genuinely leaves bytes undefined.
  Evidence: pooling compares all 4096 bytes including page-7's gap and index;
  conv compares the full BO and the untouched C32 tail; GEMM compares its
  device-captured surface and requires the remaining BO bytes to preserve the
  test canary exactly; ew-int compares declared lanes and their masks.
- [x] Run all six families on one compiled unified configuration, plus mixed
  operation sequences without re-elaboration or image changes. Check repeated
  jobs, ACK/rearm, required links, backpressure, error recovery and stale-state
  isolation between engines. Evidence: `a64e2a27` six-operation suite (41/41
  checks) and the 47-case corpus on the same load; `gemm_repeat`, `fdiv_rearm`,
  RKOP refusal and the sticky-error path are covered.
- [x] Regenerate the complete corpus report in a fresh evidence directory. Bind
  source/fixture hashes, tools, seeds, command lines, result codes and actual
  comparison counts; retain historical partial reports. Evidence:
  `build/board-prep/20261216T114947Z-corpus-a64e2a27/report.json` binds the
  source manifest `a64e2a27…`, bitstream `0aaa72a1…`, per-oracle SHA-256,
  staging command lines and exit codes, tool paths, 47 comparison records and
  the 7 skips with reasons. The fixtures are deterministic, so there is no RNG
  seed to record; earlier partial receipts under `build/board-prep` are retained.
- [ ] Review changed RTL and integration again, fix findings, and rerun affected
  checks plus final unified coverage after the last source change.

**Exit:** zero unresolved required cases on the unified RTL; current regression
passes; review findings closed. Engine-only or C++ numeric tests do not satisfy
this gate.

## 5. Build and qualify the single deliverable bitstream

- [x] Freeze final RTL/IP/constraints and render/check a fresh package with
  `tools/merged/vivado_merged_image.py --profile unified`.
- [x] Run its `synth --profile unified --execute --out <fresh-package>` flow,
  using `RK_CONFIRM_BOARD=YPCB_00338_1P1`, `RK_CONFIG_VOLTAGE=1.8`,
  `RK_CFGBVS=GND`, `RK_LED_ACTIVE_LOW=0`, `RK_EMIT_BITSTREAM=1`, and the fresh
  `inputs.json` value for `RK_MERGED_SOURCE_SHA`.
- [x] Record actual Vivado version and full invocation. The prior environment
  had Vivado 2026.1 and no `build/verif/host_guard/safe_run.sh`; reconcile stale
  workflow documentation and record actual execution, never invented guard
  evidence. Run long jobs in the background, one memory-heavy job at a time.
- [x] Require resource fit, required-page retention, fully routed design and
  passing setup/hold/pulse, CDC/reset, DRC and electrical gates. Fix measured
  failures without weakening constraints or dropping required engines.
- [x] Verify source hashes before/after, checkpoint lineage, bitstream SHA-256,
  USR_ACCESS and build report. Publish one source-bound release package with
  the unified simulation report and remaining limitations.

**Exit:** a fresh accepted unified bitstream. Old disp9 timing does not qualify
modified sources; bitstream emission alone does not establish FPGA execution.

## 6. Qualify all examples on that exact FPGA image

- [x] Obtain explicit volatile-load authorization and audit the actual YPCB
  target, cable, DNA/IDCODE, board configuration, ownership and exact image hash.
  Evidence: target serial `80802026a77a01` / Platform Cable USB II, IDCODE
  `23751093`, part `xc7k480tffg1156-2`, image `0aaa72a1…`, `USR_ACCESS`
  `a64e2a27`, `PROGRAMMED 1`; `flash_written=false`.
- [x] Load SRAM only under that authorization. Verify identity and transport,
  then run a bounded smoke for every operation family. Evidence: six-operation
  suite `build/board-prep/20261216T115957Z-sixop-a64e2a27/report.json`
  (41/41 checks, conv/pool/gemm/ew-fp16/ew-int/fdiv, `bridge_clean_quit=true`).
- [ ] Execute the entire case ledger through the real example/backend final
  encoder and unified descriptor submission path. Transport-only BO relocation
  is allowed; host numerical/layout repair is not.
- [x] Run mixed-family and repeated workloads on the same loaded image; collect
  complete BO readbacks and completion/error records. Compare under the same
  policies used in simulation and investigate every discrepancy. Evidence: the
  47-case corpus interleaves five families in one session and the six-operation
  suite adds `gemm_repeat` and `fdiv_rearm` on the same load.
- [x] Archive physical results bound to image/source/target hashes and tools.
  Any RTL fix returns to affected simulation, final unified coverage and a fresh
  build before renewed physical qualification. Evidence: both receipts carry
  bitstream SHA-256, source manifest `a64e2a27…`, target serial, tool paths and
  per-case oracle hashes.

**Final done:** all required example cases pass on the same accepted unified
bitstream, without per-family reprogramming or CPU fallback, with reproducible
source, simulation, build and physical receipts. No flash action is included.

## Immediate execution order

Use Tasks A–F in the handoff at the top of this file:

1. **Done: A** — reconcile case records. Inventory triage is complete; no
   unsupported case was promoted to passing.
2. **Done: B1 disposition** — pooling selection remains fixed to page 0 because
   no raw-descriptor selector is evidenced.
3. **Done: B2 source review only** — INT8 remains unsupported pending missing
   device/arithmetic/layout evidence; do not add an arbitrary bias aperture.
4. **Done (bounded): C** — the sequencer-error reporting gap and actual-top
   negative coverage are implemented, focused checks pass, and the
   same-instance mixed replay on the current source is recorded at
   `build/unified-image/mixed-qwen-20261114T212208Z/report.json` (SHA-256
   `e9f0da5446b0b9ec8621f1c1a82b62ff14a5550b661fba37ba5d5a7e9fa3f56d`, PASS);
   the restart-card checklist is satisfied and C closes.
5. **B3 / D** — resolve other required case gaps and remaining
    receipt/dependency failures; pass required regression. D's
    jobserver-propagation family is CLOSED (run-5 gate at -j8 PASS); Task D
    remains open solely on documented missing external artifacts (blockers,
    not waivers). Do not restart completed Task C by default.
6. **Done: E** — final-source unified simulation and coverage evidence
   refreshed at rev `32561686`: mixed-top `PASS_BOUNDED_SIX_FAMILY_MIXED_TOP`
   (`build/unified-image/mixed-20261115T172946Z/report.json`, SHA-256
   `469941ad881782de1d3c1b989178ad348d9c8bec81b1c9d4c755dddcc213dfd3`),
   corpus 45/57 PASS-state re-confirmed on pinned 5.048, profile check
   `VERIFIED_RENDER_ONLY`; see the Task E launch checkpoint.
7. **F** — build after simulation gates close; qualify hardware after explicit
   authorization and target audit.

The selector-bound mixed replay and partial corpus review remain valid only for
their saved source hashes. The fresh current-source replay completed in
`build/unified-image/mixed-qwen-20261114T212208Z/` (PASS, report SHA-256
`e9f0da5446b0b9ec8621f1c1a82b62ff14a5550b661fba37ba5d5a7e9fa3f56d`); the earlier
interrupted attempt (`unified-top-mixed-sequencer-result-20261115/`) remains a
historical non-result. No Vivado build or hardware action occurred.

## Documentation-review checkpoint — 2026-11-15

- **Task:** review continuation TODOs and reconcile current versus historical
  instructions at source revision `4be99dad8f362b20b41bff5cc8a9ad3419614c44`.
- **Changed file:** `plan.md` only. Marked Task D open, retired the completed
  Task C restart card from active instructions, corrected stale regression
  summaries, qualified causal claims, and made the next jobserver task explicit.
- **Review inputs:** `README.md`, `docs/INTERFACE.md`,
  `docs/REVIEW_AND_PLAN.md`, this plan and the recorded run-2 inventory.
  Commands: `git status --short`, `git rev-parse HEAD`, `git diff --check`,
  `make generated-check`; targeted text searches and diff review.
- **Checks:** `git diff --check` and `make generated-check` PASS.
  The full regression was not rerun for this documentation-only update;
  its latest recorded result remains exit 2.
- **Evidence scope:** documentation review only; no new simulation, controlled
  baseline comparison or independent revalidation of saved receipts. Historical
  pass/fail/skip counts above are unchanged. No hardware action or Vivado build.
- **Remaining blockers:** Task D's failing regression and dependencies; B3
  required-case gaps; final unified coverage, build and physical qualification.
- **One next action:** diagnose and repair the jobserver-propagation family
  using the current continuation card; validate before claiming any target fixed.

## Jobserver repair checkpoint — 2026-11-15

- **Scope:** first representative target, `ddr-dual-controls`; the other
  eleven targets are not yet repaired or revalidated.
- **Reproduction:** `PATH=/home/a/tools/oss-cad-suite/bin:$PATH make -j2
  ddr-dual-controls` exited 2 before the repair. Log:
  `build/jobserver-review-20261115-r1/baseline.log`; receipt:
  `build/ddr-dual-controls/20261115T062933750695Z/report.json`.
  `csr_verilator_compile.stderr.log` contains exactly the nested make
  "jobserver unavailable: using -j1" warning.
- **Repair:** recursive Makefile recipe plus explicit advertised jobserver
  descriptor forwarding in the Python subprocess boundary, via
  `tools/jobserver.py`. The runner binds the helper hash in its receipt.
  Strict diagnostic gates are unchanged. The recipe echoes rather than
  executes the runner during `make -n`.
- **Focused result:** identical `make -j2 ddr-dual-controls` command PASS,
  log `build/jobserver-review-20261115-r1/repaired.log`, receipt
  `build/ddr-dual-controls/20261115T063027901951Z/report.json`,
  status `PASS_DUAL_CONTROL_BENCHES_ONLY`; Verilator compile stderr is empty.
  Both runs use Verilator `5.055 devel rev v5.054-205-gf536f24e7 (mod)`.
  Receipts bind runner/RTL inputs, deterministic seed and simulator versions;
  this is control-only simulation, not hardware or numerical qualification.
- **Checks:** `python3 -m unittest tests.test_jobserver -v` PASS 5/5,
  including actual child-process pipe inheritance and rejection of closed
  advertised descriptors. `make -n -j2 ddr-dual-controls` prints/echoes the
  runner without running it. `make generated-check` passed as a prerequisite
  of the focused repaired run; `git diff --check` PASS.
- **Source state:** edits atop `4be99dad`; modified `Makefile`,
  `tools/ddr/run_dual_controls.py`, `plan.md`; added `tools/jobserver.py` and
  `tests/test_jobserver.py`. Existing documentation edits preserved.
- **Required regression:** launched `PATH=/home/a/tools/oss-cad-suite/bin:$PATH
  make -k -j1 test` in background job `sh_1dde836e8001jaILiadUOpjCVv`,
  log `build/jobserver-review-20261115-r1/make-test-k-j1.log`. Result pending;
  keep tested sources unchanged until completion. Serial target scheduling
  avoids concurrent memory-heavy targets; this run does not validate jobserver
  propagation for the eleven unrepaired targets.
- **Next action:** collect this regression's completion and record every
  failure/skipped recipe command, then trace and repair the remaining eleven
  targets, preserving process ownership and source-hash coverage. Validate each
  under parallel make; do not infer their success from the single-target result.

## PERST divergence root-cause checkpoint — 2026-11-15

- **Symptom:** `host-pcie-components-test` fails under Verilator at
  `tb_pcie_source_health.sv` line 132 (`CHECK_FAIL PERST assertion invalidates
  health while UI clock stopped`, t=22052 ns); Icarus four-state passes all 43
  checks. The failing check is one of the 34 contract checks the original
  Verilator baseline passed, so this is tool-behavior drift, not a new bench
  expectation.
- **Instrumented repro (scratch, `/tmp/opencode/pcie-perst-repro`):** at the
  instant 1 ns after `pcie_axi_aresetn=0` with the UI clock stopped, Icarus
  shows `available_reset_n=0, available_ui=0, source_healthy=0`; Verilator
  shows all of them still 1. A non-port probe variable written the same way
  updates correctly in Verilator; port-connected `pcie_link_up`/
  `pcie_axi_aresetn`/`bridge_ready_ui` writes do not.
- **Root cause (proven in generated C++, Verilator 5.055 devel rev
  v5.054-205-gf536f24e7 (mod)):** those three TB `logic` signals (declared
  with `=1`, each driving one instance `input wire` port) are compiled as
  strong-driver nets. `eval_static` installs the declared initial value as a
  permanently enabled driver slot (e.g. `pcie_link_up__strong__en0/out0 = 1/1`);
  the initial-block coroutine's blocking assignments write a *different*
  driver slot (`en1/out1`) and never disable the initial-value slot; net
  resolution ORs all enabled slots, so the initial 1 masks every write.
  `ui_clk`/`pcie_clk` (initial 0) and plain variables (`joint_reset_n`,
  `pcie_clock_run`, `probe`) are unaffected — OR with 0 is identity. RTL
  `available_reset_n` reads the same masked net, so its `negedge` never
  occurs while the UI clock is stopped. This is a Verilator codegen defect:
  a variable's initial value is not a continuous driver under IEEE 1800.
  Generated-code evidence: `obj_repro/Vtb_pcie_source_health___024root__0__Slow.cpp`
  (`eval_static` slot installs) and `Vtb_pcie_source_health___024root__0.cpp`
  (coroutine slot writes at lines 662/687, net OR at 128-147, DUT
  `available_reset_n` consuming the OR).
- **Validated workaround (not yet applied to repo sources):** remove the
  declared initializers from the three signals and assign 1 procedurally at
  the start of the main initial block (identical time-0 semantics). Under the
  same Verilator build: `PASS_SOURCE_HEALTH checks=34` (exact contract count),
  PERST check passes (`available_reset_n=0, available_ui=0` after the pulse).
  Icarus re-verified 43/43 on all four clock-ratio configs; the remaining
  three Verilator configs are being swept. No RTL change, no check removed or
  weakened, no gate edited.
- **Decision:** treat as a pinned-tool defect in the 5.055-devel drift family,
  distinct from warning re-baselining. Resolution priority after the running
  regression exits: (1) restore the pinned Verilator 5.048 (v5.048 tag build
  at /home/a/tools/verilator-5048; see the MULTIDRIVEN tool-drift checkpoint
  below) and rerun the full `host-pcie-components-test` target (4 ratios × 2
  simulators + 5 invalid cases + DMA) under it for fresh receipt evidence —
  the bench stays byte-identical to the crosswalk pin, nothing is re-pinned;
  (2) only if that restoration cannot be completed, apply the W1 two-line
  bench change, update the crosswalk `sha256` pin for
  `health_functional_bench`, and rerun the same full target for fresh receipt
  evidence.

## MULTIDRIVEN tool-drift checkpoint — 2026-11-15

- **Symptom (run-2 evidence, `build/full-regression/20261115T034330Z/make-test-k.log`):**
  - `lint` (Makefile:522, `verilator --lint-only -Wall --top-module ypcb_ew_startup_top $(STARTUP_DEMO_RTL)`, no `-Wno-fatal`): 3 new `%Warning-MULTIDRIVEN` → `make: *** [Makefile:522: lint] Error 1`.
  - `rtl-test` (Makefile:118, `tools/run_rtl.py` tb_dma_demo Verilator build): 1 new `%Warning-MULTIDRIVEN` on `watchdog` → `tb_dma_demo_build: command failed (1)` → `make: *** [Makefile:118: rtl-test] Error 1`.
- **Classification (source review, all four false positives on qualified sources):**
  - `fpga/ypcb_ew_startup_top.sv:21` `heartbeat`: one `initial` (line 15) + one `always_ff` (lines 20-23).
  - `rtl/rk_startup_reset.sv:26,27` `release_pipe`/`rst_n`: one `initial` (lines 17-22, also carries the $fatal parameter check) + one `always_ff` (line 24+).
  - `rtl/rk_ew_dma_demo.sv:50` `watchdog`: single RTL `always_ff` writer; the second "write" is the TB directed-fault `force dut.watchdog` / `release dut.watchdog` at `tests/tb_dma_demo.sv:88-89`.
- **Minimal repros (scratch, `/tmp/opencode/multidriven-min/`):** `t1.sv`/`tb1.sv` (initial+always_ff) and `t2.sv`/`tb2.sv` (force/release on always_ff variable) — the installed 5.055 devel flags both generic patterns under `--lint-only -Wall`; both patterns are IEEE 1800-legal and passed the pinned 5.048 (historical receipts, e.g. `verification/runs/2026-09-21-db97404570f5/rtl_report.json`).
- **Tool situation:** the qualified contract is "source-pinned Verilator 5.048" (`docs/BACKEND_RUNTIME.md:156`; receipts record `Verilator 5.048 2026-04-26 rev vUNKNOWN-built20260426`). The linuxbrew 5.048 install is gone from this machine; `/usr/bin/verilator` is Debian 5.020 (insufficient for the default regression per the same doc); the oss-cad-suite 2026-11-11 release bundles 5.055 devel (mod), which the recent explicit-`PATH` runs used (shadowing hazard documented in `/home/a/tools/TOOLCHAIN.md`).
- **Decision:** restore the pinned 5.048 rather than suppress or re-baseline the non-pinned 5.055 tool. Build from git tag `v5.048` (commit `d0aa828c217410fffc73d92077b6f4f54830357c`) into `/home/a/tools/verilator-5048` (source `/home/a/tools/verilator-5048-src`, build log `/home/a/tools/logs/verilator-5048-build.log`). Build prerequisites (no root): flex 2.6.4, bison 3.8.2, m4 1.4.19, libfl2 extracted from Ubuntu noble .debs (`apt-get download`) into `/home/a/tools/flex-bison`; bison needs `BISON_PKGDATADIR=/home/a/tools/flex-bison/usr/share/bison` and its user-local copy had its single hard-coded `/usr/bin/m4` path patched to `/tmp/m4x/m4` (real m4 copy; original preserved at `bison.orig`) because bison does not search PATH for m4.
- **Consequence if the 5.048 build validates:** no suppression, no RTL/TB edits, no crosswalk re-pin — both the MULTIDRIVEN and PERST families close on the pinned tool; W1 remains the validated fallback for PERST only.
- **Pending validation:** version string; the two minimal repros under 5.048 (expect no MULTIDRIVEN); then, after the running regression exits, fresh receipts for `lint`, `rtl-test` and `host-pcie-components-test` under the 5.048 PATH before counting either family closed.
- **Validated (2026-11-15):** pinned build reports exactly `Verilator 5.048 2026-04-26 rev v5.048`; fresh 5.048 receipts PASS: `host-pcie-components-test` → `build/verilator-5048-validation/host-pcie-components-autotools-20261115T092542Z.log`; `lint` → `lint-20261115T093318Z.log`; `rtl-test` → `rtl-test-20261115T093318Z.log` (autotools build, `BUILD_EXIT=0`, source tag `v5.048` commit `d0aa828c217410fffc73d92077b6f4f54830357c`, build log `/home/a/tools/logs/verilator-5048-build-autotools.log`). The PERST and MULTIDRIVEN families are closed on the pinned tool; 5.055 is not re-baselined.

## Jobserver v2 repair, run-3 baseline and -j2 validation checkpoint — 2026-11-15

- **Scope:** repair the run-2 jobserver-propagation family (inventory item 2) with bounded changes, validate every affected target under `-j2` with the pinned 5.048 PATH prefix, record the run-3 serial baseline, the DDR manifest re-pin, the retained-mailbox 5.048 re-pin, the conv-first-case timeout measurement and the missing-artifact blockers. No RTL changes; no check, timeout or diagnostic gate weakened; no failure waived.
- **Mechanism (confirmed by probe + run-3, `/tmp/opencode/jobserver-probe/`):** under a parallel parent make, a non-`+` recipe line gives the child `MAKEFLAGS` containing `--jobserver-auth` while the jobserver fds are CLOEXEC-closed. A nested `make` spawned inside the runner then prints `make[1]: warning: jobserver unavailable: using -j1` (rejected by the strict stderr/warning gates), and `jobserver_fds()` raises EBADF. Invariants: (1) any recipe line that (transitively) calls `jobserver_fds()` must be a `+` line; (2) any nested `make` spawned inside a runner must be given `pass_fds=jobserver_fds()`.
- **v2 repair (applied; zero RTL changes):**
  - `pass_fds=jobserver_fds()` + import at the direct Popen sites: `tools/owned_process.py:87` (covers the nine `run_owned` callers), `tools/run_cmac.py:32`, `tools/run_rtl.py:54`, `tools/tinystories/run_memory.py:25`, `tools/ddr/run_capacity_parent.py:179`, `tools/backend/run_layout.py:104`, `tools/ddr/run_dual_controls.py:68`.
  - New `tools/jobserver.py`: fstat-validated jobserver fd lookup (EBADF is an error, never silent); new `tests/test_jobserver.py` (5/5 OK).
  - Receipt-list bindings add `tools/jobserver.py` to the before/after source-hash sets in 11 runner files (13 lines; `run_frame_mailbox` and `run_whole_reset_control` carry explicit before+after pairs, `run_pcie_components` binds via a module constant; e.g. `tools/ddr/run_whole_reset_control.py:159`/`:234`).
  - Twenty Makefile recipe lines prefixed with `+$(if $(findstring n,$(firstword -$(MAKEFLAGS))),echo ,)$(PYTHON)` (21 total including the pre-existing reference line 584).
  - Apply-script bug found via `make -n -j2` and fixed in-repo: the v2 script's Makefile edit used `line[2:]`, stripping the tab and the `$` (20 lines became `…echo ,)(PYTHON) tools/…`, a `+` line executes even under `-n`, so `sh` errored before harm); fixed `echo ,)(PYTHON)` → `echo ,)$(PYTHON)` (exactly 20 sites). The `/tmp/opencode/jobserver-v2/apply_jobserver_v2.py` script still contains the bug and its Makefile section must not be re-applied.
  - Post-repair gates: `tests.test_jobserver` 5/5 OK; `make generated-check` OK; `git diff --check` clean; all 18 `make -n -j2` dry-runs OK.
- **Nested-make audit (the 14 runner files behind the 18 validated targets):** the only nested `make` spawn is `tools/ddr/run_dual_host_npu.py:278` (`make -C obj -f V<TOP>.mk -j2`), routed through the local `run()` → `run_owned` → `pass_fds=jobserver_fds()` (owned_process.py:87) — covered, no new fix. All other `make` mentions are `make --version` queries or `shutil.which` lookups; the four direct-spawn runners (`run_cmac`, `run_rtl`, `run_layout`, `run_capacity_parent`) spawn no `make` at all (iverilog/verilator/vvp/c++ only).
- **-j2 per-target validation (18 targets, one at a time):** driver `/tmp/opencode/jobserver-v2/j2_validation.sh`; PATH prefix `/home/a/tools/verilator-5048/bin:/home/a/tools/oss-cad-suite/bin`; fresh logs `build/jobserver-review-20261115-r1/<target>-j2.log`; summary `j2-validation-summary.txt`.
  - 15 targets rc=0 with zero `jobserver unavailable` warnings: `cmac-test`, `tinystories-memory-test`, `host-frame-mailbox-admission-test`, `host-transport-epoch-test`, `ddr-capacity-parent-controls`, `host-pcie-bridge-reset-test`, `host-pcie-components-test`, `ddr-dual-host-npu-test`, `host-frame-owner-test`, `host-frame-frontend-test`, `ddr-session-quiet-test`, `host-frame-mailbox-test`, `backend-layout-test`, `cmac-four-state-test`, `rtl-test`.
  - `host-retained-mailbox-test` rc=2 (expected): contract pinned `rev vUNKNOWN-built20260426`, the pinned 5.048 tool reports `rev v5.048`. Re-pin applied below; fresh run PASS.
  - `ddr-whole-reset-control-test` rc=2 (new; v2 apply miss): snapshot-scope defect below; fixed; fresh run PASS.
  - `host-pcie-actual-converter-test` rc=2: `Provide --vivado-root or set RK_VIVADO_ROOT; no absolute path is built in` — raised at argument resolution, before any spawn, so no jobserver chain was exercised. Out of gate: not in the `test` aggregate (Makefile:56-96). A Vivado install exists at `/home/a/AMD/2026.1/Vivado` (shim `/home/a/.local/bin/vivado`), but the runner requires an explicit root and the default plan is `--simulator both` (includes an xsim leg); its spawn chain is structurally covered (all commands via `run_owned`, owned_process.py:87). Recorded as out-of-gate/missing-dependency, not waived; no xsim run launched as part of this card.
- **host-retained-mailbox re-pin + fresh PASS:** contract `tests/host/retained_mailbox/source-contract.json:126`, single string: `verilator_version_required` `Verilator 5.048 2026-04-26 rev vUNKNOWN-built20260426` → `Verilator 5.048 2026-04-26 rev v5.048` (exact string the pinned tool reports; the check is exact equality at `run_retained_mailbox.py:222-224`). Fresh run (5.048 prefix, `-j2`): rc=0, zero jobserver warnings, log `build/jobserver-review-20261115-r1/host-retained-mailbox-test-repin-rerun.log`; report `build/retained-mailbox-native-v1/20261115T121952752999Z/report.json` status `PASS_RETAINED_MAILBOX_BOTH_NATIVE`; verilator sha256 `7550862b9b1b41aa6aadb60b6c793f1e796a3ccb5ef18375d834b7a13f39efeb`; marker `PASS retained mailbox warm-reset checks=55 ui_startup_edges=65 sys_startup_edges=65 normal_successes=2 backend_accepts=2 sys_identity_reads=1 sys_control_accepts=1 held_denials=1`; warning-policy baselines (iverilog_compile: 1 timescale line; verilator_lint/build: 10× PROCASSINIT) matched the fresh 5.048 evidence.
- **ddr-whole-reset-control snapshot-scope defect (v2 apply miss) + fix:**
  - Symptom: `-j2` run rc=2 `FAIL_PROVENANCE_OR_CLEANUP` although both simulations PASSed (iverilog 369 checks, verilator 329 checks). Report `build/ddr-whole-reset-control-native-20261115T120030.675248Z/report.json`: before snapshot 6 keys vs after snapshot 5 keys; only-in-before = `tools/jobserver.py`.
  - Root cause: the v2 receipt binding added `ROOT/'tools/jobserver.py'` to the `inputs` list at line 159 (inside `main()`), but the module-level `finally` after-snapshot at line 234 kept the 5-tuple literal (module scope cannot see `main()`'s local `inputs`), so every post-binding run mismatches 6-vs-5 keys.
  - Receipts prove run-2 (`…T034504Z`) and run-3 (`…T112243Z`, run-3 log line 3297) PASSed 5/5 before the binding; the `-j2` failure is the binding miss, not a real source mutation.
  - Fix: line 234 after-tuple extended to the 6-tuple `(RTL,BENCH,INVALID,RUNNER,OWNED,ROOT/'tools/jobserver.py')`. (First fix attempt referenced `inputs` → `NameError` at module scope; observed in the background rerun's console output — the `…-repin-rerun.log` that would have held the traceback was overwritten by the subsequent successful run, so the NameError is evidenced in the session record only.)
  - Fresh run (5.048 prefix, `-j2`): rc=0, zero jobserver warnings, log `build/jobserver-review-20261115-r1/ddr-whole-reset-control-test-repin-rerun.log`; receipt `build/ddr-whole-reset-control-native-20261115T122135.585596Z/report.json` status `PASS_WHOLE_RESET_CONTROL_ICARUS_VERILATOR_REQUIRES_INTEGRATION_REVIEW`, `sources_unchanged: true` (6/6), `all_owned_groups_stopped: true`.
- **Run-3 serial baseline (`make -k -j1 test`):** log `build/jobserver-review-20261115-r1/make-test-k-j1.log` (3415 lines, exit 2, ~5.5 h). Zero `jobserver unavailable` warnings (trivially true under `-j1`; the `-j2` validation above is the real check). model-test: `Ran 431 tests` (= 426 + the 5 new `tests/test_jobserver.py`), same 1 FAIL + 4 ERROR missing-artifact set as run-2. The 8 failing targets are all mapped to known families: `board-electrical-evidence-test` (missing donor `ramtest.xdc`), `model-test` (missing artifacts), `lint` (5.055 `%Error: Exiting due to 3 warning(s)`, closed on 5.048 per the tool-drift checkpoint), `host-jtag-preparation-test` (`dna_port None` + missing artifacts), `ddr-host-controls` (pre-DDR-fix `Expected 83 ordered framework HDL inputs`), `host-pcie-components-test` (5.055 run fail, closed on 5.048), `host-retained-mailbox-test` (5.055 version, closed by 5.048 + re-pin), `ddr-dual-host-npu-test` (pre-DDR-fix `ProfileError: Changed HDL input`). `conv-first-case-test` PASSed under `-j1` (60 s cap not hit).
  - Timeline record (file mtimes): `tools/jobserver.py`/`tests/test_jobserver.py` created 14:30 during run-3 — inert to the make graph (nothing referenced them until the v2 apply); only effect: model-test count 426→431. Run-3 log ended 19:23:27; v2 Python edits 19:31:04; Makefile `$`-fix 19:34:13 — no make input changed while a make job ran.
- **DDR manifest re-pin (validated earlier this session, receipts in `build/jobserver-review-20261115-r1/*-ddr-fix.log`):** 7 manifest hash re-pins + 2 frontend pins + two stale `"bytes": 9679` rows removed + whitelist 83→85 (`tools/ddr/framework_profile.py:32`, `framework_factored_profile.py` 3 sites) + `tests/ddr/framework_profile/test_profile.py` count updates (8 sites, tail list 15→17, pair inserted before `rk_ppu_pool_raw_dma.sv`; `expected_count=70` negative test kept red). Fresh PASS: `ddr-host-controls` rc=0 (17/17 unittest OK), `ddr-dual-host-npu-test` rc=0 (`PASS_ACTUAL_NPU_DUAL_HOST_NATIVE_ONLY`), `ddr-dual-controls` rc=0 (`PASS_DUAL_CONTROL_BENCHES_ONLY`, receipt `build/ddr-dual-controls/20261115T112927698320Z/report.json`).
- **conv-first-case timeout (measured; decision pending run-4):** steady-state vvp mode-0 wall = 17.47 / 17.88 / 18.27 s (three runs of the run-3 binary `build/convolution-first-case/iverilog-1794740931807620239/sim_conv`, same fixture, `+MODE=0`); marker `PASS CONV_C8_H5_W5_OC8 mode=0 seed=c08c8a25 commands=54 reads=264 writes=200`. The per-mode cap is 60 s in `tools/conv/test_first_case.py:191` (compile cap 600 s at line 174; `run()` default 180 s at line 68; 29 modes at lines 142-143). Run-2's 60 s `TimeoutExpired` under `-j24` is therefore load-induced (steady state ~18 s/mode). Decision after run-4: if `conv-first-case-test` PASSes under `-j24`, the 60 s cap stands unchanged (no weakening); if it fails again, reproduce under controlled load before any cap change (recommended-action item 5), preserving every RTL watchdog and numerical/negative check.
- **Missing external artifacts (re-verified 2026-11-15, all still MISSING — blockers, not waivers):** `/home/a/openTPU/bitstreams/ch1-pcie-2gb/evidence/flash-programming-audit.json`; `/home/a/openTPU/bitstreams/ch1-pcie-2gb/otpu.bit`; `/home/a/openTPU/boards/ypcb-00338/ramtest/ramtest.xdc` (blocks `board-electrical-evidence-test`); `build/verif/frozen_hashes.json` (no producer in repo; part of model-test's 4 ERROR set); `build/jtag-dual-image/20261109T160627Z/implementation/rk_jtag_dual.bit` (with missing `P1-SUMMARY.md` and `dna_port None`, blocks `host-jtag-preparation-test`). These keep the three artifact-bound failures expected in run-4; recovery requires authentic pinned sources (recommended-action item 6).
- **Run-4 gate (the Task D passing-regression gate):** command `PATH=/home/a/tools/verilator-5048/bin:/home/a/tools/oss-cad-suite/bin:$PATH make -k -j24 test` (background; fresh log under `build/full-regression/<stamp>/make-test-k-j24.log`). Acceptance: every failure ⊆ the missing-artifact set above (`board-electrical-evidence-test`, `host-jtag-preparation-test`, `model-test`), zero `jobserver unavailable` warnings anywhere, zero 5.055-related failures. Any new failure is a new finding to diagnose and record, never waived, filtered or re-baselined.
  - Result: **RECORDED (run-4 complete, `make -k -j24 test` rc=2; log `build/full-regression/20261115T123021Z/make-test-k-j24.log`, 3626 lines).** Seven make-level failures, all accounted for — zero unknown/filtered, zero `jobserver unavailable` warnings, zero 5.055 mentions.
    - **Expected missing-artifact set (3):**
      - `board-electrical-evidence-test` (Makefile:159, Error 1): 3 ERROR + 1 FAIL in `tests.test_board_electrical_evidence` — missing `flash-programming-audit.json`, `otpu.bit`, `ramtest.xdc` (×2 tests). Note: its make-error line was interleaved mid-line with another target's unittest output (log line 396), so line-start-anchored log parsing misses it — the gate analyzer (`/tmp/opencode/run5-analysis/analyze_gate.py`) now searches mid-line.
      - `host-jtag-preparation-test` (Makefile:548, Error 1): 198 tests, failures=3, skipped=1 — `missing …/rk_jtag_dual.bit` (class-D inventory + real-bitstream hashes) and `dna_port None` (4-page catalog ready).
      - `model-test` (Makefile:112, Error 1): `Ran 431 tests in 6446.699s`, failures=1, errors=4, skipped=1 — **all five are missing-artifact errors** (`flash-programming-audit.json`, `otpu.bit`, `ramtest.xdc` ×2, `build/verif/frozen_hashes.json`), zero jobserver errors. Mechanism note: `tests/process/` has no `__init__.py`, so `discover -s tests` does not recurse into it — the EBADF surface runs only under `process-controls`; `tests/test_jobserver.py` ran under model-test with all 5 tests OK, including the closed-advertised-pipe EBADF contract.
    - **Diagnosed, fixes staged (4; see interim-findings section below):**
      - `process-controls` (Makefile:710, Error 1): 8 tests, 10 errors — `OSError: [Errno 9] Bad file descriptor` at `tools/jobserver.py:21` via `run_owned` (recipe lines not `+`).
      - `tinystories-preparation-test` (Makefile:552, Error 1): `StopIteration` at `tests/tinystories/test_run_memory.py:39` — runner crashed at import (temp root missing `tools/jobserver.py`), 2 subtest errors.
      - `conv-first-case-test` (Makefile:129, Error 1): `vvp … +MODE=0` `TimeoutExpired` after 60 s — load-induced (steady state ~17–18 s).
      - `conv-3x3-c4-dma-test` (Makefile:141, Error 1): `vvp … +MODE=0` `TimeoutExpired` after 300 s — load-induced (same mechanism; `conv-dma` PASSed all 8 modes in the same run, confirming load-window dependence).
    - **Passing highlights:** `lint` PASS (three recipe lines echoed at log 550/555/566, zero warnings, pinned 5.048); `unified-top-scaffold-test` PASS (`Ran 2 tests in 4824.157s OK` — heavy bench under -j24); `conv-dma` all 8 selected modes PASS (three shapes).
    - **Verdict:** acceptance (failures ⊆ expected set) is violated only by the 4 diagnosed failures whose fixes are staged below. No cap/check was weakened. Re-run is run-5 at `-j8` (machine-sustainable; jobserver still fully activated by any `-j>1` parent make).

## Run-4 gate: interim findings — 2026-11-15 (diagnosed while `make -k -j24 test` was still running; fixes staged, applied on completion)

Run-4 (log `build/full-regression/20261115T123021Z/make-test-k-j24.log`) surfaced **4 failures outside the missing-artifact acceptance set** before completion (plus the expected `host-jtag-preparation-test`, `missing …/rk_jtag_dual.bit`). All four are diagnosed; none are waived. Zero `jobserver unavailable` warnings and zero 5.055 mentions at the interim check.

**A. Two jobserver propagation defects (the v2 repair was incomplete; both real, not load):**
- `process-controls` (Makefile:710, Error 1): `OSError: [Errno 9] Bad file descriptor` at `tools/jobserver.py:21 os.fstat(fd)` via `tools/owned_process.py:87 run_owned`. The two recipe lines are not `+`, so under `-j24` the advertised jobserver fds are CLOEXEC-closed in the unittest process, but `tests/process/test_owned_process.py` calls `run_owned()` **in-process** (not a subprocess hop), so the fds must be live there → the recipe lines must be `+`. It passed in run-3 only because `-j1` does not activate a pipe jobserver.
- `tinystories-preparation-test` (Makefile:552, Error 1): `StopIteration` at `tests/tinystories/test_run_memory.py:39` — the runner produced no `report.json`. Root cause: the v2 receipt binding made `tools/jobserver.py` a hard import (`run_memory.py:7`) and receipt dependency (`run_memory.py:19`) of the runner, but the test copies only `run_memory.py` into a temp root (not `jobserver.py`), so the runner crashes at import before writing any report. A `+` line alone cannot fix it: the test spawns the runner with a `pass_fds=None` hop, which closes non-passed fds (experiment: `pass_fds=None` → DEAD/EBADF; `pass_fds=(fd,)` → ALIVE), so the fd would not survive to the runner even with a live parent. **This is a test-isolation gap introduced by the v2 change, not a runner defect.**

**B. Two load-induced convolution timeouts (caps intact; `-j24` overloads the machine):**
- `conv-first-case-test` (Makefile:129, Error 1): `vvp … +MODE=0` `TimeoutExpired … after 60 seconds`. Steady-state mode-0 is ~17–18 s (run-3 measurement); the 60 s per-mode cap at `tools/conv/test_first_case.py:191` is not the defect — under `-j24` the machine is saturated by ~23 concurrent heavy simulation targets and the single vvp exceeds 60 s.
- `conv-3x3-c4-dma-test` (Makefile:141, Error 1): `vvp … +MODE=0` `TimeoutExpired … after 300 seconds` (same mechanism, larger 300 s cap).
- Both conv runners do **not** reach `jobserver_fds()` (verified clean), so these are pure CPU-contention artifacts, not jobserver or source regressions.

**C. Completeness audit (read-only, conclusive):** across every `unittest discover` target in the `test` aggregate and every test→runner subprocess hop in the repo, exactly **three** targets transitively reach `jobserver_fds()`: `model-test` (Makefile:112, `discover -s tests`), `process-controls` (Makefile:710, `discover -s tests/process`), `tinystories-preparation-test` (Makefile:552, `discover -s tests/tinystories`). All other spawned runners (`tools/merged/*`, `tools/ppu/run_pool_corpus.py`, `tools/conv/run_conv_simple_axi.py`, `tools/host/rkop_*`/`transport.py`, `tools/cmac/board_contract.py`, `tools/cmac/run.py`, `tools/prepare_ew_fpga.py`) are clean of `run_owned`/`jobserver`. The fix surface is therefore closed: no further EBADF can surface.

**Staged fixes (apply when run-4 exits; zero RTL, no cap/check weakening):**
1. Makefile: prefix `+$(if $(findstring n,$(firstword -$(MAKEFLAGS))),echo ,)$(PYTHON)` on `process-controls` (both recipe lines) and `model-test` line 112 (`unittest discover -s tests -v`). `tinystories-preparation-test` needs no `+` (its only jobserver-reaching test is `test_run_memory.py`, handled by fix 2).
2. `tests/tinystories/test_run_memory.py`: copy `tools/jobserver.py` into the temp root (satisfies the import + receipt binding) and run the runner with `MAKEFLAGS=''` in the subprocess env (hermetic: the test asserts runner rejection behavior, not jobserver propagation; avoids the artificial stale-MAKEFLAGS/dead-fd scenario). This is not a weakened expectation — the asserted FAIL status and error strings are unchanged.
3. Conv: controlled-load reproduction (run `conv-first-case-test` and `conv-3x3-c4-dma-test` in isolation, confirm steady-state well under caps) before any cap change; then re-run the full DAG at a machine-sustainable parallelism.

**Fix status (2026-11-15, post run-4 exit):** fixes 1+2 applied via `/tmp/opencode/jobserver-v2/apply_run4_fixes.py` (all 4 replacements matched exactly once; `git diff` reviewed). Validation: `make -k -j2 process-controls` rc=0, zero `jobserver unavailable` warnings (jobserver fds live in-process via the `+` guards); `make -k -j2 tinystories-preparation-test` rc=0, zero warnings, 62 tests OK; serial reference `tests.tinystories.test_run_memory` rc=0 (asserted FAIL status/error strings unchanged — not a weakened expectation). **New finding during validation (diagnosed, fixed, not waived):** the session checkpoint record carried a systematic filename typo — the module is `tools/jobserver.py`, but the record (and therefore the staged fix) referenced `tools/joberver.py` (nonexistent), so the test's copy step raised `FileNotFoundError` on the first validation pass (`build/jobserver-review-fixes-20261115T142253Z/`: process-controls green, tinystories red). Corrected to the real name; zero `joberver` occurrences remain outside build artifacts, and the sources were always correct (`run_memory.py:7,19`, `run_whole_reset_control.py:159,234`, `run_capacity_parent.py` etc.). Clean pass: `build/jobserver-review-fixes2-20261115T142620Z/`. Fix 3 (conv) = isolated control leg + run-5 at `-j8`.
**Conv control leg COMPLETE (2026-11-15):** `build/conv-load-repro/20261115T142700Z/` — both targets PASS in isolated serial make: `conv-first-case-test` rc=0 wall=395s (`PASS_CAPTURED_CONV_C8_H5_W5_OC8_RAW_STREAM_AND_WHOLE_BO` marker present), `conv-3x3-c4-dma-test` rc=0 wall=835s (all shapes, iverilog+verilator), zero `TimeoutExpired` in either log. The run-4 -j24 timeouts are therefore confirmed load-induced; the 60 s/300 s caps stand **unchanged** (no weakening).

**Gate-parallelism note:** `-j24` is the jobserver stress point but overloads the 24-core machine for the serial-within-target convolution simulations. The caps (60 s/300 s) are calibrated for near-serial execution and are **not** weakened; the re-run uses a sustainable parallelism and records it. The jobserver remains exercised because any parallel `-j` parent make activates the pipe jobserver.

## Run-5 gate: final result — 2026-11-15 (log `build/full-regression/20261115T144748Z/make-test-k-j8.log`, 3463 lines, `make -k -j8 test` rc=2)

**GATE VERDICT: PASS.** The three make-level failures are exactly the documented missing-artifact set; all four run-4 diagnosed failures are resolved. Zero `jobserver unavailable` warnings, zero 5.055 mentions, zero `TimeoutExpired`.

- **Resolved (green under the -j8 gate):**
  - `process-controls` (Makefile:710): all 8 `test_owned_process` tests ok on **both** recipe lines (plain + `-O` runs) — the `+` guards keep the jobserver fds live in the unittest process.
  - `tinystories-preparation-test` (Makefile:552): 62 tests OK, `test_run_memory` ok — the `tools/jobserver.py` temp-root copy + `MAKEFLAGS=''` hermetic runner env work; asserted FAIL status/error strings unchanged.
  - `conv-first-case-test` (Makefile:129): PASS — `PASS_CAPTURED_CONV_C8_H5_W5_OC8_RAW_STREAM_AND_WHOLE_BO` marker present (log line 527), no timeouts.
  - `conv-3x3-c4-dma-test` (Makefile:141): PASS — all shapes (stride2/valid/pad1_zero_frame) in both iverilog and verilator, no timeouts.
  - `unified-top-scaffold-test`: `Ran 2 tests in 4653.198s OK` (heavy bench under -j8).
- **Expected missing-artifact failures (3, unchanged from run-4):**
  - `board-electrical-evidence-test` (Makefile:159): missing `ramtest.xdc` / `otpu.bit` / `flash-programming-audit.json` donor evidence.
  - `host-jtag-preparation-test` (Makefile:548): missing `rk_jtag_dual.bit` + `dna_port None`.
  - `model-test` (Makefile:112): `Ran 431 tests in 6270.653s`, failures=1, errors=4, skipped=1 — the **same five missing-artifact errors as run-4** (3 donor-file errors, `test_frozen_ew_files_untouched` on `build/verif/frozen_hashes.json`, donor-hash FAIL), zero jobserver errors; `tests/test_jobserver.py` 5/5 ok in the live-fd (`+`-guarded) environment, including the closed-advertised-pipe EBADF contract.
- **Acceptance (unchanged from run-4):** failures ⊆ {board-electrical-evidence-test, host-jtag-preparation-test, model-test} ✓; zero `jobserver unavailable` ✓; zero 5.055 ✓; conv PASS marker present ✓. Analyzer: `/tmp/opencode/run5-analysis/analyze_gate.py` (mid-line interleaving fix from the run-4 board-electrical lesson) → `GATE VERDICT: PASS`.
- **No cap/check was weakened anywhere in the run-4→run-5 chain.** The 60 s/300 s conv caps stand; the -j24→-j8 change is a recorded gate-parallelism choice (note above), not a relaxation of any check. The jobserver remained fully activated (any `-j>1` parent make). Remaining work is only the documented missing external artifacts (blockers, not waivers).

## Task E launch checkpoint — 2026-11-15 (source revision `32561686`, clean tree)

The jobserver family is closed; Task D remains open solely on the documented
missing external artifacts (no in-repo producer; blockers, not waivers). The
next plan task is **Task E — refresh final simulation evidence**, because the
last mixed receipt (`mixed-qwen-20261114T212208Z`) is bound to source
`0039c88b`, not the current `32561686` (jobserver v2 + run-4/run-5 fixes
touched `tools/` runners and the Makefile; the plan requires hash-rebound
evidence after source changes). Pre-launch `make generated-check` PASS
(pinned-5.048 PATH prefix). Launched (background, fresh dirs, pinned tools):

- **Mixed-top replay (~4.6 h):** `PATH=/home/a/tools/oss-cad-suite/bin:$PATH python3 tools/merged/run_unified_top_mixed.py --out build/unified-image/mixed-20261115T172946Z` — background shell `sh_1e0424aad001A640QRyGkBNzWg` (PID 536589), log `/home/a/.local/share/opencode/shell/c66387cd29a6151bac334a5aac13a09fb1d509f2/sh_1e0424aad001A640QRyGkBNzWg.out`.
- **Dispatcher corpus sweep:** `PATH=/home/a/tools/verilator-5048/bin:/home/a/tools/oss-cad-suite/bin:$PATH python3 tools/merged/run_dispatcher_corpus.py --all --out build/unified-image/corpus-20261115T172946Z` — background shell `sh_1e0424aad002EzkFJK9YTkFrlU` (PID 536591). Pinned 5.048 prefix per tool policy (the prior final-source sweep recorded 5.055-devel and must not be re-used as current evidence).
- **Profile check (complete):** `.../vivado_merged_image.py check --profile unified --out build/unified-image/check-20261115T172946Z` — `sh_1e0424aae001rv209RpGvF513x`: status `VERIFIED_RENDER_ONLY`, 9 pages, `PAGE_MASK=111111111`, `build_tcl_sha256 97192f4e99104cabf124138e12d2959b4204bd62cbe545b4c2302653e85d2076`, `source_manifest_sha256 00be253e…`, `vivado_executed: false`, `hardware_accessed: false`.

**Completion records (2026-11-15/16):**

- **Mixed-top replay — COMPLETE (2026-11-15T22:11Z, ~4.7 h):** status `PASS_BOUNDED_SIX_FAMILY_MIXED_TOP`, exit 0 (`run_exit 0`, `compile_exit 0`), 7/7 pass markers present (`missing_pass_markers: []`), six families across seven dispatches (EW ADD → FDIV → ew-int → conv → fixed pool page 0 → GEMM → repeated GEMM). Comparisons: **conv** 1024 FP32 elements vs the frozen device capture `device_out.bin`, 961 bit-exact, worst |delta| = 4.768e-07 ≤ tol 0.001, failures = 0, untouched-tail byte mismatches = 0; **pooling_page0** 8 lanes, worst |delta| = 0 ≤ tol 0.0625, failures = 0, tail byte-exact; **gemm** and **gemm_repeat** 256 B declared output surface each, 64 FP32 values bit-exact (worst 0.0), 3840 B tail canary `0xa5c35a3c` preserved (0 mismatches) — the repeated GEMM dump is byte-identical to the first (sha `be7a591d…`), as expected for the same captured command re-submitted with a distinct tag. Report `build/unified-image/mixed-20261115T172946Z/report.json` (SHA-256 `469941ad881782de1d3c1b989178ad348d9c8bec81b1c9d4c755dddcc213dfd3`): `tools.iverilog/vvp = "Icarus Verilog 14.0 (devel) (s20260301-964-g3c970ad81-dirty)"` (pinned oss-cad-suite), python 3.12.3, `run_seconds 16875.2`, `compile_seconds 2.27`, `hardware_accessed: false`, `vivado_executed: false`, `bitstream_emitted: false`, `worktree_dirty: false` at report time. **Source-binding verification (done after completion):** all 95 recorded `source_hashes` and all 51 `fixture_hashes` re-verified byte-identical against the current tree (0 mismatches). Honest caveats, recorded exactly: (a) the tree changed twice during the run — `72aa030a` (2026-11-15T17:45:50Z) and `2ca703b1` (2026-11-15T21:19:25Z) — touching only `plan.md`, `tests/conv/runtime/conv_runtime_model.py`, `tests/conv/runtime/run_decode_unit.py`; NONE of those files is in the runner's hashed source set (verified), so no compiled-simulation input changed; (b) the report's `source_revision: 2ca703b1…` is the HEAD at report-write time (end of run), not at launch — the run launched at `32561686` on a clean tree, and the recorded hash set (verified equal to the current tree) is the binding evidence; (c) the runner records source hashes once at launch and performs no before/after comparison, so the post-hoc re-verification above is what establishes the binding.
- **Dispatcher corpus sweep — COMPLETE, exit 1, `45/57` PASS (45/47 runnable, 10 BLOCKED skips):** identical to the previously recorded state ("Dispatcher corpus: 45/57 passed … 2 staging failures and 10 skips"), so **no new failure**: the two runnable FAILs are the same two known INT8 staging gaps, `simple_conv_int8_5x5_c8_h8_w8_oc32` and `simple_conv_int8_depthwise_3x3_c64_h8_w8_oc64_g64`, both failing with the explicit fail-closed `buffer 'bias' has no aperture bank mapping; refusing to place it somewhere arbitrary`. Report `build/unified-image/corpus-20261115T172946Z/corpus-report.json` (SHA-256 `2934f3941079f3fe161639e9b78271eb1e475b16f3816ab0db21e6149c2a304b`): `tools.verilator = "Verilator 5.048 2026-04-26 rev v5.048"` (pinned tool recorded inside the report), `source_revision 32561686…`, `source_hashes_before == source_hashes_after`, `changed_sources_during_run: []`, `missing_source_inputs: []`. Caveat recorded honestly: `worktree_dirty: true` — the only tracked file modified during the run was `plan.md` (this document); no source input changed.
- **Vendor-conv no-runner disposition (Task A item 2 / section 1 item 3) — COMPLETE:** all six READY `conv-gemm-vendor` cases with `coverage_status=no-runner-mapped` were run through the strict golden decode contract `tests/conv/runtime/conv_runtime_model.py decode()` (model verified 15/15 against the RTL decoder via `run_decode_unit.py`, report `build/runtime-conv-lab/decode-unit/iverilog-20261113T165649Z/report.json`): **0/6 decode, 6/6 fail-closed rejections with specific field-level contract gaps** — `conv_1x1_c1_oc6_h4w4` (C1 NHWC pack `CVT_CON5=0x1` outside the accepted set for ic=1; second unreported violation: 1x1 `CVT_CON0=0xb` vs pointwise marker `0x01`), `conv_grouped_3x3_c4_oc4_g2_h5w5` (grouped-spatial `CVT_CON0=0x1` vs spatial marker `0x0b`; no group field in the 52-word contract), `conv_legacy_3x3_c4_oc4_h9w9` (weight layout: per-kernel `WEIGHT_SIZE1=0x120` matches the model formula, but device total `WEIGHT_SIZE0=0x240`=576 B vs 4608 B from the model's 16-lane chunked layout, align_c=16), `conv_depthwise_…_task0/task1` (byte-identical 52-QWORD regcmd; depthwise-spatial `CVT_CON0=0x1`; unfrozen 2026-11-05 device capture present), `conv_py_3x3_c32_oc128_h14w14_fullsetup` (112-QWORD full-setup family, first QWORD tag `0x0201:0x1040` in neither canonical sequence; unfrozen 2026-11-05 device capture present). No runner was inferred from name similarity; none of the six is mapped in `run_runtime_equiv.py`'s registry. Disposition: `UNSUPPORTED_BY_DECODER_CONTRACT` — explicit, not a waiver. Evidence: `build/unified-image/vendor-conv-disposition-20261115T173500Z/disposition.json` (revised 2026-11-15T21:14Z to correct the device-capture claims and append the RTL negative-replay evidence; SHA-256 `03586d3dc256c6d9578805d718797377313fb23d1f41ebbb2ca9af5117f54027`). Per-case next actions: source-backed contract evidence first, then decoder extension + positive/negative tests; the three bundle-only cases additionally require an oracle-verified fixture freeze of their existing captures (re-capture with explicit RK3588 authorization only if the freeze fails).
- **RTL negative replays of the six no-runner vendor streams (recorded follow-up) — COMPLETE (2026-11-15T21:11Z):** new harness only, zero RTL changes — `VENDOR_NEGATIVE_BUNDLES` + `load_vendor_negative()` in `conv_runtime_model.py` (relocation via the frozen capture's addresses + the job's documented value32 patches; expectation = the model's own `DecodeError`, recomputed at run time; model acceptance would be a recorded test defect), and `--vendor-negative [NAME|all]` in `run_decode_unit.py` (MAX_WORDS parsed from the tb source; `DECODE_ERROR code == model code` → PASS; `DECODE_OK` → divergence FAIL with the RTL config line recorded; `qwords > 54` → `SKIPPED_BENCH_CAPACITY`). Run with `BENCH_MIN_BATTERY=30 BENCH_CPUS=0-1 BENCH_CPU_QUOTA=60`, iverilog 14.0 (devel) — same toolchain as the 15/15 baseline, and the RTL/tb hashes in the report are byte-identical to that baseline. **Result: 4/6 PASS, 1 divergence FAIL, 1 SKIP (exit 1, honest).** PASS: `conv_grouped_3x3_c4_oc4_g2_h5w5`, `conv_legacy_3x3_c4_oc4_h9w9`, `conv_depthwise_…_task0/task1` — all `DECODE_ERROR code=2` at `word_index=51` (CHECK-state field rejection) == model code 2. **DIVERGENCE (FAIL, recorded not filtered): `conv_1x1_c1_oc6_h4w4`** — RTL `DECODE_OK` with the IC==1 NHWC oc-major decode (ic=1, pack=1, oc=6, kernels=6, wmode=0, align=8, in/w/out bytes 32/96/512, real_mask=1) while the model rejects with code 2 (`CVT_CON5 does not select a captured pack mode`); the RTL decoder intentionally models this encoding (its IC==1/oc-major path carries the `conv_gemm.py` source citations), so the Python model is the stale side. SKIP: `conv_py_3x3_c32_oc128_h14w14_fullsetup` — 112 QWORDs > bench `MAX_WORDS=54` (extending the `cmd_last` protocol is a separate bounded change). Report `build/runtime-conv-lab/decode-unit/vendor-negative-20261115T211140Z/report.json` (SHA-256 `814cd6f8f1d1dd4d4a10ec425e62e042603ca0cfeb25642b6b2951117518226c`), per-case logs in the same directory. **Bounded next action for the divergence:** sync the Python model to the RTL's documented IC==1/oc-major contract (source evidence: `conv_gemm.py` `_conv_input_pack_c2` :248-250, `should_use_nhwc_pack` :240-241, `use_nhwc` :275-276, CONV_CON1 emission :486-490) or narrow the RTL — decided with a numeric/shape contract plus positive/negative tests; expectations are not changed to force a green run.
- **Profile check — COMPLETE** (see launch bullet): `VERIFIED_RENDER_ONLY`, 9 pages, `PAGE_MASK=111111111`, no Vivado, no hardware.

**Remaining after this checkpoint:** all three Task E legs are complete and verified at the current source revision (corpus 45/57 PASS-state re-confirmed on pinned 5.048; profile check `VERIFIED_RENDER_ONLY`; mixed-top `PASS_BOUNDED_SIX_FAMILY_MIXED_TOP` with all comparisons and hash bindings recorded above) — Task E's in-repo evidence is closed. The next bounded work unit is the **conv_1x1 model-sync decision** (recorded in the negative-replay bullet above and in the disposition's `open_finding`): sync the Python golden model to the RTL's documented IC==1/oc-major contract (source evidence `conv_gemm.py` :240-250, :275-276, :486-490 as cited in the RTL) or narrow the RTL — decided with a numeric/shape contract plus positive/negative tests; the frozen fixture `tests/conv/fixtures/conv_1x1_c1_oc6_h4w4/` uses `input.bin`/`weight.bin` naming (freezer manifest format), which the model's `load_case` conv-fp16 path does not load as-is, so the unit must investigate the fixture manifest/load path first. Expectations must not be changed to force a green run. Task D remains open solely on the documented missing external artifacts (no in-repo producer; blockers, not waivers).

## conv_1x1 model-sync unit — COMPLETE 2026-11-16 (verified at HEAD `d9dbf8c1` plus this unit's two test-file edits, bound by the hashes below; zero RTL changes)

- **Decision (the unit's one decision): sync the Python golden model to the RTL's documented IC==1/oc-major contract.** The RTL decoder was correct; the model was stale. No RTL change, no RTL narrowing, no expectation change to force a green run.
- **Evidence (all re-verified this unit against disk, not copied forward from logs):**
  - Donor source `/home/a/rk3588/examples/conv_gemm.py` (also present at `/home/a/rk3588/experimental/kernel_6_18/conv_gemm.py`; not in the git tree): `_conv_input_pack_c2` (:248-251) returns 2 for `in_c == 1`; `should_use_nhwc_pack(1, 2)` is true (`c2 // channels == 2`); `use_nhwc` set (:275-276); CONV_CON1 emission (:486-490) `(2<<4)|(2<<7)|((1<<30)|(1<<29)|((7+in_c)<<12))` = `0x6000_8120` for ic=1 — exactly the frozen capture; CVT_CON0 emission (:516-518) `(use_nhwc<<3)|(use_nhwc<<1)|1` = `0x0b`; `_pack_default` (:307-312) = `[OC][kh][kw][aligned_in]`; WS0 = kh·kw·align_c·2·out_c = 96, WS1 = taps·align_c·2 = 16 — exactly the stream's redundant selector words.
  - The frozen device capture (`submit_ret 0`, `build/rk3588-example-captures/conv-gemm-vendor/results/conv-gemm-vendor-20261105T214000Z/conv-gemm-vendor/conv_1x1_c1_oc6_h4w4/`, bundle `build/rk3588-example-captures/conv-gemm-vendor/cases/conv_1x1_c1_oc6_h4w4/`): the RTL's recorded `DECODE_OK` (negative replay, report SHA `814cd6f8…`) matches every one of the 42 post-sync model-derived fields: `ih=4 iw=4 oh=4 ow=4 kh=1 kw=1 stride=1 dw=0 ic=1 ical=8 pack=1 planes=1 oc=6 kernels=6 blocks=1 wmode=0 align=8 fp16=1 in_base=4096 w_base=8192 out_base=12288 in_bytes=32 w_bytes=96 out_bytes=512 surface_add=512 taps=1 frame_w=6 w_hw=48 w_lanes=48 block_stride=16 total_atoms=16 plane_words=16 pixel_bytes=2 plane_bytes=32 block_bytes=256 chunk_bytes=96 block_plane_bytes=256 real_mask=1`.
  - Fixture load path: `tests/conv/fixtures/conv_1x1_c1_oc6_h4w4/` is freezer format (manifest `shape` is the string `b1_c1_h4_w4_oc6_wic1_k1x1_g1`; `command_stream.addresses` {input 4096, weight 8192, output 12288}; patches value32 @18/24/32; files 192 B real output / 4096 B input / 4096 B weight / 4096 B device_out / 256 B oracle). The model's `load_case` loads it; `check_case` gained a freezer branch tying decoded extents to the manifest-declared real sizes (in/w/out 32/96/512 B) with BO-allocation fits, preserving the exact file-size ties for the pinned fixtures.
- **Scope safety (why no existing case changed):** every pre-existing case has `oc > 8` or `taps > 1` (or is the 54-word family), so the `oc_major` gate — mirroring RTL L429-432 (`!depthwise && taps==1 && out_c<=8 && ws0==min(oc,8)*align_c*2 && ws1==taps*align_c*2`) — is False for all of them; the 54-word family is excluded by the `family == 'conv_simple'` guard. The bundle case `conv_1x1_valid_c8_h5_w5_oc8` is a 54-word stream (ic 8, oc 8, ws0 256, in/w/out 800/256/1600) and is untouched (`kh_major`).
- **Changed files (model + harness only; RTL byte-identical, SHA-256 `2feb4184b906f1981916f49ae9a2e3d398c24d85a95d538146f542fd83d9a864` in both new reports, identical to the 15/15 baseline):**
  - `tests/conv/runtime/conv_runtime_model.py` (SHA-256 `8037f429b135967ebe521a27812c6dccf04d3ed0bbf9a601062dabf13663c15f` = the new negative report's `model_hash`): docstring donor list + `import re`; NHWC gate `1 < ic` → `1 <= ic` with the IC==1 evidence comment; CVT_CON0 check moved from the channel-packing branch into the weight section as derived `cvt0_expected` (oc_major → NHWC-keyed `0x0b`/`0x01`; else kernel-keyed `0x0b`/`0x01`); `oc_major` gate + new `'oc_major'` weight mode (lanes = kernels·align_c, chunk_lanes 0); `CASES += conv_1x1_c1_oc6_h4w4: 'conv-simple'`; `VENDOR_NEGATIVE_BUNDLES -= conv_1x1` (5 remain); `check_case` freezer-format branch.
  - `tests/conv/runtime/run_decode_unit.py` (SHA-256 `3142ce244ed4bd5e6d5413c31437213b236679ab978053a5a6df3c30245691ce`): `golden()` weight-mode map += `'oc_major': 0` (byte-identical to the kh-major walk at taps==1 → same RTL wmode 0).
- **Verification (fresh this unit; pinned toolchain; guard `BENCH_MIN_BATTERY=30 BENCH_CPUS=0-1 BENCH_CPU_QUOTA=60`):**
  - Model self-test `python3 tests/conv/runtime/conv_runtime_model.py`: **16/16 cases decode consistently, 0 field-map problems**; new row `PASS conv-simple conv_1x1_c1_oc6_h4w4 4x4 k1x1 s1 C1->OC6 4x4 in=32 w=96 out=512 fp16 oc_major pack=1 align=8/16`.
  - Positive decode unit `run_decode_unit.py` (iverilog **14.0 (devel) s20260301-964-g3c970ad81-dirty**, oss-cad-suite): **16/16 PASS** — the 15/15 baseline stays green and the new case passes all 42 field checks. Report `build/runtime-conv-lab/decode-unit/iverilog-20261115T225619Z/report.json` (SHA-256 `801328e5fc4a0f5e5daeaf7f7a4e7effc99c8cf40b702414d050661451955f9c`).
  - Vendor-negative `run_decode_unit.py --vendor-negative` (all 5 remaining): **4 PASS + 1 SKIP** — `conv_grouped_3x3_c4_oc4_g2_h5w5`, `conv_legacy_3x3_c4_oc4_h9w9`, `conv_depthwise_…_task0/task1` all `DECODE_ERROR code=2` == model code 2; `conv_py_3x3_c32_oc128_h14w14_fullsetup` 112 QWORDs > bench `MAX_WORDS=54` → `SKIPPED_BENCH_CAPACITY` (unchanged). Rejection codes unchanged from the prior replay; the cvt0-family message text is recomputed at run time (recorded in the report, not asserted) and reads "CNA CVT_CON0 is not the captured packing-family mode". Report `build/runtime-conv-lab/decode-unit/vendor-negative-20261115T225619Z/report.json` (SHA-256 `272bebfd1cd026e539520b5b4c9bad747c4f28381e107ef7d925f03db29de069`).
  - `make generated-check` (pinned-5.048 PATH prefix): all generators current (regfile, demo, pool corpus, conv 3x3 profiles, conv-simple profiles, conv demo, pool demo).
- **Honest notes:** the decode unit is a decoder-only comparison (no output-byte comparison — by design; the frozen fixture's numeric comparison belongs to a later runner-backed unit). Simulation does not validate the FPGA or RK3588 silicon. The numerical special-value policy remains candidate behavior until hardware differential tests establish it. No cap, check, timing, DRC or electrical constraint was touched; the conv 60 s/300 s caps stand.
- **Remaining:** Task D remains open solely on the documented missing external artifacts (blockers, not waivers; no in-repo producer). The four remaining vendor bundles stay `UNSUPPORTED_BY_DECODER_CONTRACT` with their per-case contract units as the next bounded work (see the rebased "Current next action" card at the top of this file).

## Section 5 unified build — LAUNCHED 2026-11-16 (source revision `2e8e5902`, clean tree) → MEASURED FAIL at place_design (DRC UTLZ-1); root-caused; geometry fixed to C32/K8 (next checkpoint)

- **Why now:** the conv_1x1 unit closed the last in-repo divergence; section 5 is the sole remaining step to "ready to run on FPGA" (a fresh accepted unified bitstream). Task E evidence (`VERIFIED_RENDER_ONLY`, corpus 45/57 PASS-state) covers simulation only; no bitstream exists until this build.
- **Tool (actual, recorded from this host):** Vivado **v2026.1 (64-bit), SW Build 6511674, Tue Jun 16 11:01:26 MDT 2026**, invoked as `/home/a/.local/bin/vivado` (resolved by the tool via `shutil.which('vivado')`). Host: 24 CPUs, ~21 GiB free RAM, ~934 GiB free disk at launch; no battery sysfs; `build/verif/host_guard/safe_run.sh` **does not exist on this host** (the tool docstring references it) — actual execution is recorded here instead of invented guard evidence, per section 5's own wording.
- **Fresh render (foreground, this unit):** `python3 tools/merged/vivado_merged_image.py render --profile unified --out build/merged-image/render-20261115T232935Z` → package `build/merged-image/render-20261115T232935Z/`, **`source_manifest_sha256 00be253e77bd1519a259c76edf3b5be7aadc072acb721309a1bbd3119ed9cc19`** (= Task E's `00be253e…` baseline; no source change between Task E and this launch), `build_tcl_sha256 fa62e8f3823394160b985fe57690c9009416e1a78a4f619a26e6fc843a175503`. Rendered Tcl binds `set source_sha 00be253e…`, 9-bit PAGE_MASK gates, `synth_design -top ypcb_unified_top -part xc7k480tffg1156-2 -generic PAGE_MASK=9'b111111111`, `BITSTREAM.CONFIG.USR_ACCESS 0x00be253e`, `write_bitstream -force [file join $out host-merged.bit]`.
- **Full invocation (background, single memory-heavy job):**
  ```sh
  RK_CONFIRM_BOARD=YPCB_00338_1P1 RK_CONFIG_VOLTAGE=1.8 RK_CFGBVS=GND \
  RK_LED_ACTIVE_LOW=0 RK_EMIT_BITSTREAM=1 \
  RK_MERGED_SOURCE_SHA=00be253e77bd1519a259c76edf3b5be7aadc072acb721309a1bbd3119ed9cc19 \
  python3 tools/merged/vivado_merged_image.py synth --profile unified --execute \
    --out build/merged-image/synth-20261115T233011Z
  ```
  (the tool re-renders into the fresh package dir, re-hashes all 85 sources before/after, then runs `vivado -mode batch -source <pkg>/build.tcl -log vivado.log -journal vivado.jou` with a 7200 s subprocess cap.)
- **Acceptance gates (the tool is fail-closed on all of these):** vivado rc=0; `implementation/{timing,drc,utilization}.rpt` + `routed.dcp` present; WNS ≥ 0 and WHS ≥ 0; no DRC `Error` rows; `implementation/host-merged.bit` present (receipt records `bitstream_sha256`); post-build source hashes identical (`source_match: true`); final `inputs.json` status `PASS`. A 7200 s `TimeoutExpired` would leave `inputs.json` at `status=RUNNING` — an honest finding, not a pass, to be diagnosed from `vivado.log`.
- **Result (measured FAIL, recorded 2026-11-16):** `inputs.json` status **FAIL**, `source_match: true`, **no bitstream**. Vivado synthesis completed; the pre-place DRC at `place_design` (vivado.log:3056–3074) raised **ERROR [DRC UTLZ-1]: "This design requires 408705 of such cell types [LUT as Logic] but only 298600 compatible sites are available"** → `place_design failed`, no route, no bitstream. Post-synth `utilization_synth.rpt`: **411,522 Slice LUTs (137.82% of 298,600)**, 104,022 FFs, 33 DSPs, 57 RAMB36. Root cause (hierarchical `report_utilization -hierarchical` on `post_synth.dcp`): conv page `rk_conv_runtime_page_axi` = 336,155 LUTs (82% of the design) → core 334,553 → `rk_runtime_cacc_fp16_array` 283,800 → `rk_runtime_fp16_array` **276,098** (vendor `NV_NVDLA_CMAC_CORE_MAC_mul` HLS lanes) — commit `4c9059e7` had set the page to C32/**K16** = 512 products, doubling the array vs the C16/K16 (256-product) geometry. Fitting baseline: the 2026-11-12 C16 build (`build/unified-image/unified-disp6-20261112T135030Z`, manifest `c989c3fe…`, 8 pages) **routed at 238,309 LUTs (79.81%)** and emitted a bitstream. K480 is the largest Kintex-7 on YPCB_00338; C32/K16 (411.5K) cannot fit it. Fix: the "Section 5 geometry fix" checkpoint below. No hardware was touched: the tool's Tcl contains no `open_hw`/`program_hw`/`write_cfgmem`/`reset_hw` (FORBIDDEN_TCL gate); section 6 (volatile load) still requires explicit authorization + target audit.

## Section 5 geometry fix — unified conv page C32/K16 → C32/K8 (2026-11-16; the measured UTLZ-1 fix)

**Decision:** right-size the unified page's runtime geometry to `#(.ATOMIC_C(32), .ATOMIC_K(8))` — keep the C32 input-reduction width (the READY, oracle-adopted IC=32 corpus case stays executable in the FPGA image) and cut the K dimension from 16 to 8. Not a revert to C16: on a C16 page the IC=32 frame silently truncates (the frame bus is `ATOMIC_C*16` bits with one frame per (output atom, kernel tap) and no IC sub-tiling in the front's EMIT path, while the decode accepts IC up to 32) — i.e. a C16 build would drop a required, oracle-adopted corpus case from FPGA execution, which section 5 forbids ("without … dropping required engines").

**Why K8 is numerically lossless (source evidence):**
- The cmac array cost scales with C×K products: C32/K16 = 512 products = 276,098 LUTs (measured on `post_synth.dcp`); C32/K8 = 256 products — the **same product count as the C16/K16 geometry that routed at 238,309 LUTs (79.81%)**. Per-product vendor HLS cost is constant (~539 LUTs/product); K-lanes are independent genvars (`rk_cmac_fp16_array` kernels loop; CACC bank per-lane `lane_ready/lane_valid/lane_busy/lane_error`), so K8 computes exactly K16's lanes 0–7.
- Both output stages consume exactly 8 CACC groups per frame: `rk_conv_runtime_core.sv:249` (FP16 atom: `.ATOMIC_K(8)`, `.in_values(cacc_values[255:0])`) and `:268` (FP32: `.in_values(cacc_values[255:0])`). K16's lanes 8–15 were computed then discarded (~145K LUTs of dead compute).
- `d_kernels` maxes at 8 (`rk_conv_runtime_decode.sv:363`), so no corpus command can use lanes 8–15.
- K ∈ {8,16} is the only K the frozen donor legalises (`rk_cmac_array_datapath.sv:39`); K8 is the donor-native small geometry.
- IC=32 fits the C-bus exactly (`frame_data_q` is `ATOMIC_C*16` = 512 bits; the front's highest placement index is 31×16+15 = 495), and the decode rejects IC > 32 (`MAX_CHANNELS = 32`) — on this geometry every legal command is executable and every illegal one is an explicit failure.

**Changed:** `rtl/cmac/experimental/runtime/rk_conv_runtime_page_axi.sv` (core parameter C32/K16→C32/K8 + comments) and `tests/conv/test_conv_runtime_width_contract.py` (geometry pin re-pinned c32_k16→c32_k8 with this rationale). Zero other RTL changes: core/front/stage/cacc/fp16_array are unchanged (all parameterised), the equiv bench is unchanged (it instantiates the core at its own chosen geometry), and generated sources are untouched (`make generated-check` clean).

**Expected fit (estimate, to be confirmed by the fresh build):** cmac ≈138K (256 products) + CACC K8 (smaller than K16) + rest ≈90–100K → **≈230–250K post-synth** vs 298,600 available — the same envelope as the routed C16 baseline (238,309).

**Verification on the new source (SHA-bound, COMPLETE 2026-11-16):** the Task E evidence (corpus 45/57, mixed-top `PASS_BOUNDED_SIX_FAMILY_MIXED_TOP` SHA `469941ad…`) was hash-bound to the C32/K16 tree and stale by construction, so both gates were re-run on the committed C32/K8 revision `e01d9e9d` (clean tree): dispatcher corpus `build/unified-image/dispatcher-20261116T005502Z/` → **45/57, per-case identical to the Task E baseline** (C32 case PASS vs device capture); six-family mixed-top `build/unified-image/mixed-20261116T005502Z/` → **PASS_BOUNDED_SIX_FAMILY_MIXED_TOP** (all markers, iverilog/vvp 14.0 devel, no hardware). Then the fresh `render` + `synth --execute` below.

## Section 5 unified build — LAUNCHED 2026-11-16 (source revision `e01d9e9d`, clean tree; C32/K8 geometry) → **ACCEPTED (PASS, measured; section-5 exit achieved)**

- **Why now:** the C32/K16 attempt above MEASURED FAILed (UTLZ-1: 408,705 LUT-as-logic required vs 298,600 available). The C32/K8 fix (commit `e01d9e9d`) is SHA-bound verified on the committed tree by both simulation gates:
  - Dispatcher corpus `build/unified-image/dispatcher-20261116T005502Z/` (Verilator 5.048 pinned): **45/57**, per-case `(ok, result_code, expected_result_code)` **identical to the Task E baseline** (`corpus-20261115T172946Z`); the 12 not-ok cases are the documented no-runnable-capture/decoder-contract set; `conv_simple_fp16_1x1_c32_h8_w8_oc32` **PASS** vs the device capture (2048 fp32 elements, 1914 bit-exact, worst |delta|=1.907e-06 ≤ 0.001, result_code 00 = expected, untouched tail byte-exact).
  - Six-family mixed-top `build/unified-image/mixed-20261116T005502Z/` (iverilog/vvp 14.0 devel pinned): **PASS_BOUNDED_SIX_FAMILY_MIXED_TOP**, all pass markers present, `missing_pass_markers: []`, conv 1024 fp32 vs device capture (961 bit-exact, worst |delta|=4.768e-07 ≤ 0.001, untouched tail byte-exact); `bitstream_emitted`/`hardware_accessed`/`vivado_executed` all false (simulation only).
  - Both reports: `source_revision e01d9e9d…`, `worktree_dirty: false`.
- **Tool (actual, recorded from this host):** Vivado **v2026.1 (64-bit), SW Build 6511674, Tue Jun 16 11:01:26 MDT 2026**, invoked as `/home/a/.local/bin/vivado` (resolved via `shutil.which('vivado')`). Host: 24 CPUs, ~20 GiB available RAM at launch; no battery sysfs; `build/verif/host_guard/safe_run.sh` **does not exist on this host** — actual execution recorded here, not invented guard evidence.
- **Fresh render (foreground, this unit):** `python3 tools/merged/vivado_merged_image.py render --profile unified --out build/merged-image/render-20261116T005518Z` → package `build/merged-image/render-20261116T005518Z/`, **`source_manifest_sha256 38eb3f7564261bd0d121bd7b366d742f2107ecac5e76fb5bf3ff81341ee02744`** (vs `00be253e…` for the C32/K16 render — it reflects the page change), `build_tcl_sha256 7b3a035dc709dbaf2ac5b4a5845e29f287e275fd25e15ee662c507b223ec1f19`, status RENDERED, profile `host-jtag-unified` (same as the C32/K16 render). Tcl verified: `set source_sha 38eb3f75…` with the env-gate mismatch error, `create_project -in_memory -part xc7k480tffg1156-2`, `synth_design -top ypcb_unified_top -part xc7k480tffg1156-2 -generic LED_ACTIVE_LOW=$emit_polarity -generic PAGE_MASK=9'b… -generic REQUIRED_PAGE_MASK=9'b…`; sources are read in-place from `/home/a/rknpu-fpga`, so the tree must stay clean during the build (it is: this commit is the last change before launch).
- **Full invocation (background, single memory-heavy job):**
  ```sh
  RK_CONFIRM_BOARD=YPCB_00338_1P1 RK_CONFIG_VOLTAGE=1.8 RK_CFGBVS=GND \
  RK_LED_ACTIVE_LOW=0 RK_EMIT_BITSTREAM=1 \
  RK_MERGED_SOURCE_SHA=38eb3f7564261bd0d121bd7b366d742f2107ecac5e76fb5bf3ff81341ee02744 \
  python3 tools/merged/vivado_merged_image.py synth --profile unified --execute \
    --out build/merged-image/synth-20261116T033122Z
  ```
  (the tool re-renders into the fresh package dir, re-hashes all 85 sources before/after, then runs `vivado -mode batch -source <pkg>/build.tcl -log vivado.log -journal vivado.jou` with a 7200 s subprocess cap.)
- **Expected fit (from the geometry-fix checkpoint):** ≈230–250K post-synth LUTs vs 298,600 — the same envelope as the C16/K16 baseline that routed at 238,309 (79.81%). If place still fails on LUTs, that is a measured finding to record and diagnose from the fresh `post_synth.dcp` — not a reason to weaken constraints or drop engines.
- **Acceptance gates (the tool is fail-closed on all of these):** vivado rc=0; `implementation/{timing,drc,utilization}.rpt` + `routed.dcp` present; WNS ≥ 0 and WHS ≥ 0; no DRC `Error` rows; `implementation/host-merged.bit` present (receipt records `bitstream_sha256`); post-build source hashes identical (`source_match: true`); final `inputs.json` status `PASS`. A 7200 s `TimeoutExpired` would leave `inputs.json` at `status=RUNNING` — an honest finding to diagnose from `vivado.log`, not a pass.
- **Result (measured PASS, recorded 2026-11-16):** `inputs.json` status **PASS**, `source_match: true`, `vivado_executed: true`, `hardware_accessed: false`, `bitstream_emitted: true`, top `ypcb_unified_top`, part `xc7k480tffg1156-2`, page masks 9'b111111111 / required 9'b111111111 (all nine pages retained), TCK 166.666 ns, rendered 03:32:58Z → finished 03:54:54Z (~22 min wall). Side effect disclosed: Vivado rewrote the tracked `clockInfo.txt` in the repo root (tool version/date/host/design metadata, auto-generated by the project flow; not one of the 85 hashed sources — `source_match` stayed true). It was left unmodified and uncommitted (no test/tool consumes it); it is a machine byproduct of this build, not authored work. **Timing** (`implementation/timing.rpt`, read from the report, not just the tool summary): WNS **+0.602 ns** (TNS 0.000, 0 failing of 239,766 endpoints), WHS **+0.045 ns** (THS 0.000, 0 of 238,626), WPWS +9.232 ns — setup/hold/pulse all clean. **DRC** (`implementation/drc.rpt`): **0 Error rows**; the 7 Warning classes (CHECK-3, DPIP-1, DPOP-1, DPOP-2, DPOR-1, DPREG-4, REQP-1839) are the reviewed warning inventory, no errors. **Route** (`route_status.rpt`): 339,580/339,580 routable nets fully routed, 0 nets with routing errors. **Utilization** (`utilization.rpt`, post-route): **255,864 Slice LUTs (85.69% of 298,600)** — 254,766 LUT-as-logic + 1,098 LUT-ram (1.01% of distributed-ram sites). Fits with margin; the C32/K16 attempt was 411,522 (137.82%) at the same point, and the C16/K16 routed baseline was 238,309 (79.81%). The 255,864 is slightly above the geometry-fix checkpoint's ≈230–250K estimate (the estimate was labelled an estimate; the measured number is the record). **Bitstream:** `implementation/host-merged.bit`, 18,735,213 bytes, **SHA-256 `616df4bb7852bddcfe53f824d0d83c8cb73a8c673a1ff6bff695fb6eab3ce23d`** (re-hashed on disk, matches `inputs.json`); USR_ACCESS = 0x38eb3f75 (source-derived tag, `build.tcl:342`); `write_bitstream` completed with 0 errors ("Merged image bitstream written; NOT programmed. Candidate image, review pending."). Tool: Vivado v2026.1 (64-bit) SW Build 6511674. **This is the section-5 exit: a fresh accepted, source-bound unified bitstream ("ready to run on FPGA").** No hardware was touched: the Tcl contains no `open_hw`/`program_hw`/`write_cfgmem`/`reset_hw` (FORBIDDEN_TCL gate); `hardware_accessed: false`; section 6 (volatile card load + physical qualification) still requires explicit authorization + target audit, and a bitstream alone does not establish FPGA execution.

## Vendor bundle #1 — grouped-spatial contract evidence — 2026-11-16 (`conv_grouped_3x3_c4_oc4_g2_h5w5`)

- **Result: 52/52 QWORD field-exact (0 mismatches), reproducible in-repo.** `python3 tools/conv/compare_grouped_vendor_donor.py` (new, committed in this unit) reconstructs (a) the donor stream from the pinned donor source alone and (b) the device-executed stream from the frozen vendor bundle plus the device capture, and compares all 52 words; exit 0 on this host.
- **Donor pin:** `/home/a/rk3588/examples/conv_gemm.py`, SHA-256 `eeb584b025c1…` == family manifest `source_example_sha256` (pinned path `/home/fedora/rk3588/examples/conv_gemm.py`, line-identical copy). Import is verbatim and side-effect-free: the only skipped statement is the module-level device call `open_npu_context()` at line 205 (the file's only module-level call; the main flow is under the `__main__` guard at line 1183) — no device access. Donor line pins: `_is_grouped_spatial` :235-238 (spatial ∧ groups>1 ∧ in_c≠groups ∧ ¬depthwise ⇒ true for ic4/oc4/g2), `should_use_nhwc_pack` :240, `_conv_align_c` :243-246 (→16), `_conv_input_pack_c2` :248-250 (→8), `_conv_params` :263 with `use_nhwc` forced False at :275-276 → **CVT_CON0 = (use_nhwc<<3)|(use_nhwc<<1)|1 = 0x01** (emitted :516-518; regular spatial donors emit 0x0b — the exact field the model/RTL currently reject), `_expand_grouped_weights` :286 (zero outside each group's ic/g slice), `pack_conv_weights_for_shape` :332, `_unpack_grouped_spatial_output` :365, `_reorder_grouped_spatial_weights_block16` :374, `make_conv2d_regs` :457-591 (47 register words), `write_regs_to_npu_task`/`enable_npu_units` :743/:747-763 (terminal tail: PC_BASE 0 / AMOUNTS 0 / VERSION 0 / ENABLE (6<<1)|1 = 0x0d), raw DMA emissions :523/:533/:551.
- **Stream composition:** 47 register words (w00 DPU S_POINTER 0x4004 … w46 DPU SURFACE_ADD 0x40c0) + terminal 4-word PC tail (w47–w50) + documented zero parity pad (w51) = **52 QWORDs**, matching the vendor descriptor (regcfg 47, parity pad 1, rocket count 52). Discriminating words: CVT_CON0 (w13, addr 0x104c) = **0x01** (grouped-spatial packing, use_nhwc=False); CVT_CON5 (w25, addr 0x1180, between DCOMP_ADDR0 w24 and CORE_MISC_CFG w26) = **0x7** (align_c=16, input pack_c2=8); CVT_CON1..4 (w14–17) = 0x10000 (1.0 scale).
- **value32 seam resolved:** the on-disk bundle/fixture `regcmd.bin` (SHA `8835296d0dab…`, 416 B) holds placeholder `dma<<16` value fields at w18/w24/w32 (0x10000000/0x20000000/0x30000000); the device capture records `command_stream.sha256 = fdb7a0be7f02…` (≠ bundle file). Runner `rocket_run.py` value32 = mask bits[47:16] ← raw dma (PATCH_MASKS :59-67). **Reconstruction: bundle regcmd + value32 patches @18/24/32 with the device-capture addresses {input 4096, weight 8192, output 12288} → SHA-256 exactly `fdb7a0be7f022712cbff89c78b242ad3bac7e6ee9237b2717179ee13ad197fa6` (byte-identical, 416 B).** The donor emits the raw dma in those three words ⇒ **the donor 52-word stream == the device-executed stream**.
- **Grouped-spatial field contract (no explicit group field in the stream; identity is implicit in the shape + packing fields):** ic=4 (DATA_SIZE1=0x30010: ic−1=3, align_c−1=0x10), ih=5/width_stride=5 (DATA_SIZE0=0x50005), ow=3 (DATA_SIZE2=3), atoms=9 (DATA_SIZE3=9), oh=ow=3 (DATAOUT_SIZE_0=0x20002), DATAOUT_SIZE_1=0xf (align_out_c=16), WEIGHT_SIZE0=0x480=out_c·9·16·2 (1152 B), WEIGHT_SIZE1=0x120=9·16·2 (288 B), WEIGHT_SIZE2=0x03030004 (kw=3, kh=3, kernels field=4), CONV_CON1=0x120, CONV_CON2=0x80 (grains 8), CONV_CON3=0x9 (stride 1,1), CBUF_CON0=0xb1, CBUF_CON1=3, FC_DATA_SIZE0=0x50005, FC_DATA_SIZE1=0x10, CORE_MISC_CFG=0x201, CUBE W/H=2/2 (oh_cube=ow_cube=3), CUBE_CHANNEL=0x3000f (cube_c=16), WDMA_SIZE_0=0xf, WDMA_SIZE_1=0x20002, DST_SURF_STRIDE=0xc0, SURFACE_ADD=0x180, DATA_FORMAT=0x48000002, FEATURE_MODE_CFG=0x1e4, BS/BN=0x53, BS_OW=0x126, EW_CFG=0x383, OUT_CVT_SCALE=0x10001. Weight BO layout is **[OC][kh][kw][IC_aligned16]**; the real output is 72 B (9 atoms × oc4 × 2 B, logical NCHW [1,4,3,3] fp16, host-numpy oracle tolerance 0.2); the device output BO is 384 B (192 fp16 elements, out_width_stride=12) unpacked by `_unpack_grouped_spatial_output`.
- **Fixture status:** `tests/conv/fixtures/conv_grouped_3x3_c4_oc4_g2_h5w5/` is already frozen and hash-bound (`FROZEN_CONV` in `test_conv_gemm_vendor_fixture_contract.py`; fixture status READY_CAPTURE_BOUNDED_CANDIDATE) — no new freeze is needed for this case.
- **Current rejection (unchanged by this commit):** the model's conv-simple branch rejects with `DecodeError(2, 'CNA CVT_CON0 is not the captured packing-family mode')` (model :437-441); the RTL twin rejects with `DECODE_ERROR code=2` in the CHECK state; the case remains in `VENDOR_NEGATIVE_BUNDLES` (model :668).
- **Next (next commit of this unit):** decoder + model extension — accept CVT_CON0=0x01 in the conv-simple path only under exactly this field/shape contract (taps=9 non-oc_major spatial, WEIGHT_SIZE0/1 = out_c·9·16·2 / 9·16·2, CVT_CON5=7, ic=4/oc=4 pattern; reject if the extension would widen beyond the evidenced pattern); a new weight mode for [OC][kh][kw][IC16]; positive decode + donor/device stream identity tests + negative mutations (same codes in model and RTL); move the case out of `VENDOR_NEGATIVE_BUNDLES` into the positive registry; re-run the model self-test, the decode-unit positive + `--vendor-negative` (the remaining 4 bundles must keep rejecting with unchanged codes), `make generated-check`, and the SHA-bound sim gates on the committed tree.

## Vendor bundle #1 — Commit B: decoder + model extension — 2026-11-16 (`conv_grouped_3x3_c4_oc4_g2_h5w5`)

**Scope:** per the "Next" line of the contract-evidence entry above: accept the grouped-spatial capture in the conv-simple decode path under exactly the evidenced field/shape contract, add the new weight mode, and move the case into the positive registry. RTL changes are confined to the decode twin; the front's wmode-3 execution is a follow-up unit (see boundary below). No error expectation changed anywhere (the remaining negative bundles keep code 2).

**Model (`tests/conv/runtime/conv_runtime_model.py`):**
- New `grouped_spatial` gate in the conv-simple path, true only for `(not depthwise and ic==4 and out_c==4 and align_c==16 and taps==9 and cvt5==7 and weight_bytes_field==out_c*taps*align_c*2 and per_kernel_field==taps*align_c*2)` — exactly the frozen C4/OC4/G2/align16/3x3 pattern; every other shape (including oc>8, where the grouped and 16-OC-chunked WEIGHT_SIZE0 totals collide) stays an explicit rejection (fail-closed).
- `cvt0_expected` gains the grouped branch → 0x01 (conv_gemm-keyed, non-NHWC; the conv_simple kernel-keyed spatial is 0x0b, so the stream's 0x01 remains discriminative).
- New weight mode `'grouped_spatial'` (chunk_lanes=0): `weight_lanes=out_c*align_c` (64), `frame_weight_halfwords=kernels*align_c` (64), `weight_halfwords=taps*weight_lanes` (576), `weight_bytes=1152=0x480`; the existing size + frame checks pass unchanged (frame 64 ≤ lanes 64).
- The case moved out of `VENDOR_NEGATIVE_BUNDLES` (4 remain) into `CASES` ('conv-simple').
- `check_case` freezer fixes: the 6th shape group is `wic` = in_c/groups (was misnamed `stride`); the stride re-check dropped (CONV_CON3's stride is stream-validated inside decode()); new `in_c == groups*wic` assertion; non-NHWC input extent = ceil(max(in_c,align_c)/pack_c2)·ih·iw·pack_c2·2 (grouped: 2·25·8·2 = 800 B) vs the NHWC real extent; the manifest packing has no `c2_in`, so `expected['pack_c2']` stays None → skipped (honest).

**RTL twin (`rtl/cmac/experimental/runtime/rk_conv_runtime_decode.sv`):** `d_grouped` declared + derived with the same gate; added to the (family54‖oc_major) branches of `d_weight_lanes`/`d_chunks`; `d_cvt0_exp` += `d_grouped ? 32'h01`; `d_frame_weight` grouped branch `kernels*align_c` (=64 — the prior `kernels*ic`=16 was wrong for this mode); `cfg_weight_mode` += `d_grouped ? 2'd3` (wmode 3 = grouped [OC][kh][kw][IC16]; wmode 0's taps==1 oc-major byte-identity unchanged); `cfg_chunk_lanes` 0-branch += d_grouped; port/seam/CHECK comments updated.

**Harness (`tests/conv/runtime/run_decode_unit.py`):** golden `weight_mode_id` += `'grouped_spatial': 3`; new `--mutations [CASE]` mode with the `MUTATION_CASES`/`GROUPED_GATE_MUTATIONS` table + `field_tag`/`find_word_index`/`set_value32` helpers: rewrites exactly one value32 in the accepted stream and requires the same rejection code from the golden model (a model ACCEPT = test_defect) and from the RTL (an RTL DECODE_OK = divergence FAIL).

**Gates (actual, this host; iverilog 14.0 (devel) s20260301-964-g3c970ad81-dirty; `build/verif/host_guard/safe_run.sh` is ABSENT — `BENCH_MIN_BATTERY=30 BENCH_CPUS=0-1 BENCH_CPU_QUOTA=60` + direct invocation, recorded honestly):**
- Model self-test `python3 tests/conv/runtime/conv_runtime_model.py`: **17/17 PASS, 0 field-map problems**; grouped row `conv-simple conv_grouped_3x3_c4_oc4_g2_h5w5 5x5 k3x3 s1 C4->OC4 3x3 in=800 w=1152 out=384 fp16 grouped_spatial pack=8 align=16/16`.
- Positive decode unit: **17/17 PASS** → `build/runtime-conv-lab/decode-unit/iverilog-20261116T093252Z/report.json`. The RTL decoder ACCEPTS the grouped case with **wmode=3** and every cfg field == golden model (ih=5 iw=5 oh=3 ow=3 kh=kw=3 stride=1 dw=0 ic=4 ical=16 pack=8 planes=1 oc=4 kernels=4 blocks=1 wmode=3 align=16 fp16=1 in_base=4096 w_base=8192 out_base=12288 in_bytes=800 w_bytes=1152 out_bytes=384 surface_add=384 taps=9 frame_w=64 w_hw=576 w_lanes=64 block_stride=9 total_atoms=9 plane_words=200 pixel_bytes=16 plane_bytes=400 block_bytes=144 chunk_bytes=1152 block_plane_bytes=144 real_mask=15).
- Gate-boundary mutations (`--mutations`): **5/5 rejected with code 2 in BOTH model and RTL** → `build/runtime-conv-lab/decode-unit/mutations-20261116T093205Z/report.json` (model sha256 `7e85a34e2bcab744b62586261f0eb3fa8befc0dd80e1e9a976c3dcc2c0bf020b`). Each mutation rewrites exactly one value32 of the accepted stream: CVT_CON0 0x01→0x0b (w13), CVT_CON5 7→3 (w25), WEIGHT_SIZE0 0x480→0x1200 (w8), WEIGHT_SIZE1 0x120→0x240 (w9), CNA_DATA_SIZE1 ic-1 3→7 (w5; target/addr fields preserved). Model message for all five: "CNA CVT_CON0 is not the captured packing-family mode" (the cvt0 check fires first in both sides). **Finding (honest record):** the first wiring run (`mutations-20261116T093031Z`, superseded) carried an ic8 expression `(word & 0xffff) | (7 << 16)` that destroyed the word's 16-bit target field (0x0201→0x0000); both model and RTL then rejected with code 1 (non-canonical tag) — matching codes for the WRONG reason. Caught by report-message inspection, fixed to `set_value32(word, (7<<16)|((word>>16)&0xffff))`, re-run → code 2 in both.
- `--vendor-negative all` (now 4 bundles): **3/4 matched + 1 SKIP** → `vendor-negative-20261116T093354Z/report.json`; legacy h9w9 + depthwise task0/task1 still code 2, conv_py still SKIP 112>54 (bench capacity; the cmd_last extension is a separate change). Rejection codes unchanged.
- Donor stream identity (`tools/conv/compare_grouped_vendor_donor.py`): 52/52, exit 0 (donor outside the repo, SHA-pinned; unchanged by this commit).
- `make generated-check`: exit 0.
- SHA-bound sim gates (dispatcher corpus 45/57 + six-family mixed-top): the prior evidence was hash-bound to `e01d9e9d` and is stale by construction on this revision (the decode RTL is in both closures). The d_grouped gate is false for every stream in those registries (no 52-word corpus case has ic=oc=4 with the grouped size tie), so the change is behavior-preserving there — but the evidence must still be re-established on the committed revision: launched in the background on the committed revision (results recorded on completion; follow-up entry below).

**Scope boundary (unchanged / follow-up):**
- Front execution: the front's tap advance `n_group_hw += cfg_weight_lanes` and block base (wmode-2 only, else 0) coincidentally coincide for c1_blocks=1 grouped addressing, but the ASSEMBLE frame-lane mapping for [OC][IC16] (4 real of 16 IC lanes) is unverified → the front's wmode-3 support/verification is a follow-up unit before any full-runtime equivalence replay of this case. The decode unit does not compile the front; the equiv/corpus/mixed-top registries do not include this case, so their gates are unaffected.
- The conv-simple corpus case `conv_simple_fp16_grouped_3x3_c8_h8_w8_oc8_g2` is a different donor family (conv_simple.py) — do not merge contracts.

**Synth-closure impact (staleness note):** the accepted section-5 build `build/merged-image/synth-20261116T033122Z` was rendered from the pre-Commit-B tree (source manifest `38eb3f75…`), and its `build.tcl` includes `rk_conv_runtime_decode.sv` in the synthesized closure → it is **stale by source revision** with respect to this commit. A fresh render+synth must re-establish the section-5 exit on the new revision before "ready to run on FPGA" is re-claimed; sequencing: after the remaining decoder units land (each unit re-hashes the tree).

**Next (exactly one):** vendor bundle #2 `conv_legacy_3x3_c4_oc4_h9w9` — establish the field contract by in-repo donor-vs-device stream comparison (donor family `conv_legacy.py`, distinct from conv_gemm/conv_simple); investigate the weight-layout gap (device WS0=0x240=576 B vs 16-lane chunked 4608 B, align_c=16); it stays a documented rejection unless the donor evidence supports the pattern (no error-expectation changes).

## Vendor bundle #2 — legacy kh-major contract evidence (Part 1) — 2026-11-16 (`conv_legacy_3x3_c4_oc4_h9w9`)

**Scope:** Part 1 of unit #2 — establish the field contract for the legacy vendor case by in-repo donor-vs-device stream comparison (the "Next" card above). No RTL or model changes in this commit; no error expectation changed (the case stays in `VENDOR_NEGATIVE_BUNDLES`).

- **Result: 52/52 QWORD field-exact + data-plane prefixes, reproducible in-repo.** `python3 tools/conv/compare_legacy_vendor_donor.py` (new, committed in this unit) reconstructs (a) the donor stream from the pinned donor source alone, (b) the device-executed stream from the frozen vendor bundle plus the device capture, compares all 52 words, then compares the donor's seed-42 packed weight/input tensors against the leading bytes of the bundle buffers; **exit 0 on this host** (RESULT: ALL 52 QWORDS AND DATA PREFIXES MATCH).
- **Donor pin:** `/home/a/rk3588/examples/conv_legacy.py`, SHA-256 `b4cc1f57ef782fe3f89ec61d4b94f841b2a2820a912609f3755fbf517f9efad9` == family manifest `source_example_sha256` (989 lines; a **third donor family**, distinct from `conv_gemm.py`/`conv_simple.py`). Import: every top-level statement exec'd verbatim **except the eight module-level device-buffer setup assignments at lines 198–205** (`fd = os.open("/dev/dri/card1", …)` + five `mem_allocate` tuple-target assignments + two `ctypes.cast` bindings) — the tool skips exactly that pinned set and asserts `skipped == [198..205]`, so any donor edit is an explicit failure; everything else is pure (constants, ctypes structs, the `reg` class, function definitions) and the main flow sits under the `__main__` guard at line 843. Donor line pins: `should_use_nhwc_pack` :232, `_is_kh_major` :222 (ic4/oc4/k3x3/g1 ⇒ True), `_conv_align_c` :235 (→8), `_conv_input_pack_c2` :240 (→8), `_conv_params` :260 (`use_nhwc` True for this shape), `_expand_grouped_weights` :283, `_pack_kh_major` :295, `_pack_default` :304, `pack_conv_weights_for_shape` :329 (routes to `_pack_kh_major` via `_is_kh_major`), `_pack_conv_input_fp16` :339 (NHWC `(in_h, width_stride, in_c)`), `make_conv2d_regs` :456–600 (47 register words; raw DMA emissions :525/:535/:553), `enable_npu_units` :598 (terminal tail PC_BASE 0 / AMOUNTS 0 / VERSION 0 / ENABLE (6<<1)|1 = 0x0d), `run_conv2d` :648 (`hw_out_fp16` forced True at :655 via `is_spatial`; `np.random.seed(42)` at :657; weight pack at :681; input pack at :720; direct non-PC-chain submit at :797). Shape from the manifest `source_shape_parameters`: `conv2d_b1_c4_h9_w9_oc4_wic4_k3x3_g1` (batch 1, ic 4, 9×9 → 7×7, oc 4, k 3×3, g 1, weight_in_c 4).
- **Stream composition:** 47 register words (w00 DPU S_POINTER 0x4004 … w46 DPU SURFACE_ADD 0x40c0) + terminal 4-word PC tail (w47–w50) + documented zero parity pad (w51; vendor descriptor `regcfg_amount_qwords=47`, `parity_pad_qwords=1`, `terminal_tail_style=pc_base_zero`, rocket 52, `repeat_submissions=1`) = **52 QWORDs**. value32 seams at w18/w24/w32 (FEATURE_DATA_ADDR / DCOMP_ADDR0 / DST_BASE_ADDR): the on-disk bundle holds placeholder `dma<<16` value fields; the device capture (`build/rk3588-example-captures/results/conv-gemm-vendor-20261105T214000Z/conv-gemm-vendor/conv_legacy_3x3_c4_oc4_h9w9/capture.json`) records status OK, addresses {input 4096, weight 8192, output 12288}, `hashes.command_stream.sha256 = 9173a48b…` (== `regcmd_patched`). **Reconstruction: bundle regcmd (SHA `12e5033f…`, 416 B) + value32 patches @18/24/32 with the capture addresses → SHA-256 exactly `9173a48bd4529934375f2563bfdd7b17a7bb73e18c0fb5036685c73f3ed2460f` (byte-identical)** ⇒ donor 52-word stream == device-executed stream; fixture regcmd == bundle.
- **Field contract (all donor-derived, stream-verified, donor == device):** S_POINTER 0x0e; CONV_CON1 **0x6000b120** = (1<<30)|(1<<29)|((7+4)<<12)|(2<<7)|(2<<4); CONV_CON2 0xc0 (grains 12); CONV_CON3 0x9; DATA_SIZE0 0x000a0009 (ih 9, width_stride 10); DATA_SIZE1 0x30008 (ic−1=3, align_c−1=7); DATA_SIZE2 0x7; DATA_SIZE3 0x31; WS0 0x240; WS1 0x90; WS2 0x03030004; CBUF_CON0 0x1b; CBUF_CON1 0x6c (`_cbuf_entries(10,8,9)` = ceil(80/32)·9·4 = 108); CVT_CON0 0x0b; CVT_CON1–4 0x10000 (1.0 scale); DMA_CON0 0xf000f; DMA_CON1 0xa; DMA_CON2 0x50; FC_DATA_SIZE0 0x90009; FC_DATA_SIZE1 8; CVT_CON5 0xf; CORE_MISC_CFG 0x201; CORE_DATAOUT_SIZE_0 0x60006; CORE_DATAOUT_SIZE_1 0xf; CORE_RESERVED_3030 0; FEATURE_MODE_CFG 0x1e4; DATA_FORMAT 0x48000002 (out_fp16=True); DST_SURF_STRIDE 0x340; DATA_CUBE 6/6/0/0x3000f; BS_CFG 0x53; BS_OW_CFG 0x126; WDMA_SIZE_0 0xf; WDMA_SIZE_1 0x60006; BN_CFG 0x53; EW_CFG 0x383; EW_CVT_SCALE 1; OUT_CVT_SCALE 0x10001; SURFACE_ADD 0x680 (52·2·16); tail PC 0/0/0/0x0d; parity pad 0. Donor constants: FP16_ATOM_ELEMENTS=16, RK_CBUF_BANKS=12, RK_MAX_CONV_FLAT_STRIDE=992, UNPACK_C2=8; helpers `_feature_grains`→12 (NHWC spatial: floor(in_h+kh)), `_data_bank`→11 (spatial+NHWC: RK_CBUF_BANKS−1).
- **Correction of the stale "Next" card numbers:** CONV_CON1 is **0x6000b120** (not the "0x60002D20" carried in an earlier checkpoint), and the weight-layout gap is device WS0 0x240 (576 B) vs the model's 16-OC-chunked expectation **0x900 (2304 B) at align_c=8** — not "4608 B / align_c=16" (that arithmetic assumed align_c=16; this case is align_c=8).
- **Data plane (the crux for the Part-2 decision):** the donor's seed-42 tensors, packed exactly as `run_conv2d` does — weights via `pack_conv_weights_for_shape` → `_pack_kh_major` → **[kh][kw][OC][IC8] kh-major, 9·4·8·2 = 576 B = device WS0**, input NHWC (in_h, width_stride, in_c) 720 B — match the leading bytes of the bundle's `weight.bin`/`input.bin` **byte-for-byte** (tails 3520/3376 B all zero; bundle SHAs == manifest pins). The kh-major [ky][kx][OC][IC8], align_c=8, NHWC layout is therefore **proven device-executed**, not merely claimed.
- **Current rejection (unchanged by this commit):** the golden model on the relocated device stream (sha `9173a48b…`) rejects with `code=2, 'WEIGHT_SIZE0 total size disagrees with the decoded weight layout'` — a **weight-layout** rejection, not a packing-mode one: the cvt0 check passes at 0x0b (conv-simple spatial expectation, model :456–461); `oc_major` False (taps=9 ≠ 1, model :431–433); `grouped_spatial` False (align_c=8 ≠ 16, cvt5=0xf ≠ 7, model :446–449) — so the stream falls to the default 16-OC-chunked branch (model :475–477: chunk_lanes=16, kernels=min(oc,8)=4, c1_blocks=1, chunks=ceil(4/16)=1, weight_lanes=16·8=128, weight_halfwords=9·128·1=1152, weight_bytes=**2304=0x900**). The per-kernel check passes (0x90 == 9·8·2 = 144, model :508), so the rejection is the total-size check at model :511–513: 0x240 ≠ 0x900. The RTL twin rejects with the same code 2 (Commit B `--vendor-negative` run, unchanged by this commit). The case stays in `VENDOR_NEGATIVE_BUNDLES` for the decoder contract only.
- **Fixture status (corrects the stale "no frozen fixture" note):** `tests/conv/fixtures/conv_legacy_3x3_c4_oc4_h9w9/` is already frozen with the full bundle set (capture.json, device_out.bin, expected.bin, input.bin, job.json, manifest.json, oracle_recomputed.bin, regcmd.bin, weight.bin); SHAs match the manifest pins (regcmd `12e5033f…`, input `dc0282b9…`, weight `c5b19d54…`, expected `41228d27…`). No new freeze is needed for this case.
- **Tool bugs found/fixed during this unit (honest record):** (a) the first donor import assumed zero module-level calls → PermissionError at line 198 (`os.open("/dev/dri/card1")`); (b) the skip check matched only bare `Name` targets and missed the five tuple-target assignments at 199–203 → NameError `fd`; (c) `_pack_conv_input_fp16` takes the per-batch 3-D tile (`input_nchw[0]`, as `run_conv2d` :720 passes it), not the 4-D batched tensor. All three fixed; the recorded exit-0 run is the final revision.
- **Decoder decision preview (Part 2):** per the plan's "stays a documented rejection unless the donor evidence supports the pattern" — the donor evidence here **supports the pattern** (kh-major [ky][kx][OC][IC8], align_c=8, NHWC, taps=9, single tile, device-execution-proven above). Part 2 decision: extend (a new weight mode for exactly this evidenced pattern — model gate pinned to it + RTL twin + harness golden + gate-boundary mutations + registry move `VENDOR_NEGATIVE_BUNDLES` → `CASES`) or keep the documented rejection.
- **Next (exactly one):** unit #2 Part 2 — the decoder decision on the evidenced kh-major pattern (no error-expectation changes until the decision lands; the remaining negative bundles keep their codes).

## Vendor bundle #2 — decoder extension for the evidenced kh-major pattern (Part 2) — 2026-11-16 (`conv_legacy_3x3_c4_oc4_h9w9`)

**Scope:** Part 2 of unit #2 — per the Part-1 decision preview the donor evidence supports the pattern, so the decoder is extended with a new weight mode pinned to exactly the evidenced legacy kh-major profile: model gate + `'legacy_kh_major'` weight mode, RTL twin, harness golden map + gate-boundary mutations, and the registry move `VENDOR_NEGATIVE_BUNDLES` → `CASES['conv-simple']`. No other error expectation changed; the remaining negative bundles keep their codes (verified below).

- **Model (`tests/conv/runtime/conv_runtime_model.py`):** new `legacy_kh_major` gate `(not depthwise and ic == 4 and out_c == 4 and align_c == 8 and taps == 9 and cvt5 == 15 and weight_bytes_field == out_c*taps*align_c*2 and per_kernel_field == taps*align_c*2)` — pinned to the frozen C4/OC4/3x3/G1 capture; the redundant `WEIGHT_SIZE0` word selects the order (0x240 differs from the 16-OC-chunked total 0x900 at align_c=8 and from the grouped-spatial profile's align_c=16/cvt5=7), so any other shape or total stays an explicit rejection. New weight mode `'legacy_kh_major'` (chunk_lanes=0): weight_lanes = out_c·align_c = 32, frame_weight_halfwords = kernels·align_c = 32, weight_halfwords = 288, weight_bytes = 576. `cvt0_expected` gains an explicit legacy branch → 0x0b (conv_legacy-keyed, NHWC; stated explicitly rather than left to the spatial fallthrough). Self-test **18/18, 0 field-map problems**; legacy line: `PASS conv-simple conv_legacy_3x3_c4_oc4_h9w9 9x 9 k3x3 s1 C4->OC4 7x7 in= 648 w= 576 out= 1664 fp16 legacy_kh_major pack=4 align=8/16`.
- **RTL (`rk_conv_runtime_decode.sv` + `rk_conv_runtime_core.sv` + `rk_conv_runtime_front.sv` + `tb_runtime_decode_unit.sv`):** `d_legacy` gate mirrors the model (align_c==8, cvt5==15, ws0 == oc·taps·align_c·2, ws1 == per_kernel); `d_weight_lanes` first branch (kernels·align_c = 32, since oc == kernels == 4); `d_chunks` == 1 branch; explicit `d_cvt0_exp` 0x0b branch; `d_frame_weight` += `(d_grouped || d_legacy)` → kernels·align_c (the default kernels·ic walk is wrong for this mode); `cfg_chunk_lanes` 0-branch += `d_legacy`. **`cfg_weight_mode` widened from 2 to 3 bits** (decode port, core wire, front input, tb wire): the first Part-2 attempt used `2'd4` on the 2-bit port — iverilog flagged `warning: Numeric constant truncated to 2 bits` (4 truncates to wmode 0, i.e. a silent mislabel as the 54-word kh-major walk); the port was widened instead of forcing the value, so wmode-4 is a real distinct value. wmode encoding now: 0 kh/oc-major, 1 depthwise, 2 chunked, 3 grouped-spatial, 4 legacy kh-major.
- **Harness (`tests/conv/runtime/run_decode_unit.py`):** `weight_mode_id` += `'legacy_kh_major': 4`; new `LEGACY_GATE_MUTATIONS` (5) + `MUTATION_CASES` entry. **Documented deviation from the pinned candidate:** the originally pinned `WEIGHT_SIZE0 0x240 → 0x900` rewrite is infeasible — 0x900 is exactly the 16-OC-chunked total for this geometry, so that stream re-decodes as `chunked` and the model ACCEPTS it (a test_defect, not a rejection); it is replaced by `0x480` (the grouped-spatial total at align_c=8), which falls to the chunked branch and fails the weight-total check. Final table (all code 2 on both sides, traced end-to-end before implementation): `cvt5_pack_c8` (CVT_CON5 15→7; model weight-total 0x900 vs 0x240, RTL line-stride via d_nhwc=0), `ws0_grouped_total` (WS0 0x240→0x480; weight-total check), `ws1_per_kernel_2x` (WS1 0x90→0x120; per-kernel check), `ic8_off_contract` (CNA_DATA_SIZE1 upper half 3→7, the generic `None` case that keeps the lower half align_c−1=7; model CVT_CON5 pack check, RTL pack range gate), `oc8_off_contract` (CNA_WEIGHT_SIZE2 0x03030004→0x03030008, kernels_field 4→8; cube-channel geometry cross-check, model :407 / RTL :604).
- **Gates (all on this committed revision; iverilog 14.0 (devel) `s20260301-964-g3c970ad81-dirty`; launched with `BENCH_MIN_BATTERY=30 BENCH_CPUS=0-1 BENCH_CPU_QUOTA=60`; `build/verif/host_guard/safe_run.sh` is absent on this host — recorded, not worked around):**
  - Model self-test: 18/18, exit 0.
  - Decode-unit positive: **18/18 PASS, exit 0** — `build/runtime-conv-lab/decode-unit/iverilog-20261116T110726Z/report.json` (legacy case: decoder config equals the golden model, wmode=4).
  - Gate-boundary mutations: **10/10 PASS, exit 0** — grouped 5 (codes unchanged from Commit B) + legacy 5 (all code 2 in model and RTL) — `mutations-20261116T110726Z/report.json`.
  - Vendor-negative: **2/3 PASS + 1 SKIP, exit 0** — depthwise task0/task1 `code=2` unchanged; `conv_py_3x3_c32_oc128_h14w14_fullsetup` 112 QWORD > bench 54 `SKIPPED_BENCH_CAPACITY` unchanged — `vendor-negative-20261116T110726Z/report.json`.
  - `tools/conv/compare_legacy_vendor_donor.py`: exit 0 on this revision (52/52 QWORD donor==device, stream SHA `9173a48b…` == capture; data prefixes match) — Part-1 tool, unchanged.
  - `make generated-check`: exit 0.
  - **Superseded runs (recorded, not evidence):** the first Part-2 battery `…-20261116T110354Z` (all three modes) failed at compile — the wmode-4 truncation warning above; the `9da1ae51` corpus gate `corpus-20261116T094042Z` (57/57 per-case identical to the Task-E and dispatcher baselines) and the `9da1ae51` mixed-top run cover the tree **before this RTL change** and are superseded by this commit.
- **Stale by source revision (by design):** section-5 bitstream `synth-20261116T033122Z` (decode RTL is in its closure); fresh render+synth after the decoder units settle. Fresh SHA-bound corpus + mixed-top sim gates launched on this commit; their results are recorded in the follow-up entry.
- **Next (exactly one):** unit #3 — `conv_depthwise_3x3_c3_oc3_h11w28_task0/task1` (oracle-verified freeze of the unfrozen 2026-11-05 capture first; byte-identical 52-QWORD regcmd pair, depthwise-spatial `CVT_CON0=0x1` rejection).

## Vendor bundle #3 — manifest BO correction + freeze disposition — 2026-11-16 (`conv_depthwise_3x3_c3_oc3_h11w28_task0/task1`)

**Scope:** unit #3 Part 1 — correct the two split-task rows' output-surface fields in the family manifest against the device capture, then run the oracle-verified freeze of the unfrozen 2026-11-05 capture. No RTL/model changes; no error expectation changed; no fixture was created because the freeze is a genuine, evidence-backed REJECT (recorded below, not forced green).

- **Manifest correction (applied, `build/rk3588-example-captures/conv-gemm-vendor/manifest.json`, 4-line diff):** both `_task0` and `_task1` rows: `conv_layout.hardware_output_bytes` 15104→**7552**, `conv_layout.hardware_output_elements` 7552→**3776**. Evidenced value (four independent sources agree): device capture `output.bin` = 7552 B, SHA-256 `23762b457623a1a1…` (both tasks, `results/conv-gemm-vendor-20261105T214000Z/`); donor `conv_legacy.py` :807 `out_c1 = ceil(align_out_c=16 / unpack_c2=8) = 2` planes, :819 `read_output(2 × 236 × 8)` = 3776 fp16 elements = 7552 B; the BLOCKED two-task row already carried 7552/3776; the family generator's own formula (`prepare_bundles.py:408` `out_count = ((align_out_c+c2-1)//c2) × out_width_stride × c2` = 2×236×8 = 3776). The 15104 was the 4-plane size from the depthwise *register channel field* (`_align_up(align_out_c,32)/8`, donor :477) — a register-channel artifact, not the readback surface. **Documented deviation from the pending list:** `sizes.output_buffer_bytes` is **kept at 15104** — it is the declared job output BO (the split `job.json` declares output size 15104; the invariant `sizes.*_buffer_bytes == job.json buffer size` holds for every row, and the README documents the declaration as `DPU_DATA_CUBE_CHANNEL=0x1f` + `SURFACE_ADD=7552` → two 7552-byte surface groups). Declared BO (15104) > actual hardware surface (7552) is the same relation as the other READY rows (declared 4096 vs surface 512/1664). Runtime-model consistency: the extent cross-check (`conv_runtime_model.py:1004-1008`, decoded output extent vs `layout.hardware_output_bytes`) now agrees with both the decoded extent and the 7552-B device BO; the old 15104 would have been a spurious mismatch.
- **Validation after the edit:** `check_oracles.py` **PASS 10/10** (all `max_abs_diff=0.0`); `validate_bundles.py` shows only the 13 pre-existing environmental `missing source /home/fedora/…` errors (donor tree lives at `/home/a/rk3588/examples` on this host; every error is a source-path lookup, none involves the changed fields — the pre-fix tree produces the identical error set). `git diff` = exactly the 4 intended lines; `sizes` blocks byte-identical; no other row changed (script re-parse assert).
- **Freeze: REJECT — recorded, root-caused, not forced.** `python3 tools/conv/freeze_vendor_fixtures.py --case …_task0 --case …_task1` → both **REJECT**, exit 1: `independent oracle does not reproduce the device output` (`exact: false, mode: tolerance, max_abs_diff: 3076082.5` (fp32-reinterpret of the fp16 surface), `tolerance: 0.2, compared_bytes: 3776`; repack facts `values: 1888, c2: 8, stride: 236`). **Root cause (position-level diagnosis):** the device capture is a **partial computation** — of the 702 logical output values (3 ch × 9 × 26), only **48 are non-zero**: exactly the first 16 output pixels (h=0, w=0..15) for each of the 3 channels, and **all 48 are bit-exact against the oracle**; the remaining 654 oracle values are zero in the device BO (636 over the 0.2 tolerance); plane 1 (the second 8-lane group, unused for out_c=3) is all zero. No inf/nan in the capture (raw leading bytes `21c8ac3e…`). **Independently documented at capture time** — `results/…/host-analysis/summary.tsv` (a second, independent unpack implementation, `host-analysis/compare.py`): both task rows `submit_ret 0, exact_pass False, tolerance_pass False, logical_exact_elements 48/702, max_abs_diff 12.84375, over_tolerance 636, output_sha256 23762b45…`. The capture-time `validation.json` is host-side only (`scope: "host-side schema, range, hash and NumPy oracle checks only; no board, vendor ioctl, FPGA or silicon action"`), so the family never claimed device-oracle agreement; the case was admitted READY as a replay/decode bundle, which it remains. **Disposition:** this case is **not** an oracle-consistent fixture and no fixture was created; admission rule 3 of the freezer is the correct behavior. The partial single-submit computation of this depthwise-spatial profile on the 2026-11-05 capture is recorded as a documented capture characteristic (re-capture with explicit RK3588 authorization is the only path to an oracle-consistent fixture, and is out of scope here — no hardware action was requested or taken). The checkpoint card's expectation ("mode exact or tolerance 0.2") is falsified by the evidence; per the rules the REJECT is the record, not a green run.
- **Next (exactly one):** unit #3 Part 2 — decoder decision on the depthwise-spatial pattern (current: `DECODE_ERROR code=2` at word 51, `CVT_CON0=0x1` outside the captured packing-family set; donor evidence to gather: `_direct_submit_repeat` :437-445, depthwise path in `run_conv2d` :648-828, `make_conv2d_regs` :456-593; extend like legacy only if the stream-verified donor evidence supports a pinned pattern, else keep the documented rejection).

## Vendor bundle #3 — depthwise-spatial decoder decision (Part 2) — 2026-11-16 (`conv_depthwise_3x3_c3_oc3_h11w28_task0/task1`)

**Scope:** decide, on stream-verified donor evidence, whether the decoder extends to the depthwise-spatial pattern or keeps the documented rejection. **Decision: keep the documented rejection; no model/RTL/error-expectation change.** The two cases remain in `VENDOR_NEGATIVE_BUNDLES`; `decode()` rejects code 2 (`CNA CVT_CON0 is not the captured packing-family mode`, `conv_runtime_model.py:475-481`) and the RTL decoder agrees (fresh battery at HEAD below).

- **Why the rejection is correct, not blind:** the conv_simple family's spatial fallthrough expects `CVT_CON0=0x0b` (kernel-keyed conv_simple convention); this profile is `0x01` (CVT_BYPASS only, non-NHWC) — a different, donor-pinned convention (donor :516-518 `((use_nhwc<<3)|(use_nhwc<<1)|1)` with `use_nhwc=False`). All three weight-order templates (`oc_major`/`grouped_spatial`/`legacy_kh_major`) explicitly require `not depthwise`, so no template silently claims this stream.
- **Why no extension (yet):** the positive decode path requires an oracle-verified frozen fixture (`load_case` needs `device_out.bin`); the freeze REJECTED (Part 1: partial computation, 48/702). A decoder contract with no fixture exercising it would be an unverified contract — worse than an explicit failure. This is the symmetric of unit #2, where the extension was paired with a byte-exact frozen fixture.
- **Pinned pattern (stream-verified donor evidence, new tool `tools/conv/compare_depthwise_vendor_donor.py`, committed, exit 0 at HEAD):** donor pinned SHA `b4cc1f57…` == manifest `source_example_sha256` (module-level device statements 198-205 skipped, same side-effect-free import as the legacy tool). (1) Split-pair invariants: task0 == task1 (both SHA `906cacd0…`), task0+task1 == the 832-B BLOCKED evidence regcmd with two-task descriptors [0,52) [52,104). (2) Device-stream reconstruction: bundle regcmd + value32 seams @18/24/32 (input 4096, weight 12288, output 16384) → SHA `4e41d625…` == the capture's recorded `hashes.command_stream.sha256` exactly. (3) **52/52 QWORD donor==device** (47 register QWORDs from `make_conv2d_regs(1, 3, 11, 28, 3, 3, 3, in, wt, out, groups=3, out_fp16=True)` — the non-PC-chain direct submit path :797-805, single tile (0,in_h) since is_spatial, `hw_out_fp16` forced true :655 — + PC tail + parity pad; seams marked). (4) Pinned fields: `CVT_CON0=0x01`, `CVT_CON5=0x7` (= `input_pack_c2-1`, donor :468/:536), `WEIGHT_SIZE0=WEIGHT_SIZE1=0x90` = kh*kw*align_c*2 (depthwise per-kernel == total, donor :480-481), `WEIGHT_SIZE2=0x03030001` (kw/kh/kernels=1), `CONV_CON1` mode=3, `CONV_CON2` grains=13 (donor `_feature_grains` :387 depthwise-spatial `min(13, floor)`), `CORE_MISC_CFG=0x203` (dw_en=1, op_en=1), `out_channel_field=31` = `_align_up(16,32)-1` (:477), `DST_SURF_STRIDE=236<<4`, output surface 2×236×8 fp16 = 7552 B. (5) Data plane: seed-42 diagonal expansion (:669-671) → `_pack_dw_spatial_major` (:319-327) `[1][3][3][8]` = **144 B weight prefix MATCH** (BO tail 3952 B all zero); non-NHWC c2=8 input pack (`_pack_conv_input_fp16` :341-350) = **4928 B input MATCH** (full buffer).
- **Gates at HEAD (`55c85dfb`, fresh):** vendor-negative battery exit 0 — 2/3 PASS (both depthwise tasks: RTL rejection code 2 == golden model code), 1 SKIP (`conv_py` 112 QWORDs vs bench capacity 54, documented; `cmd_last` extension separate), report `build/runtime-conv-lab/decode-unit/vendor-negative-20261116T131314Z/report.json`; `make generated-check` exit 0. No RTL/model file touched by this unit.
- **Path to future support (only if a re-capture is authorized):** RK3588 re-capture (explicit authorization required; out of scope, no hardware action requested or taken) → freeze → if oracle-verified, extend the conv_simple family with a `depthwise_spatial` gate (CVT_CON0=0x01 pinned above, weight mode to be added alongside wmode 0-4) + RTL twin + mutation battery. This section + the tool is the evidence base for that change.
- **Next (exactly one):** unit #4 — `conv_py_3x3_c32_oc128_h14w14_fullsetup` (112-QWORD family, bench-capacity bound, `cmd_last` extension separate).

## Vendor bundle #4 — full-setup decoder decision — 2026-11-16 (`conv_py_3x3_c32_oc128_h14w14_fullsetup`)

**Scope:** unit #4 — decide, on stream-verified donor evidence, whether the decoder extends to the 112-QWORD full-setup family or keeps the documented rejection. **Decision: keep the documented rejection; no model/RTL/error-expectation change.** The case remains in `VENDOR_NEGATIVE_BUNDLES`; `decode()` rejects with code 3 at the framing gate (`unsupported command length 112 (expected 52 or 54)`) — before any field check — and the RTL decoder rejects with the same code. The RTL replay of this bundle is additionally bench-capacity bound (112 > 54 QWORD, `SKIPPED_BENCH_CAPACITY`); extending the `cmd_last` protocol is a separate change per this plan, so no decoder extension is attempted in this unit.

- **Freeze: REJECTED (recorded, honest):** `python3 tools/conv/freeze_vendor_fixtures.py --case conv_py_3x3_c32_oc128_h14w14_fullsetup` exits 1 — the conv-layout oracle is the byte-exact surface repack of the bundle's `expected.bin` (`host_oracle_repack`), and the device `output.bin` is not bit-exact against it (the tolerance fallback reinterprets fp16 byte pairs as fp32 → `max_abs_diff 131072.0`, a meaningless comparison on an fp16 surface). **Unlike the depthwise case (unit #3), the capture is COMPLETE, not a partial computation:** all 18,432 elements are nonzero, all 18,432 are within the declared 0.12 host-numpy tolerance, max diff 0.015625 (one fp16 ULP), 18,422/18,432 bit-exact — 10 elements diverge by 1 ULP of hardware-vs-host rounding. Declared output BO == logical size == capture size (36,864 B = 16 c1-blocks × 144 stride × 8 c2, no padding; out_h·out_w=144 == stride, out_c=128 = 16×8 exactly). No fixture exists, so the positive decode path (`load_case` requires `device_out.bin`) cannot be built and the decoder contract cannot be extended with a positive case.
- **Pinned pattern (stream-verified donor evidence, new tool `tools/conv/compare_fullsetup_vendor_donor.py`, committed, exit 0 at this revision):** donor `/home/a/rk3588/examples/conv.py` pinned SHA `07c15957…` == manifest `source_example_sha256` (side-effect-free import: the only impure top-level construct is the `__main__` guard at line 2926, skipped; the `conv_expt` namespace package resolves via the donor's parent directory on sys.path; the planner module top level is a docstring). (1) Device-stream reconstruction: bundle regcmd (SHA `ae7ac6a3…` == manifest) + value32 seams @25/34/61 (input 4096, weight 20480, output 94208) → SHA `44b451b6…` == the capture's recorded `regcmd_patched` == `command_stream`. (2) **112/112 QWORD donor==device** (seams marked): the 108-word static table `setup_full_reg_qwords()` (lines 581-615: 4 CNA + 1 DPU S_POINTER + 48 CNA + 5 CORE + 50 DPU) with `patch_regs` writing the three DMA addresses in place by (target, addr16) key (lines 894-900; the `make_regs` special case at lines 714-718 for the only supported `LIST_SHAPES` entry, line 536) + the 4-word terminal PC tail from `write_tasks` (lines 921-959; `PC_CHAIN_TAIL_QWORDS = 4`, line 30; vendor descriptor `parity_pad_qwords: 0`, `regcfg_amount_qwords: 108`, `rocket_regcmd_count_qwords: 112`). (3) Pinned fields (donor == device at every word): CNA_CBUF_CON0 0x1040=0xb1 (w0/w15), CNA_CONV_CON1 0x100c=0x120 (w3/w5), CONV_CON2 0x1010=0x110, CONV_CON3 0x1014=0x9, DATA_SIZE0 0x1020=0xe000e (width_stride 14 | in_h 14), DATA_SIZE1 0x1024=0x1f0020 (in_c-1=31 | aligned 32), DATA_SIZE2 0x1028=0xc (out_w 12), DATA_SIZE3 0x102c=0x90 (144=out_h·out_w), WEIGHT_SIZE0 0x1030=0x12000 (73,728 = the whole weight BO), WEIGHT_SIZE1 0x1034=0x240 (576=in_c·kh·kw·2), WEIGHT_SIZE2 0x1038=0x3030080, CBUF_CON1 0x1044=0xe, **CVT_CON0 0x104c=0xb** (the spatial packing-family marker — the conv_simple spatial convention), CVT_CON1..4 0x1050-0x105c=0x10000, CVT_CON5 0x1180=0 (non-NHWC, per the donor's `use_nhwc ? (1<<in_c)-1 : 0` convention), DMA_CON0/1/2 0x1078-0x1080=0xf000f/0x38/0x8c, FC_DATA_SIZE0/1 0x1084/0x1088=0xe000e/0x20; CORE_MISC_CFG 0x3010=0x200, CORE_DATAOUT_SIZE_0/1 0x3014/0x3018=0xb000b/0x7f, CORE_RESERVED_3030 0x3030=0; DPU: S_POINTER 0x4004=0xe, FEATURE_MODE_CFG 0x400c=0x1e4, DATA_FORMAT 0x4010=0x48000002, DST_SURF_STRIDE 0x4024=0x900 (=144<<4), DATA_CUBE_WIDTH/HEIGHT 0x4030/0x4034=0xb, DATA_CUBE_CHANNEL 0x403c=0x7f007f, BS_CFG 0x4040=0x53, BS_OW_CFG 0x4050=0x126, WDMA_SIZE_0/1 0x4058/0x405c=0x7f/0xb000b, BN_CFG 0x4060=0x53, EW_CFG 0x4070=0x383, EW_CVT_SCALE_VALUE 0x4078=1, OUT_CVT_SCALE 0x4084=0x10001, SURFACE_ADD 0x40c0=0x1200. (4) Data plane: seed-42 (input first, then weight, `run_shape` lines 2766-2769) → `pack_weights` → `_pack_kh_major` (lines 675-683, align_c=16: [oc 16-block][ic 32-block][kh][kw]) = **73,728 B == the whole weight BO byte-exact (no tail)**; `pack_input` (lines 685-692, non-NHWC c2=8) = **12,544 B == the whole input BO byte-exact (no tail)** — a stronger data-plane pin than the legacy/depthwise cases, whose BOs carried zero tails.
- **Gates at this revision (`663036e7`, pre-commit; no model/RTL file is touched by this unit):** vendor-negative battery exit 0 — 2/3 PASS (both depthwise tasks: RTL rejection code 2 == golden model code), 1 SKIP (this case: `SKIPPED_BENCH_CAPACITY`, documented), report `build/runtime-conv-lab/decode-unit/vendor-negative-20261116T133642Z/report.json`; `make generated-check` exit 0.
- **Path to future support (separate change, not started):** bench-capacity / `cmd_last` protocol extension for >54-QWORD streams (first prerequisite — the RTL testbench cannot even hold this stream) → a new 108-word full-setup family template in model + RTL (the pinned table above is the evidence base) → a re-capture with a byte-exact oracle or an explicit fixture policy for 1-ULP fp16 rounding divergence → positive/negative tests.
- **Next (exactly one):** record the sim-gates follow-up entry when the in-flight `mixed-20261116T112205Z` a5150c58 mixed-top gate completes (background, launched 19:22 local; verify report.json: verdict + source_hashes 95/95 vs the a5150c58 blobs + tool/exit records, then append + commit). Then: fresh section-5 render+synth on the settled revision — all four decoder units are landed with no RTL change since `a5150c58`, and the staleness notes at :1638/:1673 require the section-5 exit re-established on the new revision before "ready to run on FPGA" is re-claimed.

## Sim-gates follow-up — corpus + six-family mixed-top gates on the settled decoder revision — 2026-11-16

**Scope:** close the sim-side obligations of the staleness notes at :1638 (Commit B) and :1673 (unit #2 Part 2): re-establish the SHA-bound corpus and mixed-top gates on the committed revision, and correct the gate-revision attribution of the 094042Z mixed-top report. No RTL/model/tool changes in this entry — the numbers below are the evidence record, all re-verified against the committed tree (`1f8ec2ae`).

- **Corpus gate on a5150c58 — `corpus-20261116T111205Z` (11:12:05Z → 11:16:02Z): 45/57 PASS, per-case identical to the baseline.** `tools.source_revision a5150c58cb…` (the corpus runner records the revision correctly), `worktree_dirty: true` (the report does not name the dirty file; the 101 hashed closure files all match the pinned revision, which is what the gate uses), `missing_source_inputs: []`, all seven family-manifest hashes identical to the baseline, Verilator `5.048 2026-04-26 rev v5.048`, python 3.12.3. `acceptance_status: INCOMPLETE_OR_FAILED_SWEEP` (exit 1) — the documented steady state, not a regression: full manifest sweep = 116 cases, configured sweep = 57, and the 12 not-ok are the documented set — 10 BLOCKED skips (conv-simple samepad/stride2/unpadded_pack/grouped-c8-oc8-g2, int8_addition, ew-int ×3 "no runnable capture", pooling zero_write ×2) + 2 int8 staging FAILs (`simple_conv_int8_5x5_c8_h8_w8_oc32`, `simple_conv_int8_depthwise_3x3_c64_h8_w8_oc64_g64` — `staging failed: buffer 'bias' has no aperture bank mapping`).
- **Per-case identity vs baseline `corpus-20261116T094042Z` (same 57-case set):** **0 differences in the result triple (ok, completed, status, result_code, skipped) across all 57 cases**; the only fields differing between runs are the five run-specific ones (`runner_duration_seconds`, `dispatch_command`, `simulator_log_sha256`, `staged_file_hashes` in 45 cases; `stage_command` in 47); **0 non-meta staged-file hash differences**; the `meta.json` differences are run-directory paths inside `buffers[].hex` only. ⇒ the a5150c58 3-file RTL change (decode twins et al.) is behavior-preserving across the entire 57-case corpus.
- **Source-hash delta baseline → current: exactly 3 files** — `rtl/cmac/experimental/runtime/rk_conv_runtime_{core,decode,front}.sv`; each baseline hash == the 9da1ae51 blob and each current hash == the a5150c58 blob (verified against `git show <rev>:<path>`); 101 hashed keys in both, none added/removed. = the a5150c58 changeset ∩ the corpus closure (the other five a5150c58 files — plan.md, the model, the decode-unit driver/tb, the legacy donor tool — are not in the corpus closure).
- **Mixed-top a5150c58 gate — `mixed-20261116T112205Z` (19:22:05 → 22:04 local): PASS.** status `PASS_BOUNDED_SIX_FAMILY_MIXED_TOP`; compile_exit 0 (compile_seconds 1.18 — iverilog 14.0-devel compiles this top in ~1.2 s on this host; the long pole is the vvp run, 9725.1 s ≈ 162 min), run_exit 0; `missing_pass_markers: []`; 7/7 pass markers (MIX op=0 slot=0 / op=1 slot=4 / op=2 slot=1, EWINT op=4 slot=3, FDIV op=5 slot=5, SIX_FAMILY families=6 dispatched_jobs=7, MIX_REPEAT op=2 slot=1 tag=6e110c12); stage_results 5/5 exit 0 (conv-simple, pooling, gemm, ew-fp16, ew-int); `bitstream_emitted`/`vivado_executed`/`hardware_accessed` all false; tools iverilog/vvp 14.0 (devel) `s20260301-964-g3c970ad81-dirty`, python 3.12.3.
- **Gate-revision proof (hashes, not the revision string):** the 95 `source_hashes` are computed at run start (before compile; the run started 19:22:05 local, after the 19:11:03 commit of a5150c58) and match the a5150c58 blobs **95/95** (re-verified against the committed tree this session; vs 9da1ae51: 92/95, mismatches = the 3 conv-runtime RTL files). The self-recorded `source_revision: 1f8ec2ae…` + `worktree_dirty: true` are a field-timing artifact: `run_unified_top_mixed.py` writes `source_revision` from `git rev-parse HEAD` at report-write time (22:04 local, after the 21:40:32 commit of 1f8ec2ae), while the hashes were pinned at run start. Judged by the hashes, this is the a5150c58 gate.
- **094042Z re-attribution (superseded, honest record):** the previously cited "a5150c58 mixed-top" report is actually the **9da1ae51 gate** — its 95 `source_hashes` match the 9da1ae51 blobs 95/95 (vs a5150c58: 92/95); its self-recorded `source_revision: a5150c58` is the same artifact in the other direction (run started 17:40:42, 42 s after the 17:40:00 commit of 9da1ae51; report written 20:20, after the 19:11:03 commit of a5150c58). It remains valid as a 9da1ae51 gate (status PASS, the same 7 markers, run_exit 0) but is superseded by 112205Z; **never cite 094042Z as a5150c58 evidence**.
- **First-attempt PATH failure (honest record):** the first sim-gates launcher (19:12–19:16 local, log `/tmp/opencode/simgates-a5150c58.log`) ran the corpus fine (the corpus runner needs only Verilator) but the mixed-top step died immediately: `UNAVAILABLE: Icarus Verilog (iverilog and vvp) is required` (runner :138-140), `MIXED_EXIT=1` — the launcher PATH had Verilator but not iverilog/vvp. It left no run artifacts (the 112205Z directory was created at 19:22:05 and every file in it has mtime ≥ that). The relaunch with both toolchains on PATH (log `/tmp/opencode/mixedtop-a5150c58.log`) produced the PASS above.
- **Conclusion:** the sim-side gates are re-established on the settled revision — corpus behavior-preserving (45/57 identical) and mixed-top PASS, both hash-pinned to a5150c58, which remains the latest RTL revision (55c85dfb/663036e7/1f8ec2ae touched only the family manifest / plan.md / tools — none in the sim closures).

**Next (exactly one):** section-5 fresh render+synth on the settled revision (recorded in the next entry).

## Section 5 — fresh unified synth on the settled revision — 2026-11-16 (`synth-20261116T134515Z`, PASS)

**Scope:** close the staleness notes at :1638/:1673 — re-establish the section-5 exit on the settled decoder revision. The a5150c58 decode RTL is in the synth closure (per :1638); the commits after it (55c85dfb, 663036e7, 1f8ec2ae) touched only the family manifest / plan.md / tools, none in the closure. All acceptance gates are fail-closed per :1596; every number below was read from this run's own reports/receipt on this revision, not carried forward from the older build.

- **Run:** `build/merged-image/synth-20261116T134515Z` — rendered 13:45:15Z → finished 14:07:52Z (1357.092 s; the 7200 s cap not approached), vivado rc 0. `status: PASS`, `source_match: true`, `vivado_executed: true`, `hardware_accessed: false`, `bitstream_emitted: true`. Vivado **v2026.1 (64-bit) SW Build 6511674** (IP Build 6504888), batch mode via `/home/a/.local/bin/vivado`.
- **Source identity:** `source_manifest_sha256 b7aaa8cfff44f837d8ddcd5ce9fc4d9b8de57fcd56a84dc5f3e7faed8aa37a6d` (tag `b7aaa8cf`) — supersedes the stale build's `38eb3f75…` (the :1638/:1673 staleness notes); USR_ACCESS is derived from this tag (build.tcl:342). `build_tcl` SHA `4ed16be9fc906545f9dd99bc6d81a1883171340e5ad7c9385ef437c7b6872c4e`. part `xc7k480tffg1156-2`, top `ypcb_unified_top`, profile `host-jtag-unified`, page_mask `111111111` == required (all nine pages retained), TCK 166.666 ns, clk 20 ns, defines DESIGNWARE_NOEXIST+SYNTHESIS.
- **Timing** (`implementation/timing.rpt`, read directly): "All user specified timing constraints are met." — sys_clk WNS **+0.466 ns** (TNS 0.000, 0 failing of 193,812 endpoints), WHS **+0.046** (THS 0, 0 of 193,812), WPWS +9.232; jtag_tck WNS +159.361 (0 of 2,389), WHS +0.037 (0 of 2,389), WPWS +82.933; all TNS/THS/TPWS 0.
- **DRC** (`implementation/drc.rpt`, read directly): **0 `Error` rows**; the 7 warning rules (CHECK-3 ×1, DPIP-1 ×56, DPOP-1 ×33, DPOP-2 ×33, DPOR-1 ×46, DPREG-4 ×1, REQP-1839 ×20) are the same reviewed warning inventory as the previously accepted build — no errors, nothing waived.
- **Route** (`route_status.rpt`): 339,711/339,711 routable nets fully routed, 0 nets with routing errors (437,371 logical nets; 97,660 not needing routing: 97,134 internal + 526 no-load).
- **Utilization** (`utilization.rpt`, post-route): **255,776 Slice LUTs (85.66% of 298,600)** — vs 255,864 (85.69%) in the stale build: same envelope, slightly smaller after the decode change; Slice Registers 81,766/597,200 (13.69%); F7 1,534; F8 434; unique control sets 1,750.
- **Bitstream:** `implementation/host-merged.bit`, **18,735,213 B** (same size as the previously accepted bit), SHA-256 **`783efde38902627bbf5d9c120acc983fe896930b1ca34cc9e48afe8d942832cf`** — re-hashed on disk, matches the `inputs.json` receipt. This is the load candidate for section 6.
- **Duplicate-run disclosure (honest record):** two redundant relaunches — `synth-20261116T141211Z` and `synth-20261116T141239Z` — were started at 14:12:11Z / 14:12:39Z, i.e. **after** the official run had already finished (14:07:52Z), and ran concurrently with each other. A SIGTERM kill was issued (exit 143 observed) but **both completed PASS** (finished 15:18:53Z / 15:19:00Z; 4001.538 s / 3980.961 s — mutual contention explains the ~3× duration). Both: status PASS, `source_match: true`, same source manifest `b7aaa8cf…`, same measured envelope (timing_met true, WNS +0.466, WHS +0.037, 255,776 LUTs, identical 7-row warning DRC). Different implementation runs → different `build_tcl` (ef6b8dc5…/5bbe98d8…) and bitstream SHAs (`b4ff7de5…`/`6c27e0f7…`) — standard Vivado implementation non-determinism. **The official record is `synth-20261116T134515Z`; the duplicates are recorded for transparency, not as separate acceptance evidence.**
- **Envelope comparison (measured, not estimated):** stale e01d9e9d-era build (033122Z): 255,864 LUTs (85.69%), WNS +0.602, WHS +0.045, bit 18,735,213 B (SHA 616df4bb…). Settled-revision build: 255,776 (85.66%), WNS +0.466, WHS +0.037, same bit size, 1357 s. Setup margin shrank slightly (WNS +0.602 → +0.466) and every gate is still green; recorded as measured.
- **Status:** the section-5 exit is re-established on the settled revision. **Offline work is complete:** all four vendor-bundle units landed (`1f8ec2ae`), sim gates re-established (previous entry), fresh synth PASS (this entry).
- **Next (user-gated, section 6):** card load + physical qualification. Requires: the K8 FPGA (YPCB_00338_1P1 / xc7k480tffg1156-2) attached, an explicit volatile-load authorization for this bitstream (`783efde3…`), and a target audit first. No hardware action was requested or taken in this entry. Simulation and synthesis evidence do not validate the actual FPGA or RK3588 silicon; the numerical special-value policy remains candidate behavior until hardware differential tests.

## Section 6 — volatile load + first physical bring-up of the unified image — 2026-12-10 (`board-prep/20261210T061938Z-board-session`, PASS)

**Scope:** first hardware action on the section-5 candidate. User wording recorded verbatim: `test run on fpga, respect shared lock`. Scope was volatile SRAM load plus host-side bring-up reads/writes; no flash, no boot-mode change, no fabric reset, no RK3588 action. Evidence root `build/board-prep/20261210T061938Z-board-session/`; receipt `receipt.json` SHA-256 `aa4fc3a63cc2e6e51099fa87a8ccc2445d6847bc938e7e3fb3f61b37f6037182`.

- **Shared lease discipline:** every phase took the nonblocking exclusive `flock` on `/home/fedora/ypcb/build/hardware-locks/ypcb-jtag.lock`, refused if busy, and stopped its owned `hw_server` before releasing. No other user's process was signalled. **Honest note:** the read-only audit's `hw_server` wrapper kill left the loader child alive holding the lease; `/proc/locks` + the process tree identified it as this session's own process (started 14:02:46), and it was stopped before the load. The lease was free and no `hw_server` ran at session end.
- **Target audit** (`build/board-prep/20261210T060245Z-target-audit`, `PASS_READ_ONLY_TARGET_AUDIT`): exactly one target `localhost:3125/xilinx_tcf/Xilinx/80802026a77a01`; part `xc7k480t`; DNA `004E544714C705C`; raw IDCODE `0x23751093`; `CFGBVS_PIN_BIT30=0`; pre-load `INIT/DONE=1`, `USR_ACCESS=00000000`. Matches the audited board identity; no waiver.
- **Volatile load** (`load/program.tcl` SHA-256 `332060aca0c7e7311c77deb00d611099a0d1fbcf48699d37dd381ae95be6c90b`): bitstream `implementation/host-merged.bit`, 18,735,213 B, SHA-256 `783efde38902627bbf5d9c120acc983fe896930b1ca34cc9e48afe8d942832cf` (re-hashed before load; matches the build receipt). Receipt: `PROGRAM_RETURNED=1`, `INIT_COMPLETE=1`, `DONE=1`, `USR_ACCESS=b7aaa8cf`, `IDCODE_BEFORE/AFTER=23751093`, `PROGRAMMED=1`, `CLEANUP=1`, `PASS=1`; Vivado marker `PASS_HOST_USER2_VOLATILE_SRAM_PROGRAM`; log SHA-256 `c0a6755e…` (see `receipt.json` for the full hash set).
- **Post-load reads** (`test/smoke3.log`, SHA-256 `c3a0d60ac103ad74637719df5a1a36f459ca3aade6cfc880438a414d63351777`; marker `PASS_POST_LOAD_RKOP_AND_PAGE_IDENTITIES`): RKOP identity `0x524b4f50`, ABI `0x00010000`; page DEVICE_IDs all match — conv `0x524b4356` @0x10000, gemm `0x524b434d` @0x11000, EW `0x524b4557` @0x23000, ew-int `0x524b4549` @0x24000, RKOP `0x524b4f50` @0x20000; `STATUS`/`RES_TAG`/`RES_TASKS`/`RES_CODE`/`RES_ENGINE`/`ENG_CODE` all zero after load.
- **Post-load write/refusal test** (`test/write-test.log`, SHA-256 `745cfa4ec9093ee3049c27fc923f6ef1f616c87297d52818bb423f2bfef0a955`; marker `PASS_POST_LOAD_RKOP_WRITE_AND_REFUSAL`): TAG `0xa5a5c0de` write/read-back; `COMMAND=2` cleared it and `STATUS` returned 0; incomplete-descriptor submit (`OP=2` only, then `COMMAND=1`) returned `STATUS=0x000001c8` = error code 1, error bit set, `have_op` set, **not busy**; `COMMAND=2` cleared to 0. No engine was started, no command stream was fetched. Both bridge runs re-checked target DNA/`USR_ACCESS`/`INIT`/`DONE` at startup and exited with `PASS_NATIVE_USER2_BRIDGE_CLEAN_EXIT`.
- **Host adapter note (honest record):** the first adapter assumed one scan returns the response; the mailbox is **send-then-poll** (the sequence used by `transport.JtagTransport._command`: shift the request once, then shift zeros until the response sequence matches). After correcting the adapter, both tests passed. The first bridge launch was also killed by a 60 s readiness cap while still opening the target under unrelated host memory pressure (a Verilator compile was active; 840 MB free, 10.5 GB swap used); the relaunch reached `PASS_AUDITED_NATIVE_USER2_BRIDGE_READY` with no error. Neither incident affected the load.
- **What this does and does not establish:** the section-5 bitstream is now **volatile-loaded and physically answering on the USER2 mailbox**, with the RKOP page and four engine-page identities readable and the descriptor write/clear and fail-closed incomplete-submit paths exercised on the card. It does **not** establish numeric engine execution, a command-stream/BO replay, the corpus on hardware, or any RK3588 behavior; special-value policy remains candidate. No flash or persistent configuration was touched.
- **Next (exactly one):** implement and offline-validate a unified-image hardware job runner that stages one frozen fixture's command stream and BOs over the USER2 mailbox and submits one descriptor on the loaded image; do not run it on hardware until its offline check and review pass.

## Section 6b — unified hardware suite: adapter, offline gate, host blocker — 2026-12-10

**Scope:** build the hardware replay of the same six-family sequence the simulation mixed gate uses, validate it offline, and run it on the loaded section-5 image. No RTL or bitstream change.

- **Tool:** `tools/host/run_unified_hardware.py` (SHA-256 `b3b7ee8825f8b4b7bd976e9cd0caf7c0046eb9792b0149e4e4c0e4293da9243c`) submits through the same RKOP descriptor the hardware exposes (`OP`, `CMD_ADDR`, `CMD_AMOUNT`, `TAG`, `COMMAND=1`) and mirrors `tests/tb_ypcb_unified_top.sv`: page identities including pool band pages 0/18; shared-window first/last line and last word; EW/ew-int aperture round trips; descriptor register round trip and undefined-OP refusal; EW ADD (1.0+8.0=9.0); FDIV rearm (eight 0.125); captured ew-int (16 asserted bytes); conv -> pool page 0 -> GEMM, each with a complete 4096-byte BO readback and the same `run_dispatcher_corpus.compare` / `compare_surface_and_canary` oracle used by simulation; GEMM repeat with a new tag. Staging reuses `tools/merged/stage_ew_page_case.py` and the pinned case files. Hardware gates: `--authorized` + note, emitted unified receipt (SHA/top/profile/part/page mask/source tag), exact target URI, shared lease; the bridge Tcl re-checks DNA/INIT/DONE/USR_ACCESS.
- **Offline gate:** `--check` returns `PASS_CHECK` for image `783efde3…` with the pinned word counts (conv 128/64/104, pool 1024/1024/56, GEMM 1024/1024/100, FDIV 44, ew-int 36/1024/1024, EW ADD 44). `python3 -m unittest tests.host.test_run_unified_hardware` — **5 tests OK** (page bases vs top, RKOP offsets vs RTL, identity values, unknown-SHA refusal, task-count contract).
- **Hardware attempts (honest record):**
  1. `build/board-prep/20261210T112314Z-unified-hw` — FAIL in the host adapter: the aperture pattern blocks were 32 bytes, while a mailbox block write requires exactly 64. Bridge exited `PASS_NATIVE_USER2_BRIDGE_CLEAN_EXIT`, lease released, no `hw_server` left.
  2. `build/board-prep/20261210T113000Z-unified-hw` — FAIL in the host check: ew-int reports `RESULT_TASKS=0`; the SV bench asserts the task count only for conv/pool/GEMM, so the adapter was corrected to match (`expect_tasks=None` for EW/FDIV/ew-int). Bridge clean exit, lease released. Neither failure was a card fault; the image was not reloaded or reset.
  3. `build/board-prep/20261210T115500Z-unified-hw` — FAIL before the card was touched: native bridge READY timeout after 180 s under host memory pressure. At the time: `MemAvailable` 245–685 MB, swap free 233 MB; an unrelated `verilator_bin` (`gfx9_compute_unit_tb`, 30.5 GB RSS, 9.5 h) plus another session's `neko-vivado-bit` build (2.3 GB) were active. No other task's process was killed. The queued watcher that would have started the suite automatically was stopped to avoid an uncontrolled run while the host is swapping.
- **State:** the card still holds the section-5 image (`783efde3…`); the failed bridge launches exited before any test frame, and attempts 1–2 cleanly closed the bridge. No flash, no fabric reset, no RK3588 action.
- **Next (exactly one):** free host memory (wait for the unrelated `gfx9` Verilator / `neko-vivado-bit` build, or obtain user authorization to stop the unrelated `gfx9` Verilator), then run `tools/host/run_unified_hardware.py` on the loaded image; after a PASS, optionally run the `--sequencer-failure` negative and reload.
- **User decision (2026-12-10): wait, do not stop the unrelated jobs.** No process was killed. A session-local watcher (PID 347863, script `/tmp/opencode/wait-and-run-unified-hw2.sh`) holds no lease while waiting, starts the suite only after the `gfx9` Verilator and `neko-vivado-bit` processes exit and `MemAvailable >= 4 GB`, and writes the report below `build/board-prep/`.

## Section 6c — unified six-family hardware suite PASS — 2026-12-10 (`unified-hw-20261210T195800Z`)

**Scope:** run the Section 6b suite on the loaded section-5 image. The card had lost the image between sessions (the bridge refused with `Wrong loaded source image`), so the exact bitstream was reloaded first. Host memory had recovered (the unrelated gfx9 Verilator exited; 33 GB available).

- **Reload:** `load2/program.tsv` (SHA-256 `cf1a6ad9116d49c2966e62cee0c1489a44be3ffcd3eaba43ae2eba9e49507faa`): `PROGRAMMED=1`, `INIT/DONE=1`, `USR_ACCESS=b7aaa8cf`, `IDCODE_BEFORE/AFTER=23751093`, DNA `004E544714C705C`, `PASS=1`; marker `PASS_HOST_USER2_VOLATILE_SRAM_PROGRAM`. Bitstream re-hashed `783efde3…` (18,735,213 B). Authorization note recorded verbatim: `so test them`.
- **Run:** `build/board-prep/20261210T195800Z-unified-hw/report.json`, SHA-256 `50cfce2d8b1297be19a5716376d606bb74de159141d75a147829c3a23c17fe83`; `status PASS`, 41 checks, 19:58:05Z → 19:59:57Z, TCK 3 MHz. Bridge `ready_marker PASS_AUDITED_NATIVE_USER2_BRIDGE_READY`, clean quit, owned `hw_server` stopped; `fabric_programmed=false`, `fabric_reset=false`, `flash_written=false`; lease released (no server/lease left).
- **Page/ABI/transport:** identities all match — conv `524b4356`, GEMM `524b434d`, EW `524b4557`, ew-int `524b4549`, RKOP `524b4f50`, pool band page 0 `524b5001`, page 18 `524b5013`; shared-window first/last line and last word; EW aperture halfword and ew-int aperture block round trips; RKOP descriptor register round trips; undefined OP refused with code 1 and conv left idle.
- **Per-op on the card (all six):**
  - **OP 0 conv** (slot 0, tag `C04C0011`): complete 4096-B BO readback, 1024 FP32 values, 961 bit-exact, worst |delta| 4.768e-07 <= 0.001, 0 failures, untouched tail 0.
  - **OP 1 pool** (slot 4, tag `B0010011`, page 0): 8 lanes, worst 0 <= 0.0625, tail byte-exact.
  - **OP 2 GEMM** (slot 1, tag `6E110C11`): 64/64 FP32 surface values bit-exact, 3840-byte canary preserved (0 mismatches). **Repeat** with tag `6E110C12`: identical dump SHA-256 `be7a591d22385123e7f2c8498426c4450d3b9bf65265d64b412ff8ff46b0bbb5`, same exact surface/canary.
  - **OP 3 EW-FP16** (slot 2, tag `D15C0002`): dispatched ADD wrote `0x4880` (9.0) to destination.
  - **OP 4 ew-int** (slot 3, tag `D15C0004`): 16 asserted output bytes, 0 mismatches; input A/B unchanged.
  - **OP 5 FDIV** (slot 5, tag `D15C0003`): eight `0x3000` (0.125) outputs; input A/B unchanged.
- **Scope limits:** one representative frozen case per op; pooling dispatch is fixed to page 0 (pages 1–18 not routable by descriptor); EW/FDIV/ew-int checks are the SV bench's bounded first-line/asserted-byte checks; the full 57-case corpus was not run. The optional `--sequencer-failure` sticky-error negative was not run in this entry.
- **Next (exactly one):** optionally run `tools/host/run_unified_hardware.py --sequencer-failure` against the same image, record the error-code path, then reload; otherwise the six-op hardware acceptance is closed.

## Section 6d — repeat-run negative attempt: conv rearm watchdog finding; card reloaded — 2026-12-10

**Scope:** optional sticky-error negative on the already-used image, immediately after the Section 6c PASS (no reload between runs).

- **Attempt:** `build/board-prep/20261210T200055Z-unified-hw-neg/report.json`; `--sequencer-failure`; authorization `so test them`. The second suite run passed identities/window/apertures/descriptor/EW ADD/FDIV/ew-int again, then failed at **conv**: `STATUS=0x000008ee` (done + error, dispatcher code **8** = `job_wait_q >= 1<<20`, the ~21 ms job watchdog at 50 MHz). No conv output was produced. The optional sequencer-failure block was not reached.
- **Interpretation (honest, not a numerical failure):** this was the **second** conv job on the same loaded image; the first fresh-image suite (Section 6c) passed conv with a complete-BO compare. The sequencer ACKs the **target** page before launching, so the ACK path was exercised, but the conv page/engine did not complete within the watchdog on the reused image. This is a **rearm/reuse limitation** (one conv job per load, or a missing page/engine reset), not evidence that the conv datapath is wrong. It must not be cited as a second PASS, and the single fresh-image PASS remains the acceptance evidence.
- **Recovery:** the exact bitstream was reloaded (`load3/program.tsv`, SHA-256 `cf1a6ad9116d49c2966e62cee0c1489a44be3ffcd3eaba43ae2eba9e49507faa`, content-identical to `load2`): `PROGRAMMED=1`, `INIT/DONE=1`, `USR_ACCESS=b7aaa8cf`, `IDCODE_BEFORE/AFTER=23751093`, DNA `004E544714C705C`, `PASS=1`. No flash; the only configuration write was the authorized volatile reload.
- **Next (exactly one):** if repeat/rearm execution is required, investigate the conv page/engine rearm contract (ACK clears the result latch, but the second job timed out) with a source-backed unit; otherwise the six-op fresh-image acceptance stands and the optional negative can be run only on a fresh reload.

## Section 6e — conv rearm root cause + fix + first build attempt (timed out, no bitstream) — 2026-12-10/11

**Root cause (source):** `rtl/cmac/experimental/runtime/rk_conv_runtime_page_axi.sv` decoded `0x00C COMMAND` only as `start_pulse <= wdata_q[0]`. The dispatcher sequencer's generic acknowledge step writes `COMMAND=2` (bit1); on this page that was a no-op. A completed page stayed in `DONE`, so the single following `START=1` only moved `DONE -> IDLE` and never fetched; the dispatcher then hit `JOB_TIMEOUT_CYCLES = 1<<20` (code 8). The first conv after a load starts from `IDLE`, which is why the six-op PASS was valid; a second conv on the same image failed. GEMM (`rk_cmac_job_control`) and `rk_job_control` already clear on `COMMAND=2`; the conv page was the outlier.

- **Fix (committed `72a46d7`):** added `ack_pulse` on `wdata_q[1]` at `0x00C`; `DONE`/`ERR` now leave on `ack_pulse || start_pulse`; the ABI comment documents bit1 as acknowledge/clear. `START` still launches only from `IDLE`, so the sequencer's ACK-clears + START-launches sequence matches the other pages.
- **Simulation gate:** extended `tests/tb_op_dispatch_conv.sv` with `+REARM` (second descriptor on the same live page, new tag `C0FF5E12`) and `tests/merged/test_op_dispatch_conv.py` with `test_rearm_under_verilator`. Result: **PASS**, `Ran 1 test in 989.530 s`, `PASS_CONV_REARM`, first-job numerics unchanged (961/1024 bit-exact, worst `4.768e-07` <= 0.001). Test run under the same host contention; no hardware accessed.
- **New render:** `build/merged-image/render-20261210T213728Z`, `source_manifest_sha256 6cb94dc641cad12c7a6b733788f77f07589600e284b23014a74a6ec85fcbb90a` (tag `6cb94dc6`), `build_tcl_sha256 807c5789eda79cd1b78a88133393fc2826bffabddf6775cefc1436adaec84434`, page mask `111111111`, top/part unchanged.
- **First build attempt:** `build/merged-image/synth-20261210T213854Z` — the tool's 7200 s subprocess cap expired during **place_design** (synthesis completed: `post_synth.dcp` 137,951,286 B, `utilization_synth.rpt`; log stopped in placer Phase 1.3). `inputs.json` remains `status RUNNING`; **no routed DCP, no bitstream**. Cause: the unrelated `gfx9_compute_unit_tb` Verilator job held 31.8 GB (host `MemAvailable` < 1 GB), so placement was far slower than the 1357 s quiet-host build. The orphaned Vivado left by the Python timeout was stopped with its systemd scope; no hardware action was taken and the loaded section-5 image was untouched.
- **Not a pass:** the timeout is recorded honestly; the standard build must be rerun on a quiet host (the tool's 7200 s cap is ample: the quiet-host section-5 build took 1357 s). The new bitstream/tag `6cb94dc6` therefore does not exist yet.
- **Next (exactly one):** rerun `synth --profile unified --execute` with the same `RK_MERGED_SOURCE_SHA=6cb94dc6…` after the `gfx9` job exits and memory recovers; then reload the new image, rerun the six-op suite, and run a second suite/negative to prove conv rearm on hardware.

## Section 6f — conv rearm fix: rebuilt image and two-pass hardware PASS — 2026-12-11

**Scope:** put the `COMMAND=2` acknowledge fix on the card and prove a **second** conv job on the same loaded image.

- **Build:** `build/merged-image/synth-20261211T060849Z`; `finalize` PASS after the wrapper's 7200 s cap (Vivado finished later). Bitstream **`805738b63dcb969d9f42121fc658d6a6e6bf93800557ba70728a777a50071d2c`**, 18,735,213 B, source tag `6cb94dc6`; reports WNS **+0.709 ns**, WHS **+0.017 ns**, 256,100 Slice LUTs, DRC 7 warning classes / **0 errors**.
- **Builder-tool delta (honest disclosure):** the build started from tool revision `2bcaa60`; the `finalize` action was added **during** the long build (`1b1bce2`, `8f5f853`). The only recorded source delta was `tools/merged/vivado_merged_image.py`, not any RTL/top source. `finalize` was run against the exact build-time tool hash (temporary restore; the new verifier executed from `/tmp`), so the receipt is `PASS`/`source_match: true` for the build-time manifest. A future rebuild would produce a different tag; the RTL fix in this bitstream is unchanged.
- **Load:** `load4/program.tsv` SHA-256 `2db96cc8b0cb69d4af3dec6abd047a9a3cc9e13e9fcd087f8b0acbbc324d1704`; `USR_ACCESS=6cb94dc6`, `INIT_COMPLETE=1`, `DONE=1`, DNA `004E544714C705C`, IDCODE before/after `23751093`, `PASS=1`; marker `PASS_HOST_USER2_VOLATILE_SRAM_PROGRAM`.
- **Hardware run 1:** `build/board-prep/20261211T141855Z-unified-fix1/report.json` SHA-256 `4271c113f267d876b7f3ee761b760acad02774a1de9a5ab479911786c1008643`; `PASS`, 41 checks, 14:19:01Z → 14:21:06Z. All six ops as in Section 6c: conv 961/1024 bit-exact (worst 4.768e-07), pool 8 lanes exact, GEMM 64/64 bit-exact + canary, EW ADD 9.0, ew-int 16/16 masked, FDIV eight 0.125; GEMM repeat identical.
- **Hardware run 2 — rearm proof:** `build/board-prep/20261211T141856Z-unified-fix2/report.json` SHA-256 `d9cbf64e67ea14a4a0e03345254cefd8dc635f49556cf0089c1f422fa264e676`; `PASS`, 41 checks, 14:21:10Z → 14:23:03Z, **same loaded image, no reload between runs**. Conv completed again with the same complete-BO result (961/1024 bit-exact, worst 4.768e-07); the dumps are byte-identical between runs: conv `e70c6bfa…`, pool `38003d3e…`, GEMM and repeat `be7a591d…`. This is the hardware proof that the second-conv `DONE`/ACK watchdog is fixed.
- **Cleanup:** both runs: bridge clean quit, owned `hw_server` stopped, `fabric_programmed=false`, `fabric_reset=false`, `flash_written=false`; no `hw_server`/lease left. The image remains loaded.
- **Remaining (not part of this fix):** optional `--sequencer-failure` sticky-error negative; the full 57-case corpus; the tracked long-term PCIe/tinygrad RTL work package. The six-op acceptance and the conv rearm fix are closed.

## Section 6g — sticky-error negative PASS and clean reload — 2026-12-11

**Scope:** close the optional dispatcher error-path negative on the fixed image, then clear the sticky EW result.

- **Negative run:** `build/board-prep/20261211T145043Z-unified-fix-neg/report.json`, SHA-256 `30c8a570d617bb1b2c847fe9611a65f59b380846573f84ba48ce1e6ee1cf8a9e`; `status PASS`, **43 checks**, authorization `finish all todos`.
  - First EW descriptor (`qwords=1`, tag `D15CE001`): `RESULT_CODE=7`, `ENGINE_CODE=7`, slot 2, tasks 0, done — the EW DMA refusal is forwarded.
  - Second EW descriptor (`qwords=22`, tag `D15CE002`): `RESULT_CODE=7`, `ENGINE_CODE=0x11`, slot 2, tasks 0, done — the sequencer START_ADDRESS refusal is forwarded.
  - Cleanup: bridge clean quit, owned `hw_server` stopped, `fabric_programmed=false`, `fabric_reset=false`, `flash_written=false`.
- **Reload:** `load5/program.tsv` (content-identical to `load4`, SHA-256 `2db96cc8…`): `USR_ACCESS=6cb94dc6`, `INIT/DONE=1`, DNA `004E544714C705C`, IDCODE `23751093`, `PASS=1`. The sticky EW page is cleared; the card is left on the fixed `805738b6…` image.
- **Remaining:** the full 57-case hardware corpus and the tracked long-term PCIe/tinygrad RTL work package. The conv rearm fix, six-op acceptance, and the dispatcher error-path negative are closed.

## Section 6h — GEMM + ew-int corpus on hardware PASS — 2026-12-11

**Scope:** extend `tools/host/run_unified_hardware.py` with a `--corpus` replay of the four GEMM and fifteen READY ew-int cases, full 4096-byte BO readbacks, same oracles as the dispatcher corpus.

- **Offline gate:** `--check --corpus` PASS — 4 GEMM + 15 ew-int contracts validated (GEMM command 100 words, amount 45, banks 0x1000/0x2000/0x3000, surfaces 128/256/256/512; ew-int amounts 18/31/44, command 36/62/88 words, asserted bytes 8–36). Tool unit tests now **6/6 OK** (case lists bound to the READY manifests and `GEMM_TOL`).
- **First hardware run (honest finding):** `build/board-prep/20261211T150011Z-unified-corpus` failed at `gemm_m1_n16_k32` because the gate used the fixture manifest's bit-exact mode; the hardware produced 21/32 bit-exact, worst |delta| 1.907e-06. The proven dispatcher corpus uses `GEMM_TOL=0.1` for this case, so the gate was corrected to `corpus.GEMM_TOL` (0.0 only for `gemm_m2_n2_k1`). No RTL change.
- **Second hardware run PASS:** `build/board-prep/20261211T150258Z-unified-corpus2/report.json`, SHA-256 `ea603c79d4d282fb0ce8bff5a6ad1c6560a519f1159ea7748dae18ba2276d9b8`; `status PASS`, **45 checks**, **19/19 comparisons PASS**.
  - GEMM: `m2_n2_k1` 64/64 bit-exact; `m1_n16_k32` 21/32 bit-exact, worst 1.907e-06 ≤ 0.1; `m2_n16_k32` 43/64, worst 1.907e-06 ≤ 0.1; `m4_n32_k64` 3/128, worst 1.268e-04 ≤ 0.1; all 3968/3840/3584-byte output tails exactly preserve the canary.
  - ew-int: all 15 READY cases PASS the complete-BO mask (8–36 asserted bytes, 0 mismatches): int8 add/max/min/mul, int16 add/minus/mul, int32 add/max/mul-int16, the four c9 layouts, and int16→int32.
  - Bridge clean, owned `hw_server` stopped, `fabric_programmed/reset/flash_written=false`.
- **Remaining:** conv-simple corpus cases; the pooling band's pages 1–18 are not routable by the current fixed page-0 descriptor contract (page 0 is already covered by the six-op suite); PCIe/tinygrad M2–M6.
- **Next (exactly one):** extend `--corpus` to the READY conv-simple cases with per-case command bases/BO extents and complete-BO compares; record pooling pages 1–18 as explicitly unsupported rather than silently skipped.

## Section 6i — conv-simple + pool page 0 corpus PASS — 2026-12-11

**Scope:** extend the hardware corpus to the six supported FP16 conv-simple cases and the one routable pooling case (page 0); record every unsupported case explicitly.

- **Coverage:** 4 GEMM + 15 ew-int + 6 conv-simple + 1 pool = **26 cases**. The six conv cases are the READY FP16 set (`1x1_c4`, `3x3_c4`, `5x5_c4`, `1x1_c32`, `3x3_c16`, `3x3_c32_h14`). The pool case is `fp16_avg_global_k3x5_valid_c8_h3w5` (page 0). **28 cases are recorded as skipped, not silently mapped:** 8 conv (2 READY INT8 with the known bias-apeture staging gap, 5 BLOCKED, 1 `READY_DEVICE_CAPTURED_ENGINE_REFUSED`) and 20 pooling manifest cases outside page 0 (the unified dispatcher is fixed to page 0).
- **Offline gate:** `--check --corpus` `PASS_CHECK` for 26 cases / 28 skipped; tool tests 6/6 OK (case lists bound to the manifests/`GEMM_TOL`).
- **Hardware run:** `build/board-prep/20261211T151039Z-unified-corpus3/report.json`, SHA-256 `dc482e31623a90975a3a3d785b49a650aecc21670a1a4c547611739671c6635b`; `status PASS`, **59 checks**, **26/26 comparisons PASS**.
  - conv `1x1_c32`: 2048 FP32, 1914 bit-exact, worst 1.907e-06 ≤ 0.001; `1x1_c4`: 1024 FP32, 961 bit-exact, worst 4.768e-07; `3x3_c16`: 1152 FP16 bit-exact; `3x3_c32_h14`: 2304 FP16, 2303 bit-exact, worst 9.766e-04 ≤ 0.001; `3x3_c4`: 576 FP16 bit-exact; `5x5_c4`: 256 FP16 bit-exact.
  - pool page 0: 8 lanes, worst 0 ≤ 0.0625, tail byte-exact.
  - Bridge clean, owned `hw_server` stopped, `fabric_programmed/reset/flash_written=false`.
- **Remaining:** PCIe/tinygrad M2–M6 (M1 contract is `docs/PCIE_TINYGRAD_CONTRACT.md`); the 28 skipped cases are unsupported by the current image's contracts (INT8 bias staging, blocked geometries, engine-refused case, pool pages 1–18), not missing runner cases. The historical 57-case simulation denominator is not all runnable on this hardware image.
- **Next (exactly one):** start PCIe/tinygrad M2 — an offline host mailbox/BAR prototype with the existing `AxilFrameMailbox` callback contract, no hardware; M3+ remain blocked on PCIe IP/CDC/DDR integration.


## Section 6j — PCIe/tinygrad M2 host BAR + M3 offline frontend scaffold verified — 2026-12-11

**Scope:** record the M2 host BAR prototype and the existing M3 frontend simulation scaffold; no PCIe endpoint/IP/CDC/DDR or hardware is claimed.

- **M2 (`039d354`):** `tools/host/pcie_bar.py` — explicit resource-file `mmap`, 32-bit LE read/write, bounds/alignment/read-only checks, `sysfs_bar_path`, `pcie_mailbox` wiring to `AxilFrameMailbox`; `tests/host/test_pcie_bar.py` **5/5 PASS**, including a full mailbox exchange against the scripted register model. No PCIe device/resource/DMA/IRQ opened.
- **M3 offline scaffold (existing, freshly verified):** `tests/host/frame_frontend/tb_pcie_jtag_frame_frontend.sv` driven by `tools/host/run_frame_mailbox.py --component frontend`. Receipt `build/host-frame-mailbox/20261211T151958Z723192368-pcie-frontend/report.json`, SHA-256 `d8f7757fd1cbcb845f193768c599aace9ddbd5b75ab3c1efdae5f6f8429446ca`; `status PASS_PCIE_JTAG_FRAME_FRONTEND_INTEGRATION_ONLY`; **2090 checks** in both **Icarus 13.0** and **Verilator 5.048**, all version/compile/run commands PASS; `hardware_accessed=false`, `vivado_executed=false`.
- **Coverage in the scaffold:** AXI-Lite host model, backend responder, JTAG source, startup link-absence and half-write disqualification, PCIe claim/lease, link loss/epoch fault/IRQ, JTAG ownership during a PCIe epoch fault, owner release, joint reset/epoch behavior. The runner's own scope line is explicit: single-clock raw-frame component only; no PCIe IP, CDC, NPU, FPGA or RK qualification.
- **Still open:** actual M3 endpoint (7-series PCIe hard IP/XDMA, BAR, qualified CDC, PERST/link reset, MIG/DDR), M4 one-op over PCIe hardware, M5 tinygrad backend, M6 broadening. `physical_pcie_verified` remains false. The 28 skipped corpus cases remain blocked on source-backed contracts (INT8 bias staging, blocked geometries, engine-refused case, pool pages 1–18), not on a missing runner.
- **Next (exactly one):** actual M3 integration requires a physical PCIe-capable board/slot, selected XDMA/IP configuration and DDR/MIG resources; without those this is a hardware/design decision, not an offline step. The alternative offline increment is a source-backed contract for one skipped case (INT8 bias staging or pool page selection), which also requires donor/device evidence first.
## Section 6k — INT8 bias/requant contract (offline) — 2026-12-11

**Scope:** start the two READY INT8 conv-simple cases as a source-backed contract; no RTL or runner support is claimed.

- **Capture facts:** `simple_conv_int8_5x5_c8_h8_w8_oc32` (bias 128 B, out 1024 B) and `simple_conv_int8_depthwise_3x3_c64_h8_w8_oc64_g64` (bias 256 B, out 4608 B); both 70-QWORD commands (560 B) with task `regcmd_words=69` (one padding QWORD). Patches: QWORD 20 input `0x0201:0x1070`, 26 weight `0x0201:0x1110`, 36 out `0x1001:0x4020`, **61 bias `0x2001:0x5020`** (`value32`).
- **Fail-closed evidence:** the stager refuses both with `buffer 'bias' has no aperture bank mapping` and emits no meta/command file; `conv_bank_map()` has no `bias` key; the conv decoder rejects the 70-QWORD family with `DecodeError code 3: unsupported command length 70 (expected 52 or 54)` and has no `(0x2001,0x5020)` field.
- **Contract/tests:** `docs/INT8_BIAS_CONTRACT.md` and `tests/conv/test_int8_bias_contract.py` — **7/7 PASS** (capture shape/patch binding, stager refusal/no-meta, no-bias bank, decoder rejection/no field, captured requant/address values, exact device oracle, QWORD-61 relocation). Field dump: `OUT_CVT_OFFSET=0xffffff80`, `OUT_CVT_SCALE=0x4041`, `OUT_CVT_SHIFT=0x16`, `BS_CFG=0x20150`, `RDMA_BRDMA_CFG=2`, bias `0x2001:0x5020`, `PC_OP_ENABLE=0x1d`; per-case `BS_OW_CFG`/`SURFACE_ADD`/stride/RDMA mode pinned.
- **Donor evidence (exact):** `simple_conv.py:169` `RDMA_BS_BASE_ADDR=0x5020`; `pack_biases` 463-475; `expected_output` 705-727; scales 1/255. Effective `acc = packed_bias + Σ input_raw_signed·(weight_raw+128) = bias + Σ logical_input·logical_weight`, then `round(acc/255)`, clip, raw `(logical-128)`. Both device `expected.bin` streams reproduced **byte-exactly (0/512, 0/2304)**; QWORD-61 `value32` relocation writes the resolved bias address. **RTL bias/requant/output still not implemented**, so the two cases remain skipped.
- **Host staging (gated):** `stage_ew_page_case.py --int8-bias` now places/stages the bias BO and patches QWORD 61 (5x5 bias `0xf400`, depthwise `0x5200`; command above, no overlap). The default stager still refuses without the flag. Tests **8/8 PASS**. This proves host relocation, not execution. **70-QWORD decoder acceptance and the RTL bias/requant/output datapath remain unimplemented**, so the two cases remain skipped.
- **RTL plan:** `docs/INT8_RTL_PLAN.md` records the staged implementation. **Stage 1 DONE:** `rtl/cmac/experimental/runtime/rk_conv_int8_decode.sv` + TB/test; **PASS 383 checks in Icarus and Verilator**. **Stage 2 DONE:** `rtl/cmac/experimental/runtime/rk_conv_int8_core.sv` (integer MAC, packed bias, `round(acc/255)` half-even, uint8 raw output) + `tests/conv/tb_conv_int8_core.sv`/`test_conv_int8_core.py`; both captures **byte-exact** in Icarus and Verilator (2/2 methods). Stage 3 page/top integration and Stage 4 build/load/hardware remain; two cases still skipped on hardware.
- **Stage 3a DONE:** `rtl/cmac/experimental/runtime/rk_conv_int8_engine.sv` adapts the core to the page's 16-bit req/rsp handshake via `mem_ready`; `tb_conv_int8_engine.sv` uses a fixed-latency handshake model. Both captures remain byte-exact; **4/4 test methods PASS** (core + engine, Icarus + Verilator, 140.791 s). Page/top wiring, new bitstream and INT8 hardware comparison remain.
- **Next (exactly one):** implement Stage 3b page/top integration: select FP16 vs INT8 from the decoded family, mux the INT8 engine onto the page's memory master, preserve the six-op FP16 suite, then Stage 4 fresh build/load and hardware complete-BO comparisons.
- **Remaining support work:** explicit bias bank + QWORD-61 relocation, bias arithmetic/lane mapping, INT8 requant/output conversion, address/window placement, then positive/negative tests and complete-BO hardware comparison. The two cases stay in the explicit skip list until all of that lands.
- **Next (exactly one):** obtain donor/device evidence for the bias lane order and the `OUT_CVT_*`/BS requant semantics, then implement the bias/requant contract in the conv page; this is a separate RTL unit. Actual PCIe/tinygrad M3–M6 remains a hardware/design decision.

## Section 6l — INT8 RTL Stage 3b page integration + Stage 4 build — 2026-12-12

**Scope:** put the two READY INT8 conv cases onto the real page and prepare the fresh image. No hardware is claimed in this entry until the load and complete-BO runs are recorded below.

- **Stage 1 decoder:** `rtl/cmac/experimental/runtime/rk_conv_int8_decode.sv`; 70-QWORD canonical decode, both captures, wrong-tag/length/pad/shape negatives; **PASS_CONV_INT8_DECODE checks=383**, Icarus + Verilator.
- **Stage 2 core / Stage 3a engine:** `rk_conv_int8_core.sv` + `rk_conv_int8_engine.sv`; integer MAC, packed int32 bias, exact `round(acc/255)`, uint8 raw output, 16-bit req/rsp adapter. Both captures complete-BO **byte-exact**; core+engine **4/4 tests PASS** in Icarus and Verilator (168.419 s after replacing the divider with the exact reciprocal multiply).
- **Stage 3b page:** `rk_conv_runtime_page_axi.sv` selects 52/54-QWORD FP16 vs 70-QWORD INT8 by the declared family. The INT8 decoder validates every raw word and `cmd_last`; its `config_valid` produces a one-cycle engine start; the engine owns the page memory master only in RUN; a decoder error aborts STREAM into ERR. OBSERVATION is corrected to the documented 32-bit ABI. The dispatcher watchdog is raised to `1<<22` cycles for the sequential MAC; the host 30 s timeout remains the outer bound.
- **Page gate:** `tests/conv/tb_conv_int8_page.sv` drives AXI, preloads the 64 KiB image, submits the 70-QWORD stream at `0xE900`, and dumps the complete output. `tests/conv/test_conv_int8_page.py` stages both captures with `--int8-bias`; the test-only FP16-core stub variant proves page wiring in **2/2 tests, both cases byte-exact, Icarus + Verilator, 89.952 s**. `tb_page_axi_contract` with the real FP16 core still **PASS captured=54** (Icarus).
- **Hardware runner:** `tools/host/run_unified_hardware.py` now stages the two INT8 cases with the gated bias bank, uses `0xE900` for their command stream (the 5x5 weight BO ends at `0xE800`), fills the unused out-buffer tail with a canary, and compares the oracle prefix byte-exactly while checking the tail untouched. `--check --corpus` is **PASS_CHECK** for 28 cases (4 GEMM + 15 ew-int + 8 conv + 1 pool), 26 skipped; host tests 6/6 OK.
- **Target audit (read-only, before load):** `build/board-prep/20261212T020900Z-int8-target-audit/target.tsv` — exactly one target `localhost:3125/xilinx_tcf/Xilinx/80802026a77a01`, part `xc7k480t`, DNA `004E544714C705C`, INIT/DONE=1, `USR_ACCESS=00000000` (the previous image was lost), CFGBVS_PIN_BIT30=0, raw IDCODE `23751093`; `PASS_READ_ONLY_TARGET_AUDIT`, owned server stopped, lease released. No fabric write.
- **Build:** fresh `--profile unified synth --execute` at source manifest `e23ac8eca41072e6345d07fb5e3741822bbd3a5fb0cd0bde1b931c6f2f168541`, source tag `e23ac8ec`, under the shared heavy guard with `RK_CONFIRM_BOARD=YPCB_00338_1P1`, `RK_CONFIG_VOLTAGE=1.8`, `RK_CFGBVS=GND`, `RK_EMIT_BITSTREAM=1`, `RK_LED_ACTIVE_LOW=0`.
  - `synth-20261211T175709Z` stopped before synthesis: `RK_MERGED_SOURCE_SHA` was not exported. No resources used, no bitstream.
  - `synth-20261211T175859Z` was aborted at ~28 min: `BENCH_CPU_QUOTA=90` limited the build to 0.9 CPU and synthesis was crawling. No bitstream, no hardware.
  - `synth-20261211T182733Z` is the active build with `BENCH_CPU_QUOTA=400` (4 pinned cores); synthesis is running. The previous accepted unified image took ~3 h in place/route plus ~1 h in synthesis; the Python wrapper's 7200 s cap may expire before Vivado finishes, in which case `finalize` will re-hash and accept the package after Vivado exits (the established recovery path).
- **PCIe/tinygrad:** remains M1/M2/M3-offline only; `physical_pcie_verified=false`. The 26 skipped corpus cases are still explicit (blocked geometries, one engine-refused case, 20 pooling pages outside page 0); the two INT8 cases are no longer skipped once the hardware comparison below passes.

### Section 6l.1 — first INT8 hardware run: completed but numerically wrong; root cause found

**Build/load/six-op:** `synth-20261211T182733Z` PASS after the wrapper's 7200 s cap (`finalize`), bitstream **`a1bb2caf29e8394f856ff9f7d4c3134d0fa50e21fcdbfef10ca54ef5f421566e`**, 18,735,213 B, source tag `e23ac8ec`, WNS **+0.373 ns**, WHS **+0.014 ns**, **257,330** Slice LUTs (86.18%), 41 DSPs, 57 RAMB36, 0 routing errors, DRC 7 warning classes / **0 errors**, `source_match=true`. Volatile load **PASS_HOST_USER2_VOLATILE_SRAM_PROGRAM** (`USR_ACCESS=e23ac8ec`, INIT/DONE=1, DNA/IDCODE unchanged); no flash. Six-op FP16 suite **PASS**, 41 checks; conv/GEMM/repeat/pool comparisons all pass. Evidence:
`build/board-prep/20261212T003013Z-int8-sixop/report.json` (SHA-256 `fb0af65933f25678cffd9b3653c2d03c88a373e1adafd820c8448b66aaf91f70`).

**First INT8 corpus run:** `build/board-prep/20261212T003311Z-int8-corpus/report.json` (SHA-256 `e552feb078c5f0b108b72a96435b5616116561512b686bddb6c979a2e08651d1`) — **FAIL**. 4 GEMM + 15 ew-int + 6 FP16 conv + the 5x5 INT8 case passed their submit path; **25/26 comparisons passed**. The 5x5 INT8 job itself completed cleanly (`result_code=0`, `result_tasks=1`, `engine_code=0`) and wrote exactly the 512-byte prefix (the 512-byte tail canary was untouched), but **512/512 bytes mismatched** the device capture. The corpus stopped there; the depthwise INT8 case and the pool case were not run.

**Root cause (confirmed by exact reproduction):** the shared window is `rk_bram`, which is halfword-addressed and **rejects odd byte addresses** (`addr_ok = ... && !req_addr[0]`); on an odd read it returns the previous halfword and sets `rsp_error` (and the INT8 engine was ignoring `mem_rsp_error`). The INT8 core reads one byte per request, so its high-byte reads (odd addresses) returned stale data. A Python model of the core's read order with "odd read returns the previous halfword" reproduces the hardware dump **byte-for-byte (0/512 differences)**; the correct halfword-addressed model reproduces `expected.bin` exactly (0/512). The older INT8 test models ignored `addr[0]` and therefore could not catch this.

**Fix (this revision):** `rk_conv_int8_engine.sv` now issues `{core_addr[31:1], 1'b0}` to the memory; the core still selects the byte using its own unmasked address. The engine now latches `mem_rsp_error` as error code 5 instead of ignoring it. The engine/page test memory models now enforce even addresses (`$fatal` on odd) and the engine model returns the previous halfword. `rk_conv_runtime_page_axi.sv` connects `mem_rsp_error` to the engine. This requires a fresh build/load; the loaded `a1bb2caf…` image must not be cited as INT8 acceptance.

**Fix verification and rebuild:** `rk_conv_int8_engine.sv` now issues
`{core_addr[31:1], 1'b0}` to the shared memory and latches
`mem_rsp_error` as error code 5; the page connects the error. The engine and
page test models now enforce even addresses (the engine model returns the
previous halfword on odd, the page model `$fatal`s on odd). Simulation:
core+engine **4/4 PASS (141.938 s)**, page stub gate **2/2 PASS (109.338 s)**
in Icarus and Verilator, real-core page contract **PASS captured=54**. New
render: source tag **`eca069d1`**, manifest
`eca069d1efc20ee38096f42c74d977e7d0d8bbb6ee9c834247e0009a69c0cceb`. Rebuild
`build/merged-image/synth-20261212T005026Z` is running; the loaded
`a1bb2caf…` image is **not** INT8 acceptance and will be replaced.

**Rebuild status:** the fixed-source build `build/merged-image/synth-20261212T005026Z` reached the 7200 s wrapper cap with Vivado still running (same established finalize path). A background finalizer waits for Vivado to exit, re-hashes the 97 sources, parses timing/DRC/routing and accepts the bitstream. The card remains on the previous `a1bb2caf…` image; no further hardware run is claimed until the fixed image is loaded.

### Section 6l.2 — fixed image: both INT8 cases PASS on hardware (complete)

**Build:** `build/merged-image/synth-20261212T005026Z` **PASS** after the wrapper's 7200 s cap (`finalize`); bitstream **`60c87e5fd72a6c897b91bddde90e1cd6fe251193540375db8d526dbe588bcd4d`**, 18,735,213 B, source tag **`eca069d1`**, WNS **+1.006 ns**, WHS **+0.026 ns**, **257,204** Slice LUTs (86.14%), 41 DSPs, 57 RAMB36, **0 routing errors**, DRC 7 warning classes / **0 errors**, `source_match=true`. The earlier unconnected `mem_rsp_error` warning is gone.

**Load:** `build/board-prep/20261212T144500Z-int8-fix-load/load/program.tsv` — `PROGRAMMED=1`, `INIT_COMPLETE=1`, `DONE=1`, `USR_ACCESS=eca069d1`, `IDCODE_BEFORE/AFTER=23751093`, DNA `004E544714C705C`, `CLEANUP=1`, `PASS=1`, marker `PASS_HOST_USER2_VOLATILE_SRAM_PROGRAM`. No flash; owned server stopped; lease free.

**Six-op FP16 regression:** `build/board-prep/20261212T065155Z-int8-fix-sixop/report.json` (SHA-256 `1ebbd84cf4e720be0e5541bdd94a2dc01fa5aec92e674a020c74b1e972c7c39b`) — **PASS**, **41 checks**, 4/4 comparisons (conv 1024 fp32, 961 bit-exact/worst 4.768e-07; GEMM/repeat 64/64 exact + canary; pool 8 lanes exact + tail).

**Corpus with INT8:** `build/board-prep/20261212T065501Z-int8-fix-corpus/report.json` (SHA-256 `019e35264a9ad75a3b04a6304fbbf263ce2603d9715dd2242cc1fcdd740d9bb0`) — **PASS**, **63 checks**, **28/28 comparisons**:
- `simple_conv_int8_5x5_c8_h8_w8_oc32`: **512/512 raw uint8 bytes byte-exact**, 0 failures, 512-byte tail canary untouched.
- `simple_conv_int8_depthwise_3x3_c64_h8_w8_oc64_g64`: **2304/2304 raw uint8 bytes byte-exact**, 0 failures, 2304-byte tail canary untouched.
- The six FP16 conv cases, 4 GEMM, 15 ew-int and the pool page-0 case all pass.

**Conclusion:** the two READY INT8 conv cases are **hardware-accepted and removed from the skip list**. The corpus is now **28 supported cases / 26 explicitly skipped** (6 conv: 5 BLOCKED + 1 engine-refused; 20 pooling pages 1–18 outside the fixed page-0 descriptor). No flash, no fabric reset; bridge clean exit; no `hw_server`/lease left.

**Remaining separate work:** PCIe/tinygrad M3–M6 (actual endpoint/IP/CDC/DDR/driver/backend; `physical_pcie_verified=false`) and the 26 explicit skips, both blocked on hardware/design or donor/device evidence rather than the INT8 unit.

## Section 6m — pooling-band page selector (19 READY pages) — 2026-12-12

**Scope:** remove the fixed page-0 pooling dispatch without overloading `CMD_ADDR`. A new RKOP register selects the band page; the sequencer page base and the band result selector use the same latched value.

- **ABI:** RKOP `0x34 PAGE_INDEX` (RW, reset 0). `OP_POOL` accepts 0..18; out-of-range -> error **0x09**. A nonzero value on a non-pool OP -> error **0x0a**. `COMMAND=2` clears it. `CMD_ADDR` remains the raw command-BO address and is never a page selector. Contract: `docs/POOL_PAGE_SELECTOR.md`.
- **Routing:** `rk_op_dispatch.job_page_index` is latched at submit. The top computes the sequencer base as `0x0004_0000 + page*4096` and drives the band's `dispatch_page_index` from the same value. The band snapshots it at the slot-4 start pulse for result IRQ/error/tasks.
- **Directed gate:** `tests/tb_op_dispatch_page.sv` + `tests/merged/test_op_dispatch_page_selector.py` — page 18 accepted and routed, page 19 refused 0x09, conv page 1 refused 0x0a, ACK clears; **2/2 PASS in Icarus and Verilator (30.864 s)**.
- **Pool dispatcher replay:** `tests/tb_op_dispatch_pool.sv` now writes RKOP 0x34 and derives `page_base`/band selector from `job_page_index`. Page 0 numeric test **PASS** (8/8 lanes, tail byte-exact, 361 memory transactions); page 18 manual replay **PASS** with sequencer writes at `0x0005_200c/10/14/18` and `RESULT_ENGINE=4`, `RESULT_TASKS=1`.
- **Hardware runner:** `tools/host/run_unified_hardware.py` stages **19 READY pooling pages** and submits each with its sorted page index; `--check --corpus` is **PASS_CHECK for 46 cases / 8 skipped** (the 8 are 6 conv skips + 2 BLOCKED pooling zero-write cases).
- **Build:** source tag **`d0a10dc4`**, manifest `d0a10dc4a8f3eb2d01b40e2122d7d8d516c93fe1346ebb2568a3e0aded9a4591`; `build/merged-image/synth-20261212T080259Z` is running. The loaded `60c87e5f…` image still supports only pool page 0; the hardware 19-page corpus must run on the new image.

**Pool-selector effect on the skip list:** the 20 pooling skips drop to **2** (the two `BLOCKED` zero-write cases `fp32_max_k2s2_zero_write_c4_h2w2` and `int32_max_k2s2_zero_write_c4_h2w2`). The remaining explicit skips are therefore **8**: those 2 pooling BLOCKED cases and the 6 conv skips (5 BLOCKED geometries + 1 engine-refused). The 19 READY pooling pages are now staged and routed through RKOP `PAGE_INDEX`; the hardware comparison is pending on the `d0a10dc4` image.

**Build status (d0a10dc4):** `synth-20261212T080259Z` reached the 7200 s wrapper cap with Vivado still in opt/place. A background finalizer waits for Vivado to exit, re-hashes the 97 sources and applies the timing/DRC/bitstream gates. The card remains on `60c87e5f…` (INT8 accepted, pool page 0 only); no 19-page hardware claim until the new image is loaded.

### Section 6m.1 — 19-page image build/load; first corpus run finds pool page-2 hang

**Build:** `synth-20261212T080259Z` PASS after the 7200 s finalize path; bitstream **`af006f45adcb521e522d1ce1c0b6e1f58cbce33f982891c9c9e50c572df8db76`**, 18,735,213 B, source tag **`d0a10dc4`**, WNS **+0.487 ns**, WHS **+0.027 ns**, **257,242** Slice LUTs (86.15%), 0 routing errors, DRC 0 errors.

**Load:** `build/board-prep/20261213T002800Z-pool-sel-load2/load/program.tsv` — `USR_ACCESS=d0a10dc4`, INIT/DONE=1, DNA/IDCODE unchanged, `PASS=1`. An earlier load attempt failed because an unrelated `openFPGALoader` process (`neko_matmul_2+1.bit`, 500 kHz) held the Xilinx cable **outside the shared lease**; it was not killed. After it exited, the retry succeeded.

**Six-op FP16 regression:** `build/board-prep/20261212T163133Z-pool-sel-sixop/report.json` (SHA-256 `f3b817c737110b98d5d13acea074a903d2a63b8b2320c21fbb3102739b3b9c7a`) — **PASS**, 41 checks, 4/4 comparisons.

**First 46-case corpus:** `build/board-prep/20261212T163503Z-pool-sel-corpus/report.json` (SHA-256 `3783d7a20b546ae1d2b9bb5dd10fe70acd02904bd91bc867e5536e74f358d39d`) — **FAIL** at pool page 2 (`fp16_avg_k2s1_pad1_use_cnt7_c8_h1w1`). All 29 earlier comparisons passed, including both INT8 cases and pool pages 0–1. Page 2 completed neither normally nor with a page error; the dispatcher hit its completion watchdog (`STATUS=0x000008ee`, `RESULT_CODE=8`). A read-only probe of the band showed page 2 `STATUS=0x752` (`active=1`, `engine_busy=1`, `result_valid=0`, `engine_error=0`), while pages 0/1 held results and page 3 was idle. The page is reloaded and the corpus is being rerun to distinguish a deterministic page-2 defect from stale state left by pages 0–1.

**Page 2 determinism:** after a clean reload, a single page-2 job (`fp16_avg_k2s1_pad1_use_cnt7_c8_h1w1`, no pages 0–1) also hangs: dispatcher `STATUS=0x8ee` (`RESULT_CODE=8`), page `STATUS=0x752` (`active=1`, `engine_busy=1`, `result_valid=0`, `engine_error=0`). Page 2 is therefore deterministic, not state left by earlier pages. Pages 0–1 pass; page 2 uses the same leaf module and identical input/output data as page 1, differing only in the captured `use_cnt` command field and the page instance/window.

**Debug build:** added a read-only pool-page `0x30` snapshot (DMA state, leaf_in_ready/out_valid/out_last, in/out pending, atom counters, gate/leaf reset, profile flags). `rk_ppu_pool_corpus_axi.sv` is committed (`494d3af`); page-0 pool replay still passes. Source tag **`2d44d81c`**; build `synth-20261213T...` is running. The snapshot will distinguish a leaf-handshake stall from a command/profile stall on the card.

**Debug build status:** `synth-20261212T171512Z` reached the 7200 s wrapper cap with Vivado still in opt/place. A background finalizer waits for Vivado to exit, then re-hashes and applies timing/DRC/bitstream gates. The card remains on the `af006f45…` / `d0a10dc4` image; no further hardware run until the debug image is loaded.

**Page-2 handshake fix:** the debug snapshot at `0x42030` showed page 2 in `ST_RUN` with `in_atom_q=1`, `leaf_in_ready=1`, `leaf_out_valid=0`: the DMA counted an input transfer that the leaf never latched. The input valid was combinational from the DMA state. It is now a registered valid (`leaf_in_valid_q`) set on entering `ST_IN_SEND`, held until the leaf asserts `in_ready`, cleared after exactly one accepted atom, and backed by an explicit `ST_IN_SEND` ready timeout. This preserves one-transfer-per-atom streaming (`page 0` numeric replay PASS: 8/8 lanes, tail exact) while giving the page-2 leaf a stable valid cycle. Source tag **`3d5671ff`**; build `synth-20261213T...` is running.

**Registered-valid build status:** `synth-20261213T013620Z` reached the 7200 s wrapper cap with Vivado still in place/route. A background finalizer waits for Vivado to exit, then re-hashes and applies timing/DRC/bitstream gates. The card remains on `3f658782…` / `2d44d81c`; no page-2 acceptance claim until the fixed image is loaded.

### Section 6m.2 — page-2 registered-valid fix PASS; corpus rerun

**Debug image (`3f658782…`, tag `2d44d81c`)** read page 2 at `0x42030`: `state=ST_RUN`, `in_atom_q=1`, `leaf_in_ready=1`, `leaf_out_valid=0`, i.e. the DMA counted a transfer the leaf never latched. The input valid was combinational from the DMA state.

**Fix (source tag `3d5671ff`):** registered `leaf_in_valid_q`, set on entering `ST_IN_SEND`, held until `leaf_in_ready`, cleared after exactly one accepted atom; explicit ready timeout. Streaming page‑0 replay still passes (8/8 lanes, tail exact, 361 memory transactions).

**Build/load:** `synth-20261213T013620Z` **PASS**, bitstream **`1442bbab374fe1e1d658899e02808fc9e16ddd0ea194d70635fca330bf5c99d6`**, tag `3d5671ff`, WNS **+0.417 ns**, WHS **+0.048 ns**, 257,416 LUTs, 0 routing/DRC errors. Volatile load `USR_ACCESS=3d5671ff`, INIT/DONE=1, PASS.

**Page 2 alone:** **PASS** — `fp16_avg_k2s1_pad1_use_cnt7_c8_h1w1`, 32 lanes, worst 0, failures 0, oracle 4096 B. Page status `0x714` (result valid, no error), RKOP `RESULT_CODE=0`, `RESULT_ENGINE=4`. The full 46‑case corpus is rerunning.

### Section 6m.3 — page-14 int8 leaf handshake; one-entry atom skid

Pages 0–13 passed the registered-valid image; page 14 (`int8_avg_q16_k2s2_valid_c16_h2w2`) still lost one of its four input atoms (`in_atom_q=4`, leaf `in_ready=1`, `out_valid=0`) and hit the dispatcher watchdog. Page 14 also failed alone after a clean reload, so it is page-local. The int8-average leaf uses the same `rk_ppu_pool_int_avg` state machine as the passing int16 pages, so the remaining fault is the combinational valid/ready path.

**Fix:** a one-entry 128-bit atom skid between the pool DMA and every captured leaf. The DMA counts an atom only when the skid accepts it; the leaf sees registered `m_valid`/`m_data`, and the skid holds the atom until the leaf's `in_ready`. Page-0 streaming replay **PASS** (8/8 lanes, tail exact, 360 memory transactions); page-14 int8 simulation **PASS** (`RESULT_CODE=0`, tasks=1, 228 memory transactions). Source tag **`45c6f923`**; `synth-20261213T...` is running. The card remains on `1442bbab…` / `3d5671ff`; page-14 hardware acceptance is pending the skid image.

**Skid build status:** `synth-20261213T080404Z` reached the 7200 s wrapper cap with Vivado still in place/route. A background finalizer waits for Vivado to exit, then re-hashes and applies timing/DRC/bitstream gates. The card remains on `1442bbab…` / `3d5671ff`; page-14 and 19-page acceptance are pending the skid image.

**Page-14 follow-up:** the skid image still hung page 14 with the same DMA fingerprint (`in_atom_q=4`, skid empty, leaf `out_valid=0`), so the loss is inside the int8-average leaf path, not the DMA/skid. The int8/int16 average wrappers used implicit `core (.*)` connections; they are now explicit (clk/rst/valid/ready/atom/last). Page-14 simulation remains **PASS**. Source tag **`4f5a8eb3`**; build `synth-20261213T...` is running. If page 14 still fails with explicit ports, the remaining suspect is the int8 `rk_ppu_pool_int_avg` synthesis/division path, not the page selector, DMA, skid or wrapper wiring.

**Explicit-wrapper build status:** `synth-20261213T141040Z` reached the 7200 s wrapper cap with Vivado still in place/route. A background finalizer waits for Vivado to exit, then re-hashes and applies timing/DRC/bitstream gates. The card remains on `c0d2b9f5…` / `45c6f923`; page‑14 and 19-page acceptance are pending.

### Section 6m.4 — dedicated INT8 average leaf

Explicit wrapper ports did not fix page 14; the int8 accumulator path still lost the input/output handshake. Replaced the two INT8 average wrappers (pages 14/15) with a dedicated buffered leaf, `rtl/ppu/rk_ppu_pool_i8_avg.sv`: collect all KH*KW atoms in a register array, compute the signed sum/area once on the final handshake, hold one output atom until `out_ready`, and provide no EMIT self-loop or combinational valid/ready feedback.

Simulation: page 14 (`int8_avg_q16_k2s2_valid_c16_h2w2`) and page 15 (`int8_avg_q16_k3x3_valid_c16_h3w3`) both **PASS** the full pool dispatcher dump comparison (8 lanes, worst 0, failures 0). Source tag **`2a14c1ae`**; build `synth-20261214T...` is running. The card remains on `f971f036…` / `4f5a8eb3`; page‑14/15 and 19-page hardware acceptance are pending.

**INT8 leaf source binding:** the dedicated leaf is now in `fpga/unified`, `fpga/ppu/corpus_sources` and `fpga/image_b` source lists, the standalone `tools/ppu/run_pool_int_avg.py` leaf list, and the updated average contract test (7/7 PASS). The unified build `synth-20261213T202143Z` (tag `2a14c1ae`) is running; the card remains on `f971f036…` / `4f5a8eb3`.

**Dedicated INT8 leaf build status:** `synth-20261213T202143Z` reached the 7200 s wrapper cap with Vivado still in place/route. A background finalizer waits for Vivado to exit, then re-hashes and applies timing/DRC/bitstream gates. The card remains on `f971f036…` / `4f5a8eb3`; page‑14/15 and 19-page acceptance are pending.

### Section 6m.5 — int8-average hardware still hangs; page 16 exposes a second leaf bug

Image **`e2d707f5…` / tag `2a14c1ae`** (dedicated `rk_ppu_pool_i8_avg`, WNS +0.448 ns, WHS +0.052 ns, 257,663 LUTs, 0 routing errors) loaded cleanly (`INIT/DONE=1`, USR_ACCESS `2a14c1ae`).

- Page 14 (`int8_avg_q16_k2s2_valid_c16_h2w2`) **still hangs**: `STATUS=0x752`, `RESULT_CODE=8`, debug `0x04202615` (`ST_RUN`, `in_atom_q=4`, `leaf_in_ready=1`, `leaf_out_valid=0`). Identical DMA fingerprint to the old int_avg leaf.
- Page 15 (`int8_avg_q16_k3x3_valid_c16_h3w3`), tested after a clean reload, **hangs identically**: debug `0x04204e15` (`ST_RUN`, `in_atom_q=9`, `leaf_in_ready=1`, `leaf_out_valid=0`). Both int8-average pages fail with all input atoms delivered.
- A second submit after a hung page is rejected by the mailbox (`USER2 opcode 4 … status 0x80`); each page must be tested after a reload.
- Page 16 (`int8_max_k1s1_valid_c32_h1w1`) is a **different** failure: `RESULT_CODE=6`, debug `0x008111c` (`ST_FAILED`, `in_atom_q=2`, `out_atom_q_done=1`, `out_pending=1`), i.e. the second output atom's `out_last` check fails while the first write completed. So the skid/DMA do deliver atoms and the max leaf emits; the int8-average hangs are leaf-specific.
- Leaf RTL is correct in Icarus, Verilator and **XSim** (4-atom and 9-atom atom-stream tests: all atoms accepted, one output emitted). The remaining suspect is the synthesized average leaf: Vivado flags `atoms_reg` with `Synth 8-7137` (Set/reset same priority) and `Synth 8-4767` (RAM not possible, async reset). A leaf-only synthesized-netlist simulation is running to distinguish a leaf netlist defect from an input-path defect.

### Section 6m.6 — synthesis-boundary root cause and fix

The unified post-synthesis netlist explains the hardware-only failures: Vivado flattened the page-14 captured leaf into the corpus and rewrote `count_q_reg[0].CLR` as a LUT over corpus output data (`output_atom_q_reg[0][0..3]`) plus `rst_n` instead of `~rst_n`. The extracted leaf cone in `build/merged-image/synth-20261213T202143Z/implementation/post_synth.dcp` shows `count_q[1]_i_2` (INIT `0x0008FFFFFFFFFFFF`) driving the clear, so the counter is held cleared and the leaf drains all input atoms without ever emitting. The leaf RTL, XSim RTL and a **leaf-only synthesized netlist** all pass; the failure appears only in the unified synthesis context.

Fix applied (RTL):
- `(* keep_hierarchy = "yes" *)` on `rk_ppu_pool_i8_avg`, both int8-average wrappers, and the int8 max/min k1s1/k2s2 leaves.
- Explicit async reset of the whole `atoms` array in `rk_ppu_pool_i8_avg`, removing the `Synth 8-7137` set/reset conflict that accompanied the rewrite.

Validation so far:
- Page 14 and page 15 full dispatcher dumps remain **PASS** (8 lanes, worst 0) after the explicit array reset.
- Page 16 RTL **PASS** (16 lanes, worst 0); its hardware `out_last` failure is therefore also synthesis-only.
- Pages 17/18 RTL **PASS** once run with their real 26 command qwords (the earlier 28-qword run was a harness error). All 19 pool pages now pass RTL simulation.
- A synthesis-only unified build with the fix is running; it will print the page-14 `count_q_reg[0]/CLR` net and driver before any full implementation build is committed.

**Synthesis-only fix validation (PASS):** the unified `synth_design` with tag `4f5a8eb3`-era sources + the keep/reset fix completed with 0 errors and 0 critical warnings. The page-14 leaf is now a preserved `rk_ppu_pool_i8_avg` hierarchy:
- `count_q_reg[0]/CLR` net is `out_valid_q_i_2_n_0`, whose only LUT input is `rst_n` (the previous data-dependent `output_atom_q_reg[...]` terms are gone).
- `atoms_reg[0][0]` is now `FDCE` with CE `atoms[0]` (explicit reset), not the set/reset-conflicted `FDRE`.
- No `Synth 8-7137` for `atoms_reg`.
This confirms the cross-boundary rewrite is fixed before committing a full implementation build.

**Full build launched:** source tag **`39becf93`**, manifest `39becf934b65f92fdc272b0586905bd3a00f181351db7d62c363a36878aa87b8`, package `build/merged-image/synth-20261214T060839Z` (4-core quota, `RK_EMIT_BITSTREAM=1`). A finalizer watcher waits for Vivado to exit, then re-hashes the sources and applies the timing/DRC/bitstream gates. The card remains on `e2d707f5…` / `2a14c1ae`; no page-14/15/16 hardware claim until the new image is loaded and tested.

**Build in progress:** `synth-20261214T060839Z` started 2026-12-14 ~06:10Z (14:10 HKT) under the 4-core guard; the source tag is `39becf93`. The synthesis-only run took ~2h24m, so the 7200 s wrapper cap is expected to fire during implementation; the finalizer watcher is active and will apply the source re-hash, timing, DRC and bitstream gates. No RTL edits until this build finishes so the source manifest stays consistent. The post-load probe script is `/tmp/opencode/pool_page_probe.py` (pages 14/15/16, then the documented `--corpus` runner for all 46 cases / 8 skips).

**Build status:** `synth-20261214T060839Z` synthesis finished with **0 errors, 0 critical warnings** (1h48m55s elapsed); the 7200 s Python wrapper cap fired afterward as expected and Vivado continued into implementation. The finalizer watcher is waiting for Vivado to exit before applying the source/timing/DRC/bitstream gates.

### Section 6m.7 — 39becf93 hardware: pages 14/17/18 pass; 15 and 16 remain

Image **`547b949d…` / tag `39becf93`** loaded cleanly (`USR_ACCESS=39becf93`, INIT/DONE=1). Build: WNS +0.482 ns, WHS +0.031 ns, 257,668 LUTs, 0 routing/DRC errors.

- **Page 14** (`int8_avg_q16_k2s2_valid_c16_h2w2`) now **PASSES** (8 lanes, worst 0; `STATUS=0x714`). The keep_hierarchy + explicit atom reset fixed the cross-boundary counter-clear rewrite.
- **Page 15** (`int8_avg_q16_k3x3_valid_c16_h3w3`) still hangs **alone after a clean reload**: `STATUS=0x752`, `RESULT_CODE=8`, debug `0x04004e15` (`ST_RUN`, `in_atom_q=9`, `leaf_in_ready=1`, `leaf_out_valid=0`). The synthesized page-15 leaf is a preserved `rk_ppu_pool_i8_avg__parameterized0` hierarchy with `count_q_reg[*]/CLR = ~rst_n` (only input `rst_n`) and `atoms_reg` FDCE; the extracted leaf netlist accepts all 9 atoms and emits the correct output in XSim. The page-15 counter was synthesized with **CE=`count_q0`** (the skid m_valid-derived accept), unlike page 14's constant CE, making its count update edge-sensitive.
- **Page 16** (`int8_max_k1s1_valid_c32_h1w1`) still fails **alone after a clean reload**: `STATUS=0x73c`, `RESULT_CODE=6`, debug `0x008111c` (`ST_FAILED`, `in_atom_q=2`, `out_atom_q_done=1`, `out_pending=1`). Port query confirms `out_ready=leaf_out_ready`, `out_valid=engine_debug[5]`, `out_last=engine_debug[6]`, and `emit_q_reg[*]` are FDCE with CE `<const1>` (D-based). The failure is the second output's `out_last` check, consistent with the first capture not advancing `emit_q` (the corpus then captures the first output again with `out_last=0`).
- **Pages 17/18** (`int8_max_k2s2`, `int8_min_k2s2`) **PASS** on the same image (8 lanes, worst 0; `STATUS=0x714`). All 19 pool pages pass RTL; the remaining hardware gaps are pages 15 and 16.
- The worst reported hold path is in the mailbox bridge (`bridge/line_q_reg[68]` → `rsp_data_reg[68]`, +0.031 ns), not the pool leaves; an exact `report_timing` on the page-15 count CE and page-16 emit_q/beat_q paths is running to distinguish a marginal physical handshake from a logic bug. No RTL changes yet.

### Section 6m.8 — registered handshakes to remove the page-15/16 same-edge margin

The page-15/16 failures survived the clean `39becf93` image with correct netlists, ports, and positive exact hold slacks (~0.2 ns on the queried leaf paths; worst global hold +0.031 ns in the mailbox bridge). The remaining common factor is a same-edge valid/ready handshake sampled by a flop whose peer register changes on that same edge.

RTL fix (tag pending):
- `rk_ppu_pool_i8_avg`: two-cycle atom handshake. `in_ready` is now the **registered ack** (`accept_q`); the leaf latches `in_atom` into `pending_atom_q`, then consumes it on the next cycle from leaf registers. The skid holds `m_valid` until the ack, so the count/array update never samples a same-edge valid.
- `rk_ppu_pool_max_k1s1_i8_c32`: `emit_q` advances on a **registered `out_ready_q`**; the corpus still captures on the raw out_ready, preserving beat order/out_last.
- `dont_touch` added to the fragile int8 average leaf/wrappers and the max k1s1 leaf alongside `keep_hierarchy`, to stop boundary/retiming rewrites.

RTL evidence: pages 14, 15, 16, 17 and 18 all **PASS** the full dispatcher comparison (worst 0, failures 0); average contract 7/7 PASS. Source tag **`645bdca6`** (manifest `645bdca6c194b73447ffb69f4108cc7a71010944ce71b6a8c8750ed920bc7f17`); full build `synth-20261214T131643Z` is running with the finalizer watcher. The card remains on `547b949d…` / `39becf93`.

### Section 6m.9 — C16/H18/W18 conv case promoted (one skip removed)

The C16/H18/W18 `conv-simple` capture was previously `READY_DEVICE_CAPTURED_ENGINE_REFUSED` because the runtime decoder's `MAX_INPUT_PIXELS` was 320; the current source has 324 (decoder and front store).

Direct hardware replay on the loaded **`547b949d…` / `39becf93`** image:
- staged `conv_simple_fp16_3x3_c16_h18_w18_oc16` through the conv page (slot 0, 104 command words, 3 address patches);
- **PASS**: 4096/4096 float16 elements **bit-exact** against the device capture, worst |delta| 0, failures 0, untouched-tail mismatches 0;
- receipt `build/board-prep/20261214T223000Z-conv-h18/report.json`, conv page `STATUS=0x714`, `RESULT_CODE=0`.
No new bitstream was needed.

Promotion:
- `build/rk3588-example-captures/conv-simple/manifest.json` status is now `READY`; the old 320-pixel refusal is preserved as `previous_engine_status`, and the new `engine_status` binds the hardware receipt/image/tag.
- `tools/host/run_unified_hardware.py` `CONV_CORPUS_CASES` now includes the case.
- `tests/merged/test_corpus_oracle.py` and `tests/host/test_run_unified_hardware.py` updated and passing (14/14 oracle tests, 1/1 host contract).
- Host corpus is now **47 cases / 7 skips** (5 source-blocked conv-simple + 2 BLOCKED pooling zero-write probes); `--check --corpus` is `PASS_CHECK` with sequence 47.

**19-page RTL corpus with the registered handshakes:** `build/ppu-pooling/hs-corpus-20261214T2245Z/report.json` is **PASS** with all 19 cases present and zero failures (fp16 0–9, int16 10–13, int8 14–18), including the two-cycle average ack and the registered max k1s1 output ready. This supplements the five unified dispatcher page tests (14–18) and the earlier pages 0–13/17/18 hardware results.

**Test gate availability (2026-12-14):** the full `make test` initially stopped at `unified-top-scaffold-test` because the installed Icarus is **13.0**, which does not accept the TB's unpacked `[31:0] words [0:1023]` task arguments (the historical pass used Icarus 14.0-devel). The mixed-stimulus arrays are now packed `[32767:0]` vectors with explicit word part-selects; the unified bench compiles cleanly under Icarus 13.0 (only the known `rk_ew_int_aperture` constant-select "sorry" warnings). A separate pre-existing `build_case_ledger.py` crash on unrelated `build/` reports with object/list `case` fields is also fixed (non-object/non-string records are skipped); case-ledger tests are **8/8 PASS**. The scaffold gate is rerunning on Icarus 13.0; the full `make test` will be rerun from that state.

**Build 645bdca6 status:** synthesis completed clean (1h51m40s, 0 errors/critical); the 7200 s Python wrapper cap fired during implementation as expected, and the finalizer watcher is waiting for Vivado to exit. The 19-page RTL corpus and the five unified page tests are PASS; the scaffold gate now compiles under Icarus 13.0 and is running the long unified `vvp` simulation (historical receipt was 4,824 s / 80 min under a different toolchain, so this is simulation-time bound).

**Build 645bdca6 routed timing:** WNS **+0.280 ns**, WHS **+0.052 ns**, 0 failing setup/hold endpoints, 0 routing errors, **257,768** Slice LUTs (86.33%). The registered-handshake/`dont_touch` changes reduced setup margin from +0.482 to +0.280 ns but remain met; hold improved to +0.052 ns. DRC and bitstream are finishing.

**Icarus scaffold gate:** the portability fix compiles the unified TB under Icarus 13.0, but each `vvp` run exceeds the test's 1800 s cap under the current load (the two tests ran 14,520 s with 8 timeout errors). This is a simulation-time/toolchain limitation, not a compile or logic failure; the historical Icarus 14.0-devel pass remains the bench evidence. The corpus-oracle, host-contract, case-ledger (8/8) and 19-page pool corpus gates are green.

### Section 6m.10 — 645bdca6 hardware: pages 15/16 PASS; page 7 index adapter exposed

On **`46fad878…` / tag `645bdca6`** (WNS +0.280 ns, WHS +0.052 ns, 257,768 LUTs):
- Page 15 (`int8_avg_q16_k3x3_valid_c16_h3w3`) **PASS**: 8 lanes, worst 0; `STATUS=0x714`.
- Page 16 (`int8_max_k1s1_valid_c32_h1w1`) **PASS**: 16 lanes, worst 0; `STATUS=0x714`.
- The full corpus reached **35/35 passing comparisons**, including the newly promoted C16/H18 conv case, then stopped at pool page 7 (`fp16_max_k2s2_index_c8_h2w2`): dispatcher `STATUS=0x8ee`, page debug `0x04212615` (`ST_RUN`, `in_atom_q=4`, `out_atom_q_done=1`, `out_valid=0`). Page 7 also failed **alone** after a clean reload, so this is build/placement, not cross-family state.
- Root cause: the generic index adapter `rk_ppu_pool_corpus_index_leaf` advanced `S_VALUE -> S_INDEX` on the raw `out_ready` in the same cycle the corpus captured the value atom. A marginal ready path skipped the index beat. Fix: registered `ack_q <= out_valid && out_ready`; the FSM advances one cycle after the capture.
- Extra `dont_touch` attributes were removed (keep_hierarchy + registered handshakes retained) to recover timing margin; the synthesis-only validation had already proved keep_hierarchy + explicit reset fixes the counter-clear rewrite. `make generated-check` passes.
- Source tag **`185ca20a`** (manifest `185ca20a932a8bf24af88a8c839c9553b4fddcff3aa1589d448bfdef56561f98`); the 19-page RTL corpus is rerunning on the stable sources before the next build.

**Build 185ca20a launched:** the 19-page RTL corpus PASSes with the page-7 index-adapter registered ack (`build/ppu-pooling/adapter-fix2-20261215`); source tag **`185ca20a`**, manifest `185ca20a932a8bf24af88a8c839c9553b4fddcff3aa1589d448bfdef56561f98`, package `build/merged-image/synth-20261214T200612Z`. The extra `dont_touch` attributes are removed (keep_hierarchy + registered handshakes retained) to recover timing margin. Finalizer watcher active; card remains on `46fad878…` / `645bdca6` (pages 15/16 PASS, page 7 adapter defect) until the new image finalizes.

### Section 6m.11 — 185ca20a: page 7 fixed, page 14 two-cycle-ack regression; one-cycle D-count revision

On **`a70fe8c8…` / tag `185ca20a`** (WNS +0.423 ns, WHS +0.049 ns, no `dont_touch`):
- Page 7 (`fp16_max_k2s2_index_c8_h2w2`) **PASS** (8 lanes, worst 0; `STATUS=0x714`). The index-adapter registered ack fixed the skipped second beat.
- Page 14 (`int8_avg_q16_k2s2_valid_c16_h2w2`) **failed alone** with the same `0x4002615` fingerprint. The page-14/15 synthesized `count_q_reg[0]/CLR` is **clean `~rst_n`** and `atoms_reg` is FDCE, so the cross-boundary rewrite did not return. The failure is the **two-cycle registered ack** introduced for page 15; page 14 had passed on the original one-cycle leaf.
- Revision: the average leaf returns to the one-cycle capacity/ready handshake, but the input counter now uses a **combinational next-count with an unconditional register update (constant clock enable)**. This removes the 4-bit k3x3 `count_q0` CE that lost an atom on page 15 while preserving page 14's original behaviour. The max k1s1 registered output ready and the page-7 adapter ack are unchanged; `dont_touch` remains off.
- Average contract 7/7 and `make generated-check` PASS. The 19-page RTL corpus is rerunning on the stable source.

### Section 6m.12 — combining the proven configurations (tag 6b8a9d59)

Hardware cross-checks:
- **645bdca6** (`46fad878…`): page 14 **PASS** (8 lanes, worst 0) with the two-cycle ack + `dont_touch`; pages 15/16 also PASS on this image.
- **185ca20a** (`a70fe8c8…`): page 7 **PASS** (8 lanes, worst 0) with the index-adapter registered ack; page 14 **FAIL** alone and page 16 **FAIL** alone once `dont_touch` was removed, despite clean page-14/15 `count_q` clears. The `dont_touch` attributes are required for the two-cycle ack/max-k1s1 mapping, not for the counter clear.
- Conclusion: the proven combination is 645bdca6's leaf configuration (two-cycle ack + `dont_touch` for pages 14/15, registered `out_ready_q` + `dont_touch` for page 16) **plus** the page-7 index-adapter registered ack.

Source tag **`6b8a9d59`**, manifest `6b8a9d5982f5f4589791399f16b2cb352b11bed3b55d6c4aba62d6ad0b1aa66e`, package `build/merged-image/synth-20261215T024140Z`; build running with the finalizer watcher. The card currently holds `645bdca6` (page 14 PASS probe) and will be reloaded after the new image finalizes.

### Section 6m.13 — combined 6b8a9d59 hardware; page 15 hold margin; de32790c hold-strength build

On **`752e3286…` / tag `6b8a9d59`** (two-cycle ack + dont_touch + page-7 adapter ack):
- Page 7 **PASS**, page 14 **PASS**.
- Page 15 **FAIL** with `0x4004e15` (9 atoms accepted into the skid, no output) while the same leaf passed on 645bdca6. The combined image's **WHS is +0.014 ns** versus 645bdca6's +0.052 ns. The worst path is in convolution, not the page-15 ack path. Hold sensitivity is a hypothesis. Page 16 was not reached.
- `use_clock_enable=no` did **not** remove the count `CE=accept` in a leaf-only synthesis, so the one-cycle/CE-removal alternative was rejected.

Experiment: retain the leaf/wrapper configuration and page-7 adapter ack, and **strengthen** the `sys_clk` hold constraint to **50 ps** (`set_clock_uncertainty -hold 0.050`).

Source tag **`de32790c`**, manifest `de32790cbc1d8de69b85900c79b76407d892d8794b5cc4762169aaead135cc25`, package `build/merged-image/synth-20261215T090047Z`; build running with the finalizer watcher. The card holds `6b8a9d59` (page 7/14 PASS, page 15 FAIL).

### Section 6m.14 — pooling review (separate from de32790c)

- `b9e91af`: 15 corpus-oracle tests pass. Offline recheck of 37 saved pooling dumps across 19 cases passes with integer lane widths, complete BO checks and unordered-delta rejection. Multiple historical images, not a new board replay.
- `610c398` on `fix/pool-progress`: DMA timeout 8 covers blocked skid admission and missing final output; output protocol error 6 takes priority over normal transitions. Faults clear registered child reset releases. Pages 7/16 retire only actual transfers. The stricter checks exposed duplicate INT16 average outputs on pages 10/11; fixed the EMIT self-loop.
- Icarus 13.0 directed raw page-15 fault injection and page-7/16 handshake bench plus pad/average contracts: 17 tests PASS. Verilator 5.048 deterministic pooling corpus PASS, including negative control, `/tmp/opencode/rknpu-pool-progress/build/ppu-pooling/progress-emit/report.json`. No randomized seed. `make generated-check` PASS.
- `a423982` on the same branch: avoid orphaning unified Vivado at 7200 s; require Tcl and completion evidence for recovery. 18 merged tool tests PASS. Keep the active package's source tree pinned through finalization. Neither branch fix is in `de32790c`.

### Section 6m.15 — hold experiment finalized; review merged

Vivado 2026.1 exited at 2026-12-15 14:53:58 UTC. `de32790c` finalized
PASS with source match, WNS +0.738 ns and WHS +0.046 ns including the
0.050 ns user hold uncertainty. Zero routing errors; no errors or critical
warnings in either DRC report. Verified `implementation/host-merged.bit`
SHA-256 `09d21f915dcbda739b29e7fc9b65aa214f7c0235574db6c162ba7eaff1ecda35`
against `build/merged-image/synth-20261215T090047Z/inputs.json`.

After finalization, `main` fast-forwarded to `a0816f9` including the DMA,
leaf and build-tool fixes. Unified render check: `a64e2a27` (render only).
The earlier bitstream does not validate this RTL. Hardware acceptance remains open.

`make test` in `/tmp/opencode/rknpu-pool-progress` stopped at
`unified-top-scaffold-test` (exit 2). All eight Icarus 13.0 `vvp` invocations
exceeded 1800 s each: holes 0–6 and the FDIV/EW-int rearm run. Compilation
succeeded; the timeouts establish neither a pass nor an RTL mismatch.
Log: `/tmp/opencode/progress-review-make-test2.log`. A separate bounded
`vvp -v` diagnostic on `a0816f9` advanced 2107 time steps in 20 s.

### Section 6m.16 — corrected-RTL build; source freeze during synthesis

Hardware acceptance of the reviewed fixes needs a new image. Package
`build/merged-image/synth-20261216T053300Z`, source tag **`a64e2a27`**
(manifest `a64e2a27…`), `bitstream_requested=true`, launched 2026-12-16
05:33 UTC under `build/verif/host_guard/safe_run.sh`; finalizer watcher
armed. The previous image `09d21f91…` / `de32790c` predates the DMA,
INT16-average and index/max-leaf fixes and does not validate them.

**Source freeze:** the unified profile hashes 98 paths, including
`tools/merged/vivado_merged_image.py`, `tools/merged/run_dispatcher_corpus.py`,
the RTL and the rendered Tcl inputs. Any edit to those before finalize marks
the build `source_match=false`. Only `plan.md` and other unhashed docs may
change. A deferred tool fix (return a wrapper-written PASS receipt instead of
refusing it) is saved at `/tmp/opencode/finalize-pass-fix.patch` and must be
re-applied after finalize, with its test.

Corpus plan check on the corrected comparator: `PASS_CHECK`, 47 cases
(9 conv-simple, 2 conv-int8, 15 ew-int, 4 gemm, 19 pool) and the 7 documented
skips, receipt `/tmp/opencode/corpus-check-20261216/check.json`,
`hardware_accessed=false`.

### Section 6m.17 — vendor-conv reconciliation (six READY, no runner)

Fresh inventory: `build/unified-image/handoff-ledger-20261216T054625Z/case-ledger.json`
(142 entries, 18 BLOCKED, 116 numeric-comparable, 8 execution-only).
Per-case evidence: `.../reconciliation.json`. `make case-ledger-test` 8/8 PASS.

| Bucket | Cases | Device evidence | Gap |
|---|---|---|---|
| frozen fixture | `conv_1x1_c1_oc6_h4w4`, `conv_grouped_3x3_c4_oc4_g2_h5w5`, `conv_legacy_3x3_c4_oc4_h9w9` | 4096-byte `device_out.bin`, hash-bound manifest, 52-QWORD stream | no runner decodes the stream |
| deferred device-derived oracle | `conv_depthwise_3x3_c3_oc3_h11w28_task0/_task1` | corrected rerun 15104 B (two 7552-byte groups), task0 ≡ task1; original 7552 B `23762b45…` predates the BO-size fix | oracle not pinned; no fixture; no runner |
| deferred device-derived oracle | `conv_py_3x3_c32_oc128_h14w14_fullsetup` | 36864-byte device surface; packed host oracle was wrong; documented 0.12 tolerance | oracle not pinned; no fixture; no runner |

Correction to an earlier reading: all six have device captures; the three
deferred ones are not evidence-free. They stay out of the frozen seven because
a fixture must not bind a device BO to an oracle it contradicts
(`docs/CONV_GEMM_VENDOR_FIXTURES.md`). Next actions are ordered per case in
`reconciliation.json`: pin the device-derived oracle first, then map a
52/112-QWORD conv runtime runner. New regression:
`test_depthwise_rerun_capture_matches_the_documented_bo_size` locks the
15104-byte identity and the absence of `device_out.bin`; vendor contract 8/8 PASS.

### Section 6m.18 — a64e2a27 build PASS; pages 7/14/15/16 all pass on one image

Vivado exited 2026-12-16 11:43:24 UTC; the wrapper recorded PASS directly
(no finalize needed). `build/merged-image/synth-20261216T053300Z`:

| Gate | Result |
|---|---|
| Source match | true, tag `a64e2a27`, 0 of 98 hashed sources changed |
| WNS / WHS | +0.684 ns / +0.022 ns (50 ps user hold uncertainty applied) |
| Routing errors | 0 |
| DRC + bitstream DRC | 0 errors, 0 critical warnings |
| Bitstream | `0aaa72a1…` emitted, hash matches the receipt |

Worst hold path is `conv_runtime_page` frame_weight→weight_q, the same global
path as before; page 15 is not the global worst and passes.

Loaded and probed alone (`build/board-prep/20261216T114500Z-a64e2a27-pages`,
`USR_ACCESS a64e2a27`, `PROGRAMMED 1`):

- Page 7 `fp16_max_k2s2_index_c8_h2w2` **PASS** (8 FP16 lanes, index atom + gap exact)
- Page 14 `int8_avg_q16_k2s2_valid_c16_h2w2` **PASS** (16 INT8 lanes)
- Page 15 `int8_avg_q16_k3x3_valid_c16_h3w3` **PASS** (16 INT8 lanes) — the hold-margin test
- Page 16 `int8_max_k1s1_valid_c32_h1w1` **PASS** (32 INT8 lanes)

All four report worst 0 and `non-value bytes exact=True` under the corrected
comparator, which now uses the real integer lane widths instead of reinterpreting
INT8/INT16 bytes as FP16.

This is the first image where all four previously failing pages pass together.
The 50 ps hold constraint and the reviewed DMA/leaf fixes are both in this image.
Full 47-case corpus launched next.

### Section 6m.19 — full 47-case corpus PASS on a64e2a27

`build/board-prep/20261216T114947Z-corpus-a64e2a27/report.json`:
`status=PASS`, `kind=unified_hardware_corpus`, `hardware_accessed=true`,
`source_tag=a64e2a27`, bitstream `0aaa72a1…`, `page_mask=111111111`,
source manifest `a64e2a27…` matched from the build receipt.

| Metric | Value |
|---|---|
| Comparisons | **47 / 47 pass** |
| Checks | 101 / 101 pass |
| Per family | conv 9, conv-int8 2, ew-int 15, gemm 4, pooling 19 |
| Skips | 7, all documented (5 conv-simple source-blocked, 2 pooling BLOCKED zero-write) |

Pooling lanes are now compared at their real widths (e.g. page 15 → 16 int8
lanes, page 16 → 32 int8 lanes, page 7 → 8 fp16 lanes) with every non-value byte
exact. This is the first single-image pass of the complete corpus on the
reviewed RTL.

### Section 6m.20 — six-operation suite PASS; section 6 hardware boxes closed

`build/board-prep/20261216T115957Z-sixop-a64e2a27/report.json`:
`status=PASS`, `kind=unified_hardware_suite`, **41/41 checks**, 4/4 comparisons,
`source_tag=a64e2a27`, bitstream `0aaa72a1…`, target serial `80802026a77a01`,
IDCODE `23751093`, TCK 3 MHz, `bridge_clean_quit=true`, `flash_written=false`
(the fabric was already loaded by the separate audited step).

- conv: 1024 FP32 elements vs device capture, 961 bit-exact, worst |delta|
  4.768e-07 within the declared 0.001 tolerance, untouched tail exact.
- gemm and gemm_repeat: 64/64 FP32 values bit-exact each.
- pooling page 0: 8 FP16 lanes, non-value bytes exact.
- fdiv_rearm: eight exact 0.125 outputs with inputs unchanged.
- RKOP register round-trips, undefined-op refusal, and the refused submit
  leaving conv idle all pass.

Together with the 47-case corpus on the same load, section 6's authorization,
load/smoke, mixed/repeated-workload and archive items are satisfied. The
"entire case ledger" item stays open: 7 documented skips remain (5 conv-simple
source-blocked, 2 pooling BLOCKED zero-write probes).
