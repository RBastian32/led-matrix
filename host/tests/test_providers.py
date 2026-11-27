"""The provider base and the system, gpu and ollama providers (SPEC §5.4).

Every source is a fake built from a JSON fixture: no network, no hardware.
system.json is recorded. gpu.json and ollama.json are hand-written, not captured
from a real device or server; sbx-6ja.31 replaces them with real captures.
"""

import copy
import http.client
import io
import itertools
import json
import socket
import threading
import time
import urllib.error
from pathlib import Path
from types import SimpleNamespace

import pytest
import truststore
from matrixd.providers.base import MAX_BACKOFF_S, MAX_TIMEOUT_S, Provider
from matrixd.providers.gpu import NO_GPU, GpuProvider
from matrixd.providers.ollama import DEFAULT_BASE_URL, OllamaProvider
from matrixd.providers.system import SystemProvider
from matrixd.providers.web import get

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def fixture(name):
    return json.loads((FIXTURES / f"{name}.json").read_text())


def inline(job):
    job()


class FakePsutil:
    def __init__(self, data):
        self.data = data
        self.error = None
        self.disk_paths = []

    def _get(self, key):
        if self.error:
            raise self.error
        return self.data.get(key)

    def cpu_percent(self, percpu):
        assert percpu
        return self._get("cpu_percent")

    def virtual_memory(self):
        return SimpleNamespace(**self._get("virtual_memory") or {})

    def net_io_counters(self, pernic, nowrap=True):
        assert pernic
        assert not nowrap  # nowrap=True hides counter resets
        nics = self._get("net_io_counters") or {}
        return {name: SimpleNamespace(**nic) for name, nic in nics.items()}

    def disk_usage(self, path):
        self.disk_paths.append(path)
        return SimpleNamespace(**self._get("disk_usage") or {})


class NVMLError(Exception):
    pass


class LibraryNotFound(NVMLError):
    pass


class FakeNvml:
    NVMLError = NVMLError
    NVMLError_LibraryNotFound = LibraryNotFound
    NVML_TEMPERATURE_GPU = 0

    def __init__(self, data):
        self.data = data
        self.init_error = None
        self.error = None
        self.inits = self.shutdowns = 0

    def _get(self, key):
        if self.error:
            raise self.error
        if key not in self.data:
            raise NVMLError("Not Supported")
        return self.data[key]

    def nvmlInit(self):
        if self.init_error:
            raise self.init_error
        self.inits += 1

    def nvmlShutdown(self):
        self.shutdowns += 1

    def nvmlDeviceGetCount(self):
        return self._get("count")

    def nvmlDeviceGetHandleByIndex(self, index):
        if self.error:
            raise self.error
        return index

    def nvmlDeviceGetUtilizationRates(self, handle):
        return SimpleNamespace(gpu=self._get("util_gpu"))

    def nvmlDeviceGetMemoryInfo(self, handle):
        return SimpleNamespace(
            used=self._get("memory_used"), total=self._get("memory_total")
        )

    def nvmlDeviceGetTemperature(self, handle, sensor):
        assert sensor == self.NVML_TEMPERATURE_GPU
        return self._get("temperature")

    def nvmlDeviceGetPowerUsage(self, handle):
        return self._get("power_mw")


class FakeHttp:
    def __init__(self, data):
        self.body = json.dumps(data).encode()
        self.error = None
        self.requests = []

    def __call__(self, url, timeout):
        self.requests.append((url, timeout))
        if self.error:
            raise self.error
        return io.BytesIO(self.body)


def system_source(clock, submit=inline, data=None):
    fake = FakePsutil(fixture("system") if data is None else data)
    provider = SystemProvider(
        psutil=fake, disk_path="/data", clock=clock, submit=submit
    )
    return provider, fake


def gpu_source(clock, submit=inline, data=None):
    fake = FakeNvml(fixture("gpu") if data is None else data)
    return GpuProvider(load=lambda: fake, clock=clock, submit=submit), fake


