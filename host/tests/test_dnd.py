"""The do-not-disturb sign: ON AIR from mic or camera use, BUSY from a toggle."""

import socket
import threading
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from matrixd import protocol
from matrixd.control import ControlError, ControlServer, request_busy_toggle
from matrixd.dnd import BUSY, ON_AIR, DoNotDisturb, draw_sign
from matrixd.render.canvas import pixels
from matrixd.scheduler import Rotation, build_entries

NOW = datetime(2026, 11, 27, 20, tzinfo=UTC)


def game(away="PHI", home="DAL", away_score=21, home_score=17, **changes):
    return {
        "id": f"{away}-{home}",
        "kickoff": NOW,
        "state": "in",
        "away": {"abbr": away, "score": away_score},
        "home": {"abbr": home, "score": home_score},
        "period": 3,
        "clock": "7:42",
    } | changes


GAME = game()
SCORED = game(away_score=27)  # the favorite's touchdown
OTHER_GAME = game("KC", "BUF", 28, 3)
OTHER_SCORED = game("KC", "BUF", 35, 3)


def write_config(tmp_path, top, rotation=""):
    path = tmp_path / "c.toml"
    path.write_text(
        f"{top}\n[panel]\nwidth = 32\nheight = 16\n[rotation]\n{rotation}\n"
    )
    return str(path)


def connect(server, data):
    client = socket.create_connection(("127.0.0.1", server.address[1]), timeout=2)
    client.sendall(data)
    return client


def poll_until(server, done):
    """Polls until done(whether the serial port is lent out)."""
    for _ in range(200):
        if done(server.poll(ignore)):
            return
        threading.Event().wait(0.005)
    raise AssertionError("never happened")


class FakeDetector:
    def __init__(self):
        self.mic = self.camera = False

    def fetch(self):
        return {"mic": self.mic, "camera": self.camera}


@pytest.fixture
def detector():
    return FakeDetector()


@pytest.fixture
def dnd(detector):
    return DoNotDisturb(detector)


def test_no_sign_by_default(dnd):
    assert dnd.sign() is None


@pytest.mark.parametrize("device", ["mic", "camera"])
def test_on_air_while_a_device_is_in_use(dnd, detector, device):
    setattr(detector, device, True)
    assert dnd.sign() == ON_AIR
    setattr(detector, device, False)
    assert dnd.sign() is None


def test_busy_is_toggled(dnd):
    assert dnd.toggle_busy() is True
    assert dnd.sign() == BUSY
    assert dnd.toggle_busy() is False
    assert dnd.sign() is None


def test_on_air_wins_over_busy(dnd, detector):
    dnd.toggle_busy()
    detector.mic = True
    assert dnd.sign() == ON_AIR
    detector.mic = False
    assert dnd.sign() == BUSY


def test_busy_works_without_a_detector():
    dnd = DoNotDisturb(None)
    assert dnd.sign() is None
    dnd.toggle_busy()
    assert dnd.sign() == BUSY


def test_a_detector_with_no_reading_shows_nothing():
    assert DoNotDisturb(SimpleNamespace(fetch=dict)).sign() is None


@pytest.mark.parametrize("kind", [ON_AIR, BUSY])
def test_sign_golden(kind, golden):
    golden(draw_sign(kind, 32, 16), f"dnd_{kind}")


def sign_bytes(kind):
    return draw_sign(kind, 32, 16).tobytes()


def rotation_with(sign, first=GAME):
    provider = SimpleNamespace(stale=False, games=[first])
    provider.fetch = lambda: {"games": provider.games}
    entries = build_entries(["clock"], {}, 24, print, nfl_team="PHI")
    providers = {"nfl_scoreboard": provider}
    rotation = Rotation(entries, providers, 32, 16, lambda _: NOW, print, sign=sign)
    return rotation, provider


def plain_frame(shown, elapsed=0):
    """What a rotation that never had a sign shows for `game`."""
    return rotation_with(lambda: None, shown)[0].render(elapsed).tobytes()


