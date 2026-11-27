"""The screen rotation (SPEC §5.5): one screen at a time, each for its turn.

The favorite’s live game temporarily replaces the normal rotation, and a score
change in it takes over the panel for a celebration, which does not flash in
quiet hours.
"""

import math
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime, time

from PIL import Image

from matrixd.celebrations import Celebration, Opponent, ScoreWatch
from matrixd.providers.nfl import team_abbr
from matrixd.screens.base import Context, Screen
from matrixd.screens.clock import Clock
from matrixd.screens.local_ai import LocalAi
from matrixd.screens.nfl_live import PAGE_SECONDS as NFL_LIVE_PAGE_SECONDS
from matrixd.screens.nfl_live import (
    NflLive,
    NflSlate,
    fill_abbrs,
    identity,
    keep_scores,
    live_games,
    same_game,
)
from matrixd.screens.nfl_next import PAGE_SECONDS as NFL_PAGE_SECONDS
from matrixd.screens.nfl_next import NflNext, favorite_color
from matrixd.screens.vitals import PAGE_SECONDS, Vitals

DEFAULT_SCREENS = ("clock", "vitals", "local_ai", "nfl_next", "nfl_slate")
# Seconds; config.example.toml [rotation.durations] overrides them.
DEFAULT_DURATIONS = {
    "clock": 10,
    "vitals_page": PAGE_SECONDS,
    "local_ai": 8,
    "nfl_next_page": NFL_PAGE_SECONDS,
    "nfl_live_page": NFL_LIVE_PAGE_SECONDS,
}


@dataclass
class Entry:
    name: str
    screen: Screen
    seconds: Callable[[Context], float]  # how long its turn lasts
    needs: tuple[str, ...] = ()  # providers whose failures skip the screen
    optional: tuple[str, ...] = ()  # providers whose data can be omitted
    live_rotation: tuple["Entry", ...] = ()


def build_entries(
    names,
    durations: dict,
    vram_total_gb: float,
    log: Callable[[str], None],
    *,
    nfl_team: str = "",
    nfl_color: tuple[int, int, int] | None = None,
    fps: int | None = None,
) -> list[Entry]:
    """The entries for `names`, in order; a name with no screen is left out."""
    durations = DEFAULT_DURATIONS | durations
    vitals = Vitals(durations["vitals_page"])
    team = team_abbr(nfl_team)
    nfl_next = NflNext(team, durations["nfl_next_page"], nfl_color, fps)
    slate = NflSlate(team, nfl_color)
    live = NflLive(team, durations["nfl_live_page"], nfl_color)
    built = {
        entry.name: entry
        for entry in (
            Entry(
                "clock",
                Clock(team, nfl_color),
                lambda ctx: durations["clock"],
                optional=("nfl_schedule",) if team else (),
            ),
            Entry(
                "nfl_next",
                nfl_next,
                nfl_next.seconds,
                optional=("nfl_scoreboard", "nfl_schedule", "nfl_standings")
                if team
                else (),
            ),
            Entry("nfl_slate", slate, slate.seconds, optional=("nfl_scoreboard",)),
            Entry(
                "vitals",
                vitals,
                lambda ctx: len(vitals.pages(ctx)) * vitals.page_seconds,
                ("system", "gpu"),
            ),
            Entry(
                "local_ai",
                LocalAi(vram_total_gb),
                lambda ctx: durations["local_ai"],
                ("gpu", "ollama"),
            ),
        )
    }
    if team:
        score = Entry("nfl_live", live, live.live_seconds, optional=("nfl_scoreboard",))
        built["nfl_live"] = replace(
            score,
            seconds=lambda ctx: 2 * live.page_seconds,
            live_rotation=(
                score,
                replace(built["clock"], seconds=lambda ctx: 5),
                replace(built["vitals"], seconds=lambda ctx: 5),
            ),
        )
    names = list(names)
    if team and "nfl_live" not in names:
        names.append("nfl_live")
    for name in names:
        if name not in built:
            log(f"skipping screen {name!r}: not built yet")
    return [built[name] for name in names if name in built]


