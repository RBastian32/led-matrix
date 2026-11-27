"""The HTTP GET that the providers share."""

import contextlib
import functools
import http.client
import io
import socket
import ssl
import threading
import time
import urllib.parse

import truststore


def _cut(sock: socket.socket) -> None:
    with contextlib.suppress(OSError):  # already closed
        sock.shutdown(socket.SHUT_RDWR)  # wakes a read blocked in another thread


def get(url: str, timeout: float) -> io.BytesIO:
    """GET url, allowing `timeout` seconds for the whole exchange.

    A socket timeout bounds only each wait, so a reply that trickles in would
    never end: a timer shuts the socket down at the deadline instead. It can
    only start once connected; connecting has the socket timeout (per address).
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
    deadline = time.monotonic() + timeout
    timer = None
    try:
        connection.connect()
        left = max(0.0, deadline - time.monotonic())
        timer = threading.Timer(left, _cut, [connection.sock])
        timer.daemon = True
        timer.start()
        query = f"?{parts.query}" if parts.query else ""
        connection.request("GET", parts.path + query)
        reply = connection.getresponse()
        body = reply.read()
        if time.monotonic() >= deadline:  # the body may be cut short
            raise TimeoutError(f"no complete reply in {timeout} s")
        if reply.status != 200:
            raise OSError(f"HTTP {reply.status} {reply.reason}")
        return io.BytesIO(body)
    finally:
        if timer:
            timer.cancel()
        connection.close()
