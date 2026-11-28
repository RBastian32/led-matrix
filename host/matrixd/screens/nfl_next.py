"""The favorite's next game, latest result and division standings."""

import math
import re
from bisect import bisect_right
from datetime import datetime

from PIL import Image

from matrixd.render.color import ensure_visible
from matrixd.render.fonts import BIG, NORMAL, TINY, Font
from matrixd.render.text import text, text_width
from matrixd.screens.base import DAYS, WHITE, Context, Screen

PAGE_SECONDS = 4
_STANDINGS_HOLD_SECONDS = 2  # before and after the scroll
_SCROLL_STEP_SECONDS = 0.2  # per pixel, at 5 FPS or more
# The standings scroll's pages; every other page is None.
_SCROLL = "scroll"
_FINAL = "final"  # the last offset
_LINE_YS = (1, 10)
_ROW_PITCH = _LINE_YS[1] - _LINE_YS[0]
_MIN_GAP = 2  # pixels between a team and its record
_HYPHEN = Font(1, TINY.height, {"-": ". . # . ."})  # 1 px wide for the records page
_RESULT_COLORS = {"W": (0, 200, 40), "L": (255, 16, 16), "T": WHITE}
_SHORT_CHANNELS = {"PRIME VIDEO": "PRIME", "NFL NETWORK": "NFL NET"}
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


def has_color(game: dict, team: str) -> bool:
    """Whether `game` itself carries the colour of `team`."""
    return bool(_matchup(game, team)[0].get("color"))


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


