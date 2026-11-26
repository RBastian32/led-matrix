"""Tests for matrixd.protocol, the host mirror of firmware/src/protocol.c."""

import itertools
import re
import struct
from pathlib import Path

import pytest
from matrixd import protocol as p

FIRMWARE_SRC = Path(__file__).resolve().parents[2] / "firmware" / "src"


def c_defines(name: str) -> dict[str, int]:
    """Returns the integer-literal #defines of a firmware header."""
    text = (FIRMWARE_SRC / name).read_text()
    pattern = r"^#define\s+(\w+)\s+(0[xX][0-9A-Fa-f]+|\d+)u?\b"
    return {m[1]: int(m[2], 0) for m in re.finditer(pattern, text, re.MULTILINE)}


def c_expr(name: str, *headers: str) -> int:
    """Evaluates an object-like arithmetic #define, expanding other macros."""
    pattern = r"^#define\s+(\w+)[ \t]+(.*?)\s*(?://.*)?$"
    macros = {
        m[1]: m[2]
        for h in headers
        for m in re.finditer(pattern, (FIRMWARE_SRC / h).read_text(), re.MULTILINE)
    }
    expr = macros[name]
    while (expanded := re.sub(r"[A-Za-z_]\w*", lambda m: macros[m[0]], expr)) != expr:
        expr = expanded
    assert re.fullmatch(r"[\d\s()+*]+", expr), expr
    return eval(expr)


CONFIG = c_defines("config.h")
PANEL_W, PANEL_H = CONFIG["PANEL_W"], CONFIG["PANEL_H"]
FRAME_LEN = p.frame_len(PANEL_W, PANEL_H)


@pytest.fixture
def decoder() -> p.Decoder:
    return p.Decoder(frame_len=FRAME_LEN)


def test_constants_match_protocol_h():
    defines = {k: v for k, v in c_defines("protocol.h").items() if k[:6] == "PROTO_"}
    required = {
        "PROTO_VERSION",
        "PROTO_MAGIC0",
        "PROTO_MAGIC1",
        "PROTO_HEADER_LEN",
        "PROTO_CRC_LEN",
        "PROTO_NAK_BAD_CRC",
        "PROTO_NAK_BAD_LEN",
        "PROTO_NAK_UNKNOWN_TYPE",
    }
    types = ["HELLO", "FRAME", "BRIGHTNESS", "TIME_SYNC", "PING", "INFO", "PONG", "NAK"]
    required |= {f"PROTO_TYPE_{t}" for t in types}
    assert required <= defines.keys()
    for name, value in defines.items():
        assert getattr(p, name.removeprefix("PROTO_")) == value, name
    for name in ["PROTO_LEN_FRAME", "PROTO_MAX_PAYLOAD"]:
        assert c_expr(name, "config.h", "protocol.h") == FRAME_LEN, name


def test_crc_check_value():
    assert p.crc16(b"123456789") == 0x29B1
    assert p.crc16(b"") == 0xFFFF


def test_encode_layout():
    data = p.encode(p.TYPE_BRIGHTNESS, b"\x2a")
    crc = p.crc16(b"\x03\x01\x00\x2a")
    assert data == b"\xa5\x5a\x03\x01\x00\x2a" + struct.pack("<H", crc)


def host_packets() -> list[tuple[int, bytes]]:
    return [
        (p.TYPE_HELLO, b""),
        (p.TYPE_FRAME, bytes(i % 251 for i in range(FRAME_LEN))),
        (p.TYPE_BRIGHTNESS, b"\x28"),
        (p.TYPE_TIME_SYNC, struct.pack("<Ih", 1_790_000_000, -360)),
        (p.TYPE_PING, b""),
    ]


def device_packets() -> list[tuple[int, bytes]]:
    info = struct.pack("<BHHBBH", p.VERSION, PANEL_W, PANEL_H, 0, 1, 233)
    return [
        (p.TYPE_INFO, info),
        (p.TYPE_PONG, b""),
        (p.TYPE_NAK, bytes([p.NAK_UNKNOWN_TYPE])),
    ]


@pytest.mark.parametrize("packet", host_packets() + device_packets())
def test_each_type_round_trips(decoder, packet):
    assert decoder.feed(p.encode(*packet)) == [packet]


