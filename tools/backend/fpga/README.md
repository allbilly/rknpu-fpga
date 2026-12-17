# FPGA FreeRKNPU provider

`provider.c` is a FreeRKNPU-ABI library for the supervised YPCB service. It is
the target-specific runtime behind the shared `ggml-freerknpu` adapter:

1. pack F16 A row-major with K padded to 32;
2. pack F16 W into the device-native `(N/16, K/32, 16, 32)` blocks;
3. emit the RTL-derived 45-body/4-tail stream
   (`ci/llama/compact_writer.py` is the reference encoder);
4. submit only those words and BO bytes over a Unix socket;
5. read the complete output BO before ACK and extract the logical tensor.

There is no `freerknpu_limits` symbol. The provider accepts every shape the
shared adapter predicate admits (`1 ≤ M ≤ 512`, `1 ≤ K ≤ 4096`, contiguous
F16 weights/F32 activations); it tiles M and N instead of asking the adapter
to hide shapes. K is not split, so no cross-task accumulation is required.

It never opens JTAG, programs/resets the FPGA, or repairs arithmetic. Shapes
outside the adapter predicate fail with `-EINVAL` before a submission.

## Service profiles

`HELLO` returns the profile flags and the live aperture:

- **compact** (`flags=0`): the single-task unified image (`a64e2a27`),
  64 KiB window, FP32 row-major output. The 45-word stream must fit one task.
  This profile is replay-only; large K cannot be staged.
- **DDR** (`flags=3`): the qualified full512 CH1 image (`d627b715…`, source
  tag `5e99f881`), full 2 GiB CH1 aperture (`0..0x7fffffff`), native FP16 atom output.
  The provider tiles M and N:

  - `ai = align32(K)`;
  - `N_tile ≤ min(ai, floor(180224/ai))`, 32-aligned;
  - `M_tile` respects the 320 KiB input, 12-bank and live-aperture bounds;
  - the decoder requires `ai ≥ ao`, `weight_bytes ≤ 360448` and
    `input_bytes ≤ 327680`.

  The output layout is fixed by `rk_cmac_array_front`: each 16-channel group
  occupies the first 32 bytes of a 64-byte atom, and each row is `ao*4`
  bytes. The provider reads halfword `(col>>4)*64 + (col&15)*2` in each row
  and widens it exactly. The GEMM itself is entirely on the FPGA.

## Protocol

`protocol.h` defines a little-endian request/reply frame: magic `RKFG`, op,
length. Ops are `HELLO`, `ALLOC`, `WRITE`, `READ`, `SUBMIT`, `ACK`, `FREE`,
`CLOSE`. `HELLO` carries the expected image SHA-256 and USR_ACCESS tag; the
service rejects a mismatch. `SUBMIT` carries a BO handle, offset and the
45-QWORD body amount, never tensor operations. On the DDR profile the result
stays owned until `ACK`, which the provider sends only after the complete
output readback.

## Durable artifacts

The provider install and the llama.cpp adapter build used for CI evidence live
under the gitignored `build/fpga-ci/` workspace directory:

```sh
cmake -S tools/backend/fpga -B build/fpga-ci/provider \
  -DCMAKE_INSTALL_PREFIX="$PWD/build/fpga-ci/install" \
  -DFREERKNPU_HEADER=/home/fedora/freerknpu/include/freerknpu.h
cmake --build build/fpga-ci/provider -j8
cmake --install build/fpga-ci/provider
cmake -S /home/fedora/llama.cpp -B build/fpga-ci/llama \
  -DGGML_FREERKNPU=ON -DCMAKE_PREFIX_PATH="$PWD/build/fpga-ci/install" \
  -DLLAMA_BUILD_TESTS=ON -DGGML_BUILD_TESTS=OFF -DGGML_NATIVE=OFF
cmake --build build/fpga-ci/llama --target test-backend-ops -j8
```

Only disposable unit-test fixtures may use `/tmp`. Source changes and the
provider package used by the adapter stay in the repositories or `build/`.

## Host test

`tests/ci/test_fpga_provider.py` builds the library, starts
`fake_board.py` (which evaluates the packed GEMM in Python), and runs real
`freerknpu_matmul` calls. The DDR test sets `RKFPGA_TILED=1` and exercises
`K=4096`, `N>K`, `M=512`, padded tail tiles and split prepared weights:

```sh
python3 -m unittest tests.ci.test_fpga_provider -v
# or
make llama-ci-test
```

The fake board is not hardware evidence. A pass proves packing, encoding,
framing, tiling and extraction agree with an independent model.

The compact profile was hardware-validated on the loaded `a64e2a27` image on
2026-12-17: five cases, 5 submissions at amount 45, all seven page identities,
clean exit and released lease
(`build/fpga-ci/hardware-20261217T031352Z-retry`).

The qualified full512 DDR image was loaded on 2026-12-17 with the reviewed
volatile-SRAM script: `INIT=1`, `DONE=1`, `USR_ACCESS=5e99f881`,
`PASS=1` (`build/fpga-ci/ddr-load-20261217T044822Z`). The DDR provider run
(`build/fpga-ci/ddr-hardware-20261217T045354Z`) executes provider tasks at
amount 45 with status 1812 and ACK-after-readback. The direct USB suite
passed 86/86 before the CH1 aperture expansion; see `docs/FPGA_DDR_PROVIDER.md`.
