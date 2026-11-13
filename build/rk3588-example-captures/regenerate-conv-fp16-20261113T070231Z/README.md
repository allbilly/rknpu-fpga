# FP16 convolution capture bundles (device-free preparation)

This family prepares small FP16 convolution capture bundles for the
mainline Rocket NPU on the RK3588. It was generated without any board,
`/dev/accel`, `/dev/dri`, `ssh`, `scp` or FPGA access. A later single
worker owns the board and runs the queue under the shared lease.

- READY cases: **7**
- BLOCKED cases: **3**
- Bundle directory: `/home/a/rknpu-fpga/build/rk3588-example-captures/regenerate-conv-fp16-20261113T070231Z`
- Schema: `../CAPTURE_FORMAT.md`
- Generated with `/usr/bin/python3` 3.12.3 and NumPy 1.26.4; the validator is stdlib-only.

## Source inspection

| Source | Submission path | FP16 conv status | Used here |
|---|---|---|---|
| `examples/kernel_6_18/conv_new_clean.py` | Rocket via `rocket_runtime` (`drm_rocket_*`) | Cleanest current FP16 direct/grouped/depthwise/split-OC builder; valid-only geometry; pad register commented out | Yes, all READY cases |
| `examples/kernel_6_18/simple_conv_fp16.py` | Rocket via its own `DRM_IOCTL_ROCKET_*` | FP16 conv; stride fixed at 1; no pad register; older duplicate builder | No |
| `examples/kernel_6_18/conv_mesa_fp16.py` | Rocket via its own `DRM_IOCTL_ROCKET_*` | Mesa port; pad registers emitted, but register path uses uint8 zero-point/quantized semantics | No; cited for the pad blocker |
| `examples/kernel_6_18/conv_new.py` | Rocket via `rocket_runtime` | Older `conv_new` variant; superseded by `conv_new_clean.py` | No |
| `examples/kernel_6_18/conv_new_trscrs.py` | Rocket via `rocket_runtime` | Same builder with CRS translation helper; no pad register | No |
| `examples/kernel_6_18/conv_0522.py` | Rocket via `rocket_runtime` | Explicit Y/K tile planner and split enum, but tile offsets/accumulation are placeholders in the executor | No; cited for the split-K blocker |
| `examples/kernel_6_18/conv_draft.py` | Rocket via `rocket_runtime` | Draft; `PAD_MODE_SAME` flag does not emit `CNA_PAD_CON0` | No |
| `examples/conv_tiles.py` | Vendor rknpu (`/dev/dri/card1`, `DRM_IOCTL_RKNPU_*`) | Tiled family corpus with PC/subcore task policy | No; BLOCKED (vendor ABI) |

## Cases

| Case | Status | Shape | Path |
|---|---|---|---|
| `conv_1x1_valid_c8_h5_w5_oc8` | READY | C8 5x5 -> OC8 5x5, k1x1, s1, g1 | conv_new_clean.run_conv2d direct pointwise path (lines 941-1007; _unpack_flat_1x1_output at 403-406) |
| `conv_3x3_valid_c4_h9_w9_oc4` | READY | C4 9x9 -> OC4 7x7, k3x3, s1, g1 | conv_new_clean.run_conv2d direct spatial path (lines 941-1007; _unpack_nc1hwc2_output at 408-418) |
| `conv_3x3_stride2_c4_h11_w11_oc4` | READY | C4 11x11 -> OC4 5x5, k3x3, s2, g1 | conv_new_clean.run_conv2d direct spatial path with stride=2 (CNA_CONV_CON3 at builder line 505-507) |
| `conv_3x3_pad1_zero_frame_c4_h9_w9_oc4` | READY | C4 9x9 -> OC4 9x9, k3x3, s1, g1 | conv_new_clean.run_conv2d direct spatial path on an explicit 1-pixel zero frame (packed input is 11x11, valid 3x3 -> 9x9) |
| `conv_depthwise_3x3_c3_h11_w28_oc3` | READY | C3 11x28 -> OC3 9x26, k3x3, s1, g3 | conv_new_clean.run_conv2d direct depthwise path; depthwise_spatial_major weights (lines 366-369) and CNA_CONV_CON1 depthwise mode |
| `conv_grouped_3x3_c4_h5_w5_oc8_g2` | READY | C4 5x5 -> OC8 3x3, k3x3, s1, g2 | conv_new_clean.run_conv2d grouped_serial path (lines 826-850): two per-group tasks with 2-channel input and 4-channel output |
| `conv_splitoc_3x3_c16_h9_w9_oc16` | READY | C16 9x9 -> OC16 7x7, k3x3, s1, g1 | conv_new_clean.run_conv2d spatial_oc_serial path (lines 852-877): two 8-output-channel tasks sharing one input BO; full_data_bank=True at lines 868-873 |
| `conv_tiles_vendor_abi_blocked` | BLOCKED | vendor tiled direct-spatial / grouped / OC-serial corpus | blocked |
| `conv_3x3_pad_register_fp16_blocked` | BLOCKED | C4 9x9 -> OC4, k3x3, s1, g1, pad1 | blocked |
| `conv_split_k_reduction_blocked` | BLOCKED | C16 9x9 -> OC16, k3x3, s1, g1, split-K | blocked |

