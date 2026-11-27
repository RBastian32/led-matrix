"""'matrixd snake': keys, the session, the terminal and the command."""

import io
import os
import signal
import socket
import stat
import sys
import tomllib
from pathlib import Path

import pytest
from matrixd import protocol
from matrixd.__main__ import main
from matrixd.control import ControlServer
from matrixd.render.canvas import pixels
from matrixd.snake import RIGHT, START_STEP_S, draw_over, load_best, save_best
from matrixd.snake_play import Session, Terminal, TerminalError, parse_keys

UP_KEY, DOWN_KEY, RIGHT_KEY, LEFT_KEY = b"\x1b[A", b"\x1b[B", b"\x1b[C", b"\x1b[D"


@pytest.mark.parametrize(
    "data, keys",
    [
        (UP_KEY, ["up"]),
        (DOWN_KEY + RIGHT_KEY + LEFT_KEY, ["down", "right", "left"]),
        (b"\x1bOA\x1bOD", ["up", "left"]),  # application cursor mode
        (b" \r\nqQ", ["space", "enter", "enter", "quit", "quit"]),
        (b"x\x1b[5~y", []),
        (b"\x1b[1;5A", []),  # Ctrl+arrow is not an arrow
        (b"\x1b\x1b[A", ["up"]),
    ],
)
def test_parse_keys(data, keys):
    assert parse_keys(data) == (keys, b"")


@pytest.mark.parametrize("cut", [1, 2])
def test_a_key_split_across_reads_is_kept(cut):
    keys, rest = parse_keys(b" " + UP_KEY[:cut])
    assert keys == ["space"]
    assert parse_keys(rest + UP_KEY[cut:]) == (["up"], b"")


@pytest.fixture
def path(tmp_path):
    return tmp_path / "best.json"


def session(path, seed=1):
    return Session(32, 16, seed, path)


def run_into_wall(s, now):
    for _ in range(40):
        now += START_STEP_S
        s.advance(now)
        if s.state == "over":
            return now
    raise AssertionError("never hit the wall")


def head(s):
    return s.game.body[0]


def test_waits_for_the_first_arrow(path):
    s = session(path)
    s.advance(0.0)
    s.advance(100.0)
    assert s.state == "ready"
    assert head(s) == (16, 8)
    s.key("up", 100.0)
    assert s.state == "playing"
    s.advance(100.0 + START_STEP_S)
    assert head(s) == (16, 7)


def test_steps_at_the_game_speed(path):
    s = session(path)
    s.game.food = (0, 0)
    s.key("right", 0.0)
    s.advance(START_STEP_S - 0.01)
    assert head(s) == (16, 8)
    s.advance(START_STEP_S)
    s.advance(START_STEP_S * 2)
    assert head(s) == (18, 8)


def test_a_stall_does_not_burst(path):
    s = session(path)
    s.game.food = (0, 0)
    s.key("right", 0.0)
    s.advance(30.0)
    assert head(s) == (17, 8)
    s.advance(30.01)
    assert head(s) == (17, 8)


def test_space_pauses_and_arrows_then_do_nothing(path):
    s = session(path)
    s.game.food = (0, 0)
    s.key("space", 0.0)  # starts
    assert s.state == "playing"
    s.key("space", 0.0)
    assert s.state == "paused"
    s.key("up", 1.0)
    s.advance(10.0)
    assert head(s) == (16, 8)
    s.key("space", 10.0)
    s.advance(10.0)  # a full step after the pause, not at once
    assert head(s) == (16, 8)
    s.advance(10.0 + START_STEP_S)
    assert head(s) == (17, 8)


def test_hold_stops_the_clock(path):
    s = session(path)
    s.game.food = (0, 0)
    s.key("right", 0.0)
    s.hold(5.0)
    s.advance(5.01)
    assert head(s) == (16, 8)


