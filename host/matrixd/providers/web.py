"""The HTTP GET that the providers share."""

import contextlib
import functools
import http.client
import io
import queue
import socket
import ssl
import threading
import urllib.parse

import truststore


def _cut(sock: socket.socket) -> None:
    with contextlib.suppress(OSError):  # already closed
        sock.shutdown(socket.SHUT_RDWR)  # wakes a read blocked in another thread


def get(url: str, timeout: float) -> io.BytesIO:
    """GET url, allowing `timeout` seconds for the whole exchange.

    A socket timeout bounds only each wait, and not the name lookup, so the
    exchange runs on a daemon thread that the caller gives up on at the
    deadline. Its socket is then shut down, and it sends nothing more.
    """
    parts = urllib.parse.urlsplit(url)
    if parts.scheme == "https":
        # The OS's certificates: some Python installs, as on a Mac, have none.
        context = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        connection_type = functools.partial(
            http.client.HTTPSConnection, context=context
        )
    else:
        connection_type = {"http": http.client.HTTPConnection}[parts.scheme]
    connection = connection_type(parts.netloc, timeout=timeout)
    query = f"?{parts.query}" if parts.query else ""
    expired = threading.Event()
    sockets = []  # the connected one: getresponse() may drop connection.sock
    outcome = queue.SimpleQueue()  # (body, None) or (None, error)

    def exchange():
        try:
            connection.connect()
            sockets.append(connection.sock)
            if expired.is_set():
                return
            connection.request("GET", parts.path + query)
            reply = connection.getresponse()
            body = reply.read()
            if reply.status != 200:
                raise OSError(f"HTTP {reply.status} {reply.reason}")
            outcome.put((body, None))
        except Exception as error:  # noqa: BLE001 - raised by the caller
            outcome.put((None, error))
        finally:
            connection.close()

    threading.Thread(target=exchange, daemon=True).start()
    try:
        body, error = outcome.get(timeout=timeout)
    except queue.Empty:
        expired.set()
        for sock in sockets:
            _cut(sock)
        raise TimeoutError(f"no complete reply in {timeout} s") from None
    if error:
        raise error
    return io.BytesIO(body)
