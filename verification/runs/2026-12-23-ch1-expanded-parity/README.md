# Expanded CH1 physical parity — 2026-12-23

Re-runs the FPGA arm of the documented hardware CI on the expanded 2 GiB CH1
configuration: the reviewed full512 DDR image `d627b715…0031` was loaded into
volatile SRAM once, then the paired TinyStories-260K F16 smoke and the 86-case
llama.cpp `MUL_MAT` suite both passed on the audited YPCB_00338_1P1 /
`xc7k480tffg1156-2` card.

## Authorization and safety boundary

- User authorization (verbatim): `we hv the fpga ypcb free now`
- Volatile SRAM JTAG load only. No flash write, no boot-mode change, no
  persistent configuration, no fabric reset beyond the load itself.
- Every service invocation used the shared lock
  `/home/fedora/ypcb/build/hardware-locks/ypcb-jtag.lock` and direct USB
  handoff on the sole initialized DLC10 (`03fd:0008`, node
  `/dev/bus/usb/001/043`). Both bridge instances quit with
  `PASS_NATIVE_USER2_BRIDGE_CLEAN_EXIT`; each owned `hw_server` was stopped
  and the lease was released.
- The load (`ch1-expanded-stories-v2`, `load/`) completed with `PASS=1`.
  Its first service start refused before hardware access because a
  loader-owned unwrapped `hw_server` child (PID 2693065) was still listening
  on 3125; that owned process was stopped, and the stories service then
  bound and passed (`stories/attempt-v2-load-ok-port-conflict.json`,
  `stories/attempt-v2-service.log`).
- Post-run preflight: `PASS_PREFLIGHT_READY`, `ready_for_authorized_session=true`,
  no `hw_server`, bridge ports closed, lease free, exactly one initialized
  DLC10 (`preflight/preflight-post.json`).

## Target, image and sources

| Field | Value |
|---|---|
| Board / part | YPCB_00338_1P1 / `xc7k480tffg1156-2` (Kintex-7) |
| Cable URI | `localhost:3125/xilinx_tcf/Xilinx/80802026a77a01` |
| DNA port / raw IDCODE | `004E544714C705C` / `23751093` (before and after load) |
| TCK | 3,000,000 Hz |
| Top | `ypcb_ddr_dual_top` |
| Bitstream | `build/full512-ddr-preparation/full512-image-prep-v12/emission/full512-ddr-ch1-user2.bit` |
| Bitstream SHA-256 / bytes | `d627b7155c4a4ad6b948424fbd28240a666ea6071bfe8c5d5b19f7da051b0031` / 18,735,214 |
| USR_ACCESS / source tag | `5e99f881` |
| Aperture | `0x80000000` (2 GiB CH1) |
| Git revision | `3dd769f15b40b894e493a8d105dbd1309a52cbcf` |
| Provider binary SHA-256 | `3d0739736ef422424357d829282104527187ceb7ff89361adf4851a10776f65a` |
| TinyStories driver SHA-256 | `dc8148ccdc91abc4dbff0d7931895cd44f707eb6220e91320254edf936076b56` |
| Model SHA-256 | `4cd29bbe9cb3b735750837816a43c3dd4b473dbd658e8612816f7c4d3926ac21` |

The load receipt is `load/program.tsv` (`PROGRAMMED=1`, `INIT_COMPLETE=1`,
`DONE=1`, `USR_ACCESS=5e99f881`, `CLEANUP=1`, `PASS=1`). `image/` preserves
the reviewed-image metadata and DRC/timing-check excerpts; the bitstream itself
is retained in the build tree.

## Verification chain (all on the physically loaded image)

1. **Volatile SRAM load** (`tools/host/fpga_ddr_run.py --load`, Vivado Lab
   2026.1.1): `PASS_FULL512_DUAL_DDR_VOLATILE_SRAM_LOAD`, bitstream hash
   `d627b715…0031`, tag `5e99f881`, DNA and IDCODE unchanged, flash untouched.
2. **TinyStories-260K F16 paired smoke** (`build/fpga-ci/ch1-expanded-stories-v3`):
   CPU greedy tokens matched FPGA tokens 432 and 383 for prefill and one decode
   step; logit NMSE 3.6996481902400764e-7 and 5.300545110809329e-7 (budget
   1e-4). Both phases placed all 36 expected projections on FreeRKNPU and
   completed 63 tiles; 126/126 service submissions were ACKed at status 1812
   (`0x714`). Direct USB: 15,133 transfers, `failed=false`, `closed=true`.
3. **Provider `test-matmul`** (`build/fpga-ci/ch1-expanded-parity-v1/test-matmul.log`):
   13/13 cases `PASS`, including `K=4096`, `N>K`, `M=512`, padded shapes and
   prepared split-N. Every task used amount 45 with complete readback before ACK.
4. **GGML `MUL_MAT` parity suite** (`build/fpga-ci/ch1-expanded-parity-v1`):
   `test-backend-ops -b FreeRKNPU -o MUL_MAT` reported `86/86 tests passed`
   and `Backend FreeRKNPU: OK`, exit 0. The service recorded 3,576/3,576
   submissions, all at status 1812 with `ack=true` and `tasks=1`; source and
   provider hashes match `3dd769f`. Direct USB: 2,169,401 transfers,
   `failed=false`, `closed=true`, bridge quit ACK and clean marker.
5. **Post-run read-only preflight** (`preflight/preflight-post.json`): ready,
   no server or bridge process, bridge ports closed, lease unheld, single
   initialized DLC10 present.

## Tool versions

- Python 3.14.5, PyUSB 1.3.1 (from `build/fpga-ci/usb-python`)
- Vivado Lab 2026.1.1 (`vivado_lab` / `hw_server`)
- Static FreeRKNPU provider built from `3dd769f` source set
- llama.cpp runner pinned at `b0300b99f` (see `docs/FPGA_DDR_PROVIDER.md`)

## Evidence files

`index.json` records every copied file with its original workspace path, byte
size and SHA-256. `archive_SHA256SUMS` covers the bundle. All evidence files are
byte-identical copies of this session's outputs; no old logs were carried
forward.

## Scope limits

- This closes the **FPGA arm** on the expanded CH1 image: TinyStories smoke plus
  the shared 86-case GGML `MUL_MAT` floor. It is bound to the named bitstream,
  source hashes and hardware target and does not transfer to changed RTL.
- The documented three-way parity also names `rk3588 (rknpu)` and
  `rk3588 (rocket)` silicon arms bound to the same candidate pins; those were
  not run on this FPGA-only setup, so the three-way qualification remains
  open and `expanded-ch1-hardware-parity` stays blocked on those arms.
- The 86-case suite is the documented `MUL_MAT` floor, not all possible GGML
  operations; unsupported variants are reported explicitly by the backend.