def test_enter_restarts_only_after_game_over(path):
    s = session(path)
    s.key("right", 0.0)
    s.advance(START_STEP_S)
    moved = head(s)
    s.key("enter", 0.2)
    assert head(s) == moved
    now = run_into_wall(s, 0.2)
    s.key("up", now)
    s.key("space", now)
    assert s.state == "over"
    s.key("enter", now)
    assert s.state == "ready"
    assert head(s) == (16, 8)
    assert s.game.direction == RIGHT
    assert s.game.score == 0


def test_game_over_saves_a_new_best_and_shows_it(path):
    s = session(path)
    s.game.food = (17, 8)
    s.key("right", 0.0)
    run_into_wall(s, 0.0)
    score = s.game.score
    assert score >= 1
    assert load_best(path) == score
    assert pixels(s.frame()) == pixels(draw_over(32, 16, score, score))
    text = s.text("connected")
    assert "GAME OVER" in text
    assert f"score {score}" in text
    assert f"best {score}" in text
    assert "new best" in text


def test_game_over_keeps_a_better_best(path):
    save_best(path, 100)
    s = session(path)
    s.key("right", 0.0)
    run_into_wall(s, 0.0)
    assert load_best(path) == 100
    assert pixels(s.frame()) == pixels(draw_over(32, 16, s.game.score, 100))
    assert "new best" not in s.text("")


def test_finishing_mid_game_keeps_the_score(path):
    s = session(path)
    s.game.food = (17, 8)
    s.key("right", 0.0)
    s.advance(START_STEP_S)
    s.key("quit", 1.0)
    assert s.quit
    s.finish()
    assert load_best(path) == 1