@pytest.mark.parametrize("kind", [ON_AIR, BUSY])
def test_the_sign_replaces_the_live_takeover_and_it_resumes(kind):
    shown = [None]
    rotation, _ = rotation_with(lambda: shown[0])
    assert rotation.render(0).tobytes() == plain_frame(GAME)
    shown[0] = kind
    assert rotation.render(1).tobytes() == sign_bytes(kind)
    assert rotation.render(100).tobytes() == sign_bytes(kind)
    shown[0] = None
    assert rotation.render(101).tobytes() == plain_frame(GAME)


def test_a_score_behind_the_sign_is_never_celebrated(dnd, detector):
    rotation, provider = rotation_with(dnd.sign)
    rotation.render(0)
    detector.camera = True
    provider.games = [SCORED]
    assert rotation.render(1).tobytes() == sign_bytes(ON_AIR)
    assert not rotation.celebrating
    detector.camera = False
    assert rotation.render(2).tobytes() == plain_frame(SCORED)
    assert not rotation.celebrating


def test_the_sign_ends_a_running_celebration_for_good(dnd):
    rotation, provider = rotation_with(dnd.sign)
    rotation.render(0)
    provider.games = [SCORED]
    rotation.render(1)
    assert rotation.celebrating
    dnd.toggle_busy()
    assert rotation.render(1.1).tobytes() == sign_bytes(BUSY)
    assert not rotation.celebrating
    dnd.toggle_busy()
    assert rotation.render(1.2).tobytes() == plain_frame(SCORED)
    assert not rotation.celebrating


def test_a_score_after_the_sign_is_celebrated_again(dnd):
    rotation, provider = rotation_with(dnd.sign)
    rotation.render(0)
    dnd.toggle_busy()
    rotation.render(1)
    dnd.toggle_busy()
    rotation.render(2)
    provider.games = [SCORED]
    rotation.render(3)
    assert rotation.celebrating


def test_a_walk_off_behind_the_sign_leaves_only_the_final(dnd):
    rotation, provider = rotation_with(dnd.sign)
    rotation.render(0)
    dnd.toggle_busy()
    provider.games = [game(away_score=24, state="post")]
    assert rotation.render(1).tobytes() == sign_bytes(BUSY)
    dnd.toggle_busy()
    rotation.render(2)
    assert not rotation.celebrating


def test_a_league_flash_behind_the_sign_is_never_shown(dnd):
    rotation, provider = rotation_with(dnd.sign, OTHER_GAME)
    rotation.render(0)
    dnd.toggle_busy()
    provider.games = [OTHER_SCORED]
    assert rotation.render(1).tobytes() == sign_bytes(BUSY)
    assert not rotation.celebrating
    dnd.toggle_busy()
    assert rotation.render(2).tobytes() == plain_frame(OTHER_SCORED)
    assert not rotation.celebrating


# The 'matrixd busy' command and run's control port.


def ignore():
    pass


@pytest.fixture
def busy_server():
    """A control server with a BUSY switch, polled on its own thread."""
    dnd = DoNotDisturb(None)
    server = ControlServer(0, print, dnd.toggle_busy)
    stop = threading.Event()

    def serve():
        while not stop.is_set():
            server.poll(ignore)
            stop.wait(0.005)

    thread = threading.Thread(target=serve)
    thread.start()
    yield SimpleNamespace(port=server.address[1], dnd=dnd)
    stop.set()
    thread.join()
    server.close()


def test_each_request_toggles_once(busy_server):
    assert request_busy_toggle(busy_server.port) is True
    assert busy_server.dnd.sign() == BUSY
    assert request_busy_toggle(busy_server.port) is False
    assert busy_server.dnd.sign() is None


def test_a_busy_request_does_not_borrow_the_serial_port():
    server = ControlServer(0, print, DoNotDisturb(None).toggle_busy)
    released = []
    client = connect(server, b"busy\n")
    client.settimeout(2)
    for _ in range(200):
        assert server.poll(lambda: released.append(1)) is False
    assert client.recv(100) == b"busy on\n"
    assert client.recv(100) == b""
    assert released == []
    client.close()
    server.close()


