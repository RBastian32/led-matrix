"""The favorite's next game, latest result and division standings."""

import re
from datetime import datetime

from PIL import Image

from matrixd.render.color import ensure_visible
from matrixd.render.fonts import NORMAL, TINY
from matrixd.render.text import text, text_width
from matrixd.screens.base import DAYS, WHITE, Context, Screen

PAGE_SECONDS = 4
_STANDINGS_STEP_SECONDS = 2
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
EAGLES_GREEN = _TEAM_COLORS["PHI"]
EAGLES_SILVER = ensure_visible("a5acaf")


def _schedule(ctx: Context) -> dict:
    return {} if ctx.nfl_schedule_stale else ctx.nfl_schedule


def _local_kickoff(game: dict, ctx: Context) -> datetime | None:
    kickoff = game.get("kickoff")
    return kickoff.astimezone(ctx.now.tzinfo) if kickoff is not None else None


def eagles_game_day(ctx: Context, team: str) -> bool:
    if team != "PHI":
        return False
    # The date remains useful through a temporary outage and after the final.
    schedule = ctx.nfl_schedule
    return any(
        kickoff.date() == ctx.now.date()
        for key in ("next", "last")
        if (kickoff := _local_kickoff(schedule.get(key) or {}, ctx)) is not None
    )


def _matchup(game: dict, team: str):
    for side, other in (("home", "away"), ("away", "home")):
        favorite = game.get(side) or {}
        if team and favorite.get("abbr") == team:
            return favorite, game.get(other) or {}, side == "away"
    return {}, {}, False


def team_color(side: dict):
    color = side.get("color")
    return (
        color if color and color != WHITE else _TEAM_COLORS.get(side.get("abbr"), WHITE)
    )


def _record(value):
    return (
        value
        if isinstance(value, str)
        and re.fullmatch(r"[0-9]{1,2}(?:-[0-9]{1,2}){1,2}", value)
        else None
    )


def _countdown(seconds: float) -> str:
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
    return f"IN {remaining}" if text_width(f"IN {remaining}", TINY) <= 32 else remaining


class NflNext(Screen):
    def __init__(self, team: str, page_seconds: float = PAGE_SECONDS):
        self.team = team
        self.page_seconds = page_seconds

    def _pages(self, ctx: Context):
        if not self.team:
            return
        schedule = _schedule(ctx)
        standings = {} if ctx.nfl_standings_stale else ctx.nfl_standings
        records = standings.get("records", {})
        game_day = eagles_game_day(ctx, self.team)
        primary, secondary = (
            (EAGLES_GREEN, EAGLES_SILVER) if game_day else (WHITE, WHITE)
        )

        upcoming = schedule.get("next") or {}
        favorite, opponent, away = _matchup(upcoming, self.team)
        kickoff = _local_kickoff(upcoming, ctx)
        season = _record(schedule.get("record")) or _record(records.get(self.team))
        if kickoff and (abbr := opponent.get("abbr")):
            seconds = kickoff.timestamp() - ctx.now.timestamp()
            if seconds >= 0 and upcoming.get("state") != "in":
                yield (
                    self.page_seconds,
                    (
                        (f"@ {abbr}" if away else abbr, team_color(opponent)),
                        (_countdown(seconds), primary),
                    ),
                    NORMAL,
                )

            ours = _record(favorite.get("record")) or season
            theirs = _record(opponent.get("record")) or _record(records.get(abbr))
            if ours and theirs:
                day = DAYS[kickoff.weekday()]
                hour = kickoff.hour % 12 or 12
                when = f"{day}{' ' if hour < 10 else ''}{hour}:{kickoff.minute:02}"
                pair = f"{ours}v{theirs}"
                if text_width(pair, TINY) <= ctx.width:
                    yield (
                        self.page_seconds,
                        ((when, primary), (pair, secondary)),
                        NORMAL,
                    )
                else:
                    # Split the matchup across the same page time to keep both records.
                    for label in (f"{ours} V", f"V {theirs}"):
                        yield (
                            self.page_seconds / 2,
                            ((when, primary), (label, secondary)),
                            NORMAL,
                        )

        favorite, opponent, _ = _matchup(schedule.get("last") or {}, self.team)
        ours, theirs = favorite.get("score"), opponent.get("score")
        if ours is not None and theirs is not None and season:
            result = "W" if ours > theirs else "L" if ours < theirs else "T"
            yield (
                self.page_seconds,
                ((f"{result} {ours}-{theirs}", primary), (season, secondary)),
                NORMAL,
            )

        rows = []
        for team in standings.get("teams", []):
            if (abbr := team.get("abbr")) and (record := _record(team.get("record"))):
                line = f"{abbr} {record}"
                if text_width(line, TINY) > ctx.width:
                    line = f"{abbr}{record}"
                if text_width(line, TINY) > ctx.width and record.count("-") == 2:
                    # Omit ties when the full record cannot fit.
                    wins_losses = record.rsplit("-", 1)[0]
                    line = f"{abbr} {wins_losses}"
                    if text_width(line, TINY) > ctx.width:
                        line = f"{abbr}{wins_losses}"
                if text_width(line, TINY) > ctx.width:
                    line = abbr
                rows.append((line, team_color(team)))
        # Advance by whole rows so glyphs stay intact as the standings scroll.
        for i in range(max(1, len(rows) - 1) if rows else 0):
            yield _STANDINGS_STEP_SECONDS, rows[i : i + 2], TINY

    def is_relevant(self, ctx: Context) -> bool:
        return next(self._pages(ctx), None) is not None

    def seconds(self, ctx: Context) -> float:
        return sum(duration for duration, _, _ in self._pages(ctx))

    def render(self, ctx: Context) -> Image.Image:
        canvas = ctx.canvas()
        elapsed = ctx.elapsed
        for duration, lines, top in self._pages(ctx):
            if elapsed + 1e-6 < duration:
                if text_width(lines[0][0], top) > ctx.width:
                    top = TINY
                fonts = (top, TINY)[: len(lines)]
                ys = (1, 10)[: len(lines)]
                for (label, color), font, y in zip(lines, fonts, ys, strict=True):
                    if (
                        text_width(label, font) <= ctx.width
                        and y + font.height <= ctx.height
                    ):
                        text(canvas, ctx.width // 2, y, label, font, color, "center")
                break
            elapsed -= duration
        return canvas
