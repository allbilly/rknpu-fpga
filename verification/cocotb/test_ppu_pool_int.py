"""Uniform cocotb check of the signed-integer 2x2/stride-2 reducer."""
from __future__ import annotations

import os

import cocotb

from harness import (
    MismatchLog,
    corpus_family,
    deterministic_random,
    int8_atom,
    record_family,
    reset_dut,
    start_clock,
    unpack_int8_atom,
    wait_ready,
)
from model import pool

LANES = 16
METHOD = int(os.environ.get("RK_PPU_METHOD", "0"))
OP = "max" if METHOD == 0 else "min"
FAMILY = f"ppu-int-{OP}"


async def _reduce(dut, pixels: list[list[int]]) -> list[int]:
    # The reducer closes one frame per reset: frame_done_q is sticky.
    await reset_dut(dut)
    for pixel in pixels:
        dut.in_atom.value = int8_atom(pixel)
        dut.in_valid.value = 1
        await wait_ready(dut, dut.in_ready)
        await cocotb.triggers.RisingEdge(dut.clk)
    dut.in_valid.value = 0
    await wait_ready(dut, dut.out_valid)
    result = unpack_int8_atom(int(dut.out_atom.value))
    assert int(dut.out_last.value) == 1, "the fourth atom must close the window"
    await cocotb.triggers.RisingEdge(dut.clk)
    return result


@cocotb.test()
async def test_ppu_int_reducer_matches_the_oracle(dut):
    """Captured 2x2 stride-2 reduction over four INT8 atoms."""
    await start_clock(dut)
    await reset_dut(dut)
    dut.out_ready.value = 1

    corpus = corpus_family(FAMILY)
    if corpus is not None:
        trials = [entry["atoms"] for entry in corpus["vectors"]]
        expected_all = list(corpus["expected"])
    else:
        rng = deterministic_random(0x9011)
        trials = [[[rng.randint(-128, 127) for _ in range(LANES)] for _ in range(4)]
                  for _ in range(40)]
        expected_all = [
            pool.reduce_2x2_stride2([v for pixel in pixels for v in pixel], LANES, OP)
            for pixels in trials
        ]

    log = MismatchLog(f"ppu int {OP}")
    actual_all = []
    for pixels, want in zip(trials, expected_all):
        actual = await _reduce(dut, pixels)
        actual_all.append(actual)
        log.check(want, actual, f"pixels={pixels}")
    if corpus is not None:
        record_family(FAMILY, actual_all)
    log.raise_if_bad(len(trials))
