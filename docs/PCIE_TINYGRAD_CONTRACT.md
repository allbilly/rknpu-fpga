# PCIe / tinygrad contract — proposed interface and staged plan

Status: **M1 contract + M2 offline host BAR prototype.** `tools/host/pcie_bar.py`
and `tests/host/test_pcie_bar.py` exist and are tested without hardware. No PCIe
endpoint, XDMA, CDC, DDR/MIG, host driver or tinygrad backend exists in
`ypcb_unified_top`. `physical_pcie_verified`
is still `false` in `docs/BOARD_ELECTRICAL_EVIDENCE.md`. This document defines
the boundary so the work can proceed without silently changing the execution
model.

The FPGA execution boundary remains the **raw final command words**: the host
stages command/BO bytes and submits an RKOP descriptor; it never sends tensor
operations and never performs arithmetic or layout repair.

## 1. Existing components (source-backed)

| Component | What it actually provides | What it does not provide |
|---|---|---|
| `rtl/host/rk_axil_frame_mailbox.sv` | One-clock AXI4-Lite → 20-DWORD request/response packet mailbox; RKPF identity `0x524b5046`, ABI `0x00010000`; commit/ACK, observed-word mask, 00/ff-free fault codes, `irq` | BAR mapping, discovery, DMA, queues, tensor semantics |
| `rtl/host/rk_pcie_jtag_frame_frontend.sv` | PCIe mailbox + JTAG raw-frame inputs, owner mux, epoch guard, `pcie_irq`, protocol/epoch/owner fault outputs, `lease_epoch` | Actual PCIe IP, asynchronous CDC, link training, reset qualification |
| `rtl/host/rk_pcie_bridge_reset.sv`, `rk_pcie_source_health.sv`, `rk_transport_epoch_guard.sv` | Reset/health/epoch preparation for a retained transaction epoch | A qualified XDMA/PERST reset topology |
| `tools/host/axil_frame_mailbox.py` | Callback-only host side of the 20-DWORD mailbox (`read32`, `write32`, `close`); no discovery or ownership | BAR mmap, DMA, IRQ wait, tinygrad device |
| `docs/PCIE_FRAME_MAILBOX.md` | Register map and protocol rules | A complete PCIe runtime |

The packet mailbox carries the **existing 604-bit backend request** and
**640-bit response**. It does not map tensor operations and does not grant
direct DMA access to the engine BOs (`docs/PCIE_CLOCK_RESET.md`).

## 2. Proposed contract

### 2.1 Transport

- Host PCIe function → BAR → XDMA/PCIe AXI-Lite → `rk_axil_frame_mailbox`.
- Mailbox packets are **control/completion only**: one 20-DWORD request, one
  20-DWORD response, commit/ACK per packet.
- Bulk command/input/weight/output BOs use a **separate data path**: a BAR
  memory window or XDMA DMA into the FPGA BO memory. The packet mailbox is not
  a bulk DMA engine.
- 32-bit MMIO; packet fields keep the existing raw-frame layout. No tensor
  operations in the mailbox.

### 2.2 Ownership and epochs

- Exactly one owner at a time: JTAG or PCIe. The owner mux/epoch guard is the
  authority; the host driver must acquire the retained epoch before its first
  packet.
- PCIe `PERST#`, link loss, XDMA reset and compute reset must not independently
  clear retained owner/mailbox state. Only a whole-epoch reset releases it.
- A recovered link starts a **new epoch**; an accepted request is never retried
  or reassociated. A stale/mismatched response latches the mailbox fault.
- JTAG remains usable when PCIe is absent; PCIe must not claim the cable/board
  while JTAG owns it. The shared lease/fencing policy from the JTAG session
  applies to the PCIe host as well.

### 2.3 Completion

- `irq` is raised for a held response or a protocol/epoch/owner fault.
- The host reads all 20 response DWORDs, verifies the observed mask, then ACKs.
- Polling is allowed as a fallback; IRQ wait is preferred. No implicit retry on
  timeout, fault or link loss.
- A device error response is surfaced unchanged; the host never converts it to
  success.

### 2.4 Memory

- Define a 32-bit device address map and a BO allocator in DDR/MIG (not the
  64 KiB BRAM) before claiming model-scale support.
- BOs must be aligned and bounded; command streams and data buffers are placed
  by the host runtime, not by hidden RTL fixups.
- No IOMMU/DMA-BUF/DRM domain model. Address translation, if needed, is an
  explicit, documented runtime mapping — not an assumed Rockchip IOMMU.
- The current 64 KiB window is enough for the bounded corpus cases only; it is
  not a model-scale memory system.

### 2.5 tinygrad backend

A new backend (working name `RKNPU_FPGA`) must implement the tinygrad
`Device`/`Allocator`/`Buffer`/`Program` interfaces:

- `Allocator` allocates device BOs in the FPGA memory map and provides
  copy-in/copy-out.
- `Program` stages the compiled raw command QWORDs + declared BOs, submits
  `OP/CMD_ADDR/CMD_AMOUNT/TAG` through RKOP over the mailbox, polls/waits, and
  reads back the complete output BO.
- The backend maps only supported raw-command families/geometries; unsupported
  shapes must fail closed or fall back to another tinygrad device. It must not
  emulate RKNPU register writes that the FPGA does not implement.
- Start with one GEMM shape; do not claim general RK3588 compatibility.

### 2.6 Non-goals (for this increment)

- Emulating `/dev/dri/card1`, `DRM_IOCTL_RKNPU_SUBMIT`, IOMMU domains or the
  full RK3588 CNA/DPU task chain.
- Multi-host concurrent execution, hot-plug reset, or flash/boot changes.
- Treating the 20-DWORD packet mailbox as a bulk tensor DMA path.

## 3. Staged plan and acceptance

| Milestone | Work | Acceptance |
|---|---|---|
| M1 | This contract | Reviewed, source-linked, no hardware claim |
| M2 | **Implemented offline:** `tools/host/pcie_bar.py` maps an owned resource file and wires `AxilFrameMailbox`; `tests/host/test_pcie_bar.py` | 5/5 tests: mapping/round-trip, read-only, bounds/alignment, sysfs validation, mailbox callback exchange; no hardware |
| M3 | **Offline frontend scaffold verified** (`tb_pcie_jtag_frame_frontend`, 2090 checks Icarus/Verilator); actual 7-series hard IP/XDMA, BAR, CDC, reset/epoch, DDR/MIG open | Lint/CDC/reset review; native RTL replay; JTAG regression; actual endpoint/IP integration still required |
| M4 | One GEMM over PCIe | Complete-BO compare on hardware, `gemm_m2_n2_k1`; link-loss/ownership negative |
| M5 | tinygrad backend for that GEMM | One `nn.Linear`-shaped GEMM through tinygrad; copy-in/out verified |
| M6 | Broaden to the 4 GEMM + 15 ew-int (then conv/pool page 0) | Per-case complete-BO evidence; unsupported cases explicit |

Every milestone must keep the JTAG path working and must not weaken the
existing timing/DRC/electrical gates.

## 4. Open blockers

- No physical PCIe link has been observed on this card (`physical_pcie_verified=false`).
- No XDMA/PCIe hard IP integrated into the unified top; no qualified CDC/reset.
- No DDR/MIG in the unified image; only 64 KiB BRAM/apertures.
- No host driver/device node, no DMA/IRQ path.
- No tinygrad `RKNPU_FPGA` backend; `ops_rockchip.py` is DRM/IOMMU/RK3588-specific.

These are tracked in `plan.md` under “PCIe / tinygrad RTL — tracked TODO”.
