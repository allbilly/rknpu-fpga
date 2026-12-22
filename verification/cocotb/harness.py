"""Shared cocotb utilities for the uniform simulation harness.

This module deliberately contains no DUT-specific behaviour. Each test module
declares its DUT, its oracle and its stimulus; the helpers here only provide
the common clock/reset/handshake/atom plumbing so every migrated family runs
the same way.
"""
from __future__ import annotations

import json
import os
import random
from dataclasses import dataclass, field
from pathlib import Path

from cocotb.clock import Clock
from cocotb.triggers import RisingEdge


async def start_clock(dut, period_ns: int = 10) -> None:
    """Start a 50 % duty-cycle clock on ``dut.clk``."""
    Clock(dut.clk, period_ns, unit="ns").start()


async def reset_dut(dut, cycles: int = 3) -> None:
    """Drive an active-low reset, then release it on a rising edge."""
    dut.rst_n.value = 0
    for _ in range(cycles):
        await RisingEdge(dut.clk)
    dut.rst_n.value = 1
    await RisingEdge(dut.clk)


async def wait_ready(dut, signal, limit: int = 256) -> None:
    """Wait for ``signal`` to be high, bounded so a hang fails the test.

    A four-state simulator can report ``X`` before reset settles; that is
    "not ready", not a test failure.
    """
    for _ in range(limit):
        try:
            ready = int(signal.value)
        except ValueError:
            ready = 0
        if ready:
            return
        await RisingEdge(dut.clk)
    raise AssertionError(f"{signal._name} did not assert within {limit} cycles")


@dataclass
class MismatchLog:
    """Collects bounded mismatch detail instead of failing on the first one."""

    label: str
    limit: int = 10
    count: int = 0
    details: list[str] = field(default_factory=list)

    def check(self, expected, actual, context: str = "") -> None:
        if expected == actual:
            return
        self.count += 1
        if len(self.details) < self.limit:
            self.details.append(f"{context}: expected {expected!r}, got {actual!r}")

    def raise_if_bad(self, total: int) -> None:
        if self.count:
            joined = "\n".join(self.details)
            raise AssertionError(
                f"{self.label}: {self.count}/{total} mismatches\n{joined}"
            )


def int8_atom(values: list[int]) -> int:
    """Pack 16 signed INT8 lanes into one 128-bit little-endian atom."""
    if len(values) != 16:
        raise ValueError("an INT8 atom holds exactly 16 lanes")
    word = 0
    for lane, value in enumerate(values):
        if not -128 <= value <= 127:
            raise ValueError(f"lane {lane}: {value} is not INT8")
        word |= (value & 0xFF) << (8 * lane)
    return word


def unpack_int8_atom(word: int) -> list[int]:
    """Inverse of :func:`int8_atom`."""
    return [((word >> (8 * lane)) & 0xFF) - 256 * (((word >> (8 * lane)) & 0x80) >> 7)
            for lane in range(16)]


def deterministic_random(seed: int) -> random.Random:
    """One named seed per test so a failure is reproducible."""
    return random.Random(seed)


def corpus_family(family: str) -> dict | None:
    """Return this family's differential corpus entry, when one is requested.

    ``RK_DIFF_CORPUS`` points at the file written by
    ``tools/qualification/differential.py generate``. Without it the test uses
    its built-in vectors.
    """
    path = os.environ.get('RK_DIFF_CORPUS')
    if not path:
        return None
    corpus = json.loads(Path(path).read_text())
    entry = corpus.get('families', {}).get(family)
    if entry is None:
        raise AssertionError(f'differential corpus has no family {family!r}')
    return entry


def record_family(family: str, actual: list) -> None:
    """Write raw RTL results for one family when a results directory is set."""
    directory = os.environ.get('RK_DIFF_RESULTS_DIR')
    if not directory:
        return
    path = Path(directory) / f'{family}.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(actual))
