# Numerics-replay hardware differential session — 2026-12-23

Closes the final reviewed lesson (`numerical-contracts`) by replaying the entire
raw-bit differential corpus on the audited YPCB_00338_1P1 card carrying a
Kintex-7 `xc7k480tffg1156-2`, using the dedicated pin-free
`ypcb_numerics_replay_jtag_top` image.

## Authorization and safety boundary

- User authorization (verbatim): `YPCB card free now; allow to use fpga, contineu`
- Volatile SRAM JTAG load only. No flash write, no boot-mode change, no
  persistent configuration, no fabric reset beyond the load itself.
- The hardware replay driver opened an owned `hw_server` and native Vivado
  bridge and closed both cleanly (`PASS_NATIVE_USER2_BRIDGE_CLEAN_EXIT`,
  `bridge_clean_exit_marker=true`, `lease_released=true`).
- A pre-existing idle `hw_server` (PID 2390103, `127.0.0.1:3121`) was stopped
  before the session as directed by `jtag_preflight.py`. After the volatile
  load, the loader's child `hw_server` (PID 2669261) was still listening on
  3125; the hardware driver refused once with exit 2 (as designed), the owned
  process was stopped, and the replay then ran and passed.
- Post-run preflight: `ready_for_authorized_session=true`, no `hw_server`,
  lease unheld (`held=false`), exactly one initialized DLC10 (`03fd:0008`).

## Source, corpus, image

| Field | Value |
|---|---|
| Git commit | `b50e7f56c4c7bb3485c0c61e034282e05ccad521` |
| Source manifest SHA-256 (`source_revision.sha256`) | `ca8d2ff8d6d520bc6d34b4489ff82a17fc1f9bb170bbf9e271eabdd248b4005a` |
| Corpus SHA-256 | `cb5a05c0788a8a50f2230fda74d84b24260a84f18a737327abe20c0eced2b451` |
| Corpus seed | `20261222` |
| Corpus vectors | fp16-alu 2280, cmac-product 756, ppu-int-max 40, ppu-int-min 40 (3116) |
| Top / part | `ypcb_numerics_replay_jtag_top` / `xc7k480tffg1156-2` |
| Bitstream | `rk_numerics_replay.bit`, 18,735,226 bytes |
| Bitstream SHA-256 | `15f68fe4fbc5294e091384c2bb1e84bc0e155fe1e8fe164f7bdf7609cc041c2a` |
| Source tag (`USR_ACCESS`) | `f44ce192` |
| Timing (50 MHz) | WNS +1.032 ns, WHS +0.009 ns, timing_met=true |
| DRC warnings | DPIP-1 (4), DPOP-1 (1), DPOP-2 (2) pipelining advisories only |

## Verification chain (all run in this session)

1. **Simulation protocol gate** (`tools/numerics/run_numerics_replay_sim.py`,
   Verilator 5.048): `PASS`, 3116/3116 vectors, `sim/report.json`.
2. **Cocotb leaf differential replay** (cocotb 2.1.0.dev0+41564633 on Python
   3.11.6, Verilator 5.048): all four families PASS; collected results
   `differential/cocotb-results.json`; `differential.py compare` PASS
   simulation results match 4 families.
3. **Image build** (`tools/numerics/vivado_numerics_replay.py run`, Vivado
   v2026.1): `status=PASS`, `source_match=true`, `hardware_accessed=false`,
   source hashes unchanged before/after, `image/inputs.json`.
4. **Offline driver check** (`run_numerics_replay_hardware.py --check`):
   `PASS_CHECK`, 3116 vectors, binding chain verified.
5. **Audited volatile SRAM load** using
   `verification/runs/2026-10-27-host-user2-fpga/hardware/program-template.tcl.in`:
   `PASS_LOAD numerics-replay INIT=1 DONE=1 USR_ACCESS=f44ce192`,
   `PASS_HOST_USER2_VOLATILE_SRAM_PROGRAM`; `program.tsv` records target
   `localhost:3125/xilinx_tcf/Xilinx/80802026a77a01`, DNA
   `004E544714C705C`, TCK 3 MHz, IDCODE before/after `23751093`, PROGRAMMED=1,
   CLEANUP=1, PASS=1 (`load/`).
6. **Authorized hardware differential replay**
   (`tools/host/run_numerics_replay_hardware.py`): `PASS`,
   16944 mailbox commands (opcodes 1/2 only), 3116 vectors, 0 mismatches;
   `hardware/receipt.json` and per-family raw result files; bridge identities:
   IDCODE `23751093`, TCK 3 MHz, frame 640 bits, image `USR_ACCESS=f44ce192`,
   `flash_written=false`, `fabric_programmed=false`, `fabric_reset=false`.
7. **Differential collect + compare** (`tools/qualification/differential.py`,
   `--kind hardware --target-name 'YPCB_00338_1P1/xc7k480tffg1156-2'
   --bitstream-sha256 15f68fe4…041c2a`): `PASS hardware results match 4 families`.

## Tool versions

- Python 3.14.5 (driver/build/differential), Python 3.11.6 (cocotb runtime)
- Verilator 5.048 2026-04-26
- Vivado v2026.1 (64-bit)
- cocotb 2.1.0.dev0+41564633
- openFPGALoader v1.0.0 (recorded by driver; not used for programming)

## Evidence files

`index.json` records every copied file with its original workspace path,
byte size and SHA-256. `archive_SHA256SUMS` covers the bundle. All evidence
files are byte-identical copies of the 2026-12-23 run outputs; no old logs
were reused.

## Scope limits

- Hardware evidence is bound to the named bitstream SHA-256, source revision,
  corpus hash and seed. It does not transfer to changed RTL or a changed image.
- The unmapped-address SLVERR probe is proven in simulation only; it is
  deliberately skipped on hardware because the bridge quarantines on SLVERR.
- This establishes the corpus differential results on this one card; it is
  not a full RK3588 silicon qualification, and captured/candidate numerical
  policies remain subject to their documented evidence limits.
