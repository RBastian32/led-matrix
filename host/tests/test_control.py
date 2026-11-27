"""The localhost socket that makes 'matrixd run' lend out the serial port."""

import socket
import threading
from pathlib import Path

import pytest
from matrixd import protocol
from matrixd.__main__ import load_settings, main
from matrixd.control import ControlError, ControlServer, request_release


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def logs():
    return []


@pytest.fixture
def server(logs):
    server = ControlServer(0, logs.append)
    yield server
    server.close()


def connect(server, data=b"release\n"):
    client = socket.create_connection(("127.0.0.1", server.port), timeout=2)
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
    other = ControlServer(server.port, logs.append)
    assert other.poll(lambda: None) is False
    other.close()
    assert len(logs) == 1
    assert str(server.port) in logs[0]


def test_request_release_without_a_daemon_returns_none():
    assert request_release(free_port()) is None


def test_request_release_waits_for_the_answer(server):
    stop = threading.Event()

    def serve():
        while not stop.is_set():
            server.poll(lambda: None)
            stop.wait(0.005)

    thread = threading.Thread(target=serve)
    thread.start()
    try:
        lease = request_release(server.port)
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


def write_config(tmp_path, top=""):
    path = tmp_path / "c.toml"
    path.write_text(f"{top}\n[panel]\nwidth = 32\nheight = 16\n[rotation]\n")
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


def test_run_releases_the_port_and_resumes(board, clock, tmp_path, capsys):
    port = free_port()
    config = write_config(tmp_path, f"control_port = {port}")
    Path(config).write_text(Path(config).read_text() + 'screens = ["clock"]\n')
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

    assert (
        main(
            ["run", "--config", config],
            clock=clock,
            sleep=sleep,
            list_ports=board.list_ports,
            open_port=board.open_port,
        )
        == 0
    )
    assert seen["closed"]
    assert seen["quiet"]  # nothing written while the game has the port
    assert seen["opened"] == 1
    assert len(board.opened) == 2
    assert protocol.TYPE_FRAME in board.types()[seen["packets"] :]
    # The server stops listening when run ends.
    assert request_release(port) is None
