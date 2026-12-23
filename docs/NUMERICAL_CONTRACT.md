# Numerical contract index

This document is the single entry point for numerical behaviour. It indexes
the authoritative per-domain documents; it does not replace them, and it does
not promote a candidate policy to a silicon specification.

Machine-readable status is in
[`verification/qualification/manifest.json`](../verification/qualification/manifest.json);
`make qualification-audit` checks that every referenced path exists and that
every RTL source is claimed.

## Status vocabulary

| Status | Meaning |
|---|---|
| **captured** | A real RK3588 device output or command capture is the oracle for the listed cases. |
| **source-backed** | The behaviour follows reviewed RTL/source semantics, with no device capture for that detail. |
| **candidate** | Implemented and tested, but the silicon policy is inferred from a bounded capture and could be wrong outside it. |
| **unsupported** | Explicitly rejected. It must remain an error, not a silent approximation. |
| **not established** | No claim is made. |

Evidence order, strongest first: complete RK3588 device BO capture, captured
command/register stream, independent Python oracle, integer C++ model,
SystemVerilog simulation, NVDLA or other donor semantics. A lower level never
overrides a higher one, and donor semantics are never RK3588 evidence.

## FP16 EW arithmetic

Authoritative detail: [`INTERFACE.md`](INTERFACE.md), [`FDIV.md`](FDIV.md).
Oracle: [`model/half.py`](../model/half.py). RTL: `rtl/rk_fp16_alu.sv`.
The unified oracle registry is [`model/oracle.py`](../model/oracle.py); it
binds every registered model function to its RTL mirror. EW command-stream
models are [`model/profile.py`](../model/profile.py),
[`model/sim.py`](../model/sim.py) and [`model/dma.py`](../model/dma.py).

| Operation | Finite result | Rounding | Status |
|---|---|---|---|
| ADD/SUB | Exact alignment on the 2^-24 grid, signed integer sum, normalize once | RNE, gradual underflow | captured/source-backed |
| MUL | Exact 22-bit mantissa product, round once | RNE, gradual underflow | captured/source-backed |
| MAX | Encoded binary16 order; +0 beats -0 | n/a | captured/source-backed |
| FDIV | Restoring division, quotient truncated three bits below the destination ULP, then rounded | RNE from the three-guard-bit value | **candidate** (`RK_FDIV_3G_RNE`) |

Implemented special-value policy, which is **candidate behaviour**:

- NaN operands and invalid infinity combinations produce `0x7c01`. Payloads
  and exception flags are not preserved or exposed.
- Exact ADD/SUB cancellation gives `+0`, including same-sign negative zero.
- MUL zero sign is the XOR of operand signs. Overflow gives signed infinity.
- The captured SUB quirk is reproduced: same-sign infinities return `+inf`,
  opposite-sign infinities return NaN.
- FDIV precedence is documented in [`FDIV.md`](FDIV.md): any NaN or raw
  `+0/+0` gives `0x7c01`; divide-by-zero, infinity/infinity and zero numerator
  use `sign(a)`; finite results use `sign(a) ^ sign(b)`.

These are bound to captured cases only. They are not a complete IEEE or RK3588
specification. NaN payloads, exception flags, alternate rounding modes and
uncaptured special-value classes are **not established**.

## Integer EW

Authoritative detail: [`INTERFACE.md`](INTERFACE.md). Models:
[`model/int_alu.py`](../model/int_alu.py), [`model/int_sim.py`](../model/int_sim.py),
[`model/int_profile.py`](../model/int_profile.py).

Supported integer dtypes and saturation are the implemented subset. INT8
convolution bias/requant is an offline contract only: the captured 70-QWORD
family is rejected by the current decoder and runtime engine
([`INT8_BIAS_CONTRACT.md`](INT8_BIAS_CONTRACT.md)). That rejection is the
correct behaviour until the path is implemented and tested.

## CMAC product path

Authoritative detail: [`CMAC_PRODUCT_PATH.md`](CMAC_PRODUCT_PATH.md),
[`FP16_PRODUCT_CANDIDATE.md`](FP16_PRODUCT_CANDIDATE.md).

- Each finite FP16 pair produces the exact FP32-encoded product, without an
  intermediate FP16 rounding. Oracle: [`model/cmac.py`](../model/cmac.py).
- There is no accumulation, output conversion or memory write in the promoted
  product front.
- The RK-compatible reduction order and exceptional-value policy are **not
  established**. The donor's grouped result format is not RK evidence.
- Accumulator width, rounding and saturation in the array/CACC path remain
  **candidate**; see `docs/CMAC_*_CANDIDATE.md`. The dyadic donor accumulator
  reference is [`tools/cmac/cacc_reference.py`](../tools/cmac/cacc_reference.py);
  its ties-away rounding is donor semantics, not RK silicon.

