"""The live game and the league slate on a 32×16 panel."""

import math
import re

from PIL import Image, ImageDraw

from matrixd.render.fonts import NORMAL, TINY
from matrixd.render.text import text, text_width
from matrixd.screens.base import WHITE, Context, Screen
from matrixd.screens.nfl_next import team_color

PAGE_SECONDS = 5
_SLATE_Y = (1, 9)


def _draw_line(canvas, label, y, color=WHITE, *, left=1, right=1, font=TINY):
    width = canvas.width - left - right
    if text_width(label, font) <= width and y + font.height < canvas.height:
        text(canvas, left + width // 2, y, label, font, color, "center")


def _period_label(game):
    period = game.get("period") or 0
    if period > 5:
        return f"{period - 4}OT"
    if period == 5:
        return "OT"
    return f"Q{period}" if period > 0 else ""


def _clock(game):
    clock = _clock_text(game)
    return " ".join(part for part in (_period_label(game), clock) if part)


def _clock_text(game):
    clock = game.get("clock") or ""
    return clock if re.fullmatch(r"\d{1,2}:\d{2}", clock) else ""


def _draw_spaced_line(canvas, label, y, *, left, right, color=WHITE):
    width = canvas.width - left - right
    if text_width(label, TINY) <= width:
        _draw_line(canvas, label, y, color, left=left, right=right)
        return

    first, _, second = label.partition(" ")
    first_width = text_width(first, TINY)
    second_width = text_width(second, TINY)
    # Tighten the gap between the two fields to fit the available columns.
    gap = min(TINY.width, width - first_width - second_width)
    if second and gap >= 0 and y + TINY.height < canvas.height:
        x = left + width // 2 - (first_width + gap + second_width) // 2
        text(canvas, x, y, first, TINY, color)
        text(canvas, x + first_width + gap, y, second, TINY, color)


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


def _play_label(play, width):
    kind = play["kind"] if play else ""
    if not kind or text_width(kind, TINY) > width:
        return ""
    if (yards := play.get("yards")) is not None:
        for label in (f"{kind} {yards:+d}", f"{kind}{yards:+d}"):
            if text_width(label, TINY) <= width:
                return label
    return kind


def _field_page(game, ctx):
    if game.get("state") != "in" or _is_halftime(game):
        return None
    width = ctx.width - 2 * int(bool(game.get("red_zone")))
    yard_text = game.get("yard_text") or ""
    if text_width(yard_text, TINY) > width or 1 + TINY.height >= ctx.height:
        yard_text = ""
    play = ""
    if 9 + TINY.height < ctx.height:
        play = _play_label(game.get("last_play"), width)

    position = None
    yard_line = game.get("yard_line")
    side = game.get("possession")
    if yard_line is not None and side in SIDES and ctx.width >= 5 and ctx.height > 7:
        # Draw the possessing team's own goal on the left for either side.
        position = 100 - yard_line if side == "away" else yard_line
    if yard_text or position is not None or play:
        return yard_text, position, play
    return None


def _draw_field_page(canvas, draw, details):
    yard_text, position, play = details
    if yard_text:
        text(canvas, canvas.width // 2, 1, yard_text, TINY, WHITE, "center")
    if position is not None:
        start, end = 2, canvas.width - 3
        draw.line((start, 7, end, 7), fill=(0, 80, 0))
        draw.point((start + round((end - start) * position / 100), 7), fill=WHITE)
    if play:
        text(canvas, canvas.width // 2, 9, play, TINY, WHITE, "center")


_IDENTITY = ("id", "kickoff")
_TEAM_IDENTITY = ("abbr", "id")  # id: ESPN's competitor id
SIDES = ("away", "home")


def _team(game: dict, side: str, key: str) -> str | None:
    return (game.get(side) or {}).get(key)


def _shares_team(a: dict, b: dict, side: str) -> bool:
    """Whether both reads have one abbreviation or competitor id on `side`."""
    return any(
        _team(a, side, key) and _team(a, side, key) == _team(b, side, key)
        for key in _TEAM_IDENTITY
    )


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

    Every field is optional (SPEC §5.4): a different abbreviation or competitor
    id on a side rules it out, then the event ids decide, else the kickoffs, and
    reads that share neither are taken to match.
    """
    for side in SIDES:
        for key in _TEAM_IDENTITY:
            teams = _team(a, side, key), _team(b, side, key)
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
        side: {
            key: _team(game, side, key) or _team(known, side, key)
            for key in _TEAM_IDENTITY
        }
        for side in SIDES
    }


def fill_abbrs(game: dict, known: dict) -> dict:
    """`game`, with the team names and ids it lacks if it is the `known` game.

    It is that game when `matches_featured` confirms it.
    """
    if not matches_featured(known, game):
        return game
    named = identity(game, known)
    return game | {side: (game.get(side) or {}) | named[side] for side in SIDES}


def matches_featured(known: dict, game: dict) -> bool:
    """Confirm the same event before comparing scores from two league reads."""
    if not same_game(known, game):
        return False
    if game.get("id") and game["id"] == known.get("id"):
        return True
    shared_teams = sum(_shares_team(game, known, side) for side in SIDES)
    return shared_teams == 2 or bool(
        shared_teams and game.get("kickoff") and game["kickoff"] == known.get("kickoff")
    )


def shares_identity(known: dict, game: dict) -> bool:
    """Whether `game` is compatible with `known` and shares an identifying field."""
    if not same_game(known, game):
        return False
    return any(
        game.get(key) and game[key] == known.get(key) for key in _IDENTITY
    ) or any(_shares_team(game, known, side) for side in SIDES)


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
        return self._game(ctx) is not None

    def render(self, ctx: Context) -> Image.Image:
        game = self._game(ctx)
        return self.render_game(ctx, game) if game else ctx.canvas()

    def _game(self, ctx: Context) -> dict | None:
        return ctx.nfl_featured or ctx.nfl_final or self.live_game(ctx)

    def live_seconds(self, ctx: Context) -> float:
        game = ctx.nfl_featured or self.live_game(ctx)
        return max(20, 3 * self.page_seconds) if game and _field_page(game, ctx) else 20

    def render_game(self, ctx: Context, game: dict) -> Image.Image:
        canvas = ctx.canvas()
        draw = ImageDraw.Draw(canvas)
        final = game.get("state") == "post"
        field_page = _field_page(game, ctx)
        page = int((ctx.elapsed + 1e-6) / self.page_seconds) % (3 if field_page else 2)
        inset = int(bool(game.get("red_zone")))
        if final or page == 0:
            for side, y in (("away", 1), ("home", 8)):
                team = game.get(side) or {}
                label = f"{team.get('abbr') or '---'} {_score(team)}"
                color = team_color(team, self.team, self.color)
                timeouts = game.get(f"{side}_timeouts") if not final else None
                if timeouts:
                    _draw_spaced_line(canvas, label, y, left=4, right=3, color=color)
                    for dot in range(timeouts):
                        draw.point(
                            (ctx.width - 2, y + 3 - timeouts + 2 * dot), fill=WHITE
                        )
                else:
                    _draw_line(
                        canvas,
                        label,
                        y,
                        color,
                        left=1 if final else 4,
                        right=4 if final else 1,
                    )
                if not final and game.get("possession") == side:
                    draw.point((2, y + 2), fill=WHITE)
            if final and ctx.width >= 5 and ctx.height >= 11:
                text(canvas, ctx.width - 4, 6, "F", TINY, WHITE)
        elif page == 2:
            _draw_field_page(canvas, draw, field_page)
        elif _is_halftime(game):
            if inset or text_width("HALFTIME", TINY) > ctx.width:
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
            _draw_spaced_line(canvas, _clock(game), 1, left=inset, right=inset)
            _draw_line(canvas, _down(game, ctx.width - 2), 8)

        if not final and inset:
            red = round(64 + 191 * (1 + math.cos(math.tau * ctx.elapsed)) / 2)
            draw.rectangle((0, 0, ctx.width - 1, ctx.height - 1), outline=(red, 0, 0))
        return canvas


def live_games(ctx: Context) -> list[dict]:
    if ctx.nfl_scoreboard_stale:
        return []
    return [
        game
        for game in ctx.nfl_scoreboard.get("games", [])
        if game.get("state") == "in"
    ]


def closest_game(games: list[dict]) -> dict | None:
    """Pick by score margin, then latest period and least time remaining."""

    def rank(game):
        away, home = ((game.get(side) or {}).get("score") for side in SIDES)
        margin = abs(away - home) if away is not None and home is not None else math.inf
        clock = _clock_text(game)
        remaining = math.inf
        if clock:
            minutes, seconds = map(int, clock.split(":"))
            remaining = 60 * minutes + seconds
        return margin, -(game.get("period") or 0), remaining

    return min(games, key=rank, default=None)


class NflSlate(Screen):
    def __init__(self, team: str = "", color=None):
        self.team = team
        self.color = color

    def _pages(self, ctx: Context):
        if ctx.nfl_scoreboard_stale:
            return
        live = live_games(ctx)
        now = ctx.now.timestamp()
        nearby = []
        for game in live or ctx.nfl_scoreboard.get("games", []):
            kickoff = game.get("kickoff")
            when = kickoff.timestamp() if kickoff is not None else math.inf
            if live or kickoff is None or abs(when - now) <= 36 * 3600:
                nearby.append((when, game))
        for _, game in sorted(nearby, key=lambda entry: entry[0]):
            if page := self._page(ctx, game):
                yield page

    def _page(self, ctx: Context, game: dict):
        rows = []
        for side, y in zip(SIDES, _SLATE_Y, strict=True):
            if y + TINY.height > ctx.height:
                continue
            team = game.get(side) or {}
            abbr = team.get("abbr") or ""
            if text_width(abbr, TINY) > ctx.width:
                abbr = ""
            rows.append((y, team, abbr))

        items = []
        row_ends = {}
        score_column = (
            max((text_width(abbr, TINY) for _, _, abbr in rows), default=0) + 2
        )
        for y, team, abbr in rows:
            color = team_color(team, self.team, self.color)
            end = text_width(abbr, TINY)
            if abbr:
                items.append((0, y, abbr, color))
            score = team.get("score")
            if game.get("state") != "pre" and score is not None:
                label = str(score)
                width = text_width(label, TINY)
                room = ctx.width - width
                # Move a wide score left if needed, keeping the team gap.
                x = min(score_column, room) if abbr else 0
                if (end + 2 if abbr else 0) <= x <= room:
                    items.append((x, y, label, color))
                    end = x + width
            row_ends[y] = end

        for status in _slate_statuses(ctx, game):
            x = ctx.width - text_width(status, TINY)
            for y, end in row_ends.items():
                if x >= end + bool(end):
                    return [*items, (x, y, status, WHITE)]
        return items

    def is_relevant(self, ctx: Context) -> bool:
        return next(self._pages(ctx), None) is not None

    def seconds(self, ctx: Context) -> float:
        return sum(PAGE_SECONDS for _ in self._pages(ctx))

    def render(self, ctx: Context) -> Image.Image:
        canvas = ctx.canvas()
        selected = int((ctx.elapsed + 1e-6) / PAGE_SECONDS)
        for index, page in enumerate(self._pages(ctx)):
            if index == selected:
                for x, y, label, color in page:
                    text(canvas, x, y, label, TINY, color)
                break
        return canvas


def _slate_statuses(ctx: Context, game: dict) -> tuple[str, ...]:
    state = game.get("state")
    if state == "pre":
        kickoff = game.get("kickoff")
        if kickoff is None:
            return ()
        local = kickoff.astimezone(ctx.now.tzinfo)
        return (f"{local.hour % 12 or 12}:{local.minute:02}",)
    if state == "post":
        return ("F",)
    if _is_halftime(game):
        return ("HALF", "HT")
    period = _period_label(game)
    if period.endswith("OT") and period != "OT":
        return (period, "OT")
    return (period,) if period else ()
