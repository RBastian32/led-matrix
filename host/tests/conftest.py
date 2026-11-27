"""Fakes for the serial link, and the golden-image fixture."""

import socket
import struct
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

import PIL
import pytest
from matrixd import __main__ as cli
from matrixd import control, protocol
from matrixd.__main__ import main
from matrixd.transport import READ_TIMEOUT_S, WRITE_TIMEOUT_S
from PIL import Image, ImageChops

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


@pytest.fixture(autouse=True)
def private_control_port(monkeypatch):
    """Tests never take the control port of a real 'matrixd run'."""
    server = cli.ControlServer
    monkeypatch.setattr(
        cli,
        "ControlServer",
        lambda port, *args: server(0 if port == control.DEFAULT_PORT else port, *args),
    )


@pytest.fixture(autouse=True)
def no_in_use_detection(monkeypatch):
    """Tests never depend on the real mic and camera."""
    monkeypatch.setattr(cli, "in_use_provider", lambda log: None)


@pytest.fixture(autouse=True)
def ignore_local_config(monkeypatch, tmp_path):
    """Tests never pick up a developer's untracked host/config.toml."""
    monkeypatch.setattr(cli, "LOCAL_CONFIG", tmp_path / "no-config.toml")


@pytest.fixture
def free_port():
    """A localhost port that nothing listens on."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def clock():
    return FakeClock()


@pytest.fixture
def board(clock):
    return FakeBoard(clock)


@pytest.fixture
def run(board, clock):
    def run(*argv, sleep=clock.sleep, **injected):
        return main(
            list(argv),
            clock=clock,
            sleep=sleep,
            list_ports=board.list_ports,
            open_port=board.open_port,
            **injected,
        )

    return run


@pytest.fixture
def make_port_info():
    return port_info


class TclError(Exception):
    pass


class FakeTk:
    """Runs the after() callbacks on the fake clock; closes after `frames`."""

    def __init__(self, clock, frames):
        self.clock = clock
        self.frames = frames
        self.shown = []
        self.pending = []
        self.on_close = None
        self.destroyed = False

    def title(self, text):
        pass

    def resizable(self, width, height):
        pass

    def protocol(self, name, func):
        assert name == "WM_DELETE_WINDOW"
        self.on_close = func

    def after(self, ms, func):
        self.pending.append((ms, func))

    def mainloop(self):
        while not self.destroyed:
            ms, func = self.pending.pop(0)
            self.clock.sleep(ms / 1000)
            if self.frames is not None and len(self.shown) >= self.frames:
                self.on_close()
            else:
                func()

    def destroy(self):
        assert not self.destroyed
        self.destroyed = True


class FakeLabel:
    def __init__(self, root, **options):
        self.root = root

    def pack(self):
        pass

    def configure(self, image):
        self.root.shown.append(image.image)


class FakePhotoImage:
    def __init__(self, image, master):
        self.image = image


@pytest.fixture
def fake_tk(monkeypatch, clock):
    """Installs a fake tkinter and ImageTk; set .frames to close the window."""
    tk = ModuleType("tkinter")
    tk.TclError = TclError
    tk.frames = None
    tk.roots = []

    def make_root():
        tk.roots.append(FakeTk(clock, tk.frames))
        return tk.roots[-1]

    tk.Tk = make_root
    tk.Label = FakeLabel
    image_tk = ModuleType("PIL.ImageTk")
    image_tk.PhotoImage = FakePhotoImage
    monkeypatch.setitem(sys.modules, "tkinter", tk)
    monkeypatch.setitem(sys.modules, "PIL.ImageTk", image_tk)
    monkeypatch.setattr(PIL, "ImageTk", image_tk, raising=False)
    return tk


GOLDEN_DIR = Path(__file__).resolve().parent / "golden"


def pytest_addoption(parser):
    parser.addoption(
        "--update-golden",
        action="store_true",
        help="rewrite the golden PNGs instead of comparing with them",
    )


def diff_image(actual, expected):
    """White where the images differ or only one has the pixel, else black."""
    size = tuple(map(max, actual.size, expected.size))
    # difference() covers only the overlap, so the rest of the canvas stays white.
    red, green, blue = ImageChops.difference(actual, expected).split()
    worst = ImageChops.lighter(ImageChops.lighter(red, green), blue)
    diff = Image.new("RGB", size, "white")
    diff.paste(worst.point(lambda value: 255 if value else 0))
    return diff


@pytest.fixture
def golden(request, tmp_path):
    """golden(image, name) compares image with golden/<name>.png.

    A mismatch or a missing golden fails, and leaves the images to look at in
    tmp_path. --update-golden writes the golden instead.
    """

    def check(image, name):
        path = GOLDEN_DIR / f"{name}.png"
        if request.config.getoption("--update-golden"):
            path.parent.mkdir(exist_ok=True)
            image.save(path)
            return
        actual = tmp_path / f"{name}.actual.png"
        if not path.exists():
            image.save(actual)
            pytest.fail(
                f"missing golden {path}\nactual: {actual}\n"
                "write it with: pytest --update-golden",
                pytrace=False,
            )
        with Image.open(path) as stored:
            expected = stored.convert("RGB")

        def key(im):
            return im.mode, im.size, im.tobytes()

        if key(image) == key(expected):
            return
        diff = tmp_path / f"{name}.diff.png"
        image.save(actual)
        diff_image(image.convert("RGB"), expected).save(diff)
        pytest.fail(
            f"image differs from golden {path}\nactual: {actual}\ndiff: {diff}",
            pytrace=False,
        )

    return check