def test_max_length_frame(decoder):
    payload = bytes(range(256)) * (FRAME_LEN // 256) + bytes(FRAME_LEN % 256)
    data = p.encode(p.TYPE_FRAME, payload)
    assert len(data) == p.HEADER_LEN + FRAME_LEN + p.CRC_LEN
    assert decoder.feed(data) == [(p.TYPE_FRAME, payload)]


def test_bad_crc_is_skipped_then_next_packet(decoder):
    bad = bytearray(p.encode(p.TYPE_PONG, b""))
    bad[-1] ^= 0x01
    good = p.encode(p.TYPE_NAK, bytes([p.NAK_BAD_CRC]))
    assert decoder.feed(bytes(bad) + good) == [(p.TYPE_NAK, bytes([p.NAK_BAD_CRC]))]


def test_one_byte_at_a_time(decoder):
    data = p.encode(*device_packets()[0])
    out = []
    for i in range(len(data)):
        out += decoder.feed(data[i : i + 1])
    assert out == [device_packets()[0]]


@pytest.mark.parametrize("cuts", [(1,), (2, 5), (3, 4, 9), (5, 6, 7, 8)])
def test_arbitrary_splits(decoder, cuts):
    data = p.encode(*device_packets()[0]) + p.encode(p.TYPE_PONG, b"")
    edges = [0, *cuts, len(data)]
    out = []
    for a, b in itertools.pairwise(edges):
        out += decoder.feed(data[a:b])
    assert out == [device_packets()[0], (p.TYPE_PONG, b"")]


def test_garbage_between_packets(decoder):
    text = b"matrix_fw 0.1\n"
    nak = (p.TYPE_NAK, bytes([p.NAK_BAD_LEN]))
    data = text + p.encode(p.TYPE_PONG, b"") + bytes([p.MAGIC0]) + b"x"
    data += text + p.encode(*nak)
    assert decoder.feed(data) == [(p.TYPE_PONG, b""), nak]


def test_double_magic0_syncs(decoder):
    data = bytes([p.MAGIC0]) + p.encode(p.TYPE_PONG, b"")
    assert decoder.feed(data) == [(p.TYPE_PONG, b"")]


def test_len_too_big_is_skipped_at_once(decoder):
    header = bytes([p.MAGIC0, p.MAGIC1, p.TYPE_FRAME]) + struct.pack(
        "<H", FRAME_LEN + 1
    )
    assert decoder.feed(header) == []
    assert decoder.feed(p.encode(p.TYPE_PONG, b"")) == [(p.TYPE_PONG, b"")]


@pytest.mark.parametrize(
    "type_, length", [(p.TYPE_INFO, 50), (p.TYPE_HELLO, 1), (0x06, 0)]
)
def test_impossible_header_is_skipped_at_once(decoder, type_, length):
    header = bytes([p.MAGIC0, p.MAGIC1, type_]) + struct.pack("<H", length)
    data = header + p.encode(p.TYPE_PONG, b"")
    assert decoder.feed(data) == [(p.TYPE_PONG, b"")]


@pytest.mark.parametrize("type_", [0x00, 0x06, 0x80, 0xFF])
def test_unknown_type_is_skipped(decoder, type_):
    data = p.encode(type_) + p.encode(p.TYPE_PONG, b"")
    assert decoder.feed(data) == [(p.TYPE_PONG, b"")]


@pytest.mark.parametrize(
    "type_, length",
    [
        (p.TYPE_HELLO, 1),
        (p.TYPE_PONG, 1),
        (p.TYPE_NAK, 0),
        (p.TYPE_INFO, 8),
        (p.TYPE_FRAME, FRAME_LEN - 1),
    ],
)
def test_wrong_len_for_type_is_skipped(decoder, type_, length):
    data = p.encode(type_, bytes(length)) + p.encode(p.TYPE_PONG, b"")
    assert decoder.feed(data) == [(p.TYPE_PONG, b"")]


def test_rgb565():
    assert p.rgb565(0, 0, 0) == 0x0000
    assert p.rgb565(255, 255, 255) == 0xFFFF
    assert p.rgb565(255, 0, 0) == 0xF800
    assert p.rgb565(0, 255, 0) == 0x07E0
    assert p.rgb565(0, 0, 255) == 0x001F


def test_pack_frame_size():
    assert len(p.pack_frame([(0, 0, 0)] * (PANEL_W * PANEL_H))) == FRAME_LEN


def test_pack_frame_pixel_order():
    pixels = [(0, 0, 0)] * (PANEL_W * PANEL_H)
    pixels[0] = (255, 0, 0)  # top-left
    pixels[1] = (0, 255, 0)  # x = 1, y = 0
    pixels[PANEL_W] = (0, 0, 255)  # x = 0, y = 1
    pixels[-1] = (255, 255, 255)  # bottom-right
    payload = p.pack_frame(pixels)
    words = struct.unpack(f"<{PANEL_W * PANEL_H}H", payload)
    assert words[0] == 0xF800
    assert words[1] == 0x07E0
    assert words[PANEL_W] == 0x001F
    assert words[-1] == 0xFFFF
    assert payload[:2] == b"\x00\xf8"  # little-endian
