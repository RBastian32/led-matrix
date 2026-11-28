"""The localhost socket that makes 'matrixd run' lend out the serial port."""

import socket
import threading
from types import SimpleNamespace

import pytest
from matrixd import protocol
from matrixd.__main__ import load_settings
from matrixd.control import (
    ControlError,
    ControlServer,
    request_busy_toggle,
    request_release,
)
from matrixd.dnd import BUSY, ON_AIR, DoNotDisturb, draw_sign
from matrixd.render.canvas import pixels


@pytest.fixture
def logs():
    return []


@pytest.fixture
def server(logs):
    server = ControlServer(0, logs.append)
    yield server
    server.close()


def connect(server, data=b"release\n"):
    client = socket.create_connection(("127.0.0.1", server.address[1]), timeout=2)
    client.sendall(data)
    return client


def poll_until(server, held, release=lambda: None):
    for _ in range(200):
        if server.poll(release) == held:
            return
        threading.Event().wait(0.005)
    raise AssertionError(f"never became held={held}")


def test_listens_on_localhost_only(server):
    assert server.address[0] == "127.0.0.1"


def test_not_held_with_no_client(server):
    assert server.poll(lambda: None) is False


def test_releases_before_it_says_so_and_resumes_on_close(server):
    events = []

    def release():
        client.setblocking(False)
        with pytest.raises(BlockingIOError):  # nothing sent yet
            client.recv(100)
        events.append("released")

    client = connect(server)
    poll_until(server, True, release)
    client.settimeout(2)
    assert client.recv(100) == b"released\n"
    assert events == ["released"]
    assert server.poll(release) is True
    assert events == ["released"]  # once per client
    client.close()
    poll_until(server, False)


def test_a_request_split_in_two_still_works(server):
    client = connect(server, b"rele")
    for _ in range(5):
        assert server.poll(lambda: None) is False
    client.sendall(b"ase\n")
    poll_until(server, True)
    client.close()


@pytest.mark.parametrize(
    "data", [b"POST / HTTP/1.1\r\n\r\nrelease\n", b"x" * 500, b"hello\n"]
)
def test_anything_else_is_dropped_without_releasing(server, data):
    released = []
    client = connect(server, data)
    for _ in range(20):
        assert server.poll(lambda: released.append(1)) is False
        threading.Event().wait(0.002)
    assert released == []
    try:
        assert client.recv(100) == b""
    except ConnectionResetError:
        pass
    client.close()


def test_a_client_that_asks_for_nothing_holds_nothing(server):
    client = connect(server, b"")
    for _ in range(5):
        assert server.poll(lambda: None) is False
    client.close()
    assert server.poll(lambda: None) is False


def test_held_until_the_last_client_leaves(server):
    first, second = connect(server), connect(server)
    poll_until(server, True)
    first.close()
    for _ in range(10):
        assert server.poll(lambda: None) is True
    second.close()
    poll_until(server, False)


def test_a_taken_port_is_logged_not_fatal(server, logs):
    other = ControlServer(server.address[1], logs.append)
    assert other.poll(lambda: None) is False
    other.close()
    assert len(logs) == 1
    assert str(server.address[1]) in logs[0]


def test_request_release_without_a_daemon_returns_none(free_port):
    assert request_release(free_port) is None


def test_request_release_waits_for_the_answer(server):
    stop = threading.Event()

    def serve():
        while not stop.is_set():
            server.poll(lambda: None)
            stop.wait(0.005)

    thread = threading.Thread(target=serve)
    thread.start()
    try:
        lease = request_release(server.address[1])
        assert lease is not None
        lease.close()
    finally:
        stop.set()
        thread.join()
    poll_until(server, False)


def test_request_release_fails_when_nothing_answers():
    with socket.socket() as mute:
        mute.bind(("127.0.0.1", 0))
        mute.listen()
        with pytest.raises(ControlError):
            request_release(mute.getsockname()[1], timeout=0.05)


@pytest.mark.parametrize("answer", [b"", b"HTTP/1.1 400 Bad Request\r\n"])
def test_request_release_fails_on_another_program(answer):
    with socket.socket() as other:
        other.bind(("127.0.0.1", 0))
        other.listen()

        def serve():
            conn, _ = other.accept()
            with conn:
                conn.recv(100)
                conn.sendall(answer)

        thread = threading.Thread(target=serve)
        thread.start()
        with pytest.raises(ControlError):
            request_release(other.getsockname()[1], timeout=2)
        thread.join()


def write_config(tmp_path, top="", rotation=""):
    path = tmp_path / "c.toml"
    path.write_text(
        f"{top}\n[panel]\nwidth = 32\nheight = 16\n[rotation]\n{rotation}\n"
    )
    return str(path)


def test_control_port_comes_from_the_config(tmp_path):
    assert load_settings(write_config(tmp_path))["control_port"] == 7337
    config = write_config(tmp_path, "control_port = 9000")
    assert load_settings(config)["control_port"] == 9000


@pytest.mark.parametrize("value", ["0", "70000", '"7337"', "true"])
def test_a_bad_control_port_is_a_config_error(tmp_path, value):
    config = write_config(tmp_path, f"control_port = {value}")
    with pytest.raises(ValueError, match="control_port"):
        load_settings(config)


