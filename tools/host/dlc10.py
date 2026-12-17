"""DLC10 A6 transfers on an already audited, initialized USB II cable.

The caller retains the board lease from Vivado identity checks through close.
No cable firmware, USB reset, configuration instructions or fabric reset.
"""
from fractions import Fraction
from functools import lru_cache
from pathlib import Path

from tools.host.transport import ProtocolError, _uint


@lru_cache(maxsize=12)
def _pattern(bits, tms):
    # Pad in Run-Test/Idle to whole 32-bit capture groups. The A6 count
    # is zero-based. Each little-endian pair drives four clocks, LSB first.
    clocks = (bits + 31) & ~31
    data = bytearray(b'\0\xff' * (clocks // 4))
    for i in range(0, bits, 4):
        data[i // 2] = ((tms >> i) & 15) << 4
    return bytes(data)


def _packet(bits, tms, tdi):
    data = bytearray(_pattern(bits, tms))
    if tdi:
        for i, byte in enumerate(tdi.to_bytes((bits+7)//8, 'little')):
            data[4*i] |= byte & 15
            data[4*i+2] |= byte >> 4
    return data


class Dlc10:
    actual_period_ns = Fraction(1000, 3)
    actual_frequency_hz = 3000000
    host = '127.0.0.1'

    def __init__(self, node, port):
        import usb.core
        import usb.util
        self.util = usb.util
        self.port = port
        self.ir = None
        self.failed = False
        self.transfers = 0
        devices = list(usb.core.find(find_all=True, idVendor=0x03fd, idProduct=8))
        if len(devices) != 1:
            raise ProtocolError('Expected one initialized DLC10')
        dev = devices[0]
        if Path(node) != Path(f'/dev/bus/usb/{dev.bus:03}/{dev.address:03}'):
            raise ProtocolError('DLC10 enumeration changed since audit')
        usb.util.claim_interface(dev, 0)
        self.dev = dev
        try:
            self._ctrl(0x18, 0, None)
            status = dev.ctrl_transfer(0xc0, 0xb0, 0x38, 0, 1, timeout=1000)
            if len(status) != 1 or not status[0] & 0x40:
                raise ProtocolError('DLC10 target disconnected')
            self._ctrl(0x28, 0x12, None)  # speed class 2 = 3 MHz
        except BaseException:
            self.close()
            raise

    @staticmethod
    def _timeout(deadline):
        return 1000 if deadline is None else max(1, min(1000, int(deadline.remaining()*1000)))

    def _ctrl(self, command, index, deadline):
        if self.dev.ctrl_transfer(0x40, 0xb0, command, index, None,
                                  timeout=self._timeout(deadline)) != 0:
            raise ProtocolError('Unexpected DLC10 control reply')

    def _shift(self, bits, tms, tdi, deadline, capture=None):
        if self.failed or self.dev is None:
            raise ProtocolError('DLC10 closed or poisoned')
        packet = _packet(bits, tms, tdi)
        clocks = len(packet)*2
        size = clocks//8
        if capture is not None:
            # Only clock TDO into the USB reply during the 640-bit poll.
            # Offset is four-clock aligned; TMS/TDI and TCK are unchanged.
            start = capture // 2
            packet[1:start:2] = b'\x0f' * (start//2)
            packet[start+321::2] = b'\x0f' * ((len(packet)-start-320)//2)
            size = 80
        try:
            self._ctrl(0xa6, clocks-1, deadline)
            if self.dev.write(0x02, packet, self._timeout(deadline)) != len(packet):
                raise ProtocolError('Short DLC10 write')
            reply = self.dev.read(0x86, size, self._timeout(deadline))
            if len(reply) != size:
                raise ProtocolError('Short DLC10 read')
            if deadline is not None:
                deadline.remaining()
            self.transfers += 1
            return int.from_bytes(reply, 'little')
        except BaseException:
            self.failed = True
            raise

    def reset(self, *, deadline=None):
        self.ir = None
        self._shift(6, 31, 0, deadline)  # TAP only

    def scan(self, value, bits=640, *, ir=False, deadline=None):
        if ir:
            if bits != 6 or value not in (9, 3, 63):
                raise ValueError('Unsupported DLC10 IR')
        elif (self.ir, bits) not in ((9, 32), (3, 640)):
            raise ValueError('Unexpected DLC10 DR')
        _uint(value, bits, 'DLC10 scan')
        prefix = 4 if ir else 3
        tms = (3 if ir else 1) | (3 << (prefix+bits-1))
        data = self._shift(prefix+bits+2, tms, value << prefix, deadline)
        if ir:
            self.ir = value
        return (data >> prefix) & ((1 << bits)-1)

    def user2_request(self, frame, *, deadline):
        if self.ir != 3 or frame >> 572 != 0x4f54504a or not (frame >> 556) & 65535:
            raise ProtocolError('Invalid USER2 request')
        # Extra idle TCKs clock the return synchronizer before Capture-DR.
        # A stale capture still goes through the normal host zero-poll loop.
        dr = 1 | (3 << 642)
        offset = 645 + 64
        return self._shift(offset+645, dr | (dr << offset), frame << 3, deadline,
                           capture=offset+3)

    def close(self):
        if self.dev is None:
            return
        try:
            if not self.failed and self.ir is not None:
                self.scan(63, 6, ir=True)
        finally:
            try:
                self._ctrl(0x10, 0, None)
            finally:
                dev, self.dev = self.dev, None
                self.util.dispose_resources(dev)
