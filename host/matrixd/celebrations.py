"""Score celebrations: which one a score change calls for, and its frames."""

import math

from PIL import Image, ImageDraw

from matrixd.render.canvas import new_canvas
from matrixd.render.color import ensure_visible
from matrixd.render.fonts import NORMAL, SMALL, TINY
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
_TD_SECONDS = 3  # the favorite's touchdown without the eagle (SPEC §5.5)
# A field goal, a safety and the sad eagle: the scene, then its result.
_SCENE_SECONDS = 1.5
_RESULT_SECONDS = 1.5
# The opponent that previews show: no real team.
PREVIEW_OPPONENT = ("OPP", 7)
Opponent = tuple[str | None, int | None]  # abbreviation, new score
KINDS = ("td", "fg", "safety", "opponent")
_BY_POINTS = {2: "safety", 3: "fg", 6: "td", 7: "td", 8: "td"}
_FLASH_LABELS = {"td": "TD!", "fg": "FG", "safety": "SAFETY"}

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
# Head hanging, wings down.
_SAD_EAGLE = (
    "......GGGG.....",
    "....GGGGGGWW...",
    "...SGGGGGGWWW..",
    "..SSSGGGG..WWY.",
    "..SSSGGGG...YY.",
    ".SSS.GGGG....Y.",
    ".SS...GG.......",
    "SS...Y..Y......",
    "S...YY.YY......",
)
_TEAR = (0, 160, 255)

# A football player, standing; turned on its side when down.
_PLAYER = (".##.", ".##.", "####", "####", ".##.", ".##.", "#..#", "#..#")
_PLAYER_DOWN = tuple("".join(row) for row in zip(*_PLAYER))
_BALL = (200, 100, 30)
_POSTS = (255, 200, 0)
_FIELD = (0, 60, 0)
_TACKLE_SECONDS = 1.0  # until the tackler reaches the carrier


