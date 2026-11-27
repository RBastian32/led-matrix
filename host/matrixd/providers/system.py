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
        self._net = None  # (time, (bytes sent, bytes received))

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
        counters = self._psutil.net_io_counters(pernic=True) or {}
        nics = [nic for name, nic in counters.items() if not _is_loopback(name)]
        sent = [getattr(nic, "bytes_sent", None) for nic in nics]
        received = [getattr(nic, "bytes_recv", None) for nic in nics]
        if not nics or None in sent or None in received:
            self._net = None
            return None, None
        now, totals = self._clock(), (sum(sent), sum(received))
        previous, self._net = self._net, (now, totals)
        if previous is None or now <= previous[0]:
            return None, None
        then, old_totals = previous
        # A counter goes back when an interface goes away or resets.
        up, down = (
            max(0, new - old) / (now - then)
            for new, old in zip(totals, old_totals, strict=True)
        )
        return up, down
