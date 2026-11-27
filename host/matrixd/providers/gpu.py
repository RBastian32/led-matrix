"""NVIDIA GPU readings over NVML (nvidia-ml-py). A Mac has no NVML."""

import contextlib
import importlib

from matrixd.providers.base import Provider

NO_GPU = "no GPU"
_FIELDS = ("util_percent", "vram_used", "vram_total", "temp_c", "power_w")


def _load_nvml():
    return importlib.import_module("pynvml")


class GpuProvider(Provider):
    """fetch() keys: status ("ok", NO_GPU, or None before the first read),
    util_percent, vram_used, vram_total (bytes), temp_c, power_w. A reading is
    None when unknown.
    Only the first GPU is read.
    """

    def __init__(self, *, load=_load_nvml, **kwargs):
        super().__init__(**kwargs)
        self._load = load
        self._nvml = None  # set while NVML is initialised

    def empty(self) -> dict:
        return {"status": None, **dict.fromkeys(_FIELDS)}

    def read(self) -> dict:
        nvml = self._nvml
        if nvml is None:
            try:
                nvml = self._load()
            except ImportError:
                return self._no_gpu()
            try:
                nvml.nvmlInit()
            except nvml.NVMLError_LibraryNotFound:
                return self._no_gpu()
            # Any other error may pass, so it fails the read.
            self._nvml = nvml
        try:
            if nvml.nvmlDeviceGetCount() == 0:
                return self._no_gpu()
            return self._query(nvml, nvml.nvmlDeviceGetHandleByIndex(0))
        except Exception:
            # Start over next time, as after a driver restart.
            self._nvml = None
            with contextlib.suppress(Exception):
                nvml.nvmlShutdown()
            raise

    def _query(self, nvml, handle) -> dict:
        def ask(query, *args):
            try:
                return query(handle, *args)
            except nvml.NVMLError:  # not every GPU has every reading
                return None

        use = ask(nvml.nvmlDeviceGetUtilizationRates)
        memory = ask(nvml.nvmlDeviceGetMemoryInfo)
        milliwatts = ask(nvml.nvmlDeviceGetPowerUsage)
        values = {
            "util_percent": getattr(use, "gpu", None),
            "vram_used": getattr(memory, "used", None),
            "vram_total": getattr(memory, "total", None),
            "temp_c": ask(nvml.nvmlDeviceGetTemperature, nvml.NVML_TEMPERATURE_GPU),
            "power_w": None if milliwatts is None else milliwatts / 1000,
        }
        if all(value is None for value in values.values()):
            raise RuntimeError("no GPU reading succeeded")
        return {"status": "ok", **values}

    @staticmethod
    def _no_gpu() -> dict:
        return {"status": NO_GPU, **dict.fromkeys(_FIELDS)}
