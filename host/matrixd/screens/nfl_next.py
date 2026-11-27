"""The favorite's next game, latest result and division standings."""

import re
from datetime import datetime

from PIL import Image

from matrixd.render.color import ensure_visible
from matrixd.render.fonts import NORMAL, TINY
from matrixd.render.text import text, text_width
from matrixd.screens.base import DAYS, WHITE, Context, Screen

PAGE_SECONDS = 4
_STANDINGS_HOLD_SECONDS = 2  # before and after the scroll
_SCROLL_STEP_SECONDS = 0.2  # per pixel, at 5 FPS or more
_LINE_YS = (1, 10)
_ROW_PITCH = _LINE_YS[1] - _LINE_YS[0]
_MIN_GAP = 2  # pixels between a team and its record
# ESPN's NFL team list supplies colors even on weeks when the scoreboard
# doesn't contain the opponent or all four division teams.
_TEAM_COLORS = {
    team: ensure_visible(hex_rgb)
    for team, hex_rgb in (
        ("ARI", "a40227"),
        ("ATL", "a71930"),
        ("BAL", "29126f"),
        ("BUF", "00338d"),
        ("CAR", "0085ca"),
        ("CHI", "0b1c3a"),
        ("CIN", "fb4f14"),
        ("CLE", "472a08"),
        ("DAL", "002a5c"),
        ("DEN", "0a2343"),
        ("DET", "0076b6"),
        ("GB", "204e32"),
        ("HOU", "021018"),
        ("IND", "003b75"),
        ("JAX", "007487"),
        ("KC", "e31837"),
        ("LV", "000000"),
        ("LAC", "0080c6"),
        ("LAR", "003594"),
        ("MIA", "008e97"),
        ("MIN", "4f2683"),
        ("NE", "002a5c"),
        ("NO", "d3bc8d"),
        ("NYG", "003c7f"),
        ("NYJ", "115740"),
        ("PHI", "06424d"),
        ("PIT", "000000"),
        ("SF", "aa0000"),
        ("SEA", "002a5c"),
        ("TB", "bd1c36"),
        ("TEN", "4495d2"),
        ("WSH", "5a1414"),
    )
}
# The second colour on the favorite's game day and in its celebrations.
SILVER = ensure_visible("a5acaf")


def _schedule(ctx: Context) -> dict:
    return {} if ctx.nfl_schedule_stale else ctx.nfl_schedule


def _local_kickoff(game: dict, ctx: Context) -> datetime | None:
    kickoff = game.get("kickoff")
    return kickoff.astimezone(ctx.now.tzinfo) if kickoff is not None else None


def _matchup(game: dict, team: str):
    for side, other in (("home", "away"), ("away", "home")):
        favorite = game.get(side) or {}
        if team and favorite.get("abbr") == team:
            return favorite, game.get(other) or {}, side == "away"
    return {}, {}, False


def team_color(side: dict, favorite: str = "", override=None):
    """The side's colour: `override` for the favorite, else ESPN's, else the table's."""
    if override and favorite and side.get("abbr") == favorite:
        return override
    return side.get("color") or _TEAM_COLORS.get(side.get("abbr"), WHITE)


def favorite_color(team: str, override, *games):
    """team_color() of the favorite, from the first of `games` with its colour."""
    sides = (_matchup(game or {}, team)[0] for game in games)
    side = next((s for s in sides if s.get("color")), {})
    return team_color(side | {"abbr": team}, team, override)


def game_day_color(ctx: Context, team: str, override):
    """The favorite's colour if it plays, or has played, today; else None."""
    # The date remains useful through a temporary outage and after the final.
    games = [ctx.nfl_schedule.get(key) or {} for key in ("next", "last")]

    def today(game):
        kickoff = _local_kickoff(game, ctx)
        return kickoff is not None and kickoff.date() == ctx.now.date()

    todays = [game for game in games if today(game)]
    if not (team and todays):
        return None
    # Today's colour before another week's.
    return favorite_color(team, override, *todays, *games)


def _record(value):
    return (
        value
        if isinstance(value, str)
        and re.fullmatch(r"[0-9]{1,2}(?:-[0-9]{1,2}){1,2}", value)
        else None
    )


