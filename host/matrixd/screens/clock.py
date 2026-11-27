"""The time, the date and a seconds bar."""

from PIL import Image

from matrixd.render.fonts import NORMAL, TINY
from matrixd.render.text import text
from matrixd.render.widgets import hbar
from matrixd.screens.base import CYAN, DAYS, WHITE, Context, Screen
from matrixd.screens.nfl_next import SILVER, favorite_color, game_day


class Clock(Screen):
    def __init__(self, team: str = "", color=None):
        self.team = team
        self.color = color

    def render(self, ctx: Context) -> Image.Image:
        canvas = ctx.canvas()
        now = ctx.now
        # The colon is lit for the first half of each second.
        colon = ":" if now.microsecond < 500_000 else " "
        time = f"{now.hour % 12 or 12}{colon}{now.minute:02}"
        centre = ctx.width // 2
        primary, accent = WHITE, CYAN
        if game_day(ctx, self.team):
            schedule = ctx.nfl_schedule
            primary = favorite_color(
                self.team, self.color, schedule.get("next"), schedule.get("last")
            )
            accent = SILVER
        text(canvas, centre, 1, time, NORMAL, primary, "center")
        date = f"{DAYS[now.weekday()]} {now.day}"
        text(canvas, centre, 9, date, TINY, accent, "center")
        hbar(canvas, 0, ctx.height - 1, ctx.width, 1, now.second / 60, [accent])
        return canvas
