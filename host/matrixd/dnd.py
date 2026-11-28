"""The do-not-disturb sign: ON AIR or BUSY over the whole panel.

ON AIR shows while the microphone or camera is in use, and wins over BUSY,
which 'matrixd busy' toggles. BUSY lasts until toggled or until run ends.
"""

from PIL import Image, ImageDraw

from matrixd.render.canvas import new_canvas
from matrixd.render.fonts import NORMAL, SMALL
from matrixd.render.text import text

ON_AIR = "on_air"
BUSY = "busy"

# label, font, colour
_SIGNS = {
    ON_AIR: ("ON AIR", SMALL, (255, 0, 0)),  # NORMAL is too wide for 32 px
    BUSY: ("BUSY", NORMAL, (255, 200, 0)),
}


class DoNotDisturb:
    def __init__(self, detector) -> None:
        """`detector` is an InUseProvider, or None for no automatic ON AIR."""
        self._detector = detector
        self._busy = False

    def toggle_busy(self) -> bool:
        """Switches BUSY; True when it is now on."""
        self._busy = not self._busy
        return self._busy

    def sign(self) -> str | None:
        """The sign to show now: ON_AIR, BUSY or None."""
        used = self._detector.fetch() if self._detector else {}
        if used.get("mic") or used.get("camera"):
            return ON_AIR
        return BUSY if self._busy else None


def draw_sign(kind: str, width: int, height: int) -> Image.Image:
    """The sign: its word between two bars, all steady."""
    label, font, color = _SIGNS[kind]
    canvas = new_canvas(width, height)
    draw = ImageDraw.Draw(canvas)
    for top in (0, height - 2):
        draw.rectangle((0, top, width - 1, top + 1), fill=color)
    text(canvas, width // 2, (height - font.height) // 2, label, font, color, "center")
    return canvas
