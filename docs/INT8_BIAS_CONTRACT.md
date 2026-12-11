# INT8 conv bias / requant contract — two READY captures

Status: **offline contract only.** The two READY INT8 conv-simple captures are
not executable on the current unified image. They fail closed at staging (no
bias bank) and at the conv decoder (70-QWORD family unsupported); the runtime
engine has no bias input or uint8 requant/output path. No RTL or runner support
is claimed here.

## Captures

| Case | Input | Weight | Bias | Output | Command |
|---|---:|---:|---:|---:|---:|
| `simple_conv_int8_5x5_c8_h8_w8_oc32` | 2048 B | 51200 B | **128 B** | 1024 B | 70 QWORD / 560 B, task declares 69 |
| `simple_conv_int8_depthwise_3x3_c64_h8_w8_oc64_g64` | 8192 B | 1152 B | **256 B** | 4608 B | 70 QWORD / 560 B, task declares 69 |

Both `job.json` files declare four buffers in this order: input, weight, **bias**,
out. Both patch sets are identical in structure:

| QWORD | Buffer | Target | Register | Meaning |
|---:|---|---:|---:|---|
| 20 | input | `0x0201` | `0x1070` | CNA input/feature base |
| 26 | weight | `0x0201` | `0x1110` | CNA weight base |
| 36 | out | `0x1001` | `0x4020` | DPU destination base |
| **61** | **bias** | **`0x2001`** | **`0x5020`** | **RDMA bias/scale base (`value32`)** |

The raw QWORD at index 61 is `0x2001_0000_0000_5020`; the `value32` patch
replaces bits `[47:16]` with the resolved bias address. `0x5020` is not named in
`tests/conv/runtime/conv_runtime_model.py`'s `FIELDS`, and the model rejects the
70-QWORD stream with `DecodeError code 3: unsupported command length 70
(expected 52 or 54)`.

## Captured INT8 requant / address fields

Both streams are 70 QWORDs; the task declares 69, so QWORD 69 is the zero
padding word. The captured fields common to both cases:

| QWORD | target:reg | field | value |
|---:|---|---|---:|
| 42 | `0x1001:0x4040` | DPU_BS_CFG | `0x00020150` |
| 53 | `0x1001:0x4080` | OUT_CVT_OFFSET | `0xffffff80` (signed -128 if INT8 offset) |
| 54 | `0x1001:0x4084` | OUT_CVT_SCALE | `0x00004041` |
| 55 | `0x1001:0x4088` | OUT_CVT_SHIFT | `0x16` (22) |
| 60 | `0x2001:0x501c` | RDMA_BRDMA_CFG | `0x2` (BRDMA/bias path enabled) |
| 61 | `0x2001:0x5020` | RDMA bias/scale base | `0` placeholder; `value32`-patched to `bias.bin` |

Per-case fields:

| case | BS_OW_CFG (0x4050) | SURFACE_ADD (0x40c0) | DST_SURF_STRIDE (0x4024) | RDMA_FEATURE_MODE_CFG (0x5044) | PC_OP_ENABLE (0x0081:0x0008) |
|---|---:|---:|---:|---:|---:|
| 5x5 c8 oc32 | `0x124` | `0x200` | `0x100` | `0x7810` | `0x1d` |
| depthwise c64 oc64 g64 | `0x36c` | `0x900` | `0x240` | `0x7816` | `0x1d` |

The two INT8 streams also differ from the 52/54 families in CNA/CORE fields
(e.g. `CNA_CONV_CON1` 0 vs 3, `CNA_WEIGHT_SIZE2` `0x05050020` vs `0x03030001`,
`CORE_MISC_CFG` 1 vs 3, `DPU_FEATURE_MODE_CFG` `0x1e4` vs `0x1fc`,
`CNA_CBUF_CON1` 2 vs 8). These are capture facts; the current conv page does not
interpret them as an INT8 bias/requant contract.

`tests/conv/test_int8_bias_contract.py` binds these values, the bias pointer,
the stager refusal and the decoder rejection (5/5 tests).

## Donor evidence (exact)

`/home/fedora/rk3588/examples/kernel_6_18/simple_conv.py` (and the archived
`build/reference/rk3588/...` copy) defines:

- `reg.RDMA_BS_BASE_ADDR = 0x5020` (line 169) — the QWORD-61 target/register.
- `pack_biases()` (lines 463-475): `packed = bias - correction`,
  `correction = Σ (weight - WEIGHT_ZERO_POINT) * (INPUT_ZERO_POINT - 0x80)`;
  with the source constants `INPUT/WEIGHT_ZERO_POINT=0`, this is
  `packed_bias = bias + 128·Σ logical_weight`.
