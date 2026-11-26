"""USB serial link to the matrix (SPEC §5.2).

Transport finds the board, connects with HELLO -> INFO -> TIME_SYNC, sends
frames and reconnects after any serial error. Its methods never raise for a
serial error. The caller drives it: poll() at least once per frame.
"""

import math
import struct
import time
from collections.abc import Callable

import serial
from serial.tools import list_ports as serial_list_ports

from matrixd import protocol
from matrixd.windows_usb import bus_reported_product

USB_VID = 0x2E8A  # Raspberry Pi; the Debug Probe and other Picos share it.
USB_PRODUCT = "matrix_fw"

INFO_TIMEOUT_S = 1.0
RETRY_S = 0.5
TIME_SYNC_S = 600.0
KEEPALIVE_S = 1.0
READ_TIMEOUT_S = 0.05
WRITE_TIMEOUT_S = 1.0

_SERIAL_ERRORS: tuple[type[Exception], ...] = (OSError,)
try:
    import termios
except ImportError:  # Windows
    pass
else:
    # pyserial lets this one through from reset_input_buffer() on POSIX.
    _SERIAL_ERRORS += (termios.error,)


def usb_product(info) -> str | None:
    """The USB product string of a list_ports entry, if it can be known."""
    if info.product is not None or info.vid is None or not info.serial_number:
        return info.product
    # Windows: ask for the USB device behind the port, not its CDC interface.
    return bus_reported_product(
        f"USB\\VID_{info.vid:04X}&PID_{info.pid:04X}\\{info.serial_number}"
    )


def is_matrix(info) -> bool:
    """True for a list_ports entry that is the matrix firmware."""
    return info.vid == USB_VID and usb_product(info) == USB_PRODUCT


def find_port(
    configured: str = "auto", list_ports=serial_list_ports.comports
) -> str | None:
    """The device to open: `configured`, or with "auto" the first matrix."""
    if configured != "auto":
        return configured
    return min((p.device for p in list_ports() if is_matrix(p)), default=None)


def open_serial(device: str) -> serial.Serial:
    # The baud rate has no effect on a USB CDC port.
    return serial.Serial(device, timeout=READ_TIMEOUT_S, write_timeout=WRITE_TIMEOUT_S)


def _utc_offset_minutes(unix_seconds: float) -> int:
    return time.localtime(unix_seconds).tm_gmtoff // 60


