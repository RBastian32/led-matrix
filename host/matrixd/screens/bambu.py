"""The printer progress screen and its offline simulator preview."""

from datetime import UTC, datetime

from PIL import Image

from matrixd.providers.bambu import ACTIVE_STATES, TERMINAL_STATES
from matrixd.render.fonts import NORMAL, TINY
from matrixd.render.text import text
from matrixd.render.widgets import hbar
from matrixd.screens.base import WHITE, Context, Screen

_AMBER = (255, 180, 0)
_RED = (255, 45, 45)
_GREEN = (0, 220, 90)
_TRACK = (28, 28, 36)
_HOLD_SECONDS = 15 * 60


def _remaining(minutes: int | None) -> str:
    if minutes is None:
        return "--"
    if minutes == 0:
        return "<1m"
    hours, remainder = divmod(minutes, 60)
    if not hours:
        return f"{remainder}m"
    if hours < 100 and remainder:
        return f"{hours}h {remainder:02d}m"
    # Six digits and the unit fit in the seven-glyph middle band.
    return f"{min(hours, 999999)}h"


class BambuScreen(Screen):
    def is_relevant(self, ctx: Context) -> bool:
        data = ctx.fresh_bambu
        state = data.get("state")
        if state in TERMINAL_STATES:
            age = data.get("finished_age_s")
            return age is None or age < _HOLD_SECONDS
        return state in ACTIVE_STATES

    def render(self, ctx: Context) -> Image.Image:
        data = ctx.fresh_bambu
        percent = data.get("percent")
        progress = "--%" if percent is None else f"{percent}%"
        fraction = None if percent is None else percent / 100
        minutes = data.get("remaining_minutes")
        canvas = ctx.canvas()
        match data.get("state"):
            case "PREPARE":
                top = ("PREP", (0, 210, 255))
                middle = (
                    _remaining(minutes) if minutes else "HEATING",
                    (175, 245, 255),
                )
                fill = _AMBER
            case "RUNNING":
                top = (progress, WHITE)
                middle = (_remaining(minutes), (0, 220, 255))
                fill = _GREEN
            case "PAUSE":
                top = (progress, _AMBER)
                middle = ("PAUSED", _AMBER)
                fill = _AMBER
            case "FINISH":
                top = ("DONE", (0, 230, 80))
                middle = ("100%", (175, 255, 195))
                fraction, fill = 1.0, _GREEN
            case "FAILED":
                top = ("FAIL", _RED)
                middle = (
                    progress if percent is not None else "STOPPED",
                    (255, 185, 185),
                )
                fill = _RED
            case _:
                return canvas
        label, color = top
        text(canvas, ctx.width // 2, 0, label, NORMAL, color, "center")
        label, color = middle
        text(canvas, ctx.width // 2, 8, label, TINY, color, "center")
        hbar(canvas, 0, 14, ctx.width, 2, 1.0, (_TRACK,))
        hbar(canvas, 0, 14, ctx.width, 2, fraction, (fill,))
        return canvas


_PREVIEW_REPORTS = {
    "prepare": {"state": "PREPARE", "percent": 0},
    "running": {"state": "RUNNING", "percent": 45, "remaining_minutes": 83},
    "pause": {"state": "PAUSE", "percent": 60},
    "finish": {"state": "FINISH", "percent": 100},
    "failed": {"state": "FAILED", "percent": 74},
}
PRINTER_SCENES = tuple(_PREVIEW_REPORTS)


class BambuPreview:
    """Cycle through fixed print reports without connecting to a printer."""

    SCENE_SECONDS = 3

    def __init__(self, width: int, height: int, scene: str = "cycle"):
        self.width, self.height = width, height
        self.scene = scene
        self.cycle_seconds = self.SCENE_SECONDS * (
            len(PRINTER_SCENES) if scene == "cycle" else 1
        )
        self._screen = BambuScreen()

    def draw(self, elapsed: float) -> Image.Image:
        scene = self.scene
        if scene == "cycle":
            index = int(elapsed // self.SCENE_SECONDS) % len(PRINTER_SCENES)
            scene = PRINTER_SCENES[index]
        return self._screen.render(
            Context(
                self.width,
                self.height,
                datetime(2026, 11, 28, tzinfo=UTC),
                bambu=_PREVIEW_REPORTS[scene],
            )
        )
