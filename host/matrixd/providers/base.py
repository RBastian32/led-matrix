"""What every data provider shares (SPEC §5.4).

fetch() never blocks and never raises: it starts a read on the provider's own
thread when one is due, and returns the last good value.
"""

import queue
import threading
import time
from collections.abc import Callable

MAX_TIMEOUT_S = 5.0
MAX_BACKOFF_S = 60.0
# Enough doublings to reach MAX_BACKOFF_S, few enough not to overflow a float.
_MAX_DOUBLINGS = 16


class _Worker:
    """Runs jobs in order on one daemon thread, so a hung read cannot block exit."""

    def __init__(self):
        self._jobs = queue.SimpleQueue()
        self._thread = None

    def __call__(self, job: Callable[[], None]) -> None:
        if self._thread is None:
            thread = threading.Thread(target=self._run, daemon=True)
            thread.start()
            self._thread = thread
        self._jobs.put(job)

    def _run(self):
        while True:
            self._jobs.get()()


class Provider:
    """Subclasses implement read(), which returns a new dict or raises.

    A read that raises, or takes more than `timeout` seconds, marks the data
    stale and doubles the wait for the next one. A read that never returns
    leaves the provider stale, and no other read starts behind it.
    """

    poll_interval = 1.0
    timeout = MAX_TIMEOUT_S

    def __init__(self, *, clock=time.monotonic, submit=None):
        self._clock = clock
        self._submit = submit or _Worker()
        # Reentrant: a test's submit runs the job on the calling thread.
        self._lock = threading.RLock()
        self._value = self.on_failure({})
        self._stale = True
        self._due = None  # when the next read may start; None: now
        self._started = None  # start time of the read in flight
        self._timed_out = False
        self._failures = 0

    def read(self) -> dict:
        raise NotImplementedError

    def on_failure(self, last_good: dict) -> dict:
        """The value to report once a read has failed: by default the cache."""
        return last_good

    @property
    def stale(self) -> bool:
        """True until a read succeeds, and again after one fails."""
        with self._lock:
            return self._stale

    def fetch(self) -> dict:
        with self._lock:
            now = self._clock()
            if self._started is not None:
                if not self._timed_out and now - self._started > self.timeout:
                    self._timed_out = True
                    self._fail(now)
            elif self._due is None or now >= self._due:
                self._started = now
                try:
                    self._submit(self._job)
                except Exception:  # noqa: BLE001 - fetch() never raises
                    self._started = None
                    self._fail(now)
            return dict(self._value)

    def _job(self):
        try:
            value = self.read()
        except Exception:  # noqa: BLE001 - any failure marks the data stale
            value = None
        with self._lock:
            now = self._clock()
            started, self._started = self._started, None
            if self._timed_out:  # already counted as a failure
                self._timed_out = False
            elif value is None or now - started > self.timeout:
                self._fail(now)
            else:
                self._value = value
                self._stale = False
                self._failures = 0
                self._due = started + self.poll_interval

    def _fail(self, now: float):
        self._failures = min(self._failures + 1, _MAX_DOUBLINGS)
        self._value = self.on_failure(self._value)
        self._stale = True
        delay = self.poll_interval * 2**self._failures
        self._due = now + min(delay, max(MAX_BACKOFF_S, self.poll_interval))
