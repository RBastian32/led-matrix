"""Score celebrations: which one a score change calls for, and its frames."""

import math

from PIL import Image, ImageDraw

from matrixd.render.canvas import new_canvas
from matrixd.render.fonts import NORMAL, SMALL
from matrixd.render.text import text, text_width
from matrixd.screens.base import WHITE
from matrixd.screens.nfl_live import game_key
from matrixd.screens.nfl_next import EAGLES_GREEN, EAGLES_SILVER

FPS = 30
# The eagle and the marquee are the Eagles', so no other favorite gets them.
TEAM = "PHI"
_EAGLE_SECONDS = 1.0
_MARQUEE_SPEED = 40  # pixels per second
_MARQUEE = (("FLY ", EAGLES_SILVER), ("EAGLES ", EAGLES_GREEN), ("FLY", EAGLES_SILVER))
_MARQUEE_WIDTH = text_width("".join(word for word, _ in _MARQUEE), NORMAL)
_FLASH_SECONDS = 1.5
KINDS = ("td", "fg", "safety", "opponent")
_BY_POINTS = {2: "safety", 3: "fg", 6: "td", 7: "td", 8: "td"}

# The eagle faces right. S: wing, G: body, W: head and tail, Y: beak.
_EAGLE_COLORS = {
    "S": EAGLES_SILVER,
    "G": EAGLES_GREEN,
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
        self._last: tuple | None = None  # (game, {side: score})
        # Sides whose try is still to come, and the game clock at the touchdown.
        self._after_td: set[str] = set()
        self._td_time: tuple | None = None

    def update(self, game: dict | None) -> list[str]:
        """The celebrations for what changed, the favorite's first.

        None for `game` (no data, or stale data) forgets the score, so the next
        game seen is a first sight.
        """
        if game is None:
            self._last = None
            return []
        key = game_key(game)
        teams = {side: game.get(side) or {} for side in ("away", "home")}
        scores = {side: team.get("score") for side, team in teams.items()}
        last, self._last = self._last, (key, scores)
        if last is None or last[0] != key:
            self._after_td.clear()
            return []
        # The try is untimed: once the clock has moved, it is over.
        game_time = game.get("period"), game.get("clock")
        if game_time != self._td_time:
            self._after_td.clear()
        changes = {
            side: new - last[1][side]
            for side, new in scores.items()
            if None not in (new, last[1][side]) and new != last[1][side]
        }
        found = []  # (is the opponent's, kind): the favorite's sorts first
        for side, points in changes.items():
            kind = _BY_POINTS.get(points)
            if kind and not (side in self._after_td and points in (1, 2)):
                ours = teams[side].get("abbr") == self.team
                found.append((not ours, kind if ours else "opponent"))
        if changes:  # Any score ends an earlier try.
            self._after_td = {side for side, points in changes.items() if points == 6}
            self._td_time = game_time  # 7 and 8 already include the try
        return [kind for _, kind in sorted(found)]


class Celebration:
    """draw(t) -> the frame `t` seconds in; it is over after `seconds`.

    A steady frame does not pulse or flash, for quiet hours.
    """

    def __init__(self, kind: str, width: int, height: int):
        self.kind = kind
        self.size = (width, height)
        self.seconds = (
            _EAGLE_SECONDS + (width + _MARQUEE_WIDTH) / _MARQUEE_SPEED
            if kind == "td"
            else _FLASH_SECONDS
        )

    def loop(self, elapsed: float) -> Image.Image:
        """draw(), starting over each time it ends: for previews."""
        return self.draw(elapsed % self.seconds)

    def draw(self, elapsed: float, steady: bool = False) -> Image.Image:
        canvas = new_canvas(*self.size)
        if self.kind == "td":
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
        for row, dots in enumerate(art):
            for column, dot in enumerate(dots):
                if dot != ".":
                    draw.point((left + column, top + row), _EAGLE_COLORS[dot])

    def _scroll(self, canvas: Image.Image, elapsed: float) -> None:
        left = canvas.width - math.floor(elapsed * _MARQUEE_SPEED + 1e-6)
        top = (canvas.height - NORMAL.height) // 2
        for word, color in _MARQUEE:
            text(canvas, left, top, word, NORMAL, color)
            left += text_width(word, NORMAL) + 1

    def _flash(self, canvas: Image.Image, elapsed: float) -> None:
        label = self.kind.upper()
        font = NORMAL if text_width(label, NORMAL) <= canvas.width - 2 else SMALL
        top = (canvas.height - font.height) // 2
        text(canvas, canvas.width // 2, top, label, font, EAGLES_SILVER, "center")
        if int(elapsed * 4 + 1e-6) % 2 == 0:
            ImageDraw.Draw(canvas).rectangle(
                (0, 0, canvas.width - 1, canvas.height - 1), outline=EAGLES_GREEN
            )
