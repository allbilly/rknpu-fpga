"""Uniform cocotb check of the exact FP16 product leaf against model.cmac."""
from __future__ import annotations

import cocotb

from harness import (
    MismatchLog,
    corpus_family,
    deterministic_random,
    record_family,
    reset_dut,
    start_clock,
    wait_ready,
)
from model import cmac

SPECIALS = [
    0x0000, 0x8000, 0x0001, 0x8001, 0x03FF, 0x0400, 0x3C00, 0xBC00,
    0x4000, 0xC000, 0x7BFF, 0xFBFF, 0x7C00, 0xFC00, 0x7E00, 0xFE01,
]


async def _drive(dut, a: int, b: int) -> int:
    dut.in_a.value = a
    dut.in_b.value = b
    dut.in_tag.value = 0
    dut.in_valid.value = 1
    await wait_ready(dut, dut.in_ready)
    await cocotb.triggers.RisingEdge(dut.clk)
    dut.in_valid.value = 0
    await wait_ready(dut, dut.out_valid, limit=16)
    result = int(dut.out_product.value)
    await cocotb.triggers.RisingEdge(dut.clk)
    return result


@cocotb.test()
async def test_fp16_product_matches_the_oracle(dut):
    """Finite products are exact FP32 encodings, per the registered oracle."""
    await start_clock(dut)
    await reset_dut(dut)
    dut.out_ready.value = 1

    corpus = corpus_family("cmac-product")
    if corpus is not None:
        vectors = [(v["a"], v["b"]) for v in corpus["vectors"]]
        expected = list(corpus["expected"])
    else:
        rng = deterministic_random(0xC0FFEE)
        vectors = [(a, b) for a in SPECIALS for b in SPECIALS]
        vectors += [(rng.getrandbits(16), rng.getrandbits(16)) for _ in range(500)]
        expected = [cmac.fp16_product_bits(a, b) for a, b in vectors]

    log = MismatchLog("fp16 product")
    actual_all = []
    for (a, b), want in zip(vectors, expected):
        actual = await _drive(dut, a, b)
        actual_all.append(actual)
        log.check(f"0x{want:08x}", f"0x{actual:08x}",
                  f"a=0x{a:04x} b=0x{b:04x}")
    if corpus is not None:
        record_family("cmac-product", actual_all)
    log.raise_if_bad(len(vectors))
