"""One entry point for the independent numerical models.

The implementations stay in their authoritative modules: this facade does not
reimplement or tune arithmetic. It gives tests, runners and documentation a
single registry with a declared RTL mirror, so a model cannot quietly diverge
from the leaf it is supposed to explain.

Scope: the EW path (FP16 and integer ALU, both command emulators and the
byte-masked comparison policy), the integer and captured FP16 PPU reductions,
the CMAC product/CACC references and the captured conv fixture oracles. Control
paths without a numerical oracle remain test-only and are indexed by
`verification/qualification/manifest.json`.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from model import cmac, conv, half, int_alu, int_profile, int_sim, pool, profile, sim
from tools.cmac import cacc_reference


@dataclass(frozen=True)
class Oracle:
    name: str
    function: Callable
    kind: str
    rtl: tuple[str, ...]
    note: str


def emulate_ew(raw_regcmd: bytes, regions: dict[int, bytes]) -> dict:
    """Execute an EW register stream against mapped device memory.

    Returns the complete post-execution regions, transaction count and the
    latched fault (if any). A fault is sticky in the emulator, matching the RTL
    lifecycle: a later valid stream is refused until a new emulator is made.
    """
    memory = sim.Memory()
    for base, data in regions.items():
        memory.map(base, bytearray(data))
    emulator = sim.RKEmulator(memory)
    error = None
    try:
        emulator.submit(raw_regcmd)
    except profile.ProfileError as exc:
        error = {'code': exc.code, 'message': str(exc)}
    return {
        'completed': emulator.completed,
        'transactions': emulator.memory_transactions,
        'error': error,
        'regions': {base: bytes(data) for base, data in memory.regions.items()},
    }


def emulate_int(raw_regcmd: bytes, regions: dict[int, bytes]) -> dict:
    """Integer counterpart of :func:`emulate_ew`."""
    memory = int_sim.IntMemory()
    for base, data in regions.items():
        memory.map(base, bytearray(data))
    emulator = int_sim.IntEmulator(memory)
    error = None
    try:
        emulator.submit(raw_regcmd)
    except int_profile.ProfileError as exc:
        error = {'code': exc.code, 'message': str(exc)}
    return {
        'completed': emulator.completed,
        'transactions': emulator.memory_transactions,
        'error': error,
        'regions': {base: bytes(data) for base, data in memory.regions.items()},
    }


_REGISTRY = (
    Oracle('fp16.alu', half.alu, 'arithmetic', ('rtl/rk_fp16_alu.sv',),
           'ADD/SUB/MUL/MAX are binary64 then binary16 pack; FDIV is the captured integer rule.'),
    Oracle('fp16.fdiv', half.fdiv_bits, 'arithmetic', ('rtl/rk_fp16_alu.sv',),
           'Captured RK_FDIV_3G_RNE candidate, not IEEE RNE.'),
    Oracle('fp16.from_bits', half.from_bits, 'conversion', ('rtl/rk_fp16_alu.sv',),
           'IEEE binary16 decode.'),
    Oracle('fp16.to_bits', half.to_bits, 'conversion', ('rtl/rk_fp16_alu.sv',),
           'Canonical NaN is 0x7c01; overflow gives signed infinity.'),
    Oracle('int.alu', int_alu.alu, 'arithmetic', ('rtl/rk_int_alu.sv',),
           'Integer dtype/op/saturation semantics.'),
    Oracle('int.decode_item', int_alu.decode_item, 'conversion', ('rtl/rk_int_alu.sv',),
           'Decode one little-endian item.'),
    Oracle('int.encode_item', int_alu.encode_item, 'conversion', ('rtl/rk_int_alu.sv',),
           'Encode one little-endian item.'),
    Oracle('ew.emulate', emulate_ew, 'execution', ('rtl/rk_ew_core.sv', 'rtl/rk_ew_dma.sv'),
           'Register-stream emulator over device memory; faults are sticky.'),
    Oracle('int.emulate', emulate_int, 'execution',
           ('rtl/rk_ew_int_engine.sv', 'rtl/rk_ew_int_dma.sv'),
           'Integer register-stream emulator over device memory.'),
    Oracle('ew.masked_compare', int_sim.masked_compare, 'comparison', (),
           'Byte-masked comparison policy used by device capture oracles.'),
    Oracle('ppu.reduce_2x2_stride2', pool.reduce_2x2_stride2, 'arithmetic',
           ('rtl/ppu/rk_ppu_pool_int_k2s2.sv', 'rtl/ppu/rk_ppu_pool_i8_k2s2_dma.sv'),
           'Captured integer 2x2 stride-2 max/min; not a general pooling policy.'),
    Oracle('ppu.average_q16', pool.average_q16, 'arithmetic',
           ('rtl/ppu/rk_ppu_pool_avg_q16_i8_c16_k2s2.sv',
            'rtl/ppu/rk_ppu_pool_avg_q16_i16_c8_k2s2.sv'),
           'Captured truncating (sum * reciprocal) >> 17 average; reciprocal comes from the case dump.'),
    Oracle('ppu.fp16_min_capture', pool.fp16_min_2x2s1_c8_h4w4, 'arithmetic',
           ('rtl/ppu/rk_ppu_pool_min2x2s1_fp16_capture.sv',),
           'Captured C8 2x2 stride-1 FP16 minimum; refuses non-finite and negative zero.'),
    Oracle('ppu.fp16_max_index_capture', pool.fp16_max_index_2x2s2_c8_h2w2,
           'arithmetic',
           ('rtl/ppu/rk_ppu_pool_max2x2s2_index_c8_h2w2.sv',),
           'Captured C8 indexed maximum and argmax; requires a unique maximum per channel.'),
    Oracle('ppu.fp16_max_c3_tail_capture', pool.fp16_max_2x2s2_c3_tail_h2w2,
           'arithmetic',
           ('rtl/ppu/rk_ppu_pool_max2x2s2_c3_tail_h2w2.sv',),
           'Captured C3 maximum plus pinned -99 physical tail; refuses zero inputs.'),
    Oracle('cmac.fp16_product', cmac.fp16_product_bits, 'arithmetic',
           ('rtl/rk_fp16_product.sv', 'rtl/rk_cmac_product_front.sv'),
           'Exact finite FP16-to-FP32 product; canonical NaN for special values is candidate behavior.'),
    Oracle('cmac.cacc.add', cacc_reference.add, 'arithmetic',
           ('rtl/cmac/rk_cacc_fp16_array.sv',
            'rtl/cmac/shared_cacc/rk_cacc_fp16_array.sv',
            'rtl/cmac/rk_nvdla_cacc.sv'),
           'Dyadic FP44/FP48 donor reference accumulation; ties away from zero, not RK silicon.'),
    Oracle('cmac.cacc.final', cacc_reference.final, 'conversion',
           ('rtl/cmac/rk_cmac_output_fp32.sv',
            'rtl/cmac/rk_nvdla_fp32_to_fp16.sv'),
           'Dyadic accumulator finalization to FP32; donor semantics, not RK silicon.'),
    Oracle('conv.simple_oracle', conv.simple_oracle, 'arithmetic',
           ('rtl/cmac/rk_conv_simple_core.sv',
            'rtl/cmac/rk_conv_array_core.sv'),
           'Recomputes captured conv-simple outputs from packed operands; fixed profiles only.'),
    Oracle('conv.vendor_gemm_surface', conv.gemm_surface, 'arithmetic',
           ('rtl/cmac/rk_conv_array_core.sv', 'rtl/cmac/rk_cmac_fp16_array.sv'),
           'Recomputes vendor GEMM surfaces from packed operands; donor fixtures only.'),
    Oracle('conv.vendor_oracle', conv.vendor_oracle, 'comparison',
           ('rtl/cmac/rk_conv_3x3_valid_c4_core.sv',),
           'GEMM recomputation plus explicitly weaker conv host-oracle repack provenance.'),
)
REGISTRY: dict[str, Oracle] = {entry.name: entry for entry in _REGISTRY}


def resolve(name: str) -> Oracle:
    try:
        return REGISTRY[name]
    except KeyError:
        raise KeyError(f'unknown oracle {name!r}; available: {", ".join(sorted(REGISTRY))}') from None


def evaluate(name: str, *args, **kwargs):
    return resolve(name).function(*args, **kwargs)


def describe() -> list[dict]:
    return [{'name': entry.name, 'kind': entry.kind, 'rtl': list(entry.rtl),
             'note': entry.note} for entry in _REGISTRY]


__all__ = ['REGISTRY', 'Oracle', 'describe', 'emulate_ew', 'emulate_int',
           'evaluate', 'resolve']
