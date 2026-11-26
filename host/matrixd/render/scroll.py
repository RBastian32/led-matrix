"""The scroll_text widget (SPEC §5.3): a marquee the caller drives with time."""

import math

from PIL import Image

from matrixd.render.fonts import Font
from matrixd.render.text import text, text_width

SPEED = 10  # pixels per second
GAP = 8  # blank columns between repeats


class ScrollText:
    """A line of text in a box `width` wide and one font height tall.

    Text that fits is centred and still. Longer text starts at the left edge,
    scrolls left and repeats.
    """

    def __init__(
        self,
        s: str,
        font: Font,
        color: tuple[int, int, int],
        x: int,
        y: int,
        width: int,
        speed: float = SPEED,
    ) -> None:
        self.s = s
        self.font = font
        self.color = color
        self.x = x
        self.y = y
        self.width = width
        self.speed = speed

    def draw(self, canvas: Image.Image, elapsed: float) -> None:
        """Draws the frame `elapsed` seconds after the marquee started."""
        if self.width <= 0:
            return
        length = text_width(self.s, self.font)
        if length <= self.width:
            lefts = [(self.width - length) // 2]
        else:
            period = length + GAP
            offset = math.floor(elapsed * self.speed) % period
            lefts = [-offset, period - offset]
        # Draw on a copy of the box, which clips the text and keeps the background.
        box = (self.x, self.y, self.x + self.width, self.y + self.font.height)
        strip = canvas.crop(box)
        for left in lefts:
            text(strip, left, 0, self.s, self.font, self.color)
        canvas.paste(strip, box)
