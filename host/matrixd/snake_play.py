"""matrixd snake: play Snake on the panel with the keys of this terminal."""

import argparse
import contextlib
import io
import os
import select
import signal
import sys
from collections.abc import Callable
from pathlib import Path
from random import Random

from PIL import Image

from matrixd import protocol
from matrixd.control import ControlError, request_release
from matrixd.render.canvas import pixels
from matrixd.sim import show_window
from matrixd.snake import (
    DOWN,
    LEFT,
    RIGHT,
    UP,
    Game,
    draw,
    draw_over,
    load_best,
    save_best,
)
from matrixd.transport import Transport

DEFAULT_HIGHSCORE = Path.home() / ".matrixd" / "snake_highscore.json"
TICK_S = 0.02  # the longest wait between two looks at the panel and the keys
SIM_FPS = 30

DIRECTIONS = {"up": UP, "down": DOWN, "left": LEFT, "right": RIGHT}
_ARROWS = {b"A": "up", b"B": "down", b"C": "right", b"D": "left"}
_KEYS = {b" ": "space", b"\r": "enter", b"\n": "enter", b"q": "quit", b"Q": "quit"}


def parse_keys(data: bytes) -> tuple[list[str], bytes]:
    """The keys in terminal input, and the start of an unfinished sequence."""
    keys = []
    i = 0
    while i < len(data):
        if data[i : i + 1] != b"\x1b":
            if key := _KEYS.get(data[i : i + 1]):
                keys.append(key)
            i += 1
            continue
        if i + 1 == len(data):
            return keys, data[i:]
        if data[i + 1 : i + 2] not in (b"[", b"O"):
            i += 1
            continue
        end = i + 2
        while end < len(data) and not 0x40 <= data[end] <= 0x7E:
            end += 1
        if end == len(data):
            return keys, data[i:]
        # With parameters it is a modified arrow, or another key.
        if end == i + 2 and (key := _ARROWS.get(data[end : end + 1])):
            keys.append(key)
        i = end + 1
    return keys, b""


class Session:
    """Games one after another: keys and time in, frames and text out.

    A game is "ready" until the first arrow or space, then "playing" or
    "paused", and "over" until Enter starts the next one.
    """

    def __init__(
        self, width: int, height: int, seed: int | None, highscore: Path
    ) -> None:
        self._size = (width, height)
        self._rng = Random(seed)
        self._path = highscore
        self.best = load_best(highscore)
        self.quit = False
        self.error: str | None = None
        self._new_game()

    def _new_game(self) -> None:
        self.game = Game(*self._size, self._rng)
        self.state = "ready"
        self._new_best = False
        self._due = 0.0  # when the next step is

    def key(self, name: str, now: float) -> None:
        if name == "quit":
            self.quit = True
        elif self.state == "over":
            if name == "enter":
                self._new_game()
        elif name == "space":
            if self.state == "playing":
                self.state = "paused"
            else:
                self._start(now)
        elif name in DIRECTIONS and self.state != "paused":
            self.game.turn(DIRECTIONS[name])
            if self.state == "ready":
                self._start(now)

    def _start(self, now: float) -> None:
        self.state = "playing"
        self.hold(now)

    def hold(self, now: float) -> None:
        """Puts the next step a whole step from now."""
        self._due = now + self.game.step_seconds

    def wait(self, now: float) -> float:
        """How long the caller may sleep before it should look again."""
        if self.state != "playing":
            return TICK_S
        return min(TICK_S, max(0.0, self._due - now))

    def advance(self, now: float) -> None:
        """Takes the step that is due, if one is."""
        # The margin absorbs float error in summed step times.
        if self.state != "playing" or now + 1e-6 < self._due:
            return
        self.game.step()
        if self.game.over:
            self.state = "over"
            self.finish()
            return
        self._due += self.game.step_seconds
        if self._due <= now:  # Fell behind: do not rush to catch up.
            self.hold(now)

    def finish(self) -> None:
        """Saves the score if it beats the high score."""
        if self.game.score <= self.best:
            return
        self.best = self.game.score
        self._new_best = True
        try:
            save_best(self._path, self.best)
        except OSError as error:
            self.error = f"could not save the high score: {error}"

    def frame(self) -> Image.Image:
        if self.state == "over":
            return draw_over(*self._size, self.game.score, self.best)
        return draw(self.game)

    def summary(self) -> str:
        return f"score {self.game.score}, best {max(self.best, self.game.score)}"

    def text(self, status: str) -> str:
        """What the terminal shows."""
        state = {
            "ready": "Press an arrow to start.",
            "playing": "",
            "paused": "PAUSED - space to go on.",
            "over": f"GAME OVER - {self.summary()}"
            f"{' (new best!)' if self._new_best else ''} - Enter to play again.",
        }[self.state]
        lines = [
            "matrixd snake",
            "",
            "arrows steer   space pauses   Enter restarts   q or Ctrl+C quits",
            "",
            f"score {self.game.score}   best {max(self.best, self.game.score)}",
            state,
            status,
            self.error or "",
        ]
        return "\n".join(lines) + "\n"


class TerminalError(Exception):
    """There is no terminal to read single keys from."""