def ollama_source(clock, submit=inline, data=None):
    fake = FakeHttp(fixture("ollama") if data is None else data)
    return OllamaProvider(urlopen=fake, clock=clock, submit=submit), fake


# -- the contract every provider keeps ------------------------------------

# (build, the value after a failure that follows a good read)
SOURCES = [
    pytest.param(system_source, lambda good: good, id="system"),
    pytest.param(gpu_source, lambda good: good, id="gpu"),
    pytest.param(ollama_source, lambda good: {"models": []}, id="ollama"),
]


@pytest.mark.parametrize(("build", "after_failure"), SOURCES)
def test_failure_is_stale_and_never_raises(clock, build, after_failure):
    provider, fake = build(clock)
    assert provider.stale
    good = provider.fetch()
    assert not provider.stale

    fake.error = OSError("gone")
    clock.now += provider.poll_interval
    assert provider.fetch() == after_failure(good)
    assert provider.stale

    fake.error = None
    clock.now += MAX_BACKOFF_S
    assert provider.fetch()
    assert not provider.stale


BUILDERS = [system_source, gpu_source, ollama_source]


@pytest.mark.parametrize("build", BUILDERS)
def test_failures_back_off_exponentially_up_to_the_limit(clock, build):
    jobs = []

    def submit(job):
        jobs.append(clock.now)
        job()

    provider, fake = build(clock, submit)
    fake.error = OSError("gone")
    provider.fetch()
    gaps = []
    for _ in range(8):
        last = jobs[-1]
        while jobs[-1] == last:
            clock.now += 1
            provider.fetch()
        gaps.append(jobs[-1] - last)

    interval = provider.poll_interval
    assert gaps == [min(interval * 2**n, MAX_BACKOFF_S) for n in range(1, 9)]


@pytest.mark.parametrize(("build", "after_failure"), SOURCES)
def test_hung_read_times_out_and_its_late_result_is_dropped(
    clock, build, after_failure
):
    held = []
    run_now = [True]

    def submit(job):
        job() if run_now[0] else held.append(job)

    provider, _ = build(clock, submit)
    assert provider.timeout <= MAX_TIMEOUT_S
    good = provider.fetch()
    run_now[0] = False
    clock.now += provider.poll_interval
    assert provider.fetch() == good  # in flight: the cache, still fresh
    assert not provider.stale

    clock.now += provider.timeout + 0.1
    assert provider.fetch() == after_failure(good)
    assert provider.stale
    clock.now += MAX_BACKOFF_S
    provider.fetch()
    assert len(held) == 1  # no second read behind a hung one

    held.pop()()
    assert provider.stale
    assert provider.fetch() == after_failure(good)


@pytest.mark.parametrize("build", BUILDERS)
def test_read_that_returns_too_late_is_a_failure(clock, build):
    def slow(job):
        clock.now += MAX_TIMEOUT_S + 1
        job()

    provider, _ = build(clock, slow)
    provider.fetch()
    assert provider.stale


@pytest.mark.parametrize("build", BUILDERS)
def test_waits_for_the_poll_interval(clock, build):
    jobs = []
    provider, _ = build(clock, jobs.append)
    provider.fetch()
    jobs.pop()()
    clock.now += provider.poll_interval - 0.01
    provider.fetch()
    assert not jobs
    clock.now += 0.01
    provider.fetch()
    assert len(jobs) == 1


@pytest.mark.parametrize("build", BUILDERS)
def test_every_key_is_there_before_the_first_read(clock, build):
    empty = build(clock, lambda job: None)[0].fetch()
    assert empty.keys() == build(clock)[0].fetch().keys()
    assert not any(empty.values())


# -- base -------------------------------------------------------------------


class Scripted(Provider):
    def __init__(self, read, **kwargs):
        super().__init__(**kwargs)
        self.read = read


