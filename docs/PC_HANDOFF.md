# YPCB_00338_1P1 Linux PC handoff — 2026-12-18

**Start with the card powered off.** The PC needs a suitable slot, correct
auxiliary power and cooling. Retain the DLC10. The known-good design uses
USER2 JTAG and CH1 DDR. It has no working PCIe data path. A factory design
may enumerate at power-up; this does not identify our accelerator. Loading
another design while host drivers own the card can disrupt the bus.

## Move the work

Copy `build/pc-handoff-20261218/` to the PC, keeping the originals. It
contains local commits that have not been pushed. From the copied directory
on Linux, with **fresh** sibling destinations:

```sh
sha256sum -c SHA256SUMS
src=$PWD
cd "$HOME"
git clone -b main "$src/rknpu-fpga.bundle" rknpu-fpga
git clone -b main "$src/freerknpu.bundle" freerknpu
git clone -b freerknpu "$src/llama.cpp.bundle" llama.cpp
cd rknpu-fpga
git fetch "$src/int-ew.bundle" HEAD:refs/heads/handoff/int-ew
git fetch "$src/ppu-average.bundle" HEAD:refs/heads/handoff/ppu-average
cp -an "$src/overlay/." .
python3 tools/host/verify_ch1_bpi.py \
  build/full512-ddr-preparation/full512-image-prep-v12/emission/full512-ddr-ch1-user2.bit \
  "$src/bpi/ch1-user2-candidate.mcs"
```

Each clone's `origin` is initially the local bundle. The upstream repos are
`https://github.com/allbilly/{rknpu-fpga,freerknpu,llama.cpp}`. Check their
current branches before any push. Companion heads: `freerknpu` `a7b8844`,
`llama.cpp` `b0300b99f`. `worktrees.json` lists the source worktrees;
the main bundle includes local branches, including `int8-cmac`. The two
incremental bundles preserve otherwise unreachable detached heads. To
resume a worktree, use `git worktree add --detach ../NAME COMMIT` with
its recorded SHA. `wt-local/` separately preserves the untracked convolution
fixture from `d78644b24` and the local `clockInfo.txt` timestamp/host diff.
Some fixture files differ from main. Compare before applying anything.

## What is ready

* Target `xc7k480tffg1156-2`, raw ID `23751093`, DNA `004E544714C705C`,
  DLC10 `80802026a77a01`, 3 MHz. Full512 `ypcb_ddr_dual_top`, USR_ACCESS
  `5e99f881`. The `.bit` is in the overlay. SHA-256:
  `d627b7155c4a4ad6b948424fbd28240a666ea6071bfe8c5d5b19f7da051b0031`.
