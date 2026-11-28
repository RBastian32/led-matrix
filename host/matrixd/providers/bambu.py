"""Read print progress from the printer's LAN MQTT broker."""

import json
import ssl
import time
from threading import RLock

from paho.mqtt import client as mqtt

DEFAULT_PORT = 8883
ACTIVE_STATES = ("PREPARE", "RUNNING", "PAUSE")
TERMINAL_STATES = ("FINISH", "FAILED")
_STATES = (*ACTIVE_STATES, *TERMINAL_STATES, "IDLE")
_PUSH_ALL = '{"pushing": {"sequence_id": "0", "command": "pushall"}}'


def parse_report(payload: str | bytes, previous: dict | None = None) -> dict | None:
    """Merge usable print fields over the last report, leaving it untouched."""
    try:
        body = json.loads(payload)
    except (TypeError, ValueError, RecursionError):
        return None
    info = body.get("print") if isinstance(body, dict) else None
    if not isinstance(info, dict):
        return None

    fields = {}
    state = info.get("gcode_state")
    if isinstance(state, str) and (state := state.upper()) in _STATES:
        fields["state"] = state
    percent = info.get("mc_percent")
    if type(percent) is int:
        fields["percent"] = min(100, max(0, percent))
    minutes = info.get("mc_remaining_time")
    if type(minutes) is int and minutes >= 0:
        fields["remaining_minutes"] = minutes
    return (previous or {}) | fields if fields else None


class BambuProvider:
    """A lazy MQTT subscription. Only the snapshot request is published."""

    def __init__(
        self,
        host: str = "",
        serial: str = "",
        access_code: str = "",
        port: int = DEFAULT_PORT,
        *,
        clock=time.monotonic,
        client_factory=mqtt.Client,
    ):
        self._host = host
        self._port = port
        self._access_code = access_code
        self._configured = bool(host and serial and access_code)
        self._report_topic = f"device/{serial}/report"
        self._request_topic = f"device/{serial}/request"
        self._clock = clock
        self._client_factory = client_factory
        self._lock = RLock()
        self._client = None
        self._closed = False
        self._retry_at = -float("inf")
        self._connected = False
        self._print = {}
        self._terminal_since = None

    @property
    def stale(self) -> bool:
        with self._lock:
            return not self._connected or "state" not in self._print

    def fetch(self) -> dict:
        with self._lock:
            if (
                self._configured
                and not self._closed
                and self._client is None
                and self._clock() >= self._retry_at
            ):
                self._start()
            return {
                "state": self._print.get("state"),
                "percent": self._print.get("percent"),
                "remaining_minutes": self._print.get("remaining_minutes"),
                "finished_age_s": (
                    None
                    if self._terminal_since is None
                    else self._clock() - self._terminal_since
                ),
            }

    def _start(self) -> None:
        # No socket I/O on this thread. Paho reconnects from its network loop.
        try:
            client = self._client_factory(mqtt.CallbackAPIVersion.VERSION2)
            client.username_pw_set("bblp", self._access_code)
            # The printer presents a self-signed LAN broker certificate.
            client.tls_set(cert_reqs=ssl.CERT_NONE)
            client.tls_insecure_set(True)
            client.reconnect_delay_set(min_delay=2, max_delay=60)
            client.on_connect = self._on_connect
            client.on_disconnect = self._on_disconnect
            client.on_message = self._on_message
            client.connect_async(self._host, self._port)
            self._client = client
            result = client.loop_start()
        except Exception:  # noqa: BLE001 - fetch() never raises on startup failure
            result = mqtt.MQTT_ERR_UNKNOWN
        if result != mqtt.MQTT_ERR_SUCCESS:
            self._client = None
            self._reset()
            self._retry_at = self._clock() + 2

    def _on_connect(self, client, _userdata, _flags, reason, _properties):
        with self._lock:
            if client is self._client and reason == 0:
                client.subscribe(self._report_topic)
                client.publish(self._request_topic, _PUSH_ALL)
                self._connected = True

    def _on_disconnect(self, client, _userdata, _flags, _reason, _properties):
        with self._lock:
            if client is self._client:
                self._reset()

    def _reset(self) -> None:
        self._connected = False
        self._print.clear()
        self._terminal_since = None

    def _on_message(self, client, _userdata, message):
        if message.topic != self._report_topic:
            return
        fields = parse_report(message.payload)
        if fields is None:
            return
        with self._lock:
            if client is self._client and self._connected:
                state = fields.get("state")
                if state is not None and state != self._print.get("state"):
                    self._terminal_since = (
                        self._clock() if state in TERMINAL_STATES else None
                    )
                self._print.update(fields)

    def close(self) -> None:
        """Disconnect and stop the network loop, without holding the callback lock."""
        with self._lock:
            self._closed = True
            client, self._client = self._client, None
            self._reset()
        if client is not None:
            try:
                client.disconnect()
            finally:
                client.loop_stop()
