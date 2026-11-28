"""Asking macOS whether a microphone or camera is in use."""

import json
import subprocess
import sys

import pytest
from matrixd.providers.in_use import (
    InUseProvider,
    camera_in_use,
    in_use_provider,
    mic_in_use,
    query,
)


def code(text):
    return int.from_bytes(text.encode(), "big")


def objects(*devices):
    """A property getter over devices, each a dict of its properties."""

    def get(obj, selector, scope="glob"):
        if obj == 1:
            assert selector == "dev#"
            return list(range(2, 2 + len(devices)))
        device = devices[obj - 2]
        if selector == "stm#":
            assert scope == "inpt"
            return [99] if device.get("input") else []
        if selector == "tran":
            return [code(device.get("transport", "bltn"))]
        assert selector == "gone"
        return [int(device.get("running", False))]

    return get


@pytest.mark.parametrize(
    ("devices", "used"),
    [
        ([], False),
        ([{"input": True}], False),
        ([{"input": True, "running": True}], True),
        ([{"running": True}], False),  # speakers playing
        ([{"running": True}, {"input": True}], False),
        ([{"input": True, "running": True, "transport": "virt"}], False),
        ([{"input": True}, {"input": True, "running": True}], True),
    ],
)
def test_a_mic_is_a_real_device_with_input_that_runs(devices, used):
    assert mic_in_use(objects(*devices)) is used


@pytest.mark.parametrize(
    ("devices", "used"),
    [([], False), ([{}], False), ([{}, {"running": True}], True)],
)
def test_a_camera_that_runs_is_in_use(devices, used):
    assert camera_in_use(objects(*devices)) is used


class FakeRun:
    def __init__(self):
        self.result = {"mic": True, "camera": False}
        self.error = None
        self.calls = []

    def __call__(self, args, **kwargs):
        self.calls.append((args, kwargs))
        if self.error:
            raise self.error
        return subprocess.CompletedProcess(args, 0, json.dumps(self.result))


def provider_for(fake, clock, logs):
    return InUseProvider(logs.append, run=fake, clock=clock, submit=lambda job: job())


def test_each_read_asks_a_new_process_with_a_time_limit(clock):
    fake = FakeRun()
    provider = provider_for(fake, clock, [])
    assert provider.fetch() == {"mic": True, "camera": False}
    args, kwargs = fake.calls[0]
    assert args == [sys.executable, "-m", "matrixd.providers.in_use"]
    assert 0 < kwargs["timeout"] < provider.timeout
    assert kwargs["check"]
    clock.sleep(provider.poll_interval)
    fake.result = {"mic": False, "camera": False}
    assert provider.fetch() == {"mic": False, "camera": False}


def test_a_failed_read_drops_the_old_answer_and_is_logged_once(clock):
    fake, logs = FakeRun(), []
    provider = provider_for(fake, clock, logs)
    provider.fetch()
    fake.error = subprocess.CalledProcessError(1, "x", stderr="no such framework")
    for _ in range(3):
        clock.sleep(120)
        assert provider.fetch() == {}
    assert len(logs) == 1
    assert "no such framework" in logs[0]
    fake.error = None
    clock.sleep(120)
    provider.fetch()
    fake.error = OSError("gone")
    clock.sleep(120)
    provider.fetch()
    assert len(logs) == 2  # a new problem after it worked again


def test_only_macos_has_detection():
    assert isinstance(in_use_provider(print, "darwin"), InUseProvider)
    assert in_use_provider(print, "win32") is None
    assert in_use_provider(print, "linux") is None


@pytest.mark.skipif(sys.platform != "darwin", reason="asks macOS")
def test_macos_answers():
    answer = query()
    assert set(answer) == {"mic", "camera"}
    assert all(type(value) is bool for value in answer.values())