- `expected_output()` (lines 705-727): `acc = bias + Σ input·weight`;
  `logical = clip(round(acc * (INPUT_SCALE·WEIGHT_SCALE/OUTPUT_SCALE)), 0, 255)`
  with all scales `1/255`; output raw `(logical-0x80)&0xff` in `[g][x][y][16]`.

The effective packed arithmetic is therefore
`acc = packed_bias + Σ (input_raw_signed)·(weight_raw+128)`, which equals
`bias + Σ logical_input·logical_weight`. The new oracle test reproduces both
device `expected.bin` streams **byte-exactly**: 0/512 and 0/2304 mismatches.
The host `apply_patches()` relocation also writes the resolved bias address into
QWORD 61 with target/register `0x2001:0x5020` unchanged.

`tests/conv/test_int8_bias_contract.py` now has **7/7 PASS** (capture/patch
binding, stager refusal, no-bias bank, decoder rejection, captured requant
fields, exact device oracle, QWORD-61 relocation).

## Host staging (gated)

`tools/merged/stage_ew_page_case.py --family conv-simple --case <case> --int8-bias`
now computes a collision-free 64 KiB placement for input/weight/out/bias, stages
the 128 B / 256 B bias BO, resolves QWORD 61 to `0x2001:0x5020`, and emits the
70-word command with `START_AMOUNT=70`. The placement for the two captures:
5x5 bias `0xf400`, command above it; depthwise bias `0x5200`, command `0x9000`.
The **default** stager still refuses `buffer 'bias' has no aperture bank mapping`;
the opt-in is required until the RTL can consume the bias.

`tests/conv/test_int8_bias_contract.py` now has **8/8 PASS**, including the gated
bank/QWORD-61 staging and no-overlap checks. This proves the host relocation,
not execution.

The RTL bias-read/requant/output path is still **not implemented**; the 70-QWORD
decoder still rejects the family and the two cases remain explicitly skipped
until the RTL lands.

## Current fail-closed behaviour (verified)

- `tools/merged/stage_ew_page_case.py --family conv-simple` refuses both cases:
  `buffer 'bias' has no aperture bank mapping; refusing to place it somewhere
  arbitrary`. `conv_bank_map()` has no `bias` entry; the default shared-window
  banks cover input/weight/out/command only.
- The conv runtime decoder supports only the 52/54-QWORD families; the 70-QWORD
  INT8 streams are rejected, not silently truncated.
- Therefore neither capture reaches the card. This is the correct fail-closed
  state, not a test gap.

## What must be established before support

1. **Bias placement.** The bias BO (128 B / 256 B) needs an explicit, aligned
   shared-window bank and the QWORD-61 `value32` patch must resolve to it. Adding
   only a bank without an engine bias-read path would produce silently-wrong
   output, so the bank and the engine contract land together.
2. **Bias arithmetic.** The conv engine must add the bias with the captured
   INT32/INT8 semantics (channel lane mapping, accumulation, saturation). The
   exact lane order must come from the donor/device evidence, not inference.
3. **Requant/output.** The 70-QWORD stream carries the INT8 CNA/DPU conversion
   fields (batch-scale/requant, output conversion). The current page emits FP16
   or FP32 surfaces; it has no uint8 requant/output path. The precise
   `OUT_CVT_*`/BS fields and rounding must be extracted and tested.
4. **Address/window.** The output base (`0x1001:0x4020`) and the bias base must
   fit the 64 KiB shared window (or an explicitly documented larger map). One
   captured command's output placement is outside the current window; it must be
   rejected or relocated by a declared contract, never guessed.
5. **Positive/negative tests.** A decoder extension must accept the 70-QWORD
   family only after fields 1–4 are source-backed; the two current staging
   refusals remain as negative controls until then.

## Acceptance for unblocking

- The two cases are removed from the skip list only when:
  - the stager has a documented bias bank and resolves QWORD 61;
  - the conv decoder accepts the 70-QWORD family with all fields checked;
  - the RTL produces the captured output under the declared tolerance;
  - complete-BO hardware comparisons pass on the unified image.
- Until then they remain explicitly `SKIPPED` with this contract as the reason.

Evidence: `tests/conv/test_int8_bias_contract.py` binds the capture shapes,
patch indices/targets, stager refusal and decoder rejection.
