"""The favorite's live score and the league slate on a 32×16 panel."""

import math
import re

from PIL import Image, ImageDraw

from matrixd.render.fonts import NORMAL, TINY
from matrixd.render.text import text, text_width
from matrixd.screens.base import WHITE, Context, Screen
from matrixd.screens.nfl_next import team_color

PAGE_SECONDS = 5
_SLATE_STEP_SECONDS = 0.5
_SLATE_PAUSE_STEPS = 3


def _draw_line(canvas, label, y, color=WHITE, *, left=1, right=1, font=TINY):
    width = canvas.width - left - right
    if text_width(label, font) <= width and y + font.height < canvas.height:
        text(canvas, left + width // 2, y, label, font, color, "center")


def _clock(game):
    clock = game.get("clock") or ""
    if not re.fullmatch(r"\d{1,2}:\d{2}", clock):
        clock = ""
    period = game.get("period") or 0
    label = "OT" if period == 5 else f"{period - 4}OT" if period > 5 else f"Q{period}"
    return " ".join(part for part in (label if period > 0 else "", clock) if part)


def _draw_clock(canvas, label, y, inset):
    width = canvas.width - 2 * inset
    if text_width(label, TINY) <= width:
        _draw_line(canvas, label, y, left=inset, right=inset)
        return

    period, _, clock = label.partition(" ")
    period_width = text_width(period, TINY)
    clock_width = text_width(clock, TINY)
    # Tighten the gap before the time so all digits fit inside the border.
    gap = min(TINY.width, width - period_width - clock_width)
    if clock and gap >= 0 and y + TINY.height < canvas.height:
        left = canvas.width // 2 - (period_width + gap + clock_width) // 2
        text(canvas, left, y, period, TINY, WHITE)
        text(canvas, left + period_width + gap, y, clock, TINY, WHITE)


def _down(game, width):
    match = re.match(
        r"([1-4](?:ST|ND|RD|TH))\s*&\s*(GOAL|\d{1,2})\b",
        (game.get("down_distance") or "").upper(),
    )
    if not match:
        return ""
    down, distance = match.groups()
    for label in (
        f"{down} & {distance}",
        f"{down}&{distance}",
        f"{down[0]}&{distance}",
    ):
        if text_width(label, TINY) <= width:
            return label
    return ""


def _is_halftime(game):
    return "HALFTIME" in (game.get("detail") or "").upper()


_IDENTITY = ("id", "kickoff")
SIDES = ("away", "home")


def _abbr(game: dict, side: str) -> str | None:
    return (game.get(side) or {}).get("abbr")


def keep_scores(game: dict, last: dict) -> dict:
    """`game`, with the score from `last` for a side that this read lacks."""
    kept = {}
    for side in SIDES:
        team = game.get(side) or {}
        if team.get("score") is None:
            kept[side] = team | {"score": (last.get(side) or {}).get("score")}
    return game | kept


def same_game(a: dict, b: dict) -> bool:
    """Whether two reads are of one game.

    Every field is optional (SPEC §5.4): different teams on a side rule it out,
    then the ids decide, else the kickoffs, and reads that share neither are
    taken to match.
    """
    for side in SIDES:
        teams = _abbr(a, side), _abbr(b, side)
        if all(teams) and teams[0] != teams[1]:
            return False
    for key in _IDENTITY:
        if a.get(key) and b.get(key):
            return a[key] == b[key]
    return True


def identity(game: dict, known: dict | None = None) -> dict:
    """What tells `game` from another, keeping what an earlier read of it had."""
    if known is None or not same_game(known, game):
        known = {}
    return {key: game.get(key) or known.get(key) for key in _IDENTITY} | {
        side: {"abbr": _abbr(game, side) or _abbr(known, side)} for side in SIDES
    }


def fill_abbrs(game: dict, known: dict) -> dict:
    """`game`, with the abbreviations it lacks if it is the `known` game.

    It is that game if nothing rules it out, and the id or a team says so.
    """
    shared = (game.get("id") and game.get("id") == known.get("id")) or any(
        _abbr(game, side) and _abbr(game, side) == _abbr(known, side) for side in SIDES
    )
    if not (shared and same_game(known, game)):
        return game
    return game | {
        side: (game.get(side) or {}) | {"abbr": _abbr(game, side) or _abbr(known, side)}
        for side in SIDES
    }


def _score(team):
    score = team.get("score")
    return "-" if score is None else str(score)


class NflLive(Screen):
    def __init__(self, team: str, page_seconds: float = PAGE_SECONDS, color=None):
        self.team = team
        self.page_seconds = page_seconds
        self.color = color

    def favorite_games(self, ctx: Context):
        if ctx.nfl_scoreboard_stale:
            return
        for game in ctx.nfl_scoreboard.get("games", []):
            if self.team and any(
                (game.get(side) or {}).get("abbr") == self.team
                for side in ("away", "home")
            ):
                yield game

    def live_game(self, ctx: Context) -> dict | None:
        return next(
            (g for g in self.favorite_games(ctx) if g.get("state") == "in"), None
        )

    def is_relevant(self, ctx: Context) -> bool:
        return ctx.nfl_final is not None or self.live_game(ctx) is not None

    def render(self, ctx: Context) -> Image.Image:
        game = ctx.nfl_final or self.live_game(ctx)
        return self.render_game(ctx, game) if game else ctx.canvas()

    def render_game(self, ctx: Context, game: dict) -> Image.Image:
        canvas = ctx.canvas()
        draw = ImageDraw.Draw(canvas)
        final = game.get("state") == "post"
        if final or int((ctx.elapsed + 1e-6) / self.page_seconds) % 2 == 0:
            for side, y in (("away", 1), ("home", 8)):
                team = game.get(side) or {}
                label = f"{team.get('abbr') or '---'} {_score(team)}"
                _draw_line(
                    canvas,
                    label,
                    y,
                    team_color(team, self.team, self.color),
                    left=1 if final else 4,
                    right=4 if final else 1,
                )
                if not final and game.get("possession") == side:
                    draw.point((2, y + 2), fill=WHITE)
            if final and ctx.width >= 5 and ctx.height >= 11:
                text(canvas, ctx.width - 4, 6, "F", TINY, WHITE)
        elif _is_halftime(game):
            if game.get("red_zone") or text_width("HALFTIME", TINY) > ctx.width:
                font = (
                    NORMAL
                    if text_width("HALF", NORMAL) <= ctx.width - 2
                    and 5 + NORMAL.height < ctx.height
                    else TINY
                )
                _draw_line(canvas, "HALF", 5, font=font)
            else:
                _draw_line(canvas, "HALFTIME", 5, left=0, right=0)
        else:
            _draw_clock(canvas, _clock(game), 1, int(bool(game.get("red_zone"))))
            _draw_line(canvas, _down(game, ctx.width - 2), 8)

        if not final and game.get("red_zone"):
            red = round(64 + 191 * (1 + math.cos(math.tau * ctx.elapsed)) / 2)
            draw.rectangle((0, 0, ctx.width - 1, ctx.height - 1), outline=(red, 0, 0))
        return canvas


class NflSlate(Screen):
    def __init__(self, team: str = "", color=None):
        self.team = team
        self.color = color

    def _rows(self, ctx: Context):
        """(row, [(first column, end column, colour)] of the favorite) per game."""
        if ctx.nfl_scoreboard_stale:
            return []
        now = ctx.now.timestamp()
        nearby = [
            game
            for game in ctx.nfl_scoreboard.get("games", [])
            if game.get("kickoff")
            and abs(game["kickoff"].timestamp() - now) <= 36 * 3600
            and game.get("state") in ("pre", "in", "post")
            and all((game.get(side) or {}).get("abbr") for side in ("away", "home"))
        ]
        rows = []
        for game in sorted(nearby, key=lambda game: game["kickoff"]):
            away, home = game["away"], game["home"]
            if game["state"] == "pre":
                local = game["kickoff"].astimezone(ctx.now.tzinfo)
                before = f"{away['abbr']} @ "
                after = f" {local.hour % 12 or 12}:{local.minute:02}"
            else:
                if game["state"] == "post":
                    status = "F"
                elif _is_halftime(game):
                    status = "HALF"
                else:
                    status = _clock(game)
                before = f"{away['abbr']} {_score(away)}-{_score(home)} "
                after = f" {status}".rstrip()
            row = f"{before}{home['abbr']}{after}"
            marked = [
                (
                    start,
                    start + len(side["abbr"]),
                    team_color(side, self.team, self.color),
                )
                for side, start in ((away, 0), (home, len(before)))
                if side["abbr"] == self.team
            ]
            rows.append((row, marked))
        return rows

    def _pages(self, ctx):
        rows = self._rows(ctx)
        capacity = (ctx.width + 1) // (TINY.width + 1)
        if not capacity:
            return
        for i in range(max(1, len(rows) - 1) if rows else 0):
            pair = rows[i : i + 2]
            steps = max(0, max(len(row) for row, _ in pair) - capacity)
            yield pair, capacity, steps

    def is_relevant(self, ctx: Context) -> bool:
        return next(self._pages(ctx), None) is not None

    def seconds(self, ctx: Context) -> float:
        return sum(
            (steps + _SLATE_PAUSE_STEPS) * _SLATE_STEP_SECONDS
            for _, _, steps in self._pages(ctx)
        )

    def render(self, ctx: Context) -> Image.Image:
        canvas = ctx.canvas()
        step = int((ctx.elapsed + 1e-6) / _SLATE_STEP_SECONDS)
        for rows, capacity, steps in self._pages(ctx):
            if step < steps + _SLATE_PAUSE_STEPS:
                for (row, marked), y in zip(rows, (1, 9)):
                    if y + TINY.height <= ctx.height:
                        offset = min(step, max(0, len(row) - capacity))
                        end = offset + capacity
                        text(canvas, 0, y, row[offset:end], TINY, WHITE)
                        for first, stop, color in marked:
                            first, stop = max(first, offset), min(stop, end)
                            if first < stop:
                                x = (first - offset) * (TINY.width + 1)
                                text(canvas, x, y, row[first:stop], TINY, color)
                break
            step -= steps + _SLATE_PAUSE_STEPS
        return canvas
