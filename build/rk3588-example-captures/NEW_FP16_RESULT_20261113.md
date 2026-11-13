# NEW FP16 captures: one case genuinely added, and two real engine limits found

Date: 2026-11-13. Executed on the RK3588 under the exclusive lock.

## What was authored (3) and captured (3)

Generated from the donor's own packing and register code via the tracked
`generate.py`, with `/home/fedora` mirrored to `/home/a` and output redirected —
**nothing tracked was modified to produce these.**

| shape | donor verdict | board result |
|---|---|---|
| `c32_h14_w14_oc128` | OK, 52 QWORDs | `OK submit_ret=0` |
| `c16_h18_w18_oc16` | OK, 52 QWORDs | `OK submit_ret=0` |
| `c32_h14_w14_oc64` | OK, 52 QWORDs | `OK submit_ret=0` |
| `c4_h9_w9_oc4` | **REFUSED**: "expected raw channel padding: c1=2 c2=8 out_c=4" | — |
| `c3_h5_w5_oc16` | **REFUSED**: "expected raw spatial padding in selected FP16 shape" | — |
| `c32_h7_w7_oc128` | **REFUSED**: same spatial-padding assertion | — |

The donor refusing half of `LIST_SHAPES` is the generator working correctly: it
will not emit a shape the source cannot express.

## The decisive comparison: host oracle vs silicon

| case | agreement |
|---|---|
| `c16_h18_w18_oc16` | **4096/4096 halfwords bit-exact, worst 0** |
| `c32_h14_w14_oc64` | 2303/9216, worst 123.3 |
| `c32_h14_w14_oc128` | 2303/18432, worst 106.9 |

Plane-wise, the two failures are a **stride**, not arithmetic:

```
expected plane 0 == device plane 0   (2303/2304)
expected plane 1 == device plane 2   (2303/2304)
device planes 1, 3 are entirely ZERO
```

i.e. the device writes one 16-channel plane per block and leaves a hole; the
host oracle packs contiguously. The 1-halfword-per-plane residual is rounding
visible directly (`1.9756` vs `1.9766`). So `worst |delta| 123.3` is dominated by
the oracle expecting values where the device legitimately wrote zeros.

## What happened on the way to a sweep

Adding `c16_h18_w18_oc16` to the corpus exposed **two defects in my own tooling**,
both now fixed:

1. **The stager ignored a capture bundle's own address map.** `conv_bank_map()`
   read only `tests/conv/fixtures/<case>/manifest.json`; an AUTHORED case has no
   fixture, so it fell back to defaults (`weight 0x2000`) while the capture placed
   it at `0x4000`, and the input BO (10368 B) collided. It now also reads the
   bundle manifest.
2. **The sweep looked for the device BO only under `tests/conv/fixtures/`.** It
   now also checks the capture bundle. Without that, a newly authored case could
   never be compared.

## The new case does NOT pass, and the reason is a hard engine limit

```
INFO: conv page error=1 code=02
CORE err=1 code=02 decerr=1
RESULT_CODE = 07
```

18x18 = **324 input pixels** against `MAX_INPUT_PIXELS = 320`
(`rk_conv_runtime_decode.sv:89,555`). The engine refuses the shape. So this
donor-declared `try-NONE` shape is **outside the runtime engine's capture-bounded
envelope**, and capturing it on the device cannot change that on the FPGA side.

That is exactly the kind of fact the goal needed: the corpus can be extended on
the board, but the FPGA's engine is the limit, and 324 > 320 is the boundary.

## Consequence for coverage

* `conv_simple_fp16_3x3_c16_h18_w18_oc16` is **captured, device-oracle-backed and
  byte-exact** — a genuine new corpus case (conv-simple 12 → 13 cases), but it is
  **engine-refused**, so it adds coverage of the *capture set*, not of passing
  cases.
* The two large shapes are captured but their oracles need the device's plane
  stride re-derived before they can be used at all.
* `MAX_INPUT_PIXELS = 320` is now a measured boundary with a named case on
  either side. Raising it is a decision about capture-bounded envelope, not a bug.
