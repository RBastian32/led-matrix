"""USB packet format (SPEC §4.4), mirror of firmware/src/protocol.h.

A packet is MAGIC0 MAGIC1, type u8, len u16 LE, payload[len], crc16 u16 LE,
with the CRC over type, len and payload. A test checks that every constant
here matches protocol.h (SPEC §9). Panel sizes come from the caller's config.
"""

import struct
from collections.abc import Sequence

VERSION = 1

MAGIC0 = 0xA5
MAGIC1 = 0x5A
_MAGIC = bytes([MAGIC0, MAGIC1])

HEADER_LEN = 5
CRC_LEN = 2

# Host -> device.
TYPE_HELLO = 0x01
TYPE_FRAME = 0x02
TYPE_BRIGHTNESS = 0x03
TYPE_TIME_SYNC = 0x04
TYPE_PING = 0x05
# Device -> host.
TYPE_INFO = 0x81
TYPE_PONG = 0x85
TYPE_NAK = 0x8E

# Payload length of each type; FRAME's depends on the panel, see frame_len().
LEN_HELLO = 0
LEN_BRIGHTNESS = 1
LEN_TIME_SYNC = 6
LEN_PING = 0
LEN_INFO = 9
LEN_PONG = 0
LEN_NAK = 1

NAK_BAD_CRC = 1
NAK_BAD_LEN = 2
NAK_UNKNOWN_TYPE = 3

Packet = tuple[int, bytes]


def frame_len(width: int, height: int) -> int:
    """Payload length of a FRAME: RGB565, 2 bytes per pixel."""
    return width * height * 2


def crc16(data: bytes) -> int:
    """CRC-16/CCITT-FALSE: poly 0x1021, init 0xFFFF, no reflection."""
    crc = 0xFFFF
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) if crc & 0x8000 else crc << 1
            crc &= 0xFFFF
    return crc


def encode(type_: int, payload: bytes = b"") -> bytes:
    body = struct.pack("<BH", type_, len(payload)) + payload
    return _MAGIC + body + struct.pack("<H", crc16(body))


class Decoder:
    """Finds packets in a byte stream; bytes outside packets are skipped.

    A packet with a bad CRC, an unknown type or the wrong length for its type
    is dropped, and decoding resumes after its magic. The host never NAKs.
    """

    def __init__(self, frame_len: int) -> None:
        self._max_payload = frame_len
        self._lens = {
            TYPE_HELLO: LEN_HELLO,
            TYPE_FRAME: frame_len,
            TYPE_BRIGHTNESS: LEN_BRIGHTNESS,
            TYPE_TIME_SYNC: LEN_TIME_SYNC,
            TYPE_PING: LEN_PING,
            TYPE_INFO: LEN_INFO,
            TYPE_PONG: LEN_PONG,
            TYPE_NAK: LEN_NAK,
        }
        self._buf = bytearray()

    def feed(self, data: bytes) -> list[Packet]:
        """Adds `data` and returns every complete packet found, in order."""
        buf = self._buf
        buf += data
        packets: list[Packet] = []
        while True:
            start = buf.find(_MAGIC)
            if start < 0:
                # Keep a trailing MAGIC0: its MAGIC1 may come in the next read.
                del buf[: len(buf) - (buf[-1:] == bytes([MAGIC0]))]
                return packets
            del buf[:start]
            if len(buf) < HEADER_LEN:
                return packets
            type_, length = struct.unpack_from("<BH", buf, 2)
            if length > self._max_payload:
                del buf[:2]
                continue
            end = HEADER_LEN + length + CRC_LEN
            if len(buf) < end:
                return packets
            (crc,) = struct.unpack_from("<H", buf, end - CRC_LEN)
            if crc == crc16(buf[2 : end - CRC_LEN]) and self._lens.get(type_) == length:
                packets.append((type_, bytes(buf[HEADER_LEN : end - CRC_LEN])))
                del buf[:end]
            else:
                del buf[:2]


def rgb565(r: int, g: int, b: int) -> int:
    """Packs 8-bit channels into RGB565."""
    return (r >> 3) << 11 | (g >> 2) << 5 | b >> 3


def pack_frame(pixels: Sequence[tuple[int, int, int]]) -> bytes:
    """FRAME payload for (r, g, b) pixels, row-major from the top-left.

    The caller passes PANEL_W * PANEL_H pixels from its config.
    """
    return struct.pack(f"<{len(pixels)}H", *(rgb565(*px) for px in pixels))
