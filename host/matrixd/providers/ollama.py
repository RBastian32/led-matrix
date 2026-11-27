"""The models Ollama has loaded (GET /api/ps)."""

import contextlib
import http.client
import io
import json
import socket
import ssl
import threading
import time
import urllib.parse

import truststore

from matrixd.providers.base import Provider

# config.example.toml [ollama] base_url overrides it.
DEFAULT_BASE_URL = "http://localhost:11434"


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
        connection = http.client.HTTPSConnection(
            parts.netloc,
            timeout=timeout,
            context=truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT),
        )
    else:
        connection = {"http": http.client.HTTPConnection}[parts.scheme](
            parts.netloc, timeout=timeout
        )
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


def _size(value) -> int | None:
    """value if it is a byte count, else None."""
    return value if type(value) is int and value >= 0 else None


class OllamaProvider(Provider):
    """fetch() -> {"models": [{"name", "size", "size_vram"}, ...]}.

    Sizes are bytes; a missing or invalid one is None. After a failed read, such as an
    unreachable server, there are no models.
    """

    poll_interval = 3.0

    def __init__(self, base_url=DEFAULT_BASE_URL, *, urlopen=get, **kwargs):
        super().__init__(**kwargs)
        self._url = f"{base_url.rstrip('/')}/api/ps"
        self._urlopen = urlopen

    def empty(self) -> dict:
        return {"models": []}

    def on_failure(self, last_good: dict) -> dict:
        return self.empty()

    def read(self) -> dict:
        with self._urlopen(self._url, timeout=self.timeout) as reply:
            data = json.load(reply)
        models = data.get("models")
        if models is None:
            return self.empty()
        if not isinstance(models, list):
            raise TypeError("models is not a list")
        return {
            "models": [
                {
                    "name": model.get("name") or model.get("model"),
                    "size": _size(model.get("size")),
                    "size_vram": _size(model.get("size_vram")),
                }
                for model in models
                if isinstance(model, dict)
            ]
        }
