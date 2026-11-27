"""The model Ollama has loaded, and how full the video memory is."""

from PIL import Image

from matrixd.providers.gpu import NO_GPU
from matrixd.render.fonts import NORMAL, TINY
from matrixd.render.icons import icon
from matrixd.render.scroll import ScrollText
from matrixd.render.text import text, text_width
from matrixd.render.widgets import hbar
from matrixd.screens.base import RAMP, WHITE, Context, Screen, ratio

# config.example.toml [ollama] vram_total_gb overrides it.
DEFAULT_VRAM_TOTAL_GB = 24

_BRAIN = (255, 80, 180)
_NAME_X = 9  # past the 8 px icon and a blank column
_VRAM_Y = 10
_BAR_X = text_width("VRAM", TINY) + 2


class LocalAi(Screen):
    """Relevant only while a model is loaded."""

    def __init__(self, vram_total_gb: float = DEFAULT_VRAM_TOTAL_GB):
        self.vram_total_gb = vram_total_gb

    def is_relevant(self, ctx: Context) -> bool:
        return bool(ctx.ollama.get("models"))

    def vram_fraction(self, ctx: Context) -> float | None:
        """NVML's used/total with a GPU, else what Ollama says its models take."""
        if ctx.gpu.get("status") != NO_GPU:
            gpu = {} if ctx.gpu_stale else ctx.gpu
            return ratio(gpu.get("vram_used"), gpu.get("vram_total"))
        sizes = [m.get("size_vram") for m in ctx.ollama.get("models", [])]
        known = [size for size in sizes if size is not None]
        used = sum(known) if known else None
        return ratio(used, self.vram_total_gb * 1024**3)

    def render(self, ctx: Context) -> Image.Image:
        canvas = ctx.canvas()
        icon(canvas, 0, 0, "brain", _BRAIN)
        largest = max(
            ctx.ollama.get("models", []),
            key=lambda m: m.get("size") or 0,
            default={},
        )
        name = str(largest.get("name") or "?")
        width = ctx.width - _NAME_X
        ScrollText(name, NORMAL, WHITE, _NAME_X, 0, width).draw(canvas, ctx.elapsed)
        text(canvas, 0, _VRAM_Y, "VRAM", TINY, WHITE)
        width = ctx.width - _BAR_X
        frac = self.vram_fraction(ctx)
        hbar(canvas, _BAR_X, _VRAM_Y, width, TINY.height, frac, RAMP)
        return canvas
