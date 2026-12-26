# Three-target FreeRKNPU CI evidence

This directory is the host-side gate for the
[three-target llama.cpp hardware CI](../../docs/LLAMA_CPP_HARDWARE_CI.md). It
never touches the board. It decides whether a proposed FPGA stream may be
submitted and whether three receipts are a real three-way result.

For hardware-free CI, see [GitHub-hosted RTL readiness](../../docs/LLAMA_CPP_HARDWARE_CI.md#github-hosted-rtl-readiness-2026-12-27).

## Why the gate exists

The accepted image (`a64e2a27`) executes **45 body + 4 tail QWORDs** per GEMM
task (`rtl/cmac/rk_cmac_nvdla_dma.sv`, `rtl/rk_cmac_profile.sv`). FreeRKNPU
`be91d45` emits 108 body + 4 tail QWORDs for the same shape, and pads N to 16
instead of 32. Dumping that writer (without DRM) and checking it against the
RTL gives `body-qwords`, `unknown-key`, `duplicate-key` and `fixed-value`
violations. The fixture `fixtures/freerknpu-be91d45-m1_n16_k32.hex` preserves
the rejected stream.

The image's compact writer is reproducible: `compact_writer.py` regenerates
all seven pinned-backend captures and all four physically executed GEMM
fixtures byte-for-byte. That is the encoder the FPGA path must use.

## Files

| File | Purpose |
|---|---|
| `stream_contract.py` | Parses the 45-key contract from the RTL and rejects a stream before hardware. Exit 0 only when the exact body, fixed values, tail, shape and addresses pass. |
| `compact_writer.py` | Reference 45+4 encoder; byte-exact against 11 production streams. |
| `collect_receipt.py` | Normalizes one `test-backend-ops` log into a receipt. `not supported` is not a pass. A missing cleanup receipt fails. |
| `three_way.py` | Requires `rknpu`, `rocket` and `rknpu-fpga` receipts with identical pins, an identical nonempty passed-case set, a fresh run ID, released cleanup and (for FPGA) the admitted stream contract. |
| `shared-cases.json` | Candidate pins, selector, parity floor and target labels. Case IDs are pending the first supervised run. |
| `fixtures/` | Provenance for the rejected FreeRKNPU stream. |
| `../../tools/backend/fpga/` | ABI-compatible provider and wire protocol. |

## Run

```sh
make llama-ci-test
# or
python3 -m unittest tests.ci.test_stream_contract tests.ci.test_compact_writer \
  tests.ci.test_collect_receipt tests.ci.test_three_way -v
```

Inspect one stream:

```sh
python3 ci/llama/stream_contract.py \
  --stream ci/llama/fixtures/freerknpu-be91d45-m1_n16_k32.hex --output fp32
echo $?   # 1: rejected, with the exact reasons in the JSON
```

## What is still missing

- The supervised board service (lease, image gate, staging, submit, readback)
  behind the provider. The provider and a fake service are host-tested.
- The FreeRKNPU build option / `ci_llamacpp.sh --driver rknpu-fpga` wiring.
- A GGML-shaped operand fixture and a simulation run before the board.
- The protected runner, the third GitHub Actions job and hardware
  authorization.

A green `make llama-ci-test` admits structure only. It is not a physical
result and cannot satisfy a hardware check.
