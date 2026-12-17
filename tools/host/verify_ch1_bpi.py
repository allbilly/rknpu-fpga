"""Offline CH1 candidate check. This does not establish board bootability."""
import argparse
import hashlib
import json
from pathlib import Path

BIT_SHA = 'd627b7155c4a4ad6b948424fbd28240a666ea6071bfe8c5d5b19f7da051b0031'


def verify(bit, mcs):
    raw = bit.read_bytes()
    if hashlib.sha256(raw).hexdigest() != BIT_SHA:
        raise ValueError('wrong CH1 .bit')
    pos = 4 + int.from_bytes(raw[:2], 'big')
    for field in b'abcd':
        if raw[pos] != field:
            raise ValueError('bad .bit header')
        pos += 3 + int.from_bytes(raw[pos+1:pos+3], 'big')
    payload = raw[pos+5:]
    if (raw[pos] != ord('e') or int.from_bytes(raw[pos+1:pos+5], 'big') != len(payload)
            or len(payload) % 2 or len(payload) > 64 << 20):
        raise ValueError('bad bitstream length')
    # BPIx16 MCS: reverse the bits of each byte, exchange word lanes.
    rev = bytes(int(f'{i:08b}'[::-1], 2) for i in range(256))
    expected = bytearray(len(payload))
    expected[::2] = payload[1::2].translate(rev)
    expected[1::2] = payload[::2].translate(rev)
    digest = hashlib.sha256()
    offset, base, eof = 0, None, False
    with mcs.open('rb') as stream:
        for line in stream:
            digest.update(line)
            if eof or not line.startswith(b':'):
                raise ValueError('unexpected Intel HEX content')
            rec = bytes.fromhex(line[1:].decode('ascii'))
            if len(rec) < 5 or len(rec) != rec[0]+5 or sum(rec) & 255:
                raise ValueError('bad Intel HEX length or checksum')
            addr, kind, data = int.from_bytes(rec[1:3], 'big'), rec[3], rec[4:-1]
            if kind == 4 and addr == 0 and len(data) == 2:
                base = int.from_bytes(data, 'big') << 16
                if base != offset:
                    raise ValueError('unexpected segment address')
            elif kind == 0 and base is not None and data:
                if base+addr != offset or data != expected[offset:offset+len(data)]:
                    raise ValueError(f'BPI data mismatch at {offset:#x}')
                offset += len(data)
            elif kind == 1 and not addr and not data:
                eof = True
            else:
                raise ValueError('unsupported Intel HEX record')
    if not eof or offset != len(payload):
        raise ValueError('incomplete image')
    return dict(bit_sha256=BIT_SHA, mcs_sha256=digest.hexdigest(), bytes_verified=offset,
                interface='BPIx16', offset=0, hardware_accessed=False, boot_verified=False)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('bit', type=Path)
    parser.add_argument('mcs', type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.bit, args.mcs), indent=2))