def test_slow_read_does_not_block_the_caller(clock):
    release, finished = threading.Event(), threading.Event()
    threads = []

    def read():
        threads.append(threading.get_ident())
        release.wait(5)
        finished.set()
        return {"value": len(threads)}

    provider = Scripted(read, clock=clock)
    assert provider.fetch() == {}  # returns while the read still waits
    assert not finished.is_set()
    release.set()
    assert finished.wait(5)
    stored = threading.Event()
    provider._submit(stored.set)  # runs after the read's job has finished
    assert stored.wait(5)
    assert provider.fetch() == {"value": 1}

    finished.clear()
    clock.now += provider.poll_interval
    provider.fetch()
    assert finished.wait(5)
    # psutil keeps its CPU sample per thread, so every read uses the same one.
    assert threads[0] == threads[1] != threading.get_ident()


def test_changing_a_returned_value_leaves_the_cache_alone(clock):
    provider, _ = ollama_source(clock)
    value = provider.fetch()
    good = copy.deepcopy(value)
    value["models"][0]["name"] = "changed"
    value["models"].clear()
    assert provider.fetch() == good


def test_a_submit_that_fails_does_not_raise(clock):
    def submit(job):
        raise RuntimeError("can't start new thread")

    provider = Scripted(dict, clock=clock, submit=submit)
    assert provider.fetch() == {}
    assert provider.stale


def test_long_outage_keeps_the_longest_backoff(clock):
    def read():
        raise OSError("gone")

    provider = Scripted(read, clock=clock, submit=inline)
    for _ in range(2000):
        provider.fetch()
        clock.now += MAX_BACKOFF_S
    assert provider.stale


# -- system -----------------------------------------------------------------


def test_system_success(clock):
    provider, fake = system_source(clock)
    first = provider.fetch()
    # No earlier sample yet: CPU % and the network rates are unknown.
    assert first == {
        "cpu_percent": None,
        "cpu_max_core": None,
        "ram_used": 17179869184 - 4701274112,
        "ram_total": 17179869184,
        "net_up": None,
        "net_down": None,
        "disk_used": 235888893952,
        "disk_total": 494384795648,
    }
    assert fake.disk_paths == ["/data"]
    assert provider.poll_interval == 1

    fake.data["net_io_counters"]["en0"]["bytes_sent"] += 4000
    fake.data["net_io_counters"]["en0"]["bytes_recv"] += 10000
    fake.data["net_io_counters"]["lo0"]["bytes_sent"] += 999  # loopback: not counted
    clock.now += 2
    second = provider.fetch()
    assert second["cpu_percent"] == pytest.approx(65.2 / 8)
    assert second["cpu_max_core"] == 23.5
    assert (second["net_up"], second["net_down"]) == (2000, 5000)


def test_system_counter_reset_gives_no_negative_rate(clock):
    provider, fake = system_source(clock)
    provider.fetch()
    fake.data["net_io_counters"]["en0"] = {"bytes_sent": 0, "bytes_recv": 0}
    clock.now += 1
    value = provider.fetch()
    assert (value["net_up"], value["net_down"]) == (0, 0)


def test_system_interface_churn_counts_only_traffic_since_the_last_sample(clock):
    provider, fake = system_source(clock)
    nics = fake.data["net_io_counters"]
    provider.fetch()

    def traffic():
        nics["en0"]["bytes_sent"] += 100
        nics["en0"]["bytes_recv"] += 300

    def rates():
        clock.now += 1
        value = provider.fetch()
        return value["net_up"], value["net_down"]

    # An interface that arrives brings its lifetime totals: not current traffic.
    traffic()
    nics["utun0"] = {"bytes_sent": 10**9, "bytes_recv": 10**9}
    assert rates() == (100, 300)
    # One that goes away does not hide what the others carried.
    traffic()
    del nics["utun0"]
    assert rates() == (100, 300)
    # Nor does one that resets.
    nics["utun0"] = {"bytes_sent": 5000, "bytes_recv": 5000}
    rates()
    traffic()
    nics["utun0"] = {"bytes_sent": 0, "bytes_recv": 0}
    assert rates() == (100, 300)