class Rotation:
    """render(elapsed) -> the frame, for times that only move forward.

    A screen that is irrelevant, raises, or needs a provider that raised is
    skipped. Each new problem is logged once.
    """

    def __init__(
        self,
        entries: list[Entry],
        providers: dict,
        width: int,
        height: int,
        now: Callable[[float], datetime],  # elapsed -> local time
        log: Callable[[str], None],
        *,
        quiet_hours: tuple[time, time] | None = None,  # (start, end), local
        eagle: bool = False,  # the favorite's touchdowns fly the eagle
    ):
        self.quiet_hours = quiet_hours
        self.eagle = eagle
        self.entries = entries
        self._favorite_entry = next(
            (entry for entry in entries if entry.live_rotation), None
        )
        self._live_entries = (
            self._favorite_entry.live_rotation if self._favorite_entry else ()
        )
        self._live = self._live_entries[0].screen if self._live_entries else None
        self._slate = next(
            (entry for entry in entries if entry.name == "nfl_slate"), None
        )
        self._league_entries = tuple(
            entry for entry in entries if entry.name != "nfl_slate"
        )
        self._active_entries = self.entries
        self._slate_turn = False
        self._game: dict | None = None  # identity() of the live game
        self._final: tuple[dict, float] | None = None
        self._scores = ScoreWatch(self._live.team) if self._live else None
        # The favorite's colour, as the game last watched has it.
        self._color = self._live and favorite_color(self._live.team, self._live.color)
        self._celebration: tuple[Celebration, float] | None = None  # and its start
        # Kinds to play after it, each with the opponent as it was then.
        self._waiting: list[tuple[str, Opponent]] = []
        # Only the providers that a screen reads are polled.
        needed = {
            name
            for entry in (*entries, *self._live_entries)
            for name in (*entry.needs, *entry.optional)
        }
        self.providers = {n: p for n, p in providers.items() if n in needed}
        self.size = (width, height)
        self._now = now
        self._log = log
        self._index = 0
        self._since: float | None = None  # when the current turn began
        self._frozen: tuple[Context, set[str]] | None = None  # see freeze()
        self._problems: dict[str, str] = {}  # source -> its last error logged

    @property
    def celebrating(self) -> bool:
        """Whether the last frame was part of a celebration."""
        return self._celebration is not None

    def render(self, elapsed: float) -> Image.Image:
        base, failed = self.poll(elapsed)
        if self._game:
            base = self._named(base)
        live = self._live.live_game(base) if self._live else None
        self._track_final(base, live, elapsed)
        entries, slate = self._turns(base, live)
        if entries is not self._active_entries:
            self._active_entries = entries
            self._index, self._since = 0, None
            self._slate_turn = slate is not None
        if celebration := self._celebrate(base, live, elapsed):
            return celebration
        if self._final:
            base = replace(base, nfl_final=self._final[0])

        count = len(entries)
        # Every entry once, and the current one again from the start of a turn.
        for _ in range(count + 1 + bool(slate)):
            if slate and self._slate_turn:
                entry = slate
            elif count:
                entry = entries[self._index]
            else:
                break
            if (image := self._render_turn(entry, base, failed, elapsed)) is not None:
                return image
            if self._slate_turn:
                self._slate_turn = False
            else:
                self._index = (self._index + 1) % count
                # Give the slate a turn after each screen that actually showed.
                self._slate_turn = slate is not None and self._since is not None
            self._since = None

        # With no other screen showing, the slate can loop on its own.
        if slate:
            self._slate_turn = True
            if (image := self._render_turn(slate, base, failed, elapsed)) is not None:
                return image
        return base.canvas()

    def _turns(self, ctx: Context, live: dict | None):
        """The rotation's entries and the slate to insert between their turns."""
        if live:
            return self._live_entries, None
        if self._slate and live_games(ctx):
            return self._league_entries, self._slate
        return self.entries, None

    def _render_turn(
        self, entry: Entry, base: Context, failed: set[str], elapsed: float
    ) -> Image.Image | None:
        since = elapsed if self._since is None else self._since
        ctx = replace(base, elapsed=elapsed - since)
        try:
            if (
                self._shows(entry, ctx, failed)
                # The margin absorbs float error in summed frame periods.
                and (self._since is None or ctx.elapsed + 1e-6 < entry.seconds(ctx))
            ):
                image = entry.screen.render(ctx)
                self._since = since
                self._problems.pop(entry.name, None)
                return image
        except Exception as error:  # noqa: BLE001 - the loop never dies
            self._report(entry.name, error)
        return None

    def _named(self, ctx: Context) -> Context:
        """`ctx`, with the watched game's teams named if its read lacks one.

        Without the favorite's abbreviation the game would not be recognised.
        """
        games = ctx.nfl_scoreboard.get("games", [])
        games = [fill_abbrs(game, self._game) for game in games]
        return replace(ctx, nfl_scoreboard=ctx.nfl_scoreboard | {"games": games})

    def _celebrate(
        self, ctx: Context, live: dict | None, elapsed: float
    ) -> Image.Image | None:
        """The celebration's frame, while one is on."""
        if self._scores:
            # The final too: the winning score can arrive as the game ends.
            game = live or (self._final[0] if self._final else None)
            kinds = self._scores.update(None if ctx.nfl_scoreboard_stale else game)
            self._waiting += [(kind, self._scores.opponent) for kind in kinds]
            if game:
                self._color = favorite_color(self._live.team, self._live.color, game)
        if self._celebration:
            celebration, start = self._celebration
            # The margin absorbs float error in summed frame periods.
            if elapsed - start + 1e-6 >= celebration.seconds:
                self._celebration = None
        if not self._celebration:
            if not self._waiting:
                return None
            kind, opponent = self._waiting.pop(0)
            celebration = Celebration(
                kind, *self.size, self._color, eagle=self.eagle, opponent=opponent
            )
            self._celebration = celebration, elapsed
        celebration, start = self._celebration
        # Then a fresh turn; after a walk-off, of the final score.
        self._index = (
            self._active_entries.index(self._favorite_entry) if self._final else 0
        )
        self._slate_turn = False
        self._since = None
        return celebration.draw(elapsed - start, self._quiet(ctx.now))

    def _quiet(self, now: datetime) -> bool:
        if not self.quiet_hours:
            return False
        start, end = self.quiet_hours
        if start <= end:
            return start <= now.time() < end
        return now.time() >= start or now.time() < end  # across midnight

    def _track_final(self, ctx: Context, live: dict | None, elapsed: float) -> None:
        if self._final and elapsed >= self._final[1]:
            self._final = self._game = None
        if live:
            self._game = identity(live, self._game)
            self._final = None
        elif self._game is not None and not ctx.nfl_scoreboard_stale:
            # Every fresh read: the final score can still change.
            for game in self._live.favorite_games(ctx):
                if game.get("state") == "post" and same_game(self._game, game):
                    self._game = identity(game, self._game)
                    last, expires = self._final or (game, elapsed + 30 * 60)
                    self._final = keep_scores(game, last), expires
                    break

    def freeze(self) -> None:
        """Reads every provider once more, and keeps those readings from now on."""
        self._frozen = self.poll(0.0)

    def cycle_seconds(self, fps: int) -> float:
        """How long one turn of every screen takes at `fps`, with the data as it is.

        A turn ends on a frame, so it can last longer than the screen asks.
        """
        ctx, failed = self.poll(0.0)
        live = self._live.live_game(ctx) if self._live else None
        entries, slate = self._turns(ctx, live)
        if self._final and not live:
            ctx = replace(ctx, nfl_final=self._final[0])
        turns = [self._turn_frames(entry, ctx, failed, fps) for entry in entries]
        frames = sum(turns)
        if slate:
            slate_turns = max(1, sum(turn > 0 for turn in turns))
            frames += slate_turns * self._turn_frames(slate, ctx, failed, fps)
        return frames / fps

    def _turn_frames(
        self, entry: Entry, ctx: Context, failed: set[str], fps: int
    ) -> int:
        try:
            if self._shows(entry, ctx, failed):
                # render()'s margin; every turn shows at least one frame.
                return max(1, math.ceil((entry.seconds(ctx) - 1e-6) * fps))
        except Exception as error:  # noqa: BLE001 - as in render()
            self._report(entry.name, error)
        return 0

    def poll(self, elapsed: float) -> tuple[Context, set[str]]:
        """This frame's data, and the providers that raised.

        Starts the reads that are due. After freeze(), only the time changes.
        """
        if self._frozen is not None:
            ctx, failed = self._frozen
            return replace(ctx, now=self._now(elapsed)), failed
        data, failed = {}, set()
        for name, provider in self.providers.items():
            try:
                # A failed Ollama read just has no models.
                flagged = name != "ollama"
                was_stale = flagged and provider.stale
                data[name] = provider.fetch()
                # A read that finished in between: the value may be the old one,
                # which must not pass as fresh.
                if was_stale and not provider.stale:
                    data[name] = provider.fetch()
                if flagged:
                    data[f"{name}_stale"] = provider.stale
            except Exception as error:  # noqa: BLE001 - the loop never dies
                failed.add(name)
                self._report(name, error)
            else:
                self._problems.pop(name, None)
        ctx = Context(*self.size, self._now(elapsed), **data)
        return ctx, failed

    @staticmethod
    def _shows(entry: Entry, ctx: Context, failed: set[str]) -> bool:
        return not failed.intersection(entry.needs) and entry.screen.is_relevant(ctx)

    def _report(self, source: str, error: Exception) -> None:
        problem = repr(error)
        if self._problems.get(source) != problem:
            self._problems[source] = problem
            self._log(f"{source} failed: {problem}")
