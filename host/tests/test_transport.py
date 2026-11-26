import itertools
import struct

import pytest
from matrixd import protocol
from matrixd.transport import WRITE_TIMEOUT_S, Transport, find_port

FRAME_A = bytes(protocol.frame_len(32, 16))
FRAME_B = b"\xff" * len(FRAME_A)


@pytest.fixture
def messages():
    return []


@pytest.fixture
def make_transport(board, clock, messages):
    def make(**overrides):
        kwargs = {
            "clock": clock,
            "wall_clock": lambda: 1_800_000_000.7,
            "utc_offset": lambda unix: -360,
            "list_ports": board.list_ports,
            "open_port": board.open_port,
            "log": messages.append,
        }
        return Transport(32, 16, **(kwargs | overrides))

    return make


def nak(reason=protocol.NAK_BAD_CRC):
    return protocol.encode(protocol.TYPE_NAK, bytes([reason]))


def test_find_port_ignores_the_debug_probe_and_other_picos(make_port_info):
    ports = [
        make_port_info("/dev/probe", pid=0x000C, product="Debug Probe (CMSIS-DAP)"),
        make_port_info("/dev/pico", product="Pico"),
        make_port_info("/dev/other", vid=0x1234),
        make_port_info("/dev/none", vid=None, pid=None, product=None),
        make_port_info("/dev/matrix"),
    ]
    assert find_port(list_ports=lambda: ports) == "/dev/matrix"
    assert find_port(list_ports=lambda: ports[:-1]) is None


def test_find_port_uses_a_configured_port():
    assert find_port("COM7", list_ports=list) == "COM7"


def test_handshake_order_and_time_sync_payload(board, make_transport):
    link = make_transport()
    link.poll()
    assert link.connected
    assert board.opened == ["/dev/fake0"]
    assert board.types() == [protocol.TYPE_HELLO, protocol.TYPE_TIME_SYNC]
    (payload,) = board.payloads(protocol.TYPE_TIME_SYNC)
    assert struct.unpack("<Ih", payload) == (1_800_000_000, -360)
    assert link.reconnects == 0


def test_brightness_is_sent_once_after_connecting(board, clock, make_transport):
    link = make_transport(brightness=25)
    for _ in range(3):
        link.poll()
        clock.sleep(1)
    assert board.payloads(protocol.TYPE_BRIGHTNESS) == [bytes([25])]
    assert board.types()[:2] == [protocol.TYPE_HELLO, protocol.TYPE_TIME_SYNC]


def test_stale_replies_and_debug_text_before_info_are_ignored(board, make_transport):
    board.stale = nak()
    board.before_info = (
        b"matrix_fw 0.1\n"
        + protocol.encode(protocol.TYPE_PONG)
        + nak()
        + b"\xa5debug\n"
    )
    link = make_transport()
    link.poll()
    assert link.connected
    assert link.naks == 0


def test_size_mismatch_is_refused(board, make_transport, messages):
    board.width = 64
    link = make_transport()
    link.poll()
    assert not link.connected
    assert board.types() == [protocol.TYPE_HELLO]
    assert board.ports[0].closed
    assert any("64x16" in m for m in messages)
    assert link.send_frame(FRAME_A) is False


def test_no_info_within_1s_gives_up_and_retries(board, clock, make_transport):
    board.answers = False
    link = make_transport()
    start = clock()
    link.poll()
    assert not link.connected
    assert 1.0 <= clock() - start < 1.2
    assert board.ports[0].closed

    link.poll()  # too soon to retry
    assert len(board.opened) == 1
    clock.sleep(0.5)
    board.answers = True
    link.poll()
    assert link.connected
    assert link.reconnects == 0  # it had never connected before


def test_waiting_for_a_board_is_reported_once(board, clock, make_transport, messages):
    board.plugged = False
    link = make_transport()
    for _ in range(5):
        link.poll()
        clock.sleep(0.5)
    assert len(messages) == 1
    assert "waiting" in messages[0]
    assert "retrying" in messages[0]


def test_naks_are_counted_between_debug_text(board, make_transport):
    link = make_transport()
    link.poll()
    board.reply(nak() + b"debug text\n" + nak(protocol.NAK_BAD_LEN))
    link.poll()
    assert link.naks == 2


def test_serial_error_mid_stream_reconnects_and_resumes(board, clock, make_transport):
    link = make_transport()
    link.poll()
    assert link.send_frame(FRAME_A) is True

    board.broken = True
    assert link.send_frame(FRAME_B) is False
    assert not link.connected
    assert board.ports[0].closed

    clock.sleep(0.5)
    link.poll()
    assert link.connected
    assert link.reconnects == 1
    assert link.send_frame(FRAME_B) is True
    assert board.payloads(protocol.TYPE_FRAME) == [FRAME_A, FRAME_B]


