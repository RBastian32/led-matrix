"""CPU, GPU, RAM and GPU temperature as labelled bars."""

import math

from PIL import Image

from matrixd.providers.gpu import NO_GPU
from matrixd.render.fonts import TINY
from matrixd.render.text import text, text_width
from matrixd.render.widgets import hbar
from matrixd.screens.base import RAMP, WHITE, Context, Screen, ratio

PAGE_SECONDS = 5
_ROWS = (2, 9)  # the top of each of a page's two rows
_BAR_X = text_width("CPU", TINY) + 1
_NUMBER_WIDTH = text_width("99", TINY)


class Vitals(Screen):
    """Two pages with a GPU (CPU and GPU, then RAM and TMP), else one."""

    def __init__(self, page_seconds: float = PAGE_SECONDS):
        self.page_seconds = page_seconds

    def render(self, ctx: Context) -> Image.Image:
        pages = self.pages(ctx)
        # The margin absorbs float error in a time summed from frame periods.
        page = pages[int((ctx.elapsed + 1e-6) // self.page_seconds) % len(pages)]
        canvas = ctx.canvas()
        for y, (label, value) in zip(_ROWS, page, strict=True):
            _row(canvas, y, label, value)
        return canvas

    def pages(self, ctx: Context) -> list:
        """Pages of (label, value) rows; a value is 0-100, or None if unknown."""
        system = ctx.fresh_system
        cpu = ("CPU", system.get("cpu_percent"))
        used = ratio(system.get("ram_used"), system.get("ram_total"))
        ram = ("RAM", None if used is None else used * 100)
        # An unknown status is a GPU that has not been read, not a missing one.
        if ctx.gpu.get("status") == NO_GPU:
            return [(cpu, ram)]
        gpu = ctx.fresh_gpu
        return [
            (cpu, ("GPU", gpu.get("util_percent"))),
            (ram, ("TMP", gpu.get("temp_c"))),
        ]


def _row(canvas: Image.Image, y: int, label: str, value: float | None) -> None:
    text(canvas, 0, y, label, TINY, WHITE)
    number, frac = "--", None
    if value is not None and math.isfinite(value):
        number = str(min(math.floor(value + 0.5), 99))
        frac = value / 100  # hbar clips, and fills the bar from 99 up
    width = canvas.width - _BAR_X - _NUMBER_WIDTH - 1
    hbar(canvas, _BAR_X, y, width, TINY.height, frac, RAMP)
    text(canvas, canvas.width - 1, y, number, TINY, WHITE, "right")
