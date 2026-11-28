"""Whether a microphone or camera of this Mac is in use.

It only reads device properties of CoreAudio and CoreMediaIO. It opens no
device and records nothing, so macOS asks for no permission. Run as a module,
it prints one answer as JSON. The provider asks from a new process each time,
so that no answer is left over from an earlier one: whether a long-running
process sees a camera change could not be checked without turning a camera on.
"""

import ctypes
import json
import subprocess
import sys
from collections.abc import Callable

from matrixd.providers.base import Provider

_SYSTEM = 1  # the object that lists the devices, in both frameworks
_VIRTUAL = int.from_bytes(b"virt", "big")

# (object, selector, scope="glob") -> the property's 32-bit values
Get = Callable[..., list[int]]


def mic_in_use(audio: Get) -> bool:
    """True if a real device that has an input is running for some process.

    Playback does not run an input-only device. Virtual devices, such as the one
    Microsoft Teams installs, are left out: they are not microphones. A device
    with both a microphone and speakers also runs while it only plays.
    """
    return any(
        audio(device, "stm#", "inpt")
        and audio(device, "tran") != [_VIRTUAL]
        and audio(device, "gone") == [1]
        for device in audio(_SYSTEM, "dev#")
    )


def camera_in_use(video: Get) -> bool:
    """True if a camera is running for some process."""
    return any(video(device, "gone") == [1] for device in video(_SYSTEM, "dev#"))


class _Address(ctypes.Structure):
    _fields_ = [(name, ctypes.c_uint32) for name in ("selector", "scope", "element")]


def _framework(name: str, prefix: str, reports_used: bool) -> Get:
    """The property getter of CoreAudio or CoreMediaIO.

    Their calls differ only in how the data call returns the size it used.
    """
    library = ctypes.CDLL(f"/System/Library/Frameworks/{name}.framework/{name}")
    u32, size_out = ctypes.c_uint32, ctypes.POINTER(ctypes.c_uint32)
    query_types = [u32, ctypes.POINTER(_Address), u32, ctypes.c_void_p]
    get_size = getattr(library, f"{prefix}GetPropertyDataSize")
    get_size.argtypes = [*query_types, size_out]
    get_data = getattr(library, f"{prefix}GetPropertyData")
    sizes = [u32, size_out] if reports_used else [size_out]
    get_data.argtypes = [*query_types, *sizes, ctypes.c_void_p]
    get_size.restype = get_data.restype = ctypes.c_int32  # OSStatus

    def check(status: int, selector: str) -> None:
        if status:
            raise OSError(f"{name} property {selector!r} failed: {status}")

    def get(obj: int, selector: str, scope: str = "glob") -> list[int]:
        codes = (int.from_bytes(c.encode(), "big") for c in (selector, scope))
        address = _Address(*codes, 0)
        size = u32()
        check(get_size(obj, address, 0, None, size), selector)
        values = (u32 * (size.value // 4))()
        used = u32() if reports_used else size
        extra = (size, used) if reports_used else (size,)
        check(get_data(obj, address, 0, None, *extra, values), selector)
        return list(values[: used.value // 4])

    return get


def query() -> dict:
    """{"mic": bool, "camera": bool}; macOS only."""
    return {
        "mic": mic_in_use(_framework("CoreAudio", "AudioObject", False)),
        "camera": camera_in_use(_framework("CoreMediaIO", "CMIOObject", True)),
    }


class InUseProvider(Provider):
    """query(), asked every poll_interval. A failed read reports nothing."""

    poll_interval = 2.0

    def __init__(self, log: Callable[[str], None], *, run=subprocess.run, **kwargs):
        super().__init__(**kwargs)
        self._log = log
        self._run = run
        self._problem: str | None = None

    def read(self) -> dict:
        try:
            done = self._run(
                [sys.executable, "-m", "matrixd.providers.in_use"],
                capture_output=True,
                text=True,
                check=True,
                timeout=self.timeout - 1,  # kills only this child
            )
            answer = json.loads(done.stdout)
        except Exception as error:
            detail = getattr(error, "stderr", None)
            problem = f"{error} {detail.strip()}" if detail else str(error)
            if problem != self._problem:
                self._problem = problem
                self._log(f"cannot tell if the mic or camera is in use: {problem}")
            raise
        self._problem = None
        return answer

    def on_failure(self, last_good: dict) -> dict:
        return {}  # An old "in use" must not keep the sign up.


def in_use_provider(
    log: Callable[[str], None], platform: str = sys.platform
) -> InUseProvider | None:
    """The detector; None where there is no detection (anything but macOS)."""
    return InUseProvider(log) if platform == "darwin" else None


if __name__ == "__main__":
    print(json.dumps(query()))