@pytest.mark.parametrize(
    "data",
    [
        {},
        {
            "cpu_percent": [],
            "virtual_memory": {},
            "net_io_counters": {"en0": {}},
            "disk_usage": {},
        },
    ],
)
def test_system_missing_fields(clock, data):
    provider, _ = system_source(clock, data=data)
    provider.fetch()
    clock.now += 1
    value = provider.fetch()
    assert not provider.stale
    assert set(value.values()) == {None}
    assert len(value) == 8


# -- gpu ----------------------------------------------------------------------


def test_gpu_success(clock):
    provider, fake = gpu_source(clock)
    assert provider.fetch() == {
        "status": "ok",
        "util_percent": 37,
        "vram_used": 6442450944,
        "vram_total": 12884901888,
        "temp_c": 61,
        "power_w": 182.5,
    }
    clock.now += 1
    provider.fetch()
    assert fake.inits == 1
    assert provider.poll_interval == 1


def test_gpu_missing_fields(clock):
    provider, _ = gpu_source(clock, data={"count": 1, "temperature": 50})
    value = provider.fetch()
    assert not provider.stale
    assert value["temp_c"] == 50
    assert [value[k] for k in ("util_percent", "vram_used", "power_w")] == [None] * 3


def test_gpu_with_no_readable_field_is_a_failure_and_reopens_nvml(clock):
    provider, fake = gpu_source(clock)
    provider.fetch()
    fields = fake.data
    fake.data = {"count": 1}
    clock.now += 1
    provider.fetch()
    assert provider.stale
    assert fake.shutdowns == 1

    fake.data = fields
    clock.now += MAX_BACKOFF_S
    provider.fetch()
    assert not provider.stale
    assert fake.inits == 2


def assert_no_gpu(provider):
    value = provider.fetch()
    assert value["status"] == NO_GPU == "no GPU"
    assert {v for k, v in value.items() if k != "status"} == {None}
    assert not provider.stale


def test_gpu_without_the_nvml_binding(clock):
    def load():
        raise ImportError("No module named 'pynvml'")

    assert_no_gpu(GpuProvider(load=load, clock=clock, submit=inline))


def test_gpu_without_the_nvml_library(clock):
    provider, fake = gpu_source(clock)
    fake.init_error = LibraryNotFound("NVML Shared Library Not Found")
    assert_no_gpu(provider)


@pytest.mark.parametrize("error", [NVMLError("Driver Not Loaded"), OSError("busy")])
def test_gpu_transient_init_failure_keeps_the_last_sample_and_recovers(clock, error):
    provider, fake = gpu_source(clock)
    good = provider.fetch()
    # A failed query makes the next read initialise NVML again.
    fake.error = NVMLError("GPU is lost")
    clock.now += provider.poll_interval
    provider.fetch()
    fake.error, fake.init_error = None, error

    clock.now += MAX_BACKOFF_S
    assert provider.fetch() == good
    assert provider.stale

    fake.init_error = None
    clock.now += provider.poll_interval  # backing off: not read yet
    provider.fetch()
    assert provider.stale
    clock.now += MAX_BACKOFF_S
    assert provider.fetch() == good
    assert not provider.stale


def test_gpu_without_a_device(clock):
    provider, _ = gpu_source(clock, data={"count": 0})
    assert_no_gpu(provider)


# -- ollama -------------------------------------------------------------------


def test_ollama_success(clock):
    provider, fake = ollama_source(clock)
    assert provider.fetch() == {
        "models": [
            {"name": "qwen3.6:27b", "size": 19327352832, "size_vram": 12348030976}
        ]
    }
    assert DEFAULT_BASE_URL == "http://localhost:11434"
    assert fake.requests == [(f"{DEFAULT_BASE_URL}/api/ps", provider.timeout)]
    assert provider.poll_interval == 3