## Derivation

1. The donor module is loaded with a host-only `rocket_runtime` stub. The stub
   returns host byte buffers and fixed fake DMA addresses; it performs no ioctl
   and opens no device. The donor's own `_conv_params`,
   `_pack_cdma_dc_feature_input_fp16`, `pack_weights` and
   `make_conv2d_regs_from_params` produce the shape choices, packed bytes and
   register body. No register values are hand-written.
2. Each task body is passed through the donor's
   `write_regs_to_npu_task([body])`; its single-task terminal tail
   (`PC_BASE_ADDRESS=0`, `PC_REGISTER_AMOUNTS=0`, `VERSION=0`,
   `OPERATION_ENABLE=0xd`) is copied from the donor, not re-derived.
3. The three DMA address registers in each body
   (`CNA_FEATURE_DATA_ADDR=0x1070`, `CNA_DCOMP_ADDR0=0x1110`,
   `DPU DST_BASE_ADDR=0x4020`) are written as zero placeholders and declared
   as `value32` patches. `regcmd.bin` is the concatenated little-endian QWORD
   stream; each task range is aligned to an even number of QWORDs exactly as
   the donor offsets do.
4. Input and weight bytes are exactly the donor packer output, padded with
   zero bytes to a 16-byte BO size. Output BO sizes are
   `ceil(align_out_c/8) * out_width_stride * 8 * 2` bytes, matching the donor
   readback count. Outputs are not written by preparation.
5. `expected*.bin` is a host-side NumPy oracle, not a device capture. The
   primary oracle is the donor's `compute_expected_nchw` (float64 accumulation
   of FP16 operands, rounded once to FP16); an independent explicit loop
   oracle is cross-checked at generation time. Per-task oracle slices are
   concatenated and compared against the full oracle for the multi-task cases.
   The donor's own acceptance tolerance is `atol=0.2`.
6. A local layout round-trip packs the oracle into the donor NC1HWC2/flat-1x1
   raw order, runs the donor unpack function, and requires exact FP16 equality.

## Bundle ABI choices and caveats

- **Multi-task cases are not PC-linked.** The donor's multi-tile/group paths
  call `npu_submit` once per tile and reuse scratch BOs. The bundle uses one job
  with several task descriptors, each with a terminal PC tail. The patch schema
  has no `regcmd` pseudo-buffer, so a real `PC_BASE_ADDRESS` link cannot be
  expressed. `/usr/include/drm/rocket_accel.h` lines 111-116 state that all
  tasks in the same job execute sequentially on the same core, so independent
  terminal tasks are the schema-native encoding. The donor's `npu_reset` calls
  `rocket_runtime.reset_npu`, which is a no-op in the mainline runtime
  (`experimental/kernel_6_18/rocket_runtime.py` lines 159-160), so the donor's
  per-tile submits do not reset the NPU between tiles either. If the later
  worker needs explicit PC links, these two cases need a worker/schema extension.
- **No buffer+offset patches.** The schema patches a whole buffer base address.
  Grouped and split-OC cases therefore declare one output BO per task instead of
  reusing one output BO at different offsets. The input BO is shared when the
  bytes are identical. Output BOs should be freshly allocated/zeroed: the donor
  clears its reused scratch output before each multi-tile submit, while each
  bundle output BO is used by exactly one task. Only the first
  `out_c * out_h * out_w` elements are defined by the oracle; aligned channel
  lanes and stride-tail atoms are outside it.
