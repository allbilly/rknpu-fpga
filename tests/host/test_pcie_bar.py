"""Offline M2 gates: PCIe BAR mapping + AxilFrameMailbox callback wiring.

No PCIe device, BAR resource, DMA, IRQ or hardware is touched. The BAR tests
use a temporary file; the mailbox test uses the existing scripted register
model from the frame-mailbox controls.
"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from tests.host.frame_mailbox.test_mmio_client import (
    RegisterDevice, request_frame, response_frame,
)
from tools.host.pcie_bar import PcieBarError, PciBar, pcie_mailbox, sysfs_bar_path


class PcieBarTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(prefix='pcie-bar-', delete=False)
        self.tmp.write(b'\x00' * 0x100)
        self.tmp.close()
        self.path = Path(self.tmp.name)

    def tearDown(self):
        self.path.unlink(missing_ok=True)

    def test_maps_and_round_trips_little_endian_32bit_words(self):
        with PciBar(self.path, 0x100) as bar:
            bar.write32(0x00, 0x524B5046)
            bar.write32(0x10, 0xDEADBEEF)
            bar.write32(0xFC, 0x01020304)
            self.assertEqual(bar.read32(0x00), 0x524B5046)
            self.assertEqual(bar.read32(0x10), 0xDEADBEEF)
            self.assertEqual(bar.read32(0xFC), 0x01020304)
            self.assertEqual(bar.read32(0x10), 0xDEADBEEF)
        bar.close()
        bar.close()
        with self.assertRaises(PcieBarError):
            bar.read32(0x00)

    def test_read_only_mapping_refuses_writes(self):
        with PciBar(self.path, 0x100, writable=False) as bar:
            self.assertEqual(bar.read32(0x00), 0)
            with self.assertRaises(PcieBarError):
                bar.write32(0x00, 1)

    def test_alignment_bounds_and_values_are_fail_closed(self):
        with PciBar(self.path, 0x100) as bar:
            for address in (-4, 2, 0xFE, 0x100, 0x102):
                with self.assertRaises(PcieBarError):
                    bar.read32(address)
            with self.assertRaises(PcieBarError):
                bar.write32(0xFE, 1)
            with self.assertRaises(PcieBarError):
                bar.write32(0x00, 0x1_0000_0000)
            with self.assertRaises(PcieBarError):
                bar.write32(0x00, True)
        with self.assertRaises(PcieBarError):
            PciBar(self.path, 0x100, offset=4)
        with self.assertRaises(PcieBarError):
            PciBar(self.path, 0)
        with self.assertRaises(PcieBarError):
            PciBar(self.path, 0x06)

    def test_sysfs_path_is_validated_without_io(self):
        self.assertEqual(sysfs_bar_path('0000:01:00.0', 0),
                         Path('/sys/bus/pci/devices/0000:01:00.0/resource0'))
        for bdf in ('01:00.0', '0000:01:00', '0000:01:00.8', '../x'):
            with self.assertRaises(PcieBarError):
                sysfs_bar_path(bdf, 0)
        for index in (-1, 6, True, '0'):
            with self.assertRaises(PcieBarError):
                sysfs_bar_path('0000:01:00.0', index)

    def test_mailbox_callback_prototype_uses_the_owned_bar(self):
        device = RegisterDevice()
        mailbox = pcie_mailbox(device)
        response = mailbox.exchange(request_frame(seq=0x1234))
        self.assertEqual(response, response_frame(seq=0x1234))
        mailbox.close()
        self.assertEqual(device.closed, 1)


if __name__ == '__main__':
    unittest.main()
