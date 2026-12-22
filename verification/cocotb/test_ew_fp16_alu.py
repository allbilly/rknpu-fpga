"""Uniform cocotb check of the FP16 EW arithmetic leaf against model.half.alu."""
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
from model import half

OPS = {0: "ADD", 1: "SUB", 2: "MUL", 3: "MAX", 4: "FDIV"}
OPCODES = {name: code for code, name in OPS.items()}

SPECIALS = [
    0x0000, 0x8000, 0x0001, 0x8001, 0x03FF, 0x0400, 0x3C00, 0xBC00,
    0x4000, 0xC000, 0x7BFF, 0xFBFF, 0x7C00, 0xFC00, 0x7E00, 0xFE01,
]


async def _drive(dut, op: int, a: int, b: int) -> int:
    dut.in_op.value = op
    dut.in_a.value = a
    dut.in_b.value = b
    dut.in_valid.value = 1
    await wait_ready(dut, dut.in_ready)
    await cocotb.triggers.RisingEdge(dut.clk)
    dut.in_valid.value = 0
    await wait_ready(dut, dut.out_valid, limit=64)
    result = int(dut.out_data.value)
    await cocotb.triggers.RisingEdge(dut.clk)
    return result


@cocotb.test()
async def test_fp16_alu_matches_the_oracle(dut):
    """Every documented opcode agrees with the Python oracle on edge cases."""
    await start_clock(dut)
    await reset_dut(dut)
    dut.out_ready.value = 1

    corpus = corpus_family("fp16-alu")
    if corpus is not None:
        vectors = [(OPCODES[v["op"]], v["a"], v["b"]) for v in corpus["vectors"]]
        expected = list(corpus["expected"])
    else:
        rng = deterministic_random(0x5EED)
        pairs = [(a, b) for a in SPECIALS for b in SPECIALS]
        pairs += [(rng.getrandbits(16), rng.getrandbits(16)) for _ in range(200)]
        vectors = [(op, a, b) for op in OPS for a, b in pairs]
        expected = [half.alu(a, b, OPS[op]) for op, a, b in vectors]

    log = MismatchLog("fp16 alu")
    actual_all = []
    for (op, a, b), want in zip(vectors, expected):
        actual = await _drive(dut, op, a, b)
        actual_all.append(actual)
        log.check(f"0x{want:04x}", f"0x{actual:04x}",
                  f"op={OPS[op]} a=0x{a:04x} b=0x{b:04x}")
    if corpus is not None:
        record_family("fp16-alu", actual_all)
    log.raise_if_bad(len(vectors))
