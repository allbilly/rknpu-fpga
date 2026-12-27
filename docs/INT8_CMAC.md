# INT8 CMAC first increment: C32 x K8 arithmetic array

Status: **standalone arithmetic leaf implemented and natively tested; not
integrated into the raw-command core, AXI/DMA endpoint or board top.**  The
existing C32/K16 FP16 path is unchanged.

This increment covers only exact signed-INT8 dot products. It does not claim
RK3588 INT8 numerical equivalence, CACC/DPU conversion, operand packing,
command decode, full C32 x K32 geometry, FPGA execution or board results.

## Geometry and host-visible contract

The RK3588 TRM gives the hardware boundary:

- 1024 x 3 INT8 MAC operations per cycle (one core: 1024 INT8 MACs/cycle).
- In INT8, 32 kernels form one group; the `kernel_group` field is programmed
  as `kernel_count / 32 - 1`.
- The single-core array mode is the `32x32` INT8 mode.

Together these support the production INT8 geometry **C32 x K32 = 1024
products per accepted frame**, with 32 kernels per group.

This increment implements **C32 x K8 = 256 products per frame**.  It is a
four-frame reduced profile of one real 32-kernel group, not a new device mode:

- No host register exposes K8/256-MAC mode.
- `kernel_group` remains the real INT8 32-kernel grouping.
- Four internal K8 frames cover one real 32-kernel group; accumulation across
  those frames belongs to the future CACC, not to this array.
- The K8 number is an implementation/test parameter only.

The module interface is an internal valid/ready frame interface with a tag.
Inputs are a C32 data vector, K8 weight vectors, per-lane suppression masks,
and a tag.  Outputs are K8 signed 32-bit dot products plus the tag.  There is
no tensor-operation API here and no bypass around the final raw command words.

## Arithmetic contract

- Operands are two's-complement signed 8-bit integers.
- Each product is exact: signed 8 x 8 -> signed 16 bits.  The extreme pair
  `-128 * -128 = 16384` is representable.
- Products are sign-extended and summed exactly in a signed 32-bit integer.
  With C32 the representable dot-product range is
  `[-520192, +524288]`; no intermediate overflow is possible.
- There is no rounding, saturation, zero-point removal, bias addition or
  output conversion in this unit.  Those remain outside the arithmetic leaf.
- Masks are lane-suppression controls (a masked lane contributes zero).  They
  are not RK zero-point handling.

NVIDIA's NVDLA INT8 MAC performs signed 8x8 Booth multiplication
(`NV_NVDLA_CMAC_CORE_MAC_mul.v`, `cfg_is_int8` and the `is_8bit` Booth
cases).  The new cell implements the same numerical contract directly with an
explicit binary adder tree.  It deliberately does not reuse the donor's FP16
exponent alignment rows, its two-products-per-donor output packing, or its
pipeline; those are not part of the INT8 arithmetic contract.  The exhaustive
cell test checks all 65,536 signed operand pairs, not a subset.

Sources: `rtl/cmac/rk_cmac_int8_cell.sv` and
`rtl/cmac/rk_cmac_int8_array.sv`.  The array is parameterized by C and K; the
tested production-profile elaboration is C32/K8.  A C32/K1 elaboration is
also tested to exercise the K parameter.

## Test evidence

The source-bound runner is `tools/cmac/test_int8_array.py`.  It generates
fresh vectors, verifies their reports and source hashes, compiles the RTL with
Icarus and Verilator, and checks every output.

- Exhaustive cell test: all 65,536 signed 8x8 products plus two mask cases.
- Directed C32/K8: 463 frames, 3,704 checked dot products, with input masks,
  output hold/backpressure and reset-drop checks.
- Directed C32/K1: 456 frames, 456 checked dot products.
- Captured RK3588 INT8 operands: 2,752 frames / 22,016 array outputs,
  covering 2,816 captured output positions (512 from the 5x5 case, 2,304
  depthwise).  5,888 array outputs are assigned to captured arithmetic; the
  remaining 16,128 are deliberate zero-padding kernels/lanes for the reduced
  profile.

Captured cases are the two INT8 `conv-simple` cases captured from the Orange
Pi RK3588 Rocket device:

| Case | Shape | Output positions | Device bytes differing from host oracle |
|---|---|---:|---:|
| `simple_conv_int8_5x5_c8_h8_w8_oc32` | C8/H8/W8 -> OC32, 5x5 | 512 | 7, all +1 LSB |
| `simple_conv_int8_depthwise_3x3_c64_h8_w8_oc64_g64` | C64 -> OC64, 3x3 depthwise | 2,304 | 13, all +1 LSB |

The host oracle is the source's NumPy formula.  The captured input/weight
bytes use zero point `0x80`; the test reconstructs the logical operands after
that zero-point removal and verifies the host oracle exactly before generating
RTL vectors.  This is the arithmetic boundary: the array sees corrected signed
8-bit operands.  CNA packing and zero-point conversion are not modeled.

The 5x5 convolution has 200 products per output (25 taps x 8 channels), so it
is split into seven C32 frames per output group; the generator checks that the
seven exact partial sums reconstruct the full accumulator.  The depthwise case
has nine products per output and fits in one C32 frame.

### Captured +1 LSB behavior

