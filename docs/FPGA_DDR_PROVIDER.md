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
source tag, and before/after IDCODE. The same image was reloaded volatilely on
2026-12-23; that fresh receipt is preserved at
`verification/runs/2026-12-23-ch1-expanded-parity/load/program.tsv`.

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
allocator reclaims input, output and command BOs between tasks. A weight tile
stays allocated across M tiles. Prepared tiles are keyed by the live weight
object and N offset within one device. Before a cache miss the provider
reserves input, output and 4 KiB overhead. If necessary it frees the entire
resident set so the service can coalesce the aperture. Freeing a resident
weight or closing the device also clears the set.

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
- exposes the full 2 GiB CH1 aperture (`0..0x7fffffff`) with a coalescing first-fit
  allocator;
- validates each submitted stream with `stream_contract.analyze(..., 'fp16')`;
- records image/tag, stream hash, shape, BO bases, completion status and ACK;
- can serve several sequential provider clients under one lease and bridge.

The provider sends `ACK` only after reading the complete output BO. A failed
readback leaves the result owned; the next operation fails closed.

`HELLO` advertises `0x80000000` bytes as an unsigned capacity. Address zero
is valid. The [31-bit transport](../tools/host/transport.py) and loaded
image already support this range. No RTL change or CH2 mapping is involved.
The provider uses the reported capacity for resident weights and reserves
per-task workspace. The wire message ceiling remains 1 MiB; large BOs use
offset-based transfers. The service validates each raw DMA span against a
live BO and the exclusive CH1 limit. Loopback uses demand-paged anonymous
memory. The fake board's `ddr-small` profile retains the 1 MiB eviction test.

### Transport and model checks (2026-12-17)

The DDR service uses a USER2-only bridge request. One mailbox frame and up
to two zero polls share a socket round trip. A stale second reply continues
with host zero polls under the original deadline. No request is retransmitted.
The host validates sequence, status and payload. Compact and XVC paths keep
the original scan loop.

In [six alternating-path trials](../build/fpga-ci/transport-bench-20261217T085446Z/result.json)
the median 4 KiB write plus read improved from 5.360 s to 3.786 s. Each
trial checked exact readback and an unaligned overwrite with intact neighbors.
This is a small local sample; it does not measure model throughput.

### Optional DLC10 direct USB path

`--direct-usb` keeps the shared lease while Vivado checks the target, DNA,
loaded tag and raw mailbox. The service closes the bridge and its owned
server, checks that the sole initialized `03fd:0008` cable still has the
same USB node, claims interface 0 and repeats IDCODE and both DDR ABI checks.
The cable has no USB serial descriptor. The handoff assumes physical custody
of the same cable. No firmware upload, USB reset or FPGA programming occurs.

The A6 encoding follows `XilinxPlatformCableUSB::write` and `setClkFreq`
in the local openFPGALoader source: zero-based count, speed class `0x12`
(3 MHz requested), OUT `0x02`, IN `0x86`. The mailbox return synchronizer
(`rtl/vendor/opentpu/otpu_jtag_mailbox.sv`) needs TCK edges before capture.
One packet carries the original request, 64 idle clocks and one zero poll.
Late replies use the existing zero-poll path; a short USB transfer poisons
the owner. PyUSB 1.3.1 and libusb are needed only for this mode.

The [direct USB measurements](../build/fpga-ci/transport-bench-20261217T094947Z/result.json)
used alternating individual and combined scans, three trials per path,
checking 4 KiB readback and an unaligned write with untouched neighbors.
Median combined write plus read was 0.469 s (17.1 KiB/s), compared to
0.587 s for separate USB scans and 3.786 s for the earlier Tcl bridge.
The USB measurements exclude the initial Vivado audit and shutdown.
The [final reply-only capture](../build/fpga-ci/transport-bench-20261217T095343Z/result.json)
returned only the 640 poll bits and reduced the combined median to 0.401 s
(20.0 KiB/s). This is 9.45× versus optimized Tcl and 13.37× versus the
original 5.360 s. The existing bridge remains the default.

For the static-backend llama.cpp build (`b0300b99f`), build `llama` in
`build/fpga-ci/llama`, install this provider under `build/fpga-ci/install`,
then run from the repository root:

```sh
make llama-stories-driver
python3 tools/host/fpga_ddr_run.py --stories build/fpga-ci/stories260K-f16-v1.gguf --loopback
```