def test_run_releases_the_port_and_resumes(run, board, clock, free_port, tmp_path):
    port = free_port
    config = write_config(tmp_path, f"control_port = {port}", 'screens = ["clock"]')
    state = {"client": None, "ticks": 0, "phase": "before", "since": 0}
    seen = {}

    def sleep(seconds):
        clock.sleep(seconds)
        state["ticks"] += 1
        assert state["ticks"] < 2000, state["phase"]
        client = state["client"]
        if state["phase"] == "before" and state["ticks"] == 20:
            client = socket.create_connection(("127.0.0.1", port), timeout=2)
            client.sendall(b"release\n")
            client.setblocking(False)
            state.update(client=client, phase="asked")
        elif state["phase"] == "asked":
            try:
                assert client.recv(100) == b"released\n"
            except BlockingIOError:
                return
            seen["closed"] = board.ports[-1].closed
            seen["packets"] = len(board.packets)
            state.update(phase="held", since=state["ticks"])
        elif state["phase"] == "held" and state["ticks"] == state["since"] + 50:
            seen["quiet"] = len(board.packets) == seen["packets"]
            seen["opened"] = len(board.opened)
            client.close()  # as when the game exits, crashes or is closed
            state.update(phase="back", since=state["ticks"])
        elif state["phase"] == "back" and state["ticks"] == state["since"] + 50:
            raise KeyboardInterrupt

    assert run("run", "--config", config, sleep=sleep) == 0
    assert seen["closed"]
    assert seen["quiet"]  # nothing written while the game has the port
    assert seen["opened"] == 1
    assert len(board.opened) == 2
    assert protocol.TYPE_FRAME in board.types()[seen["packets"] :]
    # The server stops listening when run ends.
    assert request_release(port) is None


# The BUSY toggle: 'matrixd busy' and run's side of it.


@pytest.fixture
def switch():
    return DoNotDisturb(None)


@pytest.fixture
def busy_server(switch, logs):
    """A control server with a BUSY switch."""
    server = ControlServer(0, logs.append, switch.toggle_busy)
    yield server
    server.close()


@pytest.fixture
def serving(busy_server):
    """busy_server, polled on its own thread; its port."""
    stop = threading.Event()

    def serve():
        while not stop.is_set():
            busy_server.poll(lambda: None)
            stop.wait(0.005)

    thread = threading.Thread(target=serve)
    thread.start()
    yield busy_server.address[1]
    stop.set()
    thread.join()


def answer(server, client, release=lambda: None):
    """Polls until `client` gets a reply."""
    client.setblocking(False)
    for _ in range(200):
        server.poll(release)
        try:
            return client.recv(100)
        except BlockingIOError:
            threading.Event().wait(0.005)
    raise AssertionError("no reply")


def test_each_request_toggles_once(serving, switch):
    assert request_busy_toggle(serving) is True
    assert switch.sign() == BUSY
    assert request_busy_toggle(serving) is False
    assert switch.sign() is None


def test_a_busy_request_does_not_borrow_the_serial_port(busy_server):
    released = []
    client = connect(busy_server, b"busy\n")
    reply = answer(busy_server, client, lambda: released.append(1))
    assert reply == b"busy on\n"
    client.settimeout(2)  # the close can arrive after the reply
    assert client.recv(100) == b""
    assert busy_server.poll(lambda: released.append(1)) is False
    assert released == []
    client.close()


def test_a_split_busy_request_still_works(busy_server, switch):
    client = connect(busy_server, b"bu")
    for _ in range(5):
        busy_server.poll(lambda: None)
    assert switch.sign() is None
    client.sendall(b"sy\n")
    assert answer(busy_server, client) == b"busy on\n"
    client.close()


def test_the_serial_port_is_still_lent_while_busy(busy_server, switch):
    switch.toggle_busy()
    client = connect(busy_server)
    poll_until(busy_server, True)
    client.close()
    poll_until(busy_server, False)


def test_toggle_without_a_daemon_returns_none(free_port):
    assert request_busy_toggle(free_port) is None


def test_toggle_fails_on_a_program_that_does_not_answer():
    with socket.socket() as mute:
        mute.bind(("127.0.0.1", 0))
        mute.listen()
        with pytest.raises(ControlError):
            request_busy_toggle(mute.getsockname()[1], timeout=0.05)


def test_busy_command_says_what_the_sign_is(run, serving, tmp_path, capsys):
    config = write_config(tmp_path, f"control_port = {serving}")
    assert run("busy", "--config", config) == 0
    assert capsys.readouterr().out == "BUSY sign on\n"
    assert run("busy", "--config", config) == 0
    assert capsys.readouterr().out == "BUSY sign off\n"


def test_busy_command_without_run_fails(run, free_port, tmp_path, capsys):
    config = write_config(tmp_path, f"control_port = {free_port}")
    assert run("busy", "--config", config) == 1
    assert "not running" in capsys.readouterr().err


def test_run_shows_the_signs_and_lends_the_port_over_them(
    run, board, clock, free_port, tmp_path
):
    used = {"mic": False}
    detector = SimpleNamespace(fetch=lambda: used)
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
            used["mic"] = True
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
