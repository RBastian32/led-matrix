"""The time, the date and a seconds bar."""

from PIL import Image

from matrixd.render.fonts import NORMAL, TINY
from matrixd.render.text import text
from matrixd.render.widgets import hbar
from matrixd.screens.base import CYAN, WHITE, Context, Screen

# Not strftime: its names follow the locale.
_DAYS = ("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")


class Clock(Screen):
    def render(self, ctx: Context) -> Image.Image:
        canvas = ctx.canvas()
        now = ctx.now
        # The colon is lit for the first half of each second.
        colon = ":" if now.microsecond < 500_000 else " "
        time = f"{now.hour % 12 or 12}{colon}{now.minute:02}"
        centre = ctx.width // 2
        text(canvas, centre, 1, time, NORMAL, WHITE, "center")
        date = f"{_DAYS[now.weekday()]} {now.day}"
        text(canvas, centre, 9, date, TINY, CYAN, "center")
        hbar(canvas, 0, ctx.height - 1, ctx.width, 1, now.second / 60, [CYAN])
        return canvas
