"""Fakes for the serial link: an injected clock and a simulated board."""

import struct
from types import SimpleNamespace

import pytest
from matrixd import protocol
from matrixd.__main__ import main
from matrixd.transport import READ_TIMEOUT_S, WRITE_TIMEOUT_S

HOST_LENS = {
    protocol.TYPE_HELLO,
    protocol.TYPE_FRAME,
    protocol.TYPE_BRIGHTNESS,
    protocol.TYPE_TIME_SYNC,
    protocol.TYPE_PING,
}


class FakeClock:
    """Time moves only when something sleeps or waits on the fake port."""

    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


def port_info(device, vid=0x2E8A, pid=0x0009, product="matrix_fw", serial_number=None):
    return SimpleNamespace(
        device=device, vid=vid, pid=pid, product=product, serial_number=serial_number
    )


class FakePort:
    def __init__(self, board):
        self.board = board
        self.rx = bytearray(board.stale)
        self.closed = False
        self.timeout = READ_TIMEOUT_S
        self.write_timeout = WRITE_TIMEOUT_S

    @property
    def in_waiting(self):
        self.board.check()
        return len(self.rx)

    def reset_input_buffer(self):
        self.board.check()
        self.rx.clear()

    def read(self, size):
        self.board.check()
        if not self.rx:
            self.board.clock.sleep(self.timeout)
        data = bytes(self.rx[:size])
        del self.rx[:size]
        return data

    def write(self, data):
        self.board.check()
        type_, length = struct.unpack_from("<BH", data, 2)
        assert type_ in HOST_LENS
        self.board.clock.sleep(self.board.write_delay.get(type_, 0))
        payload = data[protocol.HEADER_LEN : protocol.HEADER_LEN + length]
        assert data == protocol.encode(type_, payload)
        if type_ == self.board.stalled_write:
            self.board.clock.sleep(self.write_timeout)
            raise OSError("write timeout")
        if type_ == self.board.short_write:
            self.board.short_write = None  # once
            return len(data) - 1
        self.board.packets.append((self.board.clock(), type_, payload))
        if type_ == protocol.TYPE_HELLO:
            self.rx += self.board.before_info
            if self.board.answers:
                self.rx += self.board.info()
        return len(data)

    def close(self):
        self.closed = True


class FakeBoard:
    """The device side: records what the host writes and answers HELLO."""

    def __init__(self, clock):
        self.clock = clock
        self.width = 32
        self.height = 16
        self.answers = True
        self.plugged = True
        self.broken = False  # the open port raises, as after an unplug
        self.short_write = None  # packet type whose next write is cut short
        self.stalled_write = None  # packet type the device stops taking
        self.write_delay = {}  # packet type -> seconds each write takes
        self.stale = b""  # waiting in the input buffer at open
        self.before_info = b""  # arrives after HELLO, ahead of INFO
        self.packets = []
        self.opened = []
        self.ports = []

    def info(self):
        payload = struct.pack(
            "<BHHBBH", protocol.VERSION, self.width, self.height, 0, 1, 200
        )
        return protocol.encode(protocol.TYPE_INFO, payload)

    def check(self):
        if self.broken or not self.plugged:
            raise OSError("device disconnected")

    def list_ports(self):
        return [port_info("/dev/fake0")] if self.plugged else []

    def open_port(self, device):
        if not self.plugged:
            raise OSError("no such device")
        self.broken = False
        self.opened.append(device)
        self.ports.append(FakePort(self))
        return self.ports[-1]

    def reply(self, data):
        self.ports[-1].rx += data

    def types(self):
        return [type_ for _, type_, _ in self.packets]

    def payloads(self, wanted):
        return [payload for _, type_, payload in self.packets if type_ == wanted]

    def times(self, wanted):
        return [when for when, type_, _ in self.packets if type_ == wanted]


@pytest.fixture
def clock():
    return FakeClock()


@pytest.fixture
def board(clock):
    return FakeBoard(clock)


@pytest.fixture
def run(board, clock):
    def run(*argv, sleep=clock.sleep):
        return main(
            list(argv),
            clock=clock,
            sleep=sleep,
            list_ports=board.list_ports,
            open_port=board.open_port,
        )

    return run


@pytest.fixture
def make_port_info():
    return port_info
