"""The widget showcase: pages with every font, widget and icon.

Laid out for the 32x16 panel; a different size clips or leaves it black. The
frame depends only on the elapsed time.
"""

import math
from functools import partial

from PIL import Image

from matrixd.render.canvas import new_canvas
from matrixd.render.fonts import BIG, NORMAL, SMALL, TINY, Font
from matrixd.render.icons import ICONS, icon
from matrixd.render.scroll import ScrollText
from matrixd.render.text import text
from matrixd.render.widgets import hbar, sparkline

PAGE_SECONDS = 3

WHITE = (255, 255, 255)
CYAN = (0, 255, 255)
GREEN = (0, 255, 0)
YELLOW = (255, 200, 0)
RED = (255, 0, 0)

ICON_COLOURS = {
    "sun": YELLOW,
    "cloud": WHITE,
    "rain": (0, 120, 255),
    "snow": CYAN,
    "football": (200, 90, 20),
    "gpu": GREEN,
    "cpu": CYAN,
    "brain": (255, 80, 180),
    "clock": WHITE,
    "bell": YELLOW,
}
# Three 8x8 icons across and two down, with blank columns between them.
_ICONS_PER_PAGE = 6


class Showcase:
    """Cycles through the pages, PAGE_SECONDS each."""

    def __init__(self, width: int, height: int):
        self.width, self.height = width, height
        names = list(ICONS)
        self.pages = [
            self._lines(TINY, "ABC 123", "xyz !?%"),
            self._lines(SMALL, "Abc123", "%+-=?!"),
            self._lines(NORMAL, "Hello", "12:45"),
            # The big font has digits, ":" and "-" only, four to a page.
            *(self._lines(BIG, digits) for digits in ("0123", "4567", "89:-")),
            self._bars,
            self._graph,
            self._marquee,
            *(
                partial(self._icons, names[i : i + _ICONS_PER_PAGE])
                for i in range(0, len(names), _ICONS_PER_PAGE)
            ),
        ]
        self.cycle_seconds = PAGE_SECONDS * len(self.pages)

    def draw(self, elapsed: float) -> Image.Image:
        """The frame `elapsed` seconds in."""
        # The margin absorbs float error in a time summed from frame periods.
        turn, into = divmod(elapsed + 1e-6, PAGE_SECONDS)
        canvas = new_canvas(self.width, self.height)
        self.pages[int(turn) % len(self.pages)](canvas, into)
        return canvas

    def _lines(self, font: Font, *lines: str):
        """A still page of centred lines, spread evenly down the panel."""

        def page(canvas: Image.Image, into: float) -> None:
            band = self.height // len(lines)
            for n, line in enumerate(lines):
                y = n * band + (band - font.height) // 2
                text(canvas, self.width // 2, y, line, font, WHITE, "center")

        return page

    def _bars(self, canvas: Image.Image, into: float) -> None:
        ramp = [GREEN, YELLOW, RED]
        # Three bars filling at different rates.
        for y, rate in ((1, 1.0), (6, 0.7), (11, 0.4)):
            hbar(canvas, 0, y, self.width, 4, (into + 0.5) / PAGE_SECONDS * rate, ramp)

    def _graph(self, canvas: Image.Image, into: float) -> None:
        # A wave that moves left, one sample per column.
        series = [math.sin(x * 0.35 + into * 4) for x in range(self.width)]
        sparkline(canvas, 0, 1, self.width, self.height - 2, series, CYAN)

    def _marquee(self, canvas: Image.Image, into: float) -> None:
        y = (self.height - NORMAL.height) // 2
        message = "Scrolling text 0123456789"
        ScrollText(message, NORMAL, YELLOW, 0, y, self.width).draw(canvas, into)

    def _icons(self, names: list[str], canvas: Image.Image, into: float) -> None:
        for n, name in enumerate(names):
            x, y = 1 + n % 3 * 11, n // 3 * 8
            icon(canvas, x, y, name, ICON_COLOURS[name])