Omit `--loopback` only on the authorized loaded target. The input was
`stories260K.gguf` (`270cba1bd5109f42d03350f60406024560464db173c0e387d91f0426d3bd256d`),
converted with `llama-quantize INPUT OUTPUT F16` from the local `b92761a5`
checkout. Expected output SHA-256:
`4cd29bbe9cb3b735750837816a43c3dd4b473dbd658e8612816f7c4d3926ac21`.
The prompt is `Once upon a time` (five tokens including BOS); context,
batch and microbatch are 64, one thread, greedy selection without RNG.
Compare all 512 final-position logits on prefill and one decode, requiring
equal greedy IDs and squared error divided by CPU squared norm ≤ 1e-4 in
each phase. This smoke threshold is separate from GGML operator tolerances.
Expect 36 named projections and 63 raw tasks per phase. The CPU process
has no service endpoint. The FPGA process opens one probe connection and
holds one backend owner for the model lifetime.

## Evidence

Offline (`make llama-ci-test`, 46 tests):

- provider tiling: `K=4096`, `N>K`, `M=512`, padded K/N, prepared split-N;
- every emitted stream byte-equal to the Python reference;
- allocator overflow/reuse controls and service protocol errors;
- 11 production command streams still byte-exact.

Hardware:

- load receipt above;
- `build/fpga-ci/ggml-focus-v1`: all 13 provider cases including signed
  fractional output and the previously failing `m=100,n=9,k=16` GGML case
  passed. `service/cleanup.json` records QUIT ACK and clean bridge exit;
- `build/fpga-ci/ddr-hardware-20261217T045354Z`: `test-matmul` PASS on all
  twelve cases, including `K=4096`, `N>K`, `M=512`, padded K/N and prepared
  split-N; provider tasks at amount 45, status 1812, `ack=true`, readback
  before ACK;
- `build/fpga-ci/parity-usb-86-v1`: 86/86 GGML cases passed with 3,558
  acknowledged hardware submissions on the previous 1 MiB service window;
- [CH1 boundary run](../build/fpga-ci/ch1-full-v1/run.json): allocated a
  single 2 GiB BO, rejected overflow and ran a signed FP16 identity GEMM
  with input at zero, weights at `0x20000000`, command at `0x40000000`
  and output at `0x7fffff80` through the last line. The 13 provider cases
  also passed; all 19 submissions had status 1812 and ACK. This sampled
  test is separate from the [capacity image sweep](DDR_CAPACITY_FPGA_TEST.md).
- `build/fpga-ci/ch1-expanded-stories-v3`: 2026-12-23 paired TinyStories-260K
  F16 smoke on the expanded 2 GiB CH1 service; both phases matched CPU greedy
  tokens 432 and 383 with logit NMSE 3.70e-7/5.30e-7, 126/126 ACKed
  submissions at status 1812, direct USB closed cleanly (`failed=false`).
- `build/fpga-ci/ch1-expanded-parity-v1`: 2026-12-23 `test-matmul` 13/13 PASS
  plus **86/86** GGML `MUL_MAT` cases PASS on the same loaded image and
  expanded service; 3,576/3,576 submissions status 1812 and ACKed, 2,169,401
  direct-USB transfers, bridge QUIT ACK and clean exit.
- Preserved, indexed evidence for both runs: [2026-12-23 expanded CH1
  parity](../verification/runs/2026-12-23-ch1-expanded-parity/README.md).

### Retention for the CH1 boundary run

The earlier 2 GiB boundary run is `build/fpga-ci/ch1-full-v1/`
(2026-12-17 23:29–23:30 +0800). Preserve the complete directory and the
artifacts it depends on when cleaning `build/`:

- `build/fpga-ci/ch1-full-v1/` — primary evidence:
  - `run.json`: image `d627b715…`, tag `5e99f881`, `boundary=PASS`,
    `aperture=2147483648`, `provider_rc=0`, `service_rc=0`, and source
    hashes. It records `revision=8ebd0393…`, the HEAD at run time. The
    source changes it exercised were committed seconds later as `aed93e2`;
    all three recorded source hashes match `aed93e2` and current `HEAD`
    `29a1972`, not `8ebd039`. Cite the recorded hashes, not `8ebd039`
    alone, as the tested source revision.
  - `service/audit.json`: audited USER2 bridge, template hash
    `bb8450df…` from `fpga/host/native_rpc.tcl.in`, generated bridge hash,
    source tag, native link, `fabric_programmed=false`, `fabric_reset=false`,
    `flash_written=false`.
  - `service/submissions.json`: 19 submissions, all amount 45, status
    `1812` (`0x714`), `ack=true`.
  - `service/usb.json`: 9153 direct-USB transfers, `failed=false`,
    `closed=true`.
  - `service/cleanup.json`: `bridge_quit_ack=true`, clean
    `PASS_NATIVE_USER2_BRIDGE_CLEAN_EXIT`, owned hw_server stopped.
  - `test-matmul.log`: 13 provider cases PASS; `service/bridge/` holds the
    generated script, logs and ready marker. `service.log` is the
    precheck only (`hardware_accessed=false`), not hardware evidence.
