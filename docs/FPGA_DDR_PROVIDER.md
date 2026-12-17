# FreeRKNPU on the full512 DDR FPGA image

This is the target-specific contract behind
`tools/backend/fpga/provider.c` and `tools/host/fpga_service.py --profile
ddr`. It uses the existing qualified TinyStories image; it does not rebuild
RTL, program from the service or add a tensor-op interface.

## Image identity

| Item | Value |
|---|---|
| Top | `ypcb_ddr_dual_top` |
| Bitstream | `build/full512-ddr-preparation/full512-image-prep-v12/emission/full512-ddr-ch1-user2.bit` |
| Bitstream SHA-256 | `d627b7155c4a4ad6b948424fbd28240a666ea6071bfe8c5d5b19f7da051b0031` |
| Source tag / `USR_ACCESS` | `5e99f881` |
| Part / target | `xc7k480tffg1156-2`, `localhost:3125/xilinx_tcf/Xilinx/80802026a77a01` |
| Loaded by | Reviewed volatile-SRAM script derived from the 2026-10-28 trained-tile run; flash untouched |

Load receipt: `build/fpga-ci/ddr-load-20261217T044822Z/load/program.tsv`
(`PROGRAMMED=1`, `INIT_COMPLETE=1`, `DONE=1`, `USR_ACCESS=5e99f881`,
`PASS=1`). The script rechecks the bitstream SHA, target, DNA port, raw IDCODE,
source tag, and before/after IDCODE.

## Command ABI

The image accepts the same terminal CMAC profile as the compact image:

- 45 body QWORDs plus the fixed 4-QWORD tail;
- `START_AMOUNT == 45`;
- job namespaces `RKAD` (`0x000`) and `RKCD` (`0x100`);
- submit address, amount and tag through the job-control registers, then
  `0x0c=1`;
- successful status `0x714` (`completed_tasks=1`, `error_code=0`);
- result ownership remains until the client reads the complete output BO and
  acknowledges through `0x0c=2`.

The writer is the same parameterised encoder validated against 11 production
streams. For the physically trained shape (`M=1`, `N=32`, `K=64`) the FP16
profile reproduces the archived command BO byte-for-byte:

```text
build/full512-ddr-preparation/trained-alternation-source-v2/vectors/initial.txt
offset 0x100e0000, 49 QWORDs -> compact_writer.encode(1, 32, 64, ..., 'fp16')
match = True
```

Large-shape corrections derived from `rtl/rk_cmac_profile.sv`:

- register `0x1070` (`stride`) is `52` for `ai > 416`, not `ai >> 3`;
- register `0x1038` (atom notch) is `((13 if ao>416 else ao>>5)<<3)-1`,
  not `ao//4 - 1`.

Both are now emitted by the C provider and `ci/llama/compact_writer.py`; the
11 original streams are unchanged.

## Tiling

The provider does not ask the adapter to hide shapes. It accepts the shared
predicate (`M ≤ 512`, `K ≤ 4096`, arbitrary N) and tiles:

```text
ai = align32(K)
ao_max = max(32, (180224 / ai) & ~31)     # weight_bytes <= 360448
ao_max = min(ao_max, ai)                  # decoder requires ai >= ao
N_tile = min(N_remaining, ao_max)         # final tile padded to 32
M_tile respects:
   M*ai*2 <= 327680                        # input bytes
   (M*ai*2 + 32767) >> 15 <= 12            # CBUF banks
   M <= 2047; M = 1 when ai > 384
   input + weight + output + 4 KiB <= aperture
```

K is never split. Each task therefore computes a complete dot product; there
is no cross-task accumulator and no host arithmetic. The first-fit service
allocator reclaims every tile's input, weight, output and command BOs between
tasks.

## Output layout

`rk_cmac_array_front` writes native FP16 atoms:

```text
row stride        ao * 4 bytes
16-channel group  first 32 bytes of a 64-byte atom
value (row,col)   row*ao*4 + (col>>4)*64 + (col&15)*2
```

The trained-tile capture confirms this: 32 outputs occupy
`0x10040000..0x1004001f` and `0x10040040..0x1004005f`, with `5a5a` in the
gaps, before the EW compaction job moves them to a linear buffer. The provider
reads exactly those halfwords and widens them with an exact FP16→FP32
conversion. The GEMM remains entirely on the FPGA; only the fixed device
layout and format are consumed.

## Service

`fpga_service.py --profile ddr`:

- constructs an explicit `NativeLink`/`DualDdrRawTransport` on the audited
  bridge port 3721;
- verifies `RKAD` and `RKCD` identity/ABI before the first write;
- exposes a 1 MiB aperture at `0x10000000` with a coalescing first-fit
  allocator;
- validates each submitted stream with `stream_contract.analyze(..., 'fp16')`;
- records image/tag, stream hash, shape, BO bases, completion status and ACK;
- can serve several sequential provider clients under one lease and bridge.

The provider sends `ACK` only after reading the complete output BO. A failed
readback leaves the result owned; the next operation fails closed.

## Evidence

Offline (`make llama-ci-test`, 42 tests):

- provider tiling: `K=4096`, `N>K`, `M=512`, padded K/N, prepared split-N;
- every emitted stream byte-equal to the Python reference;
- allocator overflow/reuse controls and service protocol errors;
- 11 production command streams still byte-exact.

Hardware:

- load receipt above;
- `build/fpga-ci/ddr-hardware-20261217T045354Z`: `test-matmul` PASS on all
  twelve cases, including `K=4096`, `N>K`, `M=512`, padded K/N and prepared
  split-N; provider tasks at amount 45, status 1812, `ack=true`, readback
  before ACK;
- the 86-case `test-backend-ops -b FreeRKNPU -o MUL_MAT` run is the remaining
  parity gate. The compact image remains replay-only and is not a parity
  endpoint.

## Limits and explicit failures

- no K split or cross-task accumulation;
- no activation/ReLU, non-contiguous tensors, batches or strided views;
- no INT8 or mixed precision;
- FP16 device output means the adapter's F32 result carries FP16 rounding;
  the shared GGML tolerance decides acceptance, not a host accumulator;
- a shape that cannot fit one task in the live aperture fails explicitly; it
  is never silently approximated.