class Transport:
    """One link to a panel of `width` x `height` pixels.

    `naks` counts NAKs received while connected, `reconnects` the successful
    connections after the first. `log` gets one line per new problem.
    """

    def __init__(
        self,
        width: int,
        height: int,
        port: str = "auto",
        brightness: int | None = None,
        *,
        clock: Callable[[], float] = time.monotonic,
        wall_clock: Callable[[], float] = time.time,
        utc_offset: Callable[[float], int] = _utc_offset_minutes,
        list_ports=serial_list_ports.comports,
        open_port=open_serial,
        log: Callable[[str], None] = lambda message: None,
    ) -> None:
        self.naks = 0
        self._connects = 0
        self._size = (width, height)
        self._configured = port
        self._brightness = brightness
        self._clock = clock
        self._wall_clock = wall_clock
        self._utc_offset = utc_offset
        self._list_ports = list_ports
        self._open_port = open_port
        self._log = log
        self._port = None
        self._decoder = protocol.Decoder()
        self._retry_at = clock()
        self._synced_at = 0.0
        self._deadline = math.inf
        self._last_frame: bytes | None = None
        self._last_frame_at = 0.0
        self._problem: str | None = None

    @property
    def connected(self) -> bool:
        return self._port is not None

    @property
    def reconnects(self) -> int:
        return max(0, self._connects - 1)

    def poll(self, deadline: float = math.inf) -> None:
        """Connects when due; when connected, reads and re-sends TIME_SYNC.

        `deadline` on the clock bounds the wait for INFO, and the writes of
        this call and of later send_frame calls; none starts after it, apart
        from the limitation noted in _write.
        """
        self._deadline = deadline
        if self._port is None:
            if self._clock() >= self._retry_at:
                self._connect()
            return
        self.read()
        if self.connected and self._clock() - self._synced_at >= TIME_SYNC_S:
            try:
                self._send_time_sync()
            except _SERIAL_ERRORS as error:
                self._drop(f"serial error: {error}")

    def read(self) -> None:
        """Takes the waiting replies without blocking; counts the NAKs."""
        if self._port is None:
            return
        try:
            waiting = self._port.in_waiting
            data = self._port.read(waiting) if waiting else b""
        except _SERIAL_ERRORS as error:
            self._drop(f"serial error: {error}")
            return
        for type_, _ in self._decoder.feed(data):
            if type_ == protocol.TYPE_NAK:
                self.naks += 1

    def send_frame(self, payload: bytes, period: float = 0.0) -> bool:
        """Sends a FRAME payload; True when it was written.

        A frame identical to the last one is skipped, unless waiting for the
        next call, `period` seconds away, would leave more than KEEPALIVE_S
        without a frame.
        """
        if self._port is None:
            return False
        now = self._clock()
        if (
            payload == self._last_frame
            # The margin absorbs float rounding of the tick times.
            and now - self._last_frame_at + period <= KEEPALIVE_S + 1e-6
        ):
            return False
        try:
            if not self._write(protocol.TYPE_FRAME, payload):
                return False
        except _SERIAL_ERRORS as error:
            self._drop(f"serial error: {error}")
            return False
        self._last_frame = payload
        self._last_frame_at = now
        return True

    def close(self) -> None:
        port, self._port = self._port, None
        if port is not None:
            try:
                port.close()
            except _SERIAL_ERRORS:
                pass  # The device is gone; there is nothing left to release.

    def _connect(self) -> None:
        try:
            device = find_port(self._configured, self._list_ports)
            if device is None:
                self._drop("no matrix serial port found")
                return
            self._port = self._open_port(device)
            self._port.reset_input_buffer()
            self._decoder = protocol.Decoder()
            self._write(protocol.TYPE_HELLO)
            info = self._await_info()
            if info is None:
                self._drop(f"no INFO reply from {device}")
                return
            _, width, height, *_ = struct.unpack("<BHHBBH", info)
            if (width, height) != self._size:
                self._drop(
                    f"{device} is a {width}x{height} panel, the config says "
                    f"{self._size[0]}x{self._size[1]}"
                )
                return
            sent = self._send_time_sync()
            if sent and self._brightness is not None:
                level = bytes([self._brightness])
                sent = self._write(protocol.TYPE_BRIGHTNESS, level)
            if not sent:
                self._drop("the deadline passed during the handshake")
                return
        except _SERIAL_ERRORS as error:
            self._drop(f"serial error: {error}")
            return
        self._connects += 1
        self._last_frame = None
        self._problem = None
        self._log(f"connected to {device}")

    def _await_info(self) -> bytes | None:
        """The INFO payload, discarding everything that arrives before it."""
        deadline = min(self._clock() + INFO_TIMEOUT_S, self._deadline)
        while (remaining := deadline - self._clock()) > 0:
            if remaining < READ_TIMEOUT_S:
                self._port.timeout = remaining
            data = self._port.read(max(1, self._port.in_waiting))
            for type_, payload in self._decoder.feed(data):
                if type_ == protocol.TYPE_INFO:
                    return payload
        return None

    def _send_time_sync(self) -> bool:
        unix = int(self._wall_clock())
        payload = struct.pack("<Ih", unix, self._utc_offset(unix))
        if not self._write(protocol.TYPE_TIME_SYNC, payload):
            return False
        self._synced_at = self._clock()
        return True

    def _write(self, type_: int, payload: bytes = b"") -> bool:
        """Writes one packet; False when the deadline has passed instead."""
        packet = protocol.encode(type_, payload)
        remaining = self._deadline - self._clock()
        if remaining <= 0:
            return False
        timeout = min(remaining, WRITE_TIMEOUT_S)
        if self._port.write_timeout != timeout:
            # Known limitation: setting it reconfigures the port, so the write
            # can start up to about 1 ms after the deadline.
            self._port.write_timeout = timeout
        written = self._port.write(packet)
        if written != len(packet):
            # pyserial on Windows returns a short count for a canceled write.
            raise OSError(f"short write: {written} of {len(packet)} bytes")
        return True

    def _drop(self, problem: str) -> None:
        """Closes the port and schedules a retry; logs a new problem once."""
        self.close()
        self._retry_at = self._clock() + RETRY_S
        if problem != self._problem:
            self._problem = problem
            self._log(f"waiting for the matrix: {problem}; retrying")
