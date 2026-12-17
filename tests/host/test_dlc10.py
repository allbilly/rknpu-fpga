"""Offline DLC10 packet and fail-closed transfer tests; no USB access."""
import unittest
from unittest.mock import Mock

from tools.host.dlc10 import Dlc10
from tools.host.transport import MAGIC, ProtocolError


class Dlc10Tests(unittest.TestCase):
    def setUp(self):
        self.link = object.__new__(Dlc10)
        self.link.ir = 3
        self.link.failed = False
        self.link.transfers = 0
        self.dev = self.link.dev = Mock()
        self.dev.ctrl_transfer.return_value = 0
        self.dev.write.side_effect = lambda ep, data, timeout: len(data)
        self.dev.read.side_effect = lambda ep, size, timeout: bytes(size)
        self.frame = MAGIC << 572 | 7 << 556 | 1 << 548 | 15 << 544 | 0xdeadbeef

    def test_request_then_zero_capture(self):
        reply = MAGIC << 536 | 7 << 520 | 0x524b4144
        self.dev.read.side_effect = lambda ep, size, timeout: reply.to_bytes(size, 'little')
        self.assertEqual(self.link.user2_request(self.frame, deadline=None), reply)
        ep, raw, _ = self.dev.write.call_args.args
        self.assertEqual(ep, 2)
        self.assertEqual(self.dev.ctrl_transfer.call_args.args[3], len(raw)*2-1)
        self.assertEqual(raw[1::2], b'\x0f'*178 + b'\xff'*160 + b'\x0f'*6)
        tdi = tms = 0
        for i, value in enumerate(raw[::2]):
            tdi |= (value & 15) << (4*i)
            tms |= (value >> 4) << (4*i)
        self.assertEqual(tdi, self.frame << 3)
        self.assertEqual([i for i in range(len(raw)*2) if tms >> i & 1],
                         [0, 642, 643, 709, 1351, 1352])

    def test_no_retry_short_transfer(self):
        self.dev.read.side_effect = lambda *args: b''
        with self.assertRaises(ProtocolError):
            self.link.user2_request(self.frame, deadline=None)
        with self.assertRaises(ProtocolError):
            self.link.scan(0)
        self.assertEqual(self.dev.write.call_count, 1)

    def test_only_id_user2_and_bypass(self):
        for ir in (0x22, 0x0b, 0x05):
            with self.assertRaises(ValueError):
                self.link.scan(ir, 6, ir=True)
        with self.assertRaises(ValueError):
            self.link.scan(0, 32)
        self.dev.write.assert_not_called()
