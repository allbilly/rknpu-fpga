# FPGA FreeRKNPU provider

`provider.c` is a FreeRKNPU-ABI library for the accepted unified image. It is
the target-specific runtime behind the shared `ggml-freerknpu` adapter:

1. pack F16 A row-major with K padded to 32;
2. pack F16 W into the image's native `(N/16, K/32, 16, 32)` blocks with N
   padded to 32;
3. emit the exact 45-body/4-tail stream reproduced from 11 production
   captures (`ci/llama/compact_writer.py`);
4. submit only those words and BO bytes over a Unix socket;
5. copy the first N floats of each padded output row.

It never opens JTAG, programs/resets the FPGA, or repairs results. Geometry
outside the compact profile fails with `-EINVAL` before a submission.

## Protocol

`protocol.h` defines a little-endian request/reply frame: magic `RKFG`, op,
length. Ops are `HELLO`, `ALLOC`, `WRITE`, `READ`, `SUBMIT`, `FREE`, `CLOSE`.
`HELLO` carries the expected image SHA-256 and USR_ACCESS tag; the service
rejects a mismatch. `SUBMIT` carries a BO handle, offset and the 45-QWORD body
amount, never tensor operations.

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
  -DLLAMA_BUILD_TESTS=OFF -DLLAMA_CURL=OFF -DGGML_NATIVE=OFF
cmake --build build/fpga-ci/llama --target ggml-freerknpu -j8
```

Only disposable unit-test fixtures may use `/tmp`. Source changes and the
provider package used by the adapter stay in the repositories or `build/`.

## Host test

`tests/ci/test_fpga_provider.py` builds the library, starts
`fake_board.py` (which evaluates the packed GEMM in Python), and runs real
`freerknpu_matmul` calls:

```sh
python3 -m unittest tests.ci.test_fpga_provider -v
# or
make llama-ci-test
```

The fake board is not hardware evidence. A pass proves packing, encoding,
framing and extraction agree with an independent model.

The real service was validated on the loaded `a64e2a27` image on
2026-12-17: five cases, 5 submissions at amount 45, all seven page
identities, clean exit and released lease
(`build/fpga-ci/hardware-20261217T031352Z-retry`). This is compact-profile
coverage only; the DDR/real-NPU contract remains open.