def _countdown(seconds: float, width: int) -> str:
    hours, minutes = divmod(int(seconds) // 60, 60)
    days, hours = divmod(hours, 24)
    if days >= 100:
        return f"IN {days}D"
    if days:
        remaining = f"{days}D{hours}H"
    elif hours:
        remaining = f"{hours}H{minutes}M"
    else:
        remaining = f"{minutes}M"
    return (
        f"IN {remaining}" if text_width(f"IN {remaining}", TINY) <= width else remaining
    )


def _centred(ctx: Context, lines) -> list[tuple]:
    """text() arguments for two centred lines of (label, colour)."""
    top = NORMAL if text_width(lines[0][0], NORMAL) <= ctx.width else TINY
    return [
        (ctx.width // 2, y, label, font, color, "center")
        for (label, color), font, y in zip(lines, (top, TINY), _LINE_YS, strict=True)
        if text_width(label, font) <= ctx.width and y + font.height <= ctx.height
    ]


def _row(ctx: Context, y: int, abbr: str, record: str, color) -> list[tuple]:
    """text() arguments for a team at the left and its record at the right."""
    room = ctx.width - text_width(abbr, TINY) - _MIN_GAP
    if text_width(record, TINY) > room and record.count("-") == 2:
        record = record.rsplit("-", 1)[0]  # omit the ties
    row = [(0, y, abbr, TINY, color, "left")]
    if text_width(record, TINY) <= room:
        row.append((ctx.width - 1, y, record, TINY, color, "right"))
    return row


class NflNext(Screen):
    def __init__(
        self, team: str, page_seconds: float = PAGE_SECONDS, color=None, fps=None
    ):
        self.team = team
        self.page_seconds = page_seconds
        self.color = color
        # No step is shorter than a frame, so that no frame skips a pixel.
        self.scroll_step = max(_SCROLL_STEP_SECONDS, 1 / fps if fps else 0)

    def _pages(self, ctx: Context):
        """(seconds, [text() arguments]) for each page or scroll step."""
        if not self.team:
            return
        schedule = _schedule(ctx)
        standings = {} if ctx.nfl_standings_stale else ctx.nfl_standings
        records = standings.get("records", {})
        color = game_day_color(ctx, self.team, self.color)
        primary, secondary = (color, SILVER) if color else (WHITE, WHITE)

        upcoming = schedule.get("next") or {}
        favorite, opponent, away = _matchup(upcoming, self.team)
        kickoff = _local_kickoff(upcoming, ctx)
        season = _record(schedule.get("record")) or _record(records.get(self.team))
        if kickoff and (abbr := opponent.get("abbr")):
            seconds = kickoff.timestamp() - ctx.now.timestamp()
            if seconds >= 0 and upcoming.get("state") != "in":
                lines = (
                    (f"@ {abbr}" if away else abbr, team_color(opponent)),
                    (_countdown(seconds, ctx.width), primary),
                )
                yield self.page_seconds, _centred(ctx, lines)

            hour = kickoff.hour % 12 or 12
            lines = (
                (DAYS[kickoff.weekday()], primary),
                (f"{hour}:{kickoff.minute:02}", primary),
            )
            yield self.page_seconds, _centred(ctx, lines)

            ours = _record(favorite.get("record")) or season
            theirs = _record(opponent.get("record")) or _record(records.get(abbr))
            if ours and theirs:
                top, bottom = _LINE_YS
                yield (
                    self.page_seconds,
                    _row(ctx, top, self.team, ours, secondary)
                    + _row(ctx, bottom, abbr, theirs, secondary),
                )

        favorite, opponent, _ = _matchup(schedule.get("last") or {}, self.team)
        ours, theirs = favorite.get("score"), opponent.get("score")
        if ours is not None and theirs is not None and season:
            result = "W" if ours > theirs else "L" if ours < theirs else "T"
            lines = ((f"{result} {ours}-{theirs}", primary), (season, secondary))
            yield self.page_seconds, _centred(ctx, lines)

        yield from self._standings(ctx, standings)

    def _standings(self, ctx: Context, standings: dict):
        """The division, two rows in view, scrolling up once, 1 px at a time."""
        rows = [
            (abbr, record, team_color(team, self.team, self.color))
            for team in standings.get("teams", [])
            if (abbr := team.get("abbr")) and (record := _record(team.get("record")))
        ]
        if not rows:
            return
        distance = max(0, len(rows) - 2) * _ROW_PITCH
        for offset in range(distance + 1):
            yield (
                _STANDINGS_HOLD_SECONDS
                if offset in (0, distance)
                else self.scroll_step,
                [
                    item
                    for i, row in enumerate(rows)
                    if -TINY.height < (y := _LINE_YS[0] + i * _ROW_PITCH - offset)
                    and y < ctx.height
                    for item in _row(ctx, y, *row)
                ],
            )

    def is_relevant(self, ctx: Context) -> bool:
        return next(self._pages(ctx), None) is not None

    def seconds(self, ctx: Context) -> float:
        return sum(duration for duration, _ in self._pages(ctx))

    def render(self, ctx: Context) -> Image.Image:
        canvas = ctx.canvas()
        elapsed = ctx.elapsed
        for duration, items in self._pages(ctx):
            if elapsed + 1e-6 < duration:
                for item in items:
                    text(canvas, *item)
                break
            elapsed -= duration
        return canvas