- `build/full512-ddr-preparation/full512-image-prep-v12/` — qualified
  image: `emission/full512-ddr-ch1-user2.bit` (SHA-256 `d627b715…`),
  `root-emission-review.json`, `emission-report.json` and emission reports.
- `build/fpga-bringup/full512-ddr-trained-prep-v6/` —
  `image-review.json`, which `fpga_service.py --profile ddr` checks for
  image status, path, hash and tag, plus the volatile-load template
  `physical-test/load-1/program.tcl` and baseline physical receipts.
- `build/fpga-ci/ddr-load-20261217T044822Z/` — the earlier volatile SRAM
  load receipt (`load/program.tsv`, `run.json`) for the same image/tag.
- `build/fpga-ci/install/` and `build/fpga-ci/llama/` — built provider and
  llama.cpp runner binaries used by the run's `test-matmul`.

`build/fpga-ci/ch1-stories-loop-v1/` is a later loopback run
(`hardware_accessed=false`, `loopback=true`), not physical evidence.
`stories-hw-00449b1` and `parity-usb-86-v1` remain preceding-host physical
receipts, not replacements for `ch1-full-v1`.

### Retention for the expanded CH1 parity run

The current expanded CH1 physical evidence is
[verification/runs/2026-12-23-ch1-expanded-parity/](../verification/runs/2026-12-23-ch1-expanded-parity/README.md)
(2026-12-23 09:03–11:08 UTC). Preserve this indexed bundle and the artifacts
needed to verify or reproduce it:

- `verification/runs/2026-12-23-ch1-expanded-parity/`: README, `index.json`,
  `archive_SHA256SUMS`, preflight receipts, volatile-load receipt (`load/`),
  TinyStories receipts (`stories/`), parity receipts (`parity/`) and image
  review/timing/DRC excerpts (`image/`).
- `build/fpga-ci/ch1-expanded-stories-v2/`: volatile-load outputs and
  `load/program.tsv` (`PASS=1`, tag `5e99f881`). Its first service start
  refused on a leftover loader-owned `hw_server`; the refusal log is preserved
  there and in the bundle as an attempt receipt, not a hardware result.
- `build/fpga-ci/ch1-expanded-stories-v3/`: passing TinyStories run
  (`run.json`, `cpu.log`, `fpga.log`, `service/`).
- `build/fpga-ci/ch1-expanded-parity-v1/`: passing 13-case provider run and
  86-case GGML suite (`run.json`, `test-matmul.log`, `test-backend-ops.log`,
  `service/`).
- `build/full512-ddr-preparation/full512-image-prep-v12/` and
  `build/fpga-bringup/full512-ddr-trained-prep-v6/`: reviewed full512 CH1
  bitstream (`d627b715…0031`), image review and load template.
- `build/fpga-ci/stories260K-f16-v1.gguf` (SHA-256 `4cd29bbe…ac21`),
  `build/fpga-ci/install/` provider binary (`3d073973…f65a`),
  `build/fpga-ci/llama/` driver binary (`dc8148cc…6b56`) and
  `build/fpga-ci/usb-python/` PyUSB 1.3.1 path used by `--direct-usb`.

Both runs record Git revision `3dd769f15b40b894e493a8d105dbd1309a52cbcf`
and per-source hashes in `run.json`; cite those hashes rather than the bare
revision string. The bitstream SHA-256, target URI, DNA `004E544714C705C`,
IDCODE `23751093` and `USR_ACCESS=5e99f881` bind the receipts to this image.

## Limits and explicit failures

- no K split or cross-task accumulation;
- no activation/ReLU, non-contiguous tensors, batches or strided views;
- no INT8 or mixed precision;
- FP16 device output means the adapter's F32 result carries FP16 rounding;
  the shared GGML tolerance decides acceptance, not a host accumulator;
- a shape that cannot fit one task in the live aperture fails explicitly; it
  is never silently approximated.