## PPU pooling

Authoritative detail: [`PPU_MAX_POOL.md`](PPU_MAX_POOL.md),
[`PPU_MIN_POOL.md`](PPU_MIN_POOL.md), [`PPU_AVERAGE.md`](PPU_AVERAGE.md),
[`PPU_GLOBAL_AVERAGE.md`](PPU_GLOBAL_AVERAGE.md),
[`PPU_MAX_INDEX.md`](PPU_MAX_INDEX.md), [`PPU_C3_TAIL.md`](PPU_C3_TAIL.md),
[`PPU_GLOBAL_MAX.md`](PPU_GLOBAL_MAX.md). Oracle:
[`model/pool.py`](../model/pool.py).

| Mode | Established for | Status of the general policy |
|---|---|---|
| MAX 2x2 | Captured C8 shapes, including captured `-infinity` padding | **candidate** outside captured shapes |
| MIN 2x2 | Captured finite range | **candidate**; oracles refuse NaN/negative zero |
| AVG 2x2 | One captured C8 shape; divisor from the case register dump | **candidate**; general rounding mode not established |
| Global AVG 3x5 | One captured C8 shape | **candidate** |
| MAX with index | Captured argmax order | **candidate**; NaN/infinity/signed-zero order not established |
| C3 tail | Captured channel tail | **candidate** |

Several PPU oracles deliberately refuse non-finite or tied inputs instead of
inventing an ordering. A refusal is not a policy. Padding value, reciprocal,
accumulation order, NaN behaviour and alternate kernels/strides remain
**not established** beyond the captured cases.

## Conv runtime and output conversion

- The conv runtime core is experimental and not on the merged supported top.
- The INT8 bias/requant path is not executable.
- FP32 output conversion and packing are **candidate**; they are not
  established against RK3588 silicon.
- The vendor GEMM/conv fixtures are frozen captures with recomputed oracles
  where possible. Cases that cannot be recomputed are rejected explicitly
  ([`CONV_GEMM_VENDOR_FIXTURES.md`](CONV_GEMM_VENDOR_FIXTURES.md)). Oracle:
  [`model/conv.py`](../model/conv.py).

## Differential corpus

`make qualification-differential` writes a deterministic raw-bit corpus for the
EW FP16 ALU, the exact CMAC product and the integer PPU reducer, with each
vector's expectation taken from the registered oracle. `make
qualification-differential-compare RESULTS=<file>` rejects length, value and
corpus-hash mismatches. A results file is labelled hardware evidence only when
it names the audited YPCB target, a 64-hex bitstream hash and the corpus source
revision; otherwise it is labelled simulation. The corpus binds the vector set
and seeds. The corpus has been replayed through the cocotb harness under both
Verilator and Icarus with zero mismatches, and on 2026-12-23 a source-bound
hardware replay was recorded on the audited YPCB_00338_1P1 /
`xc7k480tffg1156-2` card using the dedicated pin-free numerics-replay image:
bitstream SHA-256 `15f68fe4fbc5294e091384c2bb1e84bc0e155fe1e8fe164f7bdf7609cc041c2a`,
source tag `f44ce192`, source revision `b50e7f5`, seed `20261222` and corpus
SHA-256 `cb5a05c0...b451`. All 3116 vectors (2280 FP16 ALU, 756 CMAC
product, 40 PPU INT8 MAX, 40 PPU INT8 MIN) matched with zero mismatches.
Evidence is indexed in
[`verification/runs/2026-12-23-numerics-replay/index.json`](../verification/runs/2026-12-23-numerics-replay/index.json).
That replay establishes the built FPGA image against the recorded oracle; it
is not a new RK3588 silicon capture and does not promote candidate policies to
captured.

The uniform cocotb harness in [`verification/cocotb/`](../verification/cocotb/)
drives the same leaf oracles against RTL under Verilator and Icarus
(`make cocotb-test`, `make cocotb-test-icarus`).

## What this contract does not establish

- The FPGA hardware differential replay validates the recorded image against
  the registered oracle for the deterministic corpus; it does not establish
  any numerical policy against RK3588 silicon beyond the captured evidence,
  and it does not transfer to changed RTL or another bitstream.
- Verilator and Icarus simulation do not validate the FPGA, DDR or RK silicon.
- NVDLA agreement does not imply RK3588 agreement.
- A passing command acknowledgement does not imply a numerically correct BO.
- Performance, timing and resource claims are outside this contract.

## Promotion rule

A policy moves from **candidate** to **captured** only with a new device
capture that covers the specific value class, shape and mode, plus a
source-bound regression. Until then, unsupported inputs must fail explicitly.
The hardware differential plan is recorded in
[`REMAINING_WORK.md`](REMAINING_WORK.md).