* Under `build/fpga-ci/`: `parity-usb-86-v1` passed 86/86 static backend
  cases (3,558 acknowledged jobs, 1 h 58 m). `stories-hw-00449b1` matched
  CPU for TinyStories-260K prefill/decode. Both preceded the CH1 expansion.
  **2026-12-23 update:** the expanded 2 GiB CH1 FPGA arm passed TinyStories
  (tokens 432/383) and 86/86 GGML `MUL_MAT` with 3,576 ACKed tasks and clean
  direct-USB shutdown; see
  [the indexed evidence](../verification/runs/2026-12-23-ch1-expanded-parity/README.md).
  The RK3588 `rknpu`/`rocket` arms for three-way parity remain unrun.
  `ch1-full-v1` verified the 2 GiB boundary and 13 provider cases on hardware.
  These are previous-host receipts, not new-PC results. Keep the original
  `build/fpga-ci/ch1-full-v1/`, `build/full512-ddr-preparation/full512-image-prep-v12/`
  and `build/fpga-bringup/full512-ddr-trained-prep-v6/` trees; the overlay
  contains selected copies, not replacements. See
  [retention](FPGA_DDR_PROVIDER.md#retention-for-the-ch1-boundary-run).
* The last broad `make test` had eight `vvp` timeouts in
  `unified-top-scaffold-test`. Keep this separate from provider tests.
* See [provider build](../tools/backend/fpga/README.md) and
  [DDR contract](FPGA_DDR_PROVIDER.md). Rebuild on the PC; do not copy
  CMake caches. Use Python 3, C/C++, CMake, libusb, PyUSB 1.3.1 and
  Vivado 2026.1 with Kintex-7 support. First run `make generated-check`
  and `FREERKNPU_SRC="$HOME/freerknpu" make llama-ci-test` offline.
  The overlay excludes model weights, Vivado installations and credentials.
* Before hardware use, audit local paths. The service, runner, image review
  and archived SRAM Tcl assume `/home/fedora/{rknpu-fpga,ypcb,vivado}`.
  On another layout, port the path bindings together, keep the original
  receipts immutable and recheck hashes. The shared cable lock is
  `/home/fedora/ypcb/build/hardware-locks/ypcb-jtag.lock`. All controllers
  must agree on a single lock. Recheck board identity, slot ownership and
  [board procedure](BOARD_SESSION_RUNBOOK.md) before a separately authorized
  volatile load. Never assume the SRAM design survived the move.

## Offline flash candidate — hold for board review

`bpi/ch1-user2-candidate.mcs` is Vivado `write_cfgmem` BPIx16, 64 MiB
assumed, offset zero, data through `0x011ddf9b`. SHA-256:
`a62341c9a2ff6fa1c40d03f934c7c52207599900d6e17605fe51f433984e9d05`.
The verifier checks the pinned `.bit`, Intel HEX checksums, contiguous
addresses, length and all 18,735,004 payload bytes after lane/bit reversal.
Recreate offline from the repo root with a new output directory:

```sh
vivado -mode batch -nojournal -nolog -source tools/host/prepare_ch1_bpi.tcl \
  -tclargs build/full512-ddr-preparation/full512-image-prep-v12/emission/full512-ddr-ch1-user2.bit \
  build/ch1-bpi-reproduction
```

This only packages the SRAM-tested bitstream. The local board reference
`openTPU` `e15b4a44`, `docs/flash.md` and `boards/ypcb-00338/vivado/build.tcl`
suggests BPIx16, 64 MiB. The actual NOR part and straps remain unconfirmed.
The routed XDC records 1.8 V and CFGBVS GND; it does not establish BPI16
boot qualification. No flash backup or write is part of this handoff.

**Do not program this candidate to get PCIe.** Offset zero risks replacing
the factory boot image. Before any persistent change, confirm NOR markings,
geometry, straps, bus mode, timing and configuration-pin safety; review
BPI-specific DRC and boot settings; obtain separate authorization for
disruptive backup operations; verify two independent full factory reads,
keep an off-host backup and establish recovery over JTAG. Qualify the
intended PCIe design in volatile SRAM first. Require explicit image-specific
write approval, independent verify and cold-boot testing later.

## Next engineering work on the PC

1. Establish an isolated PC baseline and record factory PCIe identity/link
   state before replacing the running design. Review [clock/reset](PCIE_CLOCK_RESET.md),
   [link epochs](PCIE_LINK_EPOCH.md) and [raw BAR mailbox](PCIE_FRAME_MAILBOX.md).
2. Qualify PCIe BAR control, bulk DMA, DDR coherency, exclusive transport
   ownership, reset/fault handling and full readback before ACK. Preserve raw
   final command words and the shared GGML predicate. No CPU result repair.
3. Repeat provider and static/dynamic GGML tests. Use the pinned
   `SmolLM2-135M-Instruct-F16.gguf` from `freerknpu/.github/workflows/hardware.yml`
   for the eight-token smoke and paired `pp512`/`tg128` comparison.
   TinyStories does not cover this gate. The existing 90-minute job budget
   is already shorter than the static suite over JTAG.