def test_a_split_busy_request_still_works():
    dnd = DoNotDisturb(None)
    server = ControlServer(0, print, dnd.toggle_busy)
    client = connect(server, b"bu")
    for _ in range(5):
        server.poll(ignore)
    assert dnd.sign() is None
    client.sendall(b"sy\n")
    poll_until(server, lambda lent: dnd.sign())
    assert dnd.sign() == BUSY
    client.close()
    server.close()


def test_the_serial_port_is_still_lent_while_busy():
    dnd = DoNotDisturb(None)
    server = ControlServer(0, print, dnd.toggle_busy)
    dnd.toggle_busy()
    client = connect(server, b"release\n")
    poll_until(server, lambda lent: lent)
    client.close()
    poll_until(server, lambda lent: not lent)
    server.close()


def test_toggle_without_a_daemon_returns_none(free_port):
    assert request_busy_toggle(free_port) is None


def test_toggle_fails_on_a_program_that_does_not_answer():
    with socket.socket() as mute:
        mute.bind(("127.0.0.1", 0))
        mute.listen()
        with pytest.raises(ControlError):
            request_busy_toggle(mute.getsockname()[1], timeout=0.05)


def test_busy_command_says_what_the_sign_is(run, busy_server, tmp_path, capsys):
    config = write_config(tmp_path, f"control_port = {busy_server.port}")
    assert run("busy", "--config", config) == 0
    assert capsys.readouterr().out == "BUSY sign on\n"
    assert run("busy", "--config", config) == 0
    assert capsys.readouterr().out == "BUSY sign off\n"


def test_busy_command_without_run_fails(run, free_port, tmp_path, capsys):
    config = write_config(tmp_path, f"control_port = {free_port}")
    assert run("busy", "--config", config) == 1
    assert "not running" in capsys.readouterr().err


def test_run_shows_the_signs_and_lends_the_port_over_them(
    run, board, clock, free_port, detector, tmp_path
):
    config = write_config(
        tmp_path, f"control_port = {free_port}", 'screens = ["clock"]'
    )
    state = {"ticks": 0, "phase": "start", "since": 0, "client": None}
    frames = {}

    def shown():
        return board.payloads(protocol.TYPE_FRAME)[-1]

    def next_phase(phase, client=None):
        state.update(phase=phase, since=state["ticks"], client=client)

    def ask(request):
        client = socket.create_connection(("127.0.0.1", free_port), timeout=2)
        client.sendall(request)
        client.setblocking(False)
        return client

    def reply():
        try:
            return state["client"].recv(100)
        except BlockingIOError:
            return None

    def sleep(seconds):
        clock.sleep(seconds)
        state["ticks"] += 1
        assert state["ticks"] < 2000, state["phase"]
        phase, waited = state["phase"], state["ticks"] - state["since"]
        if phase == "start" and waited == 5:
            next_phase("toggle", ask(b"busy\n"))
        elif phase == "toggle" and (answer := reply()) is not None:
            assert answer == b"busy on\n"
            state["client"].close()
            next_phase("busy")
        elif phase == "busy" and waited == 3:
            frames["busy"] = shown()
            detector.mic = True
            next_phase("on_air")
        elif phase == "on_air" and waited == 3:
            frames["on_air"] = shown()
            next_phase("asked", ask(b"release\n"))
        elif phase == "asked" and reply() is not None:
            frames["written"] = len(board.packets)
            next_phase("lent", state["client"])
        elif phase == "lent" and waited == 20:
            frames["quiet"] = len(board.packets) == frames["written"]
            state["client"].close()
            next_phase("back")
        elif phase == "back" and waited == 20:
            frames["back"] = shown()
            raise KeyboardInterrupt

    providers = {"in_use": detector}
    assert run("run", "--config", config, sleep=sleep, providers=providers) == 0

    def payload(kind):
        return protocol.pack_frame(pixels(draw_sign(kind, 32, 16)))

    assert frames["busy"] == payload(BUSY)
    assert frames["on_air"] == payload(ON_AIR)
    assert frames["quiet"]  # a game gets the panel, sign or not
    assert frames["back"] == payload(ON_AIR)
