"""Lets another matrixd command talk to 'matrixd run' over localhost.

It can borrow run's serial port, or toggle the BUSY sign. A borrower connects to run's localhost-only control port and asks. The port is
lent for as long as that connection is open, so the operating system hands it
back even when the command crashes or its window is closed.
"""

import contextlib
import os
import socket
from collections.abc import Callable

HOST = "127.0.0.1"  # never anything wider (SPEC §5.1)
DEFAULT_PORT = 7337
REQUEST = b"release\n"
REPLY = b"released\n"
BUSY_REQUEST = b"busy\n"
BUSY_REPLIES = {True: b"busy on\n", False: b"busy off\n"}
RELEASE_TIMEOUT_S = 5.0


class ControlError(Exception):
    """Something has the control port but did not answer as run does."""


class ControlServer:
    """run's side. It never blocks; the caller polls it once per frame."""

    def __init__(
        self,
        port: int,
        log: Callable[[str], None],
        toggle_busy: Callable[[], bool] | None = None,  # True: BUSY is now on
    ) -> None:
        self._toggle_busy = toggle_busy
        # Each client's request so far; None once the port is lent to it.
        self._clients: dict[socket.socket, bytes | None] = {}
        self._listener: socket.socket | None = None
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            # On Windows this option would let a second program take the port.
            if os.name != "nt":
                listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            listener.bind((HOST, port))
            listener.listen()
            listener.setblocking(False)
        except OSError as error:
            listener.close()
            log(
                f"cannot listen on {HOST}:{port} ({error}); "
                "'matrixd snake' and 'matrixd busy' cannot reach this run"
            )
        else:
            self._listener = listener

    @property
    def address(self) -> tuple[str, int]:
        """Where it listens; only when the port could be taken."""
        return self._listener.getsockname()

    def poll(self, release: Callable[[], None]) -> bool:
        """True while the serial port is lent out.

        For each new request for it, calls release() before answering. A request
        to toggle BUSY is answered at once.
        """
        self._accept()
        for client, request in list(self._clients.items()):
            self._read(client, request, release)
        return None in self._clients.values()

    def close(self) -> None:
        for client in list(self._clients):
            self._drop(client)
        if self._listener is not None:
            self._listener.close()
            self._listener = None

    def _accept(self) -> None:
        while self._listener is not None:
            try:
                client, _ = self._listener.accept()
            except OSError:  # BlockingIOError: nobody is waiting
                return
            client.setblocking(False)
            self._clients[client] = b""

    def _read(
        self,
        client: socket.socket,
        request: bytes | None,
        release: Callable[[], None],
    ) -> None:
        try:
            data = client.recv(64)
        except BlockingIOError:
            return
        except OSError:
            data = b""
        if not data:
            self._drop(client)
            return
        if request is None:
            return
        request += data
        if request == REQUEST:
            release()
            self._clients[client] = None
            try:
                client.send(REPLY)
            except OSError:
                self._drop(client)
        elif request == BUSY_REQUEST and self._toggle_busy:
            # A new connection's empty send buffer takes the whole reply.
            with contextlib.suppress(OSError):
                client.send(BUSY_REPLIES[self._toggle_busy()])
            self._drop(client)
        elif any(known.startswith(request) for known in (REQUEST, BUSY_REQUEST)):
            self._clients[client] = request
        else:  # not ours, for example a web browser
            self._drop(client)

    def _drop(self, client: socket.socket) -> None:
        del self._clients[client]
        client.close()


def _ask(
    port: int, request: bytes, replies, timeout: float | None, problem: str
) -> tuple[socket.socket, bytes] | None:
    """Sends `request` to a running 'matrixd run' and reads its reply line.

    Returns the open connection and the reply, one of `replies`, or None when
    nothing listens. ControlError, starting with `problem`, otherwise.
    """
    timeout = RELEASE_TIMEOUT_S if timeout is None else timeout
    try:
        connection = socket.create_connection((HOST, port), timeout=timeout)
    except ConnectionRefusedError:
        return None
    except OSError as error:
        raise ControlError(f"{problem}: {error}") from error
    longest = max(map(len, replies))
    try:
        connection.sendall(request)
        reply = b""
        while not reply.endswith(b"\n") and len(reply) < longest:
            data = connection.recv(longest - len(reply))
            if not data:
                break
            reply += data
    except OSError as error:
        connection.close()
        raise ControlError(f"{problem}: {error}") from error
    if reply not in replies:
        connection.close()
        raise ControlError(f"{problem}: unexpected answer {reply!r}")
    return connection, reply


def request_release(port: int, timeout: float | None = None) -> socket.socket | None:
    """Asks a running 'matrixd run' for the serial port.

    Returns the connection to close when done with the port, or None when
    nothing listens. ControlError when there is no proper answer.
    """
    problem = f"no release of the serial port from {HOST}:{port}"
    answer = _ask(port, REQUEST, (REPLY,), timeout, problem)
    return answer and answer[0]


def request_busy_toggle(port: int, timeout: float | None = None) -> bool | None:
    """Toggles the BUSY sign of a running 'matrixd run'.

    Returns True if it is now on, or None when nothing listens. ControlError
    when there is no proper answer.
    """
    problem = f"the BUSY sign was not toggled by {HOST}:{port}"
    answer = _ask(port, BUSY_REQUEST, BUSY_REPLIES.values(), timeout, problem)
    if answer is None:
        return None
    connection, reply = answer
    connection.close()
    return reply == BUSY_REPLIES[True]