def test_ollama_uses_the_configured_base_url(clock):
    fake = FakeHttp({"models": []})
    provider = OllamaProvider(
        "http://rig:9999/", urlopen=fake, clock=clock, submit=inline
    )
    assert provider.fetch() == {"models": []}
    assert fake.requests[0][0] == "http://rig:9999/api/ps"


@pytest.mark.parametrize(
    ("data", "models"),
    [
        ({}, []),
        ({"models": None}, []),
        ({"models": ["junk", {}]}, [{"name": None, "size": None, "size_vram": None}]),
        (
            {"models": [{"model": "m:7b"}]},
            [{"name": "m:7b", "size": None, "size_vram": None}],
        ),
    ],
)
def test_ollama_missing_fields(clock, data, models):
    provider, _ = ollama_source(clock, data=data)
    assert provider.fetch() == {"models": models}
    assert not provider.stale


@pytest.mark.parametrize("size", ["4 GB", True, -1, 1.5, float("nan"), [], {}])
def test_ollama_invalid_sizes_are_unknown(clock, size):
    entry = {"name": "m", "size": size, "size_vram": size}
    provider, _ = ollama_source(clock, data={"models": [entry]})
    assert provider.fetch() == {
        "models": [{"name": "m", "size": None, "size_vram": None}]
    }
    assert not provider.stale


@pytest.mark.parametrize(
    "body",
    [
        b"not json",
        b"[]",
        b'{"models": 3}',
        b'{"models": {}}',
        b'{"models": {"name": "m:7b"}}',
        b'{"models": ""}',
        b'{"models": "m:7b"}',
    ],
)
def test_ollama_bad_reply_is_a_failure(clock, body):
    provider, fake = ollama_source(clock)
    fake.body = body
    assert provider.fetch() == {"models": []}
    assert provider.stale


def test_ollama_unreachable_reports_no_models(clock):
    provider, fake = ollama_source(clock)
    fake.error = urllib.error.URLError("connection refused")
    assert provider.fetch() == {"models": []}
    assert provider.stale


HEAD = b"HTTP/1.1 200 OK\r\nConnection: close\r\n"
TRICKLE_LIMIT_S = 3.0  # then the server gives up, so a failing test ends


@pytest.fixture
def loopback():
    """serve(*replies) -> base_url of a server on this computer only.

    Each reply is (first bytes, trickle): with trickle, a space follows every
    20 ms until the client goes away, so no single socket wait is long.
    """
    server = socket.create_server(("127.0.0.1", 0))
    server.settimeout(TRICKLE_LIMIT_S)
    done = threading.Event()
    threads = []

    def run(replies):
        for first, trickle in replies:
            conn, _ = server.accept()
            with conn:
                conn.recv(4096)
                end = time.monotonic() + TRICKLE_LIMIT_S
                try:
                    conn.sendall(first)
                    while trickle and time.monotonic() < end and not done.wait(0.02):
                        conn.sendall(b" ")
                except OSError:
                    pass  # the client gave up

    def serve(*replies):
        threads.append(threading.Thread(target=run, args=(replies,), daemon=True))
        threads[-1].start()
        return f"http://127.0.0.1:{server.getsockname()[1]}"

    yield serve
    done.set()
    for thread in threads:
        thread.join(TRICKLE_LIMIT_S)
    server.close()


@pytest.mark.parametrize(
    "first",
    [
        pytest.param(HEAD + b"\r\n{", id="body"),
        pytest.param(HEAD + b"X-Slow:", id="headers"),
    ],
)
def test_ollama_reply_that_never_ends_is_cut_off_and_retried(clock, loopback, first):
    body = json.dumps(fixture("ollama")).encode()
    url = loopback((first, True), (HEAD + b"\r\n" + body, False))
    provider = OllamaProvider(url, clock=clock, submit=inline)
    provider.timeout = 0.2

    start = time.monotonic()
    assert provider.fetch() == {"models": []}
    assert time.monotonic() - start < TRICKLE_LIMIT_S / 2
    assert provider.stale

    clock.now += MAX_BACKOFF_S
    assert provider.fetch()["models"]
    assert not provider.stale