class Terminal:
    """This terminal, giving single keys without echo while it is entered.

    It draws on its own screen, and leaves the old one as it was.
    """

    def __init__(self, stdin=None, stdout=None) -> None:
        try:
            # Imported here: Windows has neither, and runs everything else.
            import termios
            import tty
        except ImportError as error:
            raise TerminalError("needs a macOS or Linux terminal") from error
        self._termios, self._tty = termios, tty
        self._out = stdout or sys.stdout
        try:
            self._fd = (stdin or sys.stdin).fileno()
            is_terminal = os.isatty(self._fd)
        except (AttributeError, OSError, ValueError):
            is_terminal = False
        if not is_terminal:
            raise TerminalError("needs a terminal to read the keys from")

    def __enter__(self):
        self._saved = self._termios.tcgetattr(self._fd)
        self._tty.setcbreak(self._fd)  # Ctrl+C still sends SIGINT.
        self.write("\x1b[?1049h\x1b[?25l")  # other screen, no cursor
        return self

    def __exit__(self, *exc) -> None:
        # Either fails when the window is already gone.
        with contextlib.suppress(OSError, ValueError):
            self.write("\x1b[?25h\x1b[?1049l")
        with contextlib.suppress(OSError, self._termios.error):
            self._termios.tcsetattr(self._fd, self._termios.TCSADRAIN, self._saved)

    def read(self, timeout: float) -> bytes | None:
        """The input that arrives within `timeout`; None when there is no more."""
        try:
            if not select.select([self._fd], [], [], timeout)[0]:
                return b""
            return os.read(self._fd, 1024) or None
        except OSError:
            return None

    def write(self, text: str) -> None:
        self._out.write(text)
        self._out.flush()


class _Console:
    """The session's keys and text, on the terminal."""

    def __init__(self, session: Session, terminal, clock) -> None:
        self.session = session
        self.terminal = terminal
        self.clock = clock
        self._pending = b""
        self._shown: str | None = None

    def keys(self, timeout: float) -> None:
        data = self.terminal.read(timeout)
        if data is None:
            self.session.quit = True
            return
        keys, self._pending = parse_keys(self._pending + data)
        for key in keys:
            self.session.key(key, self.clock())

    def show(self, status: str) -> None:
        text = self.session.text(status)
        if text == self._shown:
            return
        # A closed window cannot be written to; its signal or input ends the game.
        with contextlib.suppress(OSError):
            self.terminal.write("\x1b[H\x1b[2J" + text)
        self._shown = text


@contextlib.contextmanager
def _stop_signals():
    """Yields a function that is True once the game was told to end.

    Ctrl+C, kill and closing the window then end it the normal way, which
    saves the score and restores the terminal.
    """
    received = []
    names = ("SIGINT", "SIGTERM", "SIGHUP")  # no SIGHUP on Windows
    numbers = [getattr(signal, name) for name in names if hasattr(signal, name)]
    previous = {
        number: signal.signal(number, lambda *_: received.append(1))
        for number in numbers
    }
    try:
        yield lambda: bool(received)
    finally:
        for number, handler in previous.items():
            signal.signal(number, handler)


def _play_on_panel(
    console: _Console, link: Transport, status: Callable[[], str], stopped
) -> None:
    session, clock = console.session, console.clock
    while not (session.quit or stopped()):
        link.poll()
        now = clock()
        if link.connected:
            session.advance(now)
        else:
            session.hold(now)  # Nobody can play what they cannot see.
        link.send_frame(protocol.pack_frame(pixels(session.frame())), TICK_S)
        console.show(status())
        console.keys(session.wait(clock()))


def _play_in_window(console: _Console, scale: int, stopped) -> tuple[int, str]:
    """(exit code, the window's error messages)."""
    session = console.session

    def render(elapsed: float) -> Image.Image:
        console.keys(0)
        session.advance(console.clock())
        console.show("simulator: keep this terminal in front to steer")
        return session.frame()

    # Kept until the terminal's own screen is gone, which would take them along.
    errors = io.StringIO()
    with contextlib.redirect_stderr(errors):
        code = show_window(
            render,
            scale,
            SIM_FPS,
            None,
            console.clock,
            done=lambda: session.quit or stopped(),
        )
    return code, errors.getvalue()


def snake_command(
    args: argparse.Namespace,
    width: int,
    height: int,
    serial_port: str,
    settings: dict,
    *,
    clock,
    list_ports,
    open_port,
    open_terminal,
    highscore: Path,
) -> int:
    try:
        terminal = open_terminal()
        session = Session(width, height, None, highscore)
    except (TerminalError, ValueError) as error:
        print(f"matrixd snake: {error}", file=sys.stderr)
        return 2
    code, errors = 0, ""
    with _stop_signals() as stopped:
        lease = None
        if not args.sim:
            try:
                lease = request_release(settings["control_port"])
            except ControlError as error:
                print(f"matrixd snake: {error}", file=sys.stderr)
                return 1
        status = "looking for the matrix"

        def log(message: str) -> None:
            nonlocal status
            status = message

        link = Transport(
            width,
            height,
            serial_port,
            settings["brightness"],
            clock=clock,
            list_ports=list_ports,
            open_port=open_port,
            log=log,
        )
        try:
            with terminal:
                console = _Console(session, terminal, clock)
                if args.sim:
                    code, errors = _play_in_window(console, args.scale, stopped)
                else:
                    _play_on_panel(console, link, lambda: status, stopped)
        finally:
            session.finish()
            link.close()
            if lease is not None:
                lease.close()  # Only now: 'matrixd run' opens the port again.
    with contextlib.suppress(OSError):  # The window may be gone.
        print(errors, end="", file=sys.stderr)
        print(session.summary())
        if session.error:
            print(f"matrixd snake: {session.error}", file=sys.stderr)
    return code