def _centred(ctx: Context, lines, left: int = 0) -> list[tuple]:
    """text() arguments for two centred lines of (label, colour)."""
    width = ctx.width - left
    top = NORMAL if text_width(lines[0][0], NORMAL) <= width else TINY
    return [
        (left + width // 2, y, label, font, color, "center")
        for (label, color), font, y in zip(lines, (top, TINY), _LINE_YS, strict=True)
        if label and text_width(label, font) <= width and y + font.height <= ctx.height
    ]


def _value_parts(value: str, narrow_hyphens: bool) -> list[tuple[str, Font]]:
    if not narrow_hyphens or "-" not in value:
        return [(value, TINY)]
    return [
        (part, _HYPHEN if part == "-" else TINY)
        for part in re.split(r"(-)", value)
        if part
    ]


def _parts_width(parts: list[tuple[str, Font]]) -> int:
    return sum(text_width(part, font) for part, font in parts) + max(0, len(parts) - 1)


def _row(
    ctx: Context,
    y: int,
    abbr: str,
    value: str | None,
    color,
    *,
    narrow_hyphens: bool = False,
) -> list[tuple]:
    """text() arguments for a team at the left and its record or score at the right."""
    row = []
    room = ctx.width
    if abbr and text_width(abbr, TINY) <= room:
        row.append((0, y, abbr, TINY, color, "left"))
        room -= text_width(abbr, TINY) + _MIN_GAP
    if not value:
        return row
    parts = _value_parts(value, narrow_hyphens)
    width = _parts_width(parts)
    if width > room and value.count("-") == 2:
        parts = _value_parts(value.rsplit("-", 1)[0], narrow_hyphens)  # omit the ties
        width = _parts_width(parts)
    if width <= room:
        if len(parts) == 1:
            row.append((ctx.width - 1, y, parts[0][0], parts[0][1], color, "right"))
        else:
            x = ctx.width - width
            for part, font in parts:
                row.append((x, y, part, font, color, "left"))
                x += text_width(part, font) + 1
    return row


def _date(kickoff: datetime | None) -> str:
    return f"{kickoff.month}/{kickoff.day}" if kickoff else ""


def _channel(ctx: Context, game: dict) -> str:
    name = game.get("channel")
    if not name and (game_id := game.get("id")) and not ctx.nfl_scoreboard_stale:
        name = next(
            (
                match["channel"]
                for match in ctx.nfl_scoreboard.get("games", [])
                if match.get("id") == game_id and match.get("channel")
            ),
            None,
        )
    if not name:
        return ""
    name = "".join(char if char in TINY.glyphs else " " for char in name.upper())
    name = " ".join(name.split())
    if text_width(name, TINY) > ctx.width:
        name = _SHORT_CHANNELS.get(name, name)[: (ctx.width + 1) // (TINY.width + 1)]
    return name.rstrip()


class NflNext(Screen):
    def __init__(
        self, team: str, page_seconds: float = PAGE_SECONDS, color=None, fps=None
    ):
        self.team = team
        self.page_seconds = page_seconds
        self.color = color
        self.fps = fps
        # No step is shorter than a frame, so that frames on time show each one.
        self.scroll_step = max(_SCROLL_STEP_SECONDS, 1 / fps if fps else 0)
        self._drawn: tuple[int, float] | None = None  # the last page and when
        self._shift = 0.0  # delay added by slow frames during the current turn

    def _pages(self, ctx: Context):
        """(seconds, [text() arguments], kind) for each page or scroll step."""
        if not self.team:
            return
        schedule = _schedule(ctx)
        standings = {} if ctx.nfl_standings_stale else ctx.nfl_standings
        records = standings.get("records", {})
        color = game_day_color(ctx, self.team, self.color)
        primary, secondary = (color, SILVER) if color else (WHITE, WHITE)

        season = _record(schedule.get("record")) or _record(records.get(self.team))
        yield from self._upcoming(
            ctx, schedule.get("next") or {}, records, season, primary, secondary
        )
        yield from self._last(
            ctx, schedule.get("last") or {}, standings, season, primary, secondary
        )
        yield from self._standings(ctx, standings)

    def _upcoming(self, ctx, game, records, season, primary, secondary):
        favorite, opponent, away = _matchup(game, self.team)
        if not favorite:
            return
        kickoff = _local_kickoff(game, ctx)
        abbr = opponent.get("abbr") or ""
        label = (f"@ {abbr}" if away else f"VS {abbr}") if abbr else ""
        countdown = ""
        if kickoff and game.get("state") != "in":
            seconds = kickoff.timestamp() - ctx.now.timestamp()
            if seconds >= 0:
                countdown = _countdown(seconds, ctx.width)
        lines = ((label, team_color(opponent)), (countdown, primary))
        if items := _centred(ctx, lines):
            yield self.page_seconds, items, None
        if kickoff:
            hour = kickoff.hour % 12 or 12
            lines = (
                (DAYS[kickoff.weekday()], primary),
                (f"{hour}:{kickoff.minute:02}", primary),
            )
            if items := _centred(ctx, lines):
                yield self.page_seconds, items, None
        lines = ((_date(kickoff), primary), (_channel(ctx, game), primary))
        if items := _centred(ctx, lines):
            yield self.page_seconds, items, None

        ours = _record(favorite.get("record")) or season
        theirs = _record(opponent.get("record")) or _record(records.get(abbr))
        top, bottom = _LINE_YS
        rows = (
            _row(ctx, top, self.team, ours, secondary, narrow_hyphens=True)
            if ours
            else []
        ) + (
            _row(ctx, bottom, abbr, theirs, secondary, narrow_hyphens=True)
            if abbr and theirs
            else []
        )
        if rows:
            yield self.page_seconds, rows, None

    def _last(self, ctx, game, standings, season, primary, secondary):
        favorite, opponent, _ = _matchup(game, self.team)
        if not favorite:
            return
        ours, theirs = favorite.get("score"), opponent.get("score")
        items = []
        if (
            ours is not None
            and theirs is not None
            and BIG.width <= ctx.width
            and BIG.height + 1 <= ctx.height
        ):
            result = "W" if ours > theirs else "L" if ours < theirs else "T"
            items.append((0, 1, result, BIG, _RESULT_COLORS[result], "left"))
        week = game.get("week")
        lines = (
            (f"WK {week}" if week is not None else "", primary),
            (_date(_local_kickoff(game, ctx)), primary),
        )
        items += _centred(ctx, lines, left=BIG.width + _MIN_GAP if items else 0)
        if items:
            yield self.page_seconds, items, None

        rows = []
        for y, side in zip(_LINE_YS, (favorite, opponent), strict=True):
            score = side.get("score")
            if y + TINY.height <= ctx.height:
                rows += _row(
                    ctx,
                    y,
                    side.get("abbr") or "",
                    str(score) if score is not None else None,
                    team_color(side, self.team, self.color),
                )
        if rows:
            yield self.page_seconds, rows, None

        streak = next(
            (
                team.get("streak")
                for team in standings.get("teams", [])
                if team.get("abbr") == self.team
            ),
            None,
        )
        lines = ((season or "", secondary), (streak or "", secondary))
        if items := _centred(ctx, lines):
            yield self.page_seconds, items, None

    def _standings(self, ctx: Context, standings: dict):
        for key, title in (
            ("record", ""),
            ("division_record", "DIV REC"),
            ("games_behind", "GB"),
            ("point_differential", "+/-"),
        ):
            rows = []
            for team in standings.get("teams", []):
                abbr = team.get("abbr")
                value = team.get(key)
                if key == "record":
                    value = _record(value)
                if abbr and value:
                    rows.append((abbr, value, team_color(team, self.team, self.color)))
            if not rows:
                continue
            if title:
                font = NORMAL if text_width(title, NORMAL) <= ctx.width else TINY
                if text_width(title, font) <= ctx.width and font.height <= ctx.height:
                    y = (ctx.height - font.height) // 2
                    yield (
                        self.page_seconds,
                        [(ctx.width // 2, y, title, font, WHITE, "center")],
                        None,
                    )
            yield from self._scroll_standings(ctx, rows)

    def _scroll_standings(self, ctx: Context, rows):
        """The division, two rows in view, scrolling up once, 1 px at a time."""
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
                _FINAL if offset == distance else _SCROLL,
            )

    def _timeline(self, ctx: Context):
        """_pages() as a list, and when each of them ends.

        A final offset starts on a frame, so that frames on time hold it for
        all of its seconds without making the turn any longer.
        """
        pages = list(self._pages(ctx))
        ends = []
        end = 0
        for duration, _, kind in pages:
            if kind == _FINAL and self.fps and ends:
                end = ends[-1] = math.ceil(end * self.fps - 1e-6) / self.fps
            end += duration
            ends.append(end)
        return pages, ends

    def is_relevant(self, ctx: Context) -> bool:
        return next(self._pages(ctx), None) is not None

    def seconds(self, ctx: Context) -> float:
        _, ends = self._timeline(ctx)
        total = ends[-1] if ends else 0
        if self._drawn and ctx.elapsed >= self._drawn[1]:
            total += self._shift
        return total

    def render(self, ctx: Context) -> Image.Image:
        canvas = ctx.canvas()
        pages, ends = self._timeline(ctx)
        if not self._drawn or ctx.elapsed < self._drawn[1]:
            self._drawn, self._shift = None, 0.0  # a new turn
        index = bisect_right(ends, ctx.elapsed - self._shift + 1e-6)
        last = None
        if self._drawn:
            last, at = self._drawn
            # A frame early or late must not skip a scroll step: while the
            # frames keep coming, stop at the first one not yet shown and push
            # the schedule back, so that the rest still plays.
            if ctx.elapsed - at < _STANDINGS_HOLD_SECONDS:
                for skipped in range(last + 1, index):
                    duration, _, kind = pages[skipped]
                    if kind:
                        index = skipped
                        self._shift = ctx.elapsed - (ends[index] - duration / 2)
                        break
        if index < len(pages):
            duration, items, kind = pages[index]
            # The final offset's hold counts from the first frame that shows it.
            if kind == _FINAL and index != last:
                self._shift = ctx.elapsed - (ends[index] - duration)
            for item in items:
                text(canvas, *item)
        self._drawn = index, ctx.elapsed
        return canvas