def test_an_unwritable_high_score_is_reported_not_fatal(tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("")
    s = session(blocker / "best.json")
    s.game.food = (17, 8)
    s.key("right", 0.0)
    run_into_wall(s, 0.0)
    assert "could not save" in s.text("")


def test_text_shows_controls_score_and_status(path):
    text = session(path).text("waiting for the matrix")
    for part in ("arrows", "space", "Enter", "q", "score 0", "best 0", "waiting"):
        assert part in text


class FakeTerminal:
    """Gives the scripted keys when the fake clock reaches their time."""

    def __init__(self, clock, script, limit=60.0):
        self.clock = clock
        self.start = clock()
        self.script = list(script)  # (seconds in, bytes or None for EOF)
        self.limit = limit
        self.written = []
        self.entered = self.exited = False
        self.on_read = lambda into: None

    def __enter__(self):
        self.entered = True
        return self

    def __exit__(self, *exc):
        self.exited = True

    def read(self, timeout):
        self.clock.sleep(max(timeout, 0.001))
        into = self.clock() - self.start
        assert into < self.limit, "the game never quit"
        self.on_read(into)
        if self.script and into >= self.script[0][0]:
            return self.script.pop(0)[1]
        return b""

    def write(self, text):
        self.written.append(text)


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class CornerFood:
    """Puts every food in the first free cell, out of the way."""

    def choice(self, cells):
        return cells[0]


@pytest.fixture(autouse=True)
def food(monkeypatch):
    monkeypatch.setattr("matrixd.snake_play.Random", lambda seed: CornerFood())


@pytest.fixture
def config(tmp_path):
    path = tmp_path / "c.toml"
    path.write_text(
        f"control_port = {free_port()}\nbrightness = 30\n"
        "[panel]\nwidth = 32\nheight = 16\n"
    )
    return str(path)


@pytest.fixture
def snake(board, clock, config, path):
    def snake(terminal, *argv):
        return main(
            ["snake", "--config", config, *argv],
            clock=clock,
            sleep=clock.sleep,
            list_ports=board.list_ports,
            open_port=board.open_port,
            open_terminal=lambda: terminal,
            highscore=path,
        )

    return snake


def frames(board):
    return board.payloads(protocol.TYPE_FRAME)


def test_plays_on_the_panel_and_quits(snake, board, clock, path, capsys):
    terminal = FakeTerminal(clock, [(0.5, UP_KEY), (5.0, b"q")])
    assert snake(terminal) == 0
    assert board.payloads(protocol.TYPE_BRIGHTNESS) == [bytes([30])]
    # Eight steps up reach the wall; then the score screen.
    assert len(set(frames(board))) >= 9
    assert frames(board)[-1] == protocol.pack_frame(
        pixels(draw_over(32, 16, 0, load_best(path)))
    )
    assert any("GAME OVER" in text for text in terminal.written)
    assert terminal.entered and terminal.exited
    assert board.ports[-1].closed
    assert "score 0" in capsys.readouterr().out


def test_ctrl_c_quits_and_restores(snake, board, clock):
    before = signal.getsignal(signal.SIGINT)
    terminal = FakeTerminal(clock, [])
    terminal.on_read = lambda into: into > 1 and signal.raise_signal(signal.SIGINT)
    assert snake(terminal) == 0
    assert terminal.exited
    assert board.ports[-1].closed
    assert signal.getsignal(signal.SIGINT) is before


@pytest.mark.skipif(not hasattr(signal, "SIGHUP"), reason="no SIGHUP")
def test_a_closed_window_keeps_the_score(snake, board, clock, path, monkeypatch):
    monkeypatch.setattr("matrixd.snake_play.Random", lambda seed: AheadFood())
    terminal = FakeTerminal(clock, [(0.5, RIGHT_KEY)])
    terminal.on_read = lambda into: into > 1.0 and signal.raise_signal(signal.SIGHUP)

    def gone(text):
        raise OSError("terminal is gone")

    terminal.write = gone
    assert snake(terminal) == 0
    assert load_best(path) == 1


class AheadFood:
    """Puts the first food just right of the head."""

    def __init__(self):
        self.first = True

    def choice(self, cells):
        if self.first:
            self.first = False
            return (17, 8)
        return cells[0]


def test_end_of_input_quits(snake, clock):
    assert snake(FakeTerminal(clock, [(0.2, None)])) == 0


def test_waits_for_the_board_before_moving(snake, board, clock):
    board.plugged = False
    terminal = FakeTerminal(clock, [(0.1, DOWN_KEY), (5.5, b"q")])
    terminal.on_read = lambda into: into > 5 and setattr(board, "plugged", True)
    assert snake(terminal) == 0
    assert any("waiting for the matrix" in text for text in terminal.written)
    assert not any("GAME OVER" in text for text in terminal.written)


def test_takes_the_port_from_a_running_daemon(snake, board, clock, config, monkeypatch):
    events = []

    class Lease:
        def close(self):
            events.append(("lease closed", board.ports[-1].closed))

    def request_release(port):
        events.append(("asked", len(board.opened)))
        return Lease()

    monkeypatch.setattr("matrixd.snake_play.request_release", request_release)
    assert snake(FakeTerminal(clock, [(0.5, b"q")])) == 0
    # Asked before opening the port; let go only after closing it.
    assert events == [("asked", 0), ("lease closed", True)]


def test_a_daemon_that_does_not_answer_is_an_error(
    snake, board, clock, config, monkeypatch, capsys
):
    monkeypatch.setattr("matrixd.control.RELEASE_TIMEOUT_S", 0.05)
    with Path(config).open("rb") as f:
        port = tomllib.load(f)["control_port"]
    terminal = FakeTerminal(clock, [])
    with socket.socket() as mute:
        mute.bind(("127.0.0.1", port))
        mute.listen()
        assert snake(terminal) == 1
    assert board.opened == []
    assert not terminal.entered
    assert "matrixd snake:" in capsys.readouterr().err


def test_no_terminal_is_a_usage_error(board, config, path, capsys):
    def no_terminal():
        raise TerminalError("needs a terminal")

    argv = ["snake", "--config", config]
    assert main(argv, open_terminal=no_terminal, highscore=path) == 2
    assert "needs a terminal" in capsys.readouterr().err


def test_sim_plays_in_a_window_without_a_board(
    snake, board, clock, fake_tk, monkeypatch
):
    def never(port):
        raise AssertionError("sim must leave the daemon alone")

    monkeypatch.setattr("matrixd.snake_play.request_release", never)
    terminal = FakeTerminal(clock, [(0.5, UP_KEY), (3.0, b"q")])
    assert snake(terminal, "--sim", "--scale", "2") == 0
    shown = fake_tk.roots[0].shown
    assert shown[0].size == (64, 32)
    assert len({image.tobytes() for image in shown}) > 5
    assert fake_tk.roots[0].destroyed
    assert board.opened == []
    assert terminal.exited


def test_sim_closing_the_window_ends_the_game(snake, clock, fake_tk):
    fake_tk.frames = 5
    terminal = FakeTerminal(clock, [])
    assert snake(terminal, "--sim") == 0
    assert terminal.exited


def test_sim_scale_too_large_is_a_usage_error(snake, clock):
    with pytest.raises(SystemExit) as exit_:
        snake(FakeTerminal(clock, []), "--sim", "--scale", "100000")
    assert exit_.value.code == 2


def test_the_default_high_score_file_is_outside_the_repo():
    from matrixd.snake_play import DEFAULT_HIGHSCORE

    repo = Path(__file__).parents[3]
    assert not DEFAULT_HIGHSCORE.is_relative_to(repo)
    assert DEFAULT_HIGHSCORE.is_relative_to(Path.home())


def test_the_launcher_is_executable_and_runs_snake():
    script = Path(__file__).parents[2] / "snake.command"
    if sys.platform != "win32":
        assert script.stat().st_mode & stat.S_IXUSR
    assert "matrixd snake" in script.read_text()
    assert b"\r" not in script.read_bytes()


@pytest.mark.skipif(sys.platform == "win32", reason="no pty")
def test_terminal_reads_keys_and_restores_the_tty():
    import pty
    import termios

    leader, follower = pty.openpty()
    try:
        with open(follower, "r", closefd=False) as stdin:
            out = io.StringIO()
            before = termios.tcgetattr(follower)
            with Terminal(stdin, out) as terminal:
                during = termios.tcgetattr(follower)
                assert not during[3] & (termios.ICANON | termios.ECHO)
                assert during[3] & termios.ISIG  # Ctrl+C still signals
                assert terminal.read(0.01) == b""
                os.write(leader, UP_KEY)
                assert terminal.read(1.0) == UP_KEY
                terminal.write("hello")
            after = termios.tcgetattr(follower)
            after[3] &= ~getattr(termios, "PENDIN", 0)  # macOS sets it itself
            assert after == before
    finally:
        os.close(leader)
        os.close(follower)
    shown = out.getvalue()
    assert shown.startswith("\x1b[?1049h")  # its own screen
    assert shown.endswith("\x1b[?25h\x1b[?1049l")  # cursor back, screen back
    assert "hello" in shown


def test_terminal_refuses_a_pipe(tmp_path):
    file = tmp_path / "f"
    file.write_text("")
    with file.open() as stdin, pytest.raises(TerminalError):
        Terminal(stdin, io.StringIO())


def test_run_still_works_when_its_control_port_is_taken(board, clock, tmp_path, capsys):
    other = ControlServer(0, print)
    port = other.port
    config = tmp_path / "c.toml"
    config.write_text(f"control_port = {port}\n[panel]\nwidth = 32\nheight = 16\n")

    def sleep(seconds):
        clock.sleep(seconds)
        if board.payloads(protocol.TYPE_FRAME):
            raise KeyboardInterrupt

    try:
        assert (
            main(
                ["run", "--config", str(config)],
                clock=clock,
                sleep=sleep,
                list_ports=board.list_ports,
                open_port=board.open_port,
            )
            == 0
        )
    finally:
        other.close()
    assert str(port) in capsys.readouterr().err
    assert frames(board)