The device differs from the host oracle only by +1 on a small set of outputs.
This is not a MAC mismatch:

- Every 5x5 and depthwise divergence is `device = expected + 1`.
- The reconstructed pre-conversion accumulators at those positions are close
  to the half-LSB boundary: the 13 depthwise divergences all have
  `accumulator mod 255 == 127`; the 5x5 divergences have remainder 126 or 127.
- `(accumulator + 128) // 255` exactly matches all 13 depthwise device bytes
  and four of the seven 5x5 divergent bytes; the remaining three 5x5 outputs
  differ by one at remainder 126.  The DPU/CORE output converter's exact
  fixed-point scale/rounding policy therefore remains a candidate behavior,
  not established here.
- No RTL expected value was changed to chase this delta.  The array's job is
  the exact integer dot product; conversion policy belongs to the future
  DPU/CACC seam.

### Evidence locations

- Combined Icarus 13.0 + Verilator 5.048 report:
  `build/rknpu-int8-cmac/run-1793948950905863701/report.json`, status
  `PASS_INT8_ARRAY_NATIVE_ARITHMETIC`.  The report contains the exact tool
  versions, source manifest, command logs, vector reports and capture
  provenance.
- Both simulators pass the exhaustive cell test, the directed C32/K8 and
  C32/K1 runs, and the complete captured corpus.  The captured run checks
  2,752 frames / 22,016 array outputs in each simulator.
- The capture source bytes remain in the main workspace read-only build tree;
  they are copied and hash-checked into the run directory.  No board or FPGA
  execution was performed.

## Out-of-context synthesis

One synthesis-only run at 50 MHz (`20.000 ns`) uses part `xc7k480tffg1156-2`
and the wrapper `tests/cmac/int8_array_area_top.sv`, which registers all
inputs.  It runs `synth_design` only: no place/route, DRC, bitstream, board
programming or FPGA execution.

Result (Vivado v2026.1, synthesis only):

| Metric | Value |
|---|---:|
| Slice LUTs | 5,267 |
| Slice registers | 618 |
| DSP48E1 | 256 |
| Block RAM tiles | 0 |
| WNS at 20 ns | +12.496 ns |
| WHS | +0.054 ns |
| Estimated minimum period | 7.504 ns |
| Estimated Fmax | 133.26 MHz |

Report: `build/rknpu-int8-cmac/synth-1793948616108843833/report.json`, status
`PASS_OOC_SYNTHESIS_TIMING_MET`.  The standard `(* use_dsp = "yes" *)`
attribute is applied to each product so the 256 signed multipliers map to 256
DSP48E1 sites.

These are synthesis resource/timing estimates, not routed or packed
utilization, not a device-fit claim and not board timing.  The OOC wrapper's
unconstrained top-level I/O is reported as bonded IOBs, but no pin plan or
electrical constraint is implied.  No place/route, DRC, bitstream, board
programming or FPGA execution was performed.

## What remains for integration

1. **CACC accumulation.**  The array computes one C32/K8 frame dot product.
   A production C32/K32 group needs four K8 frames, and larger GEMM reduction
   dimensions need a signed integer accumulator with an explicit width,
   saturation/overflow policy, clearing and backpressure contract.  Reusing
   the FP16 FP48 CACC is not numerically appropriate.
2. **CORE/DPU output conversion.**  The captured +1 LSB behavior belongs here:
   scale, offset, shift, rounding, saturation and output zero point.  It must
   be characterized against the captured cases before any numerical
   equivalence claim.  Do not modify the exact MAC to reproduce a conversion
   delta.
3. **Operand packing and zero point.**  RK INT8 input uses the
   `[group][x][y][16]` surface layout with `0x80` zero point; weights use the
   backend/device layout (the official RKNN matmul header documents
   `(N/32, K/32, 32, 32)` for INT8).  The C8 captured weight prefix is a
   source-specific packing, not a general C32/K32 layout.  Packing must happen
   in hardware or be part of the frozen command contract, never as a runtime
   CPU fixup in the FPGA path.
4. **Command decode.**  Real INT8 is C32/K32 and 32 kernels per group.  The
   command profile must keep `kernel_group` honest, reject unsupported
   precision/geometry fields explicitly, and schedule four K8 frames per
   group internally without adding a K8 host field.  Existing FP16 command
   expectations must not be relabeled as INT8 support.
5. **Integration tests.**  Full C32/K32 arithmetic, four-frame accumulation,
   CACC/DPU conversion, packing, command decode, memory handshakes, fault and
   reset paths, four-state simulation, mapped-netlist replay, and eventually
   hardware differential tests.  This increment supplies only the arithmetic
   cell/array and its native corpus.

## Reproduce

```sh
make -f fpga/cmac/Makefile int8-array-test          # Icarus + Verilator
make -f fpga/cmac/Makefile int8-array-test-iverilog
make -f fpga/cmac/Makefile int8-array-test-verilator
make -f fpga/cmac/Makefile int8-array-synth         # one OOC synthesis run
```

Reports are under `build/rknpu-int8-cmac/`.  The test runner reads the captured
bytes from
`build/rk3588-example-captures` in the current checkout read-only; it never
opens a device or programs the FPGA.  Regenerable simulator/build byproducts
must be pruned after the reports are archived.
