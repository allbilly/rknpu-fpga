"""Host PCIe BAR mapping prototype for the raw-frame mailbox.

This module performs **no discovery and no hardware access on import**. The
caller supplies an already-owned PCI resource file (for example
``/sys/bus/pci/devices/0000:01:00.0/resource0``) and the BAR size. Mapping is a
plain ``mmap`` of that resource; reads/writes are 32-bit little-endian MMIO.

It is the host half of the PCIe/tinygrad contract M2: the audited
``AxilFrameMailbox`` callback client is wired to a BAR. It does not implement
PCIe enumeration, VFIO, DMA, interrupts, ownership or the FPGA endpoint. Those
remain M3+ and are tracked in ``docs/PCIE_TINYGRAD_CONTRACT.md``.

``PciBar`` also accepts a non-PCI file in tests; the resource path is never
validated as a PCI device here.
"""
from __future__ import annotations

import mmap
import os
import re
from pathlib import Path

from tools.host.axil_frame_mailbox import AxilFrameMailbox

_BDF = re.compile(r'^[0-9a-f]{4}:[0-9a-f]{2}:[0-9a-f]{2}\.[0-7]$')


class PcieBarError(ValueError):
    """The BAR path/size/offset/value is outside the explicit contract."""


def sysfs_bar_path(bdf: str, index: int) -> Path:
    """Return the sysfs resource path for an explicit BDF/BAR; no I/O."""
    if not isinstance(bdf, str) or _BDF.fullmatch(bdf) is None:
        raise PcieBarError(f'invalid PCI BDF {bdf!r}')
    if type(index) is not int or not 0 <= index <= 5:
        raise PcieBarError(f'invalid PCI BAR index {index!r}')
    return Path('/sys/bus/pci/devices') / bdf / f'resource{index}'


class PciBar:
    """One explicitly-owned, mmapped 32-bit BAR window.

    ``size`` is the BAR window size. ``offset`` must be zero: the resource file
    is the window; sub-window offsets are a caller/runtime concern.
    ``writable=False`` maps read-only and refuses writes before touching mmap.
    """

    def __init__(self, path: str | Path, size: int | None = None, *, offset: int = 0,
                 writable: bool = True):
        self.path = Path(path)
        if type(offset) is not int or offset != 0:
            raise PcieBarError('BAR offset must be zero; use a separate resource file')
        if type(writable) is not bool:
            raise PcieBarError('writable must be an explicit bool')
        if size is None:
            try:
                size = self.path.stat().st_size
            except OSError as error:
                raise PcieBarError(f'cannot stat BAR resource {self.path}: {error}') from error
        if type(size) is not int or size <= 0 or size % 4:
            raise PcieBarError(f'BAR size must be a positive multiple of 4, got {size!r}')
        self.size = size
        self.writable = writable
        self._fd = os.open(self.path, os.O_RDWR if writable else os.O_RDONLY)
        try:
            prot = mmap.PROT_READ | (mmap.PROT_WRITE if writable else 0)
            self._map = mmap.mmap(self._fd, size, prot=prot)
        except BaseException:
            os.close(self._fd)
            raise
        self._closed = False

    def _check(self, address: int, *, write: bool, value: int | None = None):
        if self._closed:
            raise PcieBarError('BAR is closed')
        if type(address) is not int or address < 0 or address % 4 or address + 4 > self.size:
            raise PcieBarError(f'BAR access outside 32-bit window: {address!r}')
        if write:
            if not self.writable:
                raise PcieBarError('BAR is mapped read-only')
            if type(value) is not int or not 0 <= value <= 0xFFFFFFFF:
                raise PcieBarError(f'BAR write value must be a uint32, got {value!r}')

    def read32(self, address: int, *, deadline=None) -> int:
        """Read one little-endian 32-bit BAR word.

        ``deadline`` is accepted for the ``AxilFrameMailbox`` callback shape;
        mmap reads are synchronous and do not consume it.
        """
        self._check(address, write=False)
        return int.from_bytes(self._map[address:address + 4], 'little')

    def write32(self, address: int, value: int, *, deadline=None) -> None:
        """Write one little-endian 32-bit BAR word."""
        self._check(address, write=True, value=value)
        self._map[address:address + 4] = value.to_bytes(4, 'little')

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            self._map.close()
        finally:
            os.close(self._fd)

    def __enter__(self):
        return self

    def __exit__(self, *unused):
        self.close()


def pcie_mailbox(bar, *, timeout: float = 30.0) -> AxilFrameMailbox:
    """Wire an owned BAR (or a callback-compatible test model) to the mailbox.

    The caller retains ownership of ``bar``; closing the returned mailbox
    closes it exactly once. No discovery, DMA, IRQ or endpoint setup is done.
    """
    for name in ('read32', 'write32', 'close'):
        if not callable(getattr(bar, name, None)):
            raise PcieBarError(f'BAR/model lacks callable {name}')
    return AxilFrameMailbox(bar.read32, bar.write32, close=bar.close,
                            timeout=timeout)