def test_a_short_frame_write_reconnects_and_is_not_counted_as_sent(
    board, clock, make_transport
):
    link = make_transport()
    link.poll()
    board.short_write = protocol.TYPE_FRAME
    assert link.send_frame(FRAME_A) is False
    assert not link.connected
    assert board.ports[0].closed

    clock.sleep(0.5)
    link.poll()
    assert link.reconnects == 1
    assert link.send_frame(FRAME_A) is True  # not suppressed as a duplicate
    assert board.payloads(protocol.TYPE_FRAME) == [FRAME_A]


@pytest.mark.parametrize(
    "type_",
    [protocol.TYPE_HELLO, protocol.TYPE_TIME_SYNC, protocol.TYPE_BRIGHTNESS],
)
def test_a_short_handshake_write_does_not_connect(board, make_transport, type_):
    board.short_write = type_
    link = make_transport(brightness=25)
    link.poll()
    assert not link.connected
    assert board.ports[0].closed


def test_a_read_error_and_a_failed_listing_do_not_raise(board, make_transport):
    link = make_transport()
    link.poll()
    board.broken = True
    link.poll()
    assert not link.connected

    def fail():
        raise OSError("listing failed")

    link = make_transport(list_ports=fail)
    link.poll()
    assert not link.connected


def test_identical_frames_are_skipped_with_a_1s_keepalive(board, clock, make_transport):
    link = make_transport()
    link.poll()
    start = clock()
    for tick in range(35):
        clock.now = start + tick * 0.1
        link.send_frame(FRAME_A, period=0.1)
    sent = [when - start for when in board.times(protocol.TYPE_FRAME)]
    assert sent == pytest.approx([0.0, 1.0, 2.0, 3.0])


@pytest.mark.parametrize("fps", [3, 7, 30])
def test_keepalive_gap_never_exceeds_1s(board, clock, make_transport, fps):
    link = make_transport()
    link.poll()
    start = clock()
    for tick in range(5 * fps):
        clock.now = start + tick / fps
        link.send_frame(FRAME_A, period=1 / fps)
    times = board.times(protocol.TYPE_FRAME)
    assert len(times) <= 8
    assert max(b - a for a, b in itertools.pairwise(times)) <= 1.0 + 1e-6


def test_a_changed_frame_is_sent_at_once(board, make_transport):
    link = make_transport()
    link.poll()
    assert link.send_frame(FRAME_A, period=0.1)
    assert link.send_frame(FRAME_B, period=0.1)
    assert link.send_frame(FRAME_A, period=0.1)


def test_time_sync_repeats_every_10_minutes(board, clock, make_transport):
    link = make_transport()
    link.poll()
    clock.sleep(599)
    link.poll()
    assert len(board.payloads(protocol.TYPE_TIME_SYNC)) == 1
    clock.sleep(1)
    link.poll()
    link.poll()
    assert len(board.payloads(protocol.TYPE_TIME_SYNC)) == 2
    clock.sleep(600)
    link.poll()
    assert len(board.payloads(protocol.TYPE_TIME_SYNC)) == 3


def test_close_closes_the_port(board, make_transport):
    link = make_transport()
    link.poll()
    link.close()
    assert board.ports[0].closed
    assert not link.connected


def test_a_frame_whose_encoding_crosses_the_deadline_is_not_written(
    board, clock, make_transport, monkeypatch
):
    link = make_transport()
    link.poll(clock() + 0.0025)
    encode = protocol.encode

    def slow_encode(*args):
        clock.sleep(0.003)
        return encode(*args)

    monkeypatch.setattr(protocol, "encode", slow_encode)
    assert link.send_frame(FRAME_A) is False
    assert board.payloads(protocol.TYPE_FRAME) == []
    assert link.connected  # not a serial error: the last NAKs can still be read


def test_an_expired_deadline_holds_back_the_time_sync(board, clock, make_transport):
    link = make_transport()
    link.poll()
    clock.sleep(600)
    link.poll(clock())
    assert len(board.payloads(protocol.TYPE_TIME_SYNC)) == 1
    assert link.connected
    link.poll()
    assert len(board.payloads(protocol.TYPE_TIME_SYNC)) == 2


@pytest.mark.parametrize("later", [None, 60.0], ids=["removed", "extended"])
def test_a_later_deadline_restores_the_normal_write_timeout(
    board, clock, make_transport, later
):
    link = make_transport()
    link.poll(clock() + 0.5)
    assert board.ports[0].write_timeout < WRITE_TIMEOUT_S
    link.poll(*(() if later is None else (clock() + later,)))
    assert link.send_frame(FRAME_A) is True
    assert board.ports[0].write_timeout == WRITE_TIMEOUT_S
    assert link.connected
