"""Score celebrations: which one a score change calls for, and its frames."""

import math

from PIL import Image, ImageDraw

from matrixd.render.canvas import new_canvas
from matrixd.render.fonts import NORMAL, SMALL
from matrixd.render.text import text, text_width
from matrixd.screens.base import WHITE
from matrixd.screens.nfl_live import SIDES, identity, same_game
from matrixd.screens.nfl_next import SILVER

FPS = 30
_EAGLE_SECONDS = 1.0
_MARQUEE_SPEED = 40  # pixels per second
# The middle word is in the team's colour, the others in silver.
_MARQUEE = ("FLY ", "EAGLES ", "FLY")
_MARQUEE_WIDTH = text_width("".join(_MARQUEE), NORMAL)
_FLASH_SECONDS = 1.5
KINDS = ("td", "fg", "safety", "opponent")
_BY_POINTS = {2: "safety", 3: "fg", 6: "td", 7: "td", 8: "td"}

# The eagle faces right. S: wing, G: body (the team's colour), W: head and tail,
# Y: beak.
_EAGLE_COLORS = {
    "S": SILVER,
    "W": WHITE,
    "Y": (255, 200, 0),
}
_WINGS_UP = (
    "..SS...........",
    "...SSS.........",
    "....SSSS.......",
    ".....SSSS..WW..",
    "WW.GGGGGGGGWWYY",
    ".WWGGGGGGGG....",
    "WW...GGGG......",
    "...............",
    "...............",
)
_WINGS_DOWN = (
    "...............",
    "...............",
    "...............",
    "...........WW..",
    "WW.GGGGGGGGWWYY",
    ".WWGGSSSSGG....",
    "WW..SSSS.......",
    "...SSS.........",
    "..SS...........",
)
_WING_SECONDS = 0.15


def frame_rate(fps: int, animating: bool) -> int:
    """The frames per second to run at, given the configured `fps`."""
    return FPS if animating else fps


class ScoreWatch:
    """Compares the favorite's game from one frame to the next."""

    def __init__(self, team: str):
        self.team = team
        self._game: dict | None = None  # identity() of the game being watched
        self._scores: dict = {}  # side -> score
        self._after_td: set[str] = set()  # sides whose latest score was a touchdown
        self._unseen: set[str] = set()  # sides whose next change was not seen

    def update(self, game: dict | None) -> list[str]:
        """The celebrations for what changed, the favorite's first.

        None for `game` (no data, or stale data) makes each side's next score
        a first sight, whose change is not celebrated. A score missing from a
        read leaves the last one standing.
        """
        if game is None:
            self._unseen = set(SIDES)
            return []
        if self._game is None or not same_game(self._game, game):
            self._scores = {}  # nothing to compare: a first sight
            self._after_td.clear()
        self._game = identity(game, self._game)
        found = []  # (is the opponent's, kind): the favorite's sorts first
        for side in SIDES:
            team = game.get(side) or {}
            new = team.get("score")
            if new is None:
                continue
            old = self._scores.get(side)
            self._scores[side] = new
            seen = side not in self._unseen
            self._unseen.discard(side)
            if old is None or new == old:
                continue
            points = new - old
            kind = _BY_POINTS.get(points)
            # After a touchdown, +2 is the try, whenever it shows up.
            if seen and kind and not (points == 2 and side in self._after_td):
                ours = team.get("abbr") == self.team
                found.append((not ours, kind if ours else "opponent"))
            if points == 6:  # 7 and 8 already include the try
                self._after_td.add(side)
            else:
                self._after_td.discard(side)
        return [kind for _, kind in sorted(found)]


class Celebration:
    """draw(t) -> the frame `t` seconds in; it is over after `seconds`.

    A touchdown flashes like the other scores, or flies the eagle if `eagle`.
    A steady frame does not pulse or flash, for quiet hours.
    """

    def __init__(self, kind: str, width: int, height: int, color=WHITE, *, eagle=False):
        """`color` is the favorite team's."""
        self.kind = kind
        self.color = color
        self.size = (width, height)
        self._flies = eagle and kind == "td"
        self.seconds = (
            _EAGLE_SECONDS + (width + _MARQUEE_WIDTH) / _MARQUEE_SPEED
            if self._flies
            else _FLASH_SECONDS
        )

    def loop(self, elapsed: float) -> Image.Image:
        """draw(), starting over each time it ends: for previews."""
        return self.draw(elapsed % self.seconds)

    def draw(self, elapsed: float, steady: bool = False) -> Image.Image:
        canvas = new_canvas(*self.size)
        if self._flies:
            if elapsed < _EAGLE_SECONDS:
                self._eagle(canvas, elapsed)
            else:
                self._scroll(canvas, elapsed - _EAGLE_SECONDS)
        elif self.kind == "opponent":
            # One calm pulse a second, never fully dark.
            phase = 0 if steady else elapsed
            red = round(32 + 96 * (1 + math.cos(math.tau * phase)) / 2)
            canvas.paste((red, 0, 0), (0, 0, *self.size))
        else:
            self._flash(canvas, 0 if steady else elapsed)
        return canvas

    def _eagle(self, canvas: Image.Image, elapsed: float) -> None:
        art = (_WINGS_UP, _WINGS_DOWN)[int(elapsed / _WING_SECONDS) % 2]
        width = len(art[0])
        left = round((canvas.width + width) * elapsed / _EAGLE_SECONDS) - width
        top = (canvas.height - len(art)) // 2
        draw = ImageDraw.Draw(canvas)
        colors = _EAGLE_COLORS | {"G": self.color}
        for row, dots in enumerate(art):
            for column, dot in enumerate(dots):
                if dot != ".":
                    draw.point((left + column, top + row), colors[dot])

    def _scroll(self, canvas: Image.Image, elapsed: float) -> None:
        left = canvas.width - math.floor(elapsed * _MARQUEE_SPEED + 1e-6)
        top = (canvas.height - NORMAL.height) // 2
        for word, color in zip(_MARQUEE, (SILVER, self.color, SILVER), strict=True):
            text(canvas, left, top, word, NORMAL, color)
            left += text_width(word, NORMAL) + 1

    def _flash(self, canvas: Image.Image, elapsed: float) -> None:
        label = "TD!" if self.kind == "td" else self.kind.upper()
        font = NORMAL if text_width(label, NORMAL) <= canvas.width - 2 else SMALL
        top = (canvas.height - font.height) // 2
        text(canvas, canvas.width // 2, top, label, font, SILVER, "center")
        if int(elapsed * 4 + 1e-6) % 2 == 0:
            ImageDraw.Draw(canvas).rectangle(
                (0, 0, canvas.width - 1, canvas.height - 1), outline=self.color
            )