def test_ollama_error_status_is_a_failure(clock, loopback):
    url = loopback((b'HTTP/1.1 500 Oops\r\n\r\n{"models": []}', False))
    provider = OllamaProvider(url, clock=clock, submit=inline)
    provider.fetch()
    assert provider.stale


def test_get_sends_the_query_string(loopback):
    server_url = loopback((HEAD + b"\r\nok", False))
    seen = []
    real = socket.socket.sendall

    def spy(sock, data, *args):
        seen.append(bytes(data))
        return real(sock, data, *args)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(socket.socket, "sendall", spy)
        get(f"{server_url}/standings?level=3", timeout=1.0)
    assert any(data.startswith(b"GET /standings?level=3 HTTP") for data in seen)


@pytest.mark.parametrize(
    "owner, name",
    [
        pytest.param(socket, "getaddrinfo", id="dns"),
        pytest.param(socket.socket, "connect", id="connect"),
    ],
)
def test_get_gives_up_on_a_hung_setup_and_the_provider_recovers(
    clock, loopback, monkeypatch, owner, name
):
    body = json.dumps(fixture("ollama")).encode()
    url = loopback((HEAD + b"\r\n" + body, False))
    release = threading.Event()
    callers = []
    real = getattr(owner, name)

    def hang_first(*args, **kwargs):
        callers.append(threading.current_thread())
        if len(callers) == 1:
            release.wait(TRICKLE_LIMIT_S)
            raise OSError("late")
        return real(*args, **kwargs)

    monkeypatch.setattr(owner, name, hang_first)
    provider = OllamaProvider(url, clock=clock, submit=inline)
    provider.timeout = 0.2

    start = time.monotonic()
    assert provider.fetch() == {"models": []}
    assert time.monotonic() - start < TRICKLE_LIMIT_S / 2
    assert provider.stale

    clock.now += MAX_BACKOFF_S
    assert provider.fetch()["models"]
    assert not provider.stale
    release.set()
    callers[0].join(TRICKLE_LIMIT_S)


def test_get_sends_nothing_when_the_setup_ends_after_the_deadline(
    loopback, monkeypatch
):
    server_url = loopback((HEAD + b"\r\n", False))
    release = threading.Event()
    threads, sent = [], []
    connect = http.client.HTTPConnection.connect

    def slow_connect(connection):
        threads.append(threading.current_thread())
        release.wait(TRICKLE_LIMIT_S)
        connect(connection)

    monkeypatch.setattr(http.client.HTTPConnection, "connect", slow_connect)
    monkeypatch.setattr(
        socket.socket, "sendall", lambda sock, data, *args: sent.append(data)
    )
    with pytest.raises(TimeoutError):
        get(server_url, timeout=0.1)
    release.set()
    threads[0].join(TRICKLE_LIMIT_S)
    assert not threads[0].is_alive()
    assert not any(data.startswith(b"GET") for data in sent)


def test_retry_interval_backs_off_apart_from_the_poll_interval(clock):
    jobs = []

    def read():
        jobs.append(clock.now)
        raise OSError("gone")

    class Slow(Scripted):
        poll_interval = 900
        retry_interval = 30

    provider = Slow(read, clock=clock, submit=inline)
    for _ in range(4000):
        provider.fetch()
        clock.now += 1
    gaps = [b - a for a, b in itertools.pairwise(jobs)]
    assert gaps[:6] == [60, 120, 240, 480, 900, 900]


def test_get_verifies_https_against_the_system_trust_store(monkeypatch):
    contexts = []

    class Stop(Exception):
        pass

    def connection(netloc, timeout, context):
        contexts.append(context)
        raise Stop

    monkeypatch.setattr(http.client, "HTTPSConnection", connection)
    with pytest.raises(Stop):
        get("https://example.invalid/", timeout=1.0)
    assert isinstance(contexts[0], truststore.SSLContext)