def _dim(color):
    return tuple(c // 2 for c in color)


def _sprite(draw, left, top, art, colors):
    for row, dots in enumerate(art):
        for column, dot in enumerate(dots):
            if dot != ".":
                draw.point((left + column, top + row), colors[dot])


def _fit(canvas, label, *, margin: int = 0):
    """The largest font for `label`; TINY if even SMALL is too wide."""
    if text_width(label, NORMAL) <= canvas.width - 2:
        return NORMAL
    return SMALL if text_width(label, SMALL) <= canvas.width - 2 * margin else TINY


def _safety_label(width: int) -> str:
    """SAFETY if it fits in `width`, else SFTY."""
    return "SAFETY" if text_width("SAFETY", TINY) <= width else "SFTY"


def _legible(color):
    """`color`, brightened if a word in it would not show on black."""
    return ensure_visible(bytes(color).hex())


def _centred(canvas, y, label, font, color):
    text(canvas, canvas.width // 2, y, label, font, color, "center")


def frame_rate(fps: int, animating: bool) -> int:
    """The frames per second to run at, given the configured `fps`."""
    return FPS if animating else fps


class ScoreWatch:
    """Compares a game's scores from one frame to the next."""

    def __init__(self, team: str):
        self.team = team
        self.opponent: Opponent = (None, None)  # the latest to score
        self._game: dict | None = None  # identity() of the game being watched
        self._scores: dict = {}  # side -> score
        self._after_td: set[str] = set()  # sides whose latest score was a touchdown
        self._unseen: set[str] = set()  # sides whose next change was not seen

    def update(self, game: dict | None) -> list[str]:
        """The celebrations for what changed in the favorite's game."""
        found = []  # (is the opponent's, kind): the favorite's sorts first
        for side, kind in self.changes(game):
            # An earlier read's abbreviation stands in for a missing one.
            abbr = self._game[side]["abbr"]
            ours = abbr == self.team
            if not ours:
                self.opponent = (abbr, self._scores[side])
            found.append((not ours, kind if ours else "opponent"))
        return [kind for _, kind in sorted(found)]

    def changes(self, game: dict | None) -> list[tuple[str, str]]:
        """The scoring sides and kinds for the changes in this read.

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
        found = []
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
                found.append((side, kind))
            if points == 6:  # 7 and 8 already include the try
                self._after_td.add(side)
            else:
                self._after_td.discard(side)
        return found


class Celebration:
    """draw(t) -> the frame `t` seconds in; it is over after `seconds`.

    A field goal and a safety each play a scene. A touchdown flashes, or flies
    the eagle if `eagle`. An opponent's score pulses red under who scored it,
    or droops the eagle first if `eagle`.
    A steady frame does not pulse or flash, for quiet hours.
    """

    def __init__(
        self,
        kind: str,
        width: int,
        height: int,
        color=WHITE,
        *,
        eagle=False,
        short=False,
        opponent: Opponent = (None, None),
    ):
        """`color` is the team's, and `short` uses only the scoring flash.

        Kind "opponent" shows `opponent`, leaving out what is None.
        """
        self.kind = kind
        self.color = color
        self.size = (width, height)
        self.opponent = opponent
        self._short = short
        self._flies = eagle and kind == "td"
        self._mourns = eagle and kind == "opponent"
        if short:
            self.seconds = _FLASH_SECONDS
        elif self._flies:
            self.seconds = _EAGLE_SECONDS + (width + _MARQUEE_WIDTH) / _MARQUEE_SPEED
        elif self._mourns or kind in ("fg", "safety"):
            self.seconds = _SCENE_SECONDS + _RESULT_SECONDS
        elif kind == "td":
            self.seconds = _TD_SECONDS
        else:
            self.seconds = _FLASH_SECONDS

    def loop(self, elapsed: float) -> Image.Image:
        """draw(), starting over each time it ends: for previews."""
        return self.draw(elapsed % self.seconds)

    def draw(self, elapsed: float, steady: bool = False) -> Image.Image:
        canvas = new_canvas(*self.size)
        # The margin absorbs float error in a time summed from frame periods.
        in_scene = elapsed + 1e-6 < _SCENE_SECONDS
        if self._short:
            self._flash(canvas, 0 if steady else elapsed)
        elif self._flies:
            if elapsed < _EAGLE_SECONDS:
                self._eagle(canvas, elapsed)
            else:
                self._scroll(canvas, elapsed - _EAGLE_SECONDS)
        elif self.kind == "fg":
            if in_scene:
                self._kick(canvas, elapsed / _SCENE_SECONDS)
            else:
                font = _fit(canvas, "GOOD!")
                top = (canvas.height - font.height) // 2
                _centred(canvas, top, "GOOD!", font, _legible(self.color))
        elif self.kind == "safety":
            if in_scene:
                self._tackle(canvas, elapsed)
            else:
                self._safety_result(canvas)
        elif self._mourns:
            if in_scene:
                self._droop(canvas, elapsed / _SCENE_SECONDS)
            else:
                self._opponent_score(canvas)
        elif self.kind == "opponent":
            # One calm pulse a second, never fully dark.
            phase = 0 if steady else elapsed
            red = round(32 + 96 * (1 + math.cos(math.tau * phase)) / 2)
            canvas.paste((red, 0, 0), (0, 0, *self.size))
            self._opponent_score(canvas)
        else:
            self._flash(canvas, 0 if steady else elapsed)
        return canvas

    def _safety_result(self, canvas: Image.Image) -> None:
        """SAFETY (or SFTY on narrow canvases) above +2."""
        label = _safety_label(canvas.width)
        word, points = _fit(canvas, label), SMALL
        if word.height + points.height >= canvas.height:  # no room for a gap
            word = points = TINY
        rows = [(label, word, _legible(self.color)), ("+2", points, WHITE)]
        rows = [row for row in rows if text_width(row[0], row[1]) <= canvas.width]
        spare = canvas.height - sum(font.height for _, font, _ in rows)
        gap = min(2, spare) if len(rows) > 1 else 0
        top = (spare - gap) // 2
        for text_label, font, color in rows:
            _centred(canvas, top, text_label, font, color)
            top += font.height + gap

    def _opponent_score(self, canvas: Image.Image) -> None:
        """The abbreviation above the score.

        What is unknown, or too wide for the canvas, is left out.
        """
        rows = [str(value) for value in self.opponent if value is not None]
        rows = [r for r in rows if text_width(r, SMALL) <= canvas.width - 2]
        fonts = [_fit(canvas, label) for label in rows]
        pitch = NORMAL.height + 1
        if len(rows) * pitch - 1 > canvas.height:
            fonts, pitch = [TINY] * len(rows), TINY.height + 1
        top = (canvas.height - (len(rows) * pitch - 1)) // 2
        for row, (label, font) in enumerate(zip(rows, fonts, strict=True)):
            _centred(canvas, top + row * pitch, label, font, WHITE)

    def _kick(self, canvas: Image.Image, progress: float) -> None:
        """The ball arcs from the kicker over the crossbar."""
        draw = ImageDraw.Draw(canvas)
        ground = canvas.height - 1
        scale = ground / 15  # the heights below are for a 16-row canvas
        crossbar = round(9 * scale)
        draw.line((0, ground, canvas.width - 1, ground), _FIELD)
        right = canvas.width - 2  # the goalposts stand at the right edge
        left, middle = right - 6, right - 3
        for post in (left, right):
            draw.line((post, 0, post, crossbar), _POSTS)
        draw.line((left, crossbar, right, crossbar), _POSTS)
        draw.line((middle, crossbar + 1, middle, ground - 1), _POSTS)
        kicker = {"#": _legible(self.color)}
        _sprite(draw, 0, ground - len(_PLAYER), _PLAYER, kicker)
        x = round(5 + (middle - 5) * progress)
        y = round(
            ground - 2 - scale * 9 * progress - scale * 24 * progress * (1 - progress)
        )
        draw.rectangle((x - 1, y, x + 1, y + 1), fill=_BALL)

    def _tackle(self, canvas: Image.Image, elapsed: float) -> None:
        """The favorite's tackler downs the ball carrier in the end zone."""
        draw = ImageDraw.Draw(canvas)
        ground = canvas.height - 1
        drop = ground - 15  # the rows below are for a 16-row canvas
        draw.rectangle((0, ground, 10, ground), fill=_dim(self.color))  # end zone
        draw.line((11, ground, canvas.width - 1, ground), _FIELD)
        draw.line((11, 5 + drop, 11, ground), WHITE)  # the goal line
        carrier, tackler = {"#": SILVER}, {"#": _legible(self.color)}
        if elapsed < _TACKLE_SECONDS:
            _sprite(draw, 3, 7 + drop, _PLAYER, carrier)
            draw.rectangle((6, 10 + drop, 7, 11 + drop), fill=_BALL)
            start = min(26, canvas.width - 6)  # on a narrow canvas too
            left = round(start - (start - 7) * elapsed / _TACKLE_SECONDS)
            _sprite(draw, left, 7 + drop, _PLAYER, tackler)
        else:
            _sprite(draw, 0, 11 + drop, _PLAYER_DOWN, carrier)
            _sprite(draw, 2, 8 + drop, _PLAYER_DOWN, tackler)
            draw.rectangle((8, 13 + drop, 9, 14 + drop), fill=_BALL)

    def _droop(self, canvas: Image.Image, progress: float) -> None:
        """The eagle sinks, dim, and sheds a tear."""
        draw = ImageDraw.Draw(canvas)
        colors = _EAGLE_COLORS | {"G": self.color}
        colors = {dot: _dim(color) for dot, color in colors.items()}
        left = (canvas.width - len(_SAD_EAGLE[0])) // 2
        top = 2 + round(3 * progress)
        _sprite(draw, left, top, _SAD_EAGLE, colors)
        fall = int(progress * 12) % 6
        draw.point((left + 14, top + 3 + fall), _dim(_TEAR))

    def _eagle(self, canvas: Image.Image, elapsed: float) -> None:
        art = (_WINGS_UP, _WINGS_DOWN)[int(elapsed / _WING_SECONDS) % 2]
        width = len(art[0])
        left = round((canvas.width + width) * elapsed / _EAGLE_SECONDS) - width
        top = (canvas.height - len(art)) // 2
        colors = _EAGLE_COLORS | {"G": self.color}
        _sprite(ImageDraw.Draw(canvas), left, top, art, colors)

    def _scroll(self, canvas: Image.Image, elapsed: float) -> None:
        left = canvas.width - math.floor(elapsed * _MARQUEE_SPEED + 1e-6)
        top = (canvas.height - NORMAL.height) // 2
        for word, color in zip(_MARQUEE, (SILVER, self.color, SILVER), strict=True):
            text(canvas, left, top, word, NORMAL, color)
            left += text_width(word, NORMAL) + 1

    def _flash(self, canvas: Image.Image, elapsed: float) -> None:
        label = _FLASH_LABELS.get(self.kind, "TD!")
        if label == "SAFETY":
            label = _safety_label(canvas.width - 2)
        font = _fit(canvas, label, margin=1)
        top = (canvas.height - font.height) // 2
        _centred(canvas, top, label, font, SILVER)
        if int(elapsed * 4 + 1e-6) % 2 == 0:
            ImageDraw.Draw(canvas).rectangle(
                (0, 0, canvas.width - 1, canvas.height - 1), outline=self.color
            )


def preview(kind: str, width: int, height: int, color, eagle: bool) -> Celebration:
    """The celebration as sim and send-test show it, with no live game."""
    return Celebration(
        kind, width, height, color, eagle=eagle, opponent=PREVIEW_OPPONENT
    )