- **Task descriptor fields are worker defaults.** The donor also sets
  `op_idx=1`, `enable_mask=0xd`, `int_mask=(1<<8)|(1<<9)` and
  `int_clear=0x1ffff` on each `struct_rknpu_task`. The bundle `tasks` array only
  carries `regcmd_offset_words` and `regcmd_words`, so the worker must apply its
  standard Rocket descriptor defaults. If the worker exposes these fields, set
  them to the donor values above. The donor's `npu_reset` call is a no-op on
  the mainline runtime, so no extra reset action is implied by this schema.
- **Padded case is a zero frame, not `CNA_PAD_CON0`.** The clean FP16 builder
  comments out the pad register and computes valid-only geometry. The READY
  padded case feeds an explicit zero border through the valid 3x3 path. A true
  pad-register FP16 case is BLOCKED in the manifest.
- **Stride 2 is source-implemented but table-uncovered.** `_conv_params` and the
  `CNA_CONV_CON3` builder accept stride 2; the donor shape table only exercises
  stride 1. The stride-2 case is a deliberate source-supported variant.
- **Oracle is not hardware evidence.** FP16 accumulation order, aligned-channel
  padding and the stride-tail atoms are not modeled byte-for-byte. Compare the
  worker's raw `out*.bin` after applying the donor unpack; do not compare raw BO
  bytes against a fabricated raw oracle.
- **No special-value guarantee.** The oracle uses ordinary random finite inputs
  in [-2, 2); NaN/inf/subnormal behavior is outside this family.

## Blocked cases

### `conv_tiles_vendor_abi_blocked`

Tiled direct-spatial/split-family convolution corpus; vendor rknpu DRM submission path.

Vendor-only ABI: conv_tiles.py opens /dev/dri/card1 and submits through DRM_IOCTL_RKNPU_MEM_CREATE/MEM_MAP/MEM_SYNC/ACTION/SUBMIT with struct rknpu_submit and RKNPU_JOB_PC. It has no rocket_runtime or drm_rocket_task path. Re-hosting its register builder would require a new BO/submission adapter and fresh verification; producing a READY bundle would imply an unverified Rocket ABI. No registers were invented.

### `conv_3x3_pad_register_fp16_blocked`

True CNA_PAD_CON0 FP16 3x3 same-padding case.

No Rocket-capable FP16 builder emits and validates CNA_PAD_CON0. conv_new_clean.py comments the pad register out (lines 547-550) and computes valid-only geometry. conv_mesa_fp16.py does emit CNA_PAD_CON0, but its register path is the Mesa uint8 zero-point semantics (for example BS_OW_OP uses 0x80 - weights_zero_point and OUT_CVT/EW scales are quantized), so using it would change the numerical contract. A true pad-register FP16 case is therefore blocked pending source evidence and tests. The READY padded case uses an explicit zero frame instead.

### `conv_split_k_reduction_blocked`

Split-K reduction convolution, where partial K tiles would be summed.

Split-K reduction requires accumulation of partial products across tiles. Neither inspected Rocket path provides an accumulator or a second reduction pass: conv_0522._execute_conv_tiles clears the output BO before every tile and _tile_to_desc leaves all tile offsets at zero; conv_new_clean has no K-split for spatial conv. Only split-OC is encoded as READY. Adding split-K would require a new accumulation contract, not just more tasks.

## Local validation

```
/usr/bin/python3 /home/a/rknpu-fpga/build/rk3588-example-captures/regenerate-conv-fp16-20261113T070231Z/tools/gen_bundles.py   # regenerate (NumPy required)
/usr/bin/python3 /home/a/rknpu-fpga/build/rk3588-example-captures/regenerate-conv-fp16-20261113T070231Z/tools/validate_bundles.py  # stdlib-only parser
/usr/bin/python3 /home/a/rknpu-fpga/build/rk3588-example-captures/regenerate-conv-fp16-20261113T070231Z/tools/compare_oracle.py --all  # after a capture
```

The validator checks JSON shape, buffer declarations and file sizes, regcmd
length, task ranges, terminal tails, every address-register placeholder and its
patch, patch index ranges, output layout sizes and manifest hashes. It does not
run a device and does not accept a CPU result as a capture.

## Board execution

The later worker runs one case at a time under the shared board lease, copies
each `buffers[].input` into a fresh BO, submits the declared task ranges, reads
back each `out`/`inout` BO and writes `buffers[].output`. Preparation does not
submit, program or flash anything.
