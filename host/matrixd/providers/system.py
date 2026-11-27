"""CPU, RAM, network and disk readings from psutil."""

from pathlib import Path

import psutil as real_psutil

from matrixd.providers.base import Provider

_KEYS = (
    "cpu_percent",
    "cpu_max_core",
    "ram_used",
    "ram_total",
    "net_up",
    "net_down",
    "disk_used",
    "disk_total",
)


def _is_loopback(nic: str) -> bool:
    return nic == "lo" or nic.startswith(("lo0", "Loopback"))


class SystemProvider(Provider):
    """fetch() keys, each None when unknown:

    cpu_percent, cpu_max_core (0-100); ram_used, ram_total, disk_used,
    disk_total (bytes); net_up, net_down (bytes per second, without loopback).
    """

    def __init__(self, *, psutil=real_psutil, disk_path=None, **kwargs):
        super().__init__(**kwargs)
        self._psutil = psutil
        # The home folder: on macOS "/" is only the sealed system volume.
        self._disk_path = disk_path or str(Path.home())
        self._sampled = False
        self._net = None  # (time, {interface: (bytes sent, bytes received)})

    def empty(self) -> dict:
        return dict.fromkeys(_KEYS)

    def read(self) -> dict:
        # psutil measures CPU % since the previous call on this thread, so the
        # first call has nothing to measure from.
        cores = self._psutil.cpu_percent(percpu=True)
        if not self._sampled:
            self._sampled, cores = True, None
        memory = self._psutil.virtual_memory()
        total = getattr(memory, "total", None)
        # total - available means the same on every OS; `used` does not.
        available = getattr(memory, "available", None)
        disk = self._psutil.disk_usage(self._disk_path)
        net_up, net_down = self._net_rates()
        return {
            "cpu_percent": sum(cores) / len(cores) if cores else None,
            "cpu_max_core": max(cores) if cores else None,
            "ram_used": None if None in (total, available) else total - available,
            "ram_total": total,
            "net_up": net_up,
            "net_down": net_down,
            "disk_used": getattr(disk, "used", None),
            "disk_total": getattr(disk, "total", None),
        }

    def _net_rates(self) -> tuple[float | None, float | None]:
        # Raw counters: psutil's nowrap=True would turn a reset into traffic.
        counters = self._psutil.net_io_counters(pernic=True, nowrap=False) or {}
        totals = {
            name: (getattr(nic, "bytes_sent", None), getattr(nic, "bytes_recv", None))
            for name, nic in counters.items()
            if not _is_loopback(name)
        }
        if not totals or any(None in pair for pair in totals.values()):
            self._net = None
            return None, None
        now = self._clock()
        previous, self._net = self._net, (now, totals)
        if previous is None or now <= previous[0]:
            return None, None
        then, old_totals = previous
        # Difference each interface on its own: one that just arrived or went
        # away has nothing to compare, and a counter goes back when it resets.
        shared = totals.keys() & old_totals.keys()
        up, down = (
            sum(max(0, totals[n][i] - old_totals[n][i]) for n in shared) / (now - then)
            for i in (0, 1)
        )
        return up, down
