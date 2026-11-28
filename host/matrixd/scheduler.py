"""The screen rotation (SPEC §5.5): one screen at a time, each for its turn.

A live game temporarily replaces the normal rotation. A score change can take
over the panel for a celebration, which does not flash in quiet hours. A
do-not-disturb sign replaces all of these.
"""

import math
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime, time

from PIL import Image

from matrixd.celebrations import Celebration, Opponent, ScoreWatch
from matrixd.dnd import draw_sign
from matrixd.providers.nfl import team_abbr
from matrixd.providers.weather import has_location
from matrixd.screens.agent_loop import AgentLoopAlerts, AgentLoopScreen
from matrixd.screens.bambu import BambuScreen
from matrixd.screens.base import Context, Screen
from matrixd.screens.clock import Clock
from matrixd.screens.local_ai import LocalAi
from matrixd.screens.nfl_live import PAGE_SECONDS as NFL_LIVE_PAGE_SECONDS
from matrixd.screens.nfl_live import (
    NflLive,
    NflSlate,
    closest_game,
    fill_abbrs,
    identity,
    keep_scores,
    live_games,
    matches_featured,
    same_game,
    shares_identity,
)
from matrixd.screens.nfl_next import PAGE_SECONDS as NFL_PAGE_SECONDS
from matrixd.screens.nfl_next import NflNext, favorite_color, has_color, team_color
from matrixd.screens.sky import Sky
from matrixd.screens.vitals import PAGE_SECONDS, Vitals

DEFAULT_SCREENS = (
    "clock",
    "vitals",
    "local_ai",
    "sky",
    "nfl_next",
    "nfl_slate",
    "bambu",
    "agent_loop",
)
# Seconds; config.example.toml [rotation.durations] overrides them.
DEFAULT_DURATIONS = {
    "clock": 10,
    "vitals_page": PAGE_SECONDS,
    "local_ai": 8,
    "sky": 10,
    "nfl_next_page": NFL_PAGE_SECONDS,
    "nfl_live_page": NFL_LIVE_PAGE_SECONDS,
    "bambu": 8,
    "agent_loop": 8,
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
    lat: float = 0.0,
    lon: float = 0.0,
    agent_loop: bool = False,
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
                "sky",
                Sky(lat, lon),
                lambda ctx: durations["sky"],
                optional=("weather",) if has_location(lat, lon) else (),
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
            Entry(
                "bambu",
                BambuScreen(),
                lambda ctx: durations["bambu"],
                optional=("bambu",),
            ),
            Entry(
                "agent_loop",
                AgentLoopScreen(),
                lambda ctx: durations["agent_loop"],
                needs=("agent_loop",),
            ),
        )
    }
    loop_turns = (built["agent_loop"],) if agent_loop else ()
    if team:
        score = Entry("nfl_live", live, live.live_seconds, optional=("nfl_scoreboard",))
        built["nfl_live"] = replace(
            score,
            seconds=lambda ctx: 2 * live.page_seconds,
            live_rotation=(
                score,
                replace(built["clock"], seconds=lambda ctx: 5),
                replace(built["vitals"], seconds=lambda ctx: 5),
                *loop_turns,
            ),
        )
    names = list(names)
    if agent_loop and "agent_loop" not in names:
        names.append("agent_loop")
    if team and "nfl_live" not in names:
        names.append("nfl_live")
    for name in names:
        if name not in built:
            log(f"skipping screen {name!r}: not built yet")
    return [
        built[name]
        for name in names
        if name in built and (name != "agent_loop" or agent_loop)
    ]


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
        sign: Callable[[], str | None] = lambda: None,  # DoNotDisturb.sign
    ):
        self.sign = sign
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
        # Keep the favorite's final in rotation while a league game is live.
        self._featured_entries = (
            (*self._live_entries, self._favorite_entry) if self._live_entries else None
        )
        self._featured: dict | None = None
        self._featured_scores: ScoreWatch | None = None
        self._flash: tuple[Celebration, float] | None = None
        self._flashes: deque[Celebration] = deque()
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
        self._loop_alerts = (
            AgentLoopAlerts() if "agent_loop" in self.providers else None
        )
        self.size = (width, height)
        self._now = now
        self._log = log
        self._index = 0
        self._since: float | None = None  # when the current turn began
        self._animated = False  # the last frame was an animated screen's
        self._frozen: tuple[Context, set[str]] | None = None  # see freeze()
        self._problems: dict[str, str] = {}  # source -> its last error logged

    @property
    def celebrating(self) -> bool:
        """Whether the last frame was part of a celebration."""
        return self._celebration is not None or self._flash is not None

    @property
    def animating(self) -> bool:
        """Whether the last frame calls for the animation frame rate."""
        return self.celebrating or self._animated

    def render(self, elapsed: float) -> Image.Image:
        kind = self.sign()
        base, failed = self.poll(elapsed)
        image = self._render_rotation(base, failed, elapsed)
        alert = (
            self._loop_alerts.render(
                base,
                elapsed,
                covered=kind is not None or self.celebrating,
                steady=self._quiet(base.now),
            )
            if self._loop_alerts is not None
            else None
        )
        if kind is None:
            if alert is not None:
                self._animated = True
                return alert
            return image
        # The games were still followed, so nothing from behind the sign is news
        # when it goes; drop what they started, and begin a fresh turn after it.
        self._celebration = None
        self._waiting.clear()
        self._clear_featured()
        self._since = None
        self._animated = False  # the sign is steady
        return draw_sign(kind, *self.size)

    def _render_rotation(
        self, base: Context, failed: set[str], elapsed: float
    ) -> Image.Image:
        self._animated = False
        if self._game:
            base = self._named(base)
        live = self._live.live_game(base) if self._live else None
        final = self._track_final(base, live, elapsed)
        league = live_games(base) if not live else []
        finishing = None if live else self._featured_final_flash(base, elapsed)
        entries, slate = self._turns(live, league)
        featuring = entries is self._featured_entries
        if not featuring and finishing is None:
            self._clear_featured()
        if entries is not self._active_entries and finishing is None:
            self._active_entries = entries
            self._index, self._since = 0, None
            self._slate_turn = slate is not None and not featuring
        # The final too: the winning score can arrive as the game ends.
        if celebration := self._celebrate(base, live or final, elapsed):
            self._clear_featured()
            return celebration
        if finishing is not None:
            return finishing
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
            featured_turn = featuring and entry is self._live_entries[0]
            image = self._render_turn(
                entry, base, failed, elapsed, league if featured_turn else None
            )
            if image is not None:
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

    def _turns(self, live: dict | None, league: list[dict]):
        """The rotation's entries and the slate to insert between their turns."""
        if live:
            return self._live_entries, None
        if league:
            if self._featured_entries:
                return self._featured_entries, self._slate
            if self._slate:
                return self._league_entries, self._slate
        return self.entries, None

    def _render_turn(
        self,
        entry: Entry,
        base: Context,
        failed: set[str],
        elapsed: float,
        league: list[dict] | None = None,
    ) -> Image.Image | None:
        try:
            if league is not None:
                game = self._featured_game(league)
                if game is None:
                    self._clear_featured()
                    return None
                base = replace(base, nfl_featured=game, nfl_final=None)
                if self._since is not None:
                    self._since += self._finish_flash(elapsed)

            since = elapsed if self._since is None else self._since
            ctx = replace(base, elapsed=elapsed - since)
            if (
                self._shows(entry, ctx, failed)
                # The margin absorbs float error in summed frame periods.
                and (
                    self._since is None
                    or (league is not None and (self._flash or self._flashes))
                    or ctx.elapsed + 1e-6 < entry.seconds(ctx)
                )
            ):
                image = (
                    self._flash_frame(game, ctx.now, elapsed)
                    if league is not None
                    else None
                )
                if image is None:
                    image = entry.screen.render(ctx)
                    self._animated = entry.screen.animated
                self._since = since
                self._problems.pop(entry.name, None)
                return image
        except Exception as error:  # noqa: BLE001 - the loop never dies
            if league is not None:
                self._clear_featured()
            self._report(entry.name, error)
        return None

    def _clear_featured(self) -> None:
        self._featured = None
        self._featured_scores = None
        self._flash = None
        self._flashes.clear()

    def _featured_game(self, league: list[dict]) -> dict | None:
        """Choose on entry, then follow the same event through the turn."""
        known = self._featured
        if self._since is None:
            game = closest_game(league)
            if game is None:
                return None
            if (
                known is not None
                and game != known
                and not matches_featured(known, game)
            ):
                self._clear_featured()
                known = None
        elif known is not None:
            game = next(
                (
                    game
                    for game in league
                    if game == known or matches_featured(known, game)
                ),
                None,
            )
        else:
            return None
        if game is None:
            return None
        if known is not None:
            game = fill_abbrs(game, known)
            game |= {key: game.get(key) or known.get(key) for key in ("id", "kickoff")}
        else:
            self._featured_scores = ScoreWatch("")
        self._featured = game
        return game

    def _featured_final_flash(self, ctx: Context, elapsed: float) -> Image.Image | None:
        """Finish the featured game's scoring flash if the play ends the game."""
        if (
            self._featured is not None
            and self._active_entries is self._featured_entries
            and self._index == 0
            and not self._slate_turn
            and self._since is not None
            and not ctx.nfl_scoreboard_stale
        ):
            for game in ctx.nfl_scoreboard.get("games", []):
                if game.get("state") == "post" and matches_featured(
                    self._featured, game
                ):
                    self._finish_flash(elapsed)
                    game = fill_abbrs(game, self._featured)
                    return self._flash_frame(game, ctx.now, elapsed)
        return None

    def _finish_flash(self, elapsed: float) -> float:
        """Elapsed time to give back to the live turn once a flash ends."""
        if self._flash:
            flash, start = self._flash
            if elapsed - start + 1e-6 >= flash.seconds:
                self._flash = None
                return flash.seconds
        return 0

    def _flash_frame(
        self, game: dict, now: datetime, elapsed: float
    ) -> Image.Image | None:
        for side, kind in self._featured_scores.changes(game):
            color = team_color(game.get(side) or {})
            self._flashes.append(Celebration(kind, *self.size, color, short=True))
        if self._flash is None and self._flashes:
            self._flash = self._flashes.popleft(), elapsed
        if self._flash:
            flash, start = self._flash
            return flash.draw(elapsed - start, self._quiet(now))
        return None

    def _named(self, ctx: Context) -> Context:
        """`ctx`, with the watched game's teams named if its read lacks one.

        Without the favorite's abbreviation the game would not be recognised.
        """
        games = ctx.nfl_scoreboard.get("games", [])
        games = [fill_abbrs(game, self._game) for game in games]
        return replace(ctx, nfl_scoreboard=ctx.nfl_scoreboard | {"games": games})

    def _has_compatible_game(self, ctx: Context) -> bool:
        """Whether a fresh scoreboard carries an unconfirmed candidate for `_game`."""
        return self._game is not None and any(
            game.get("state") in ("in", "post") and shares_identity(self._game, game)
            for game in ctx.nfl_scoreboard.get("games", [])
        )

    def _unconfirmed(self, game: dict) -> bool:
        """Whether `game` could be the watched matchup, but too little says it is.

        It must not change what is tracked. A read that lacks nothing tracked is
        trusted, so a feed that never names a field still counts.
        """
        known = self._game
        return (
            known is not None
            and same_game(known, game)
            and not matches_featured(known, game)
            and identity(game, known) != identity(game)
        )

    def _celebrate(
        self, ctx: Context, game: dict | None, elapsed: float
    ) -> Image.Image | None:
        """The celebration's frame, while one is on."""
        if self._scores:
            # Keep the baseline while no read can be trusted to move it.
            held = self._unconfirmed(game) if game else self._has_compatible_game(ctx)
            if ctx.nfl_scoreboard_stale:
                self._scores.update(None)
            elif not held:
                kinds = self._scores.update(game)
                self._waiting += [(kind, self._scores.opponent) for kind in kinds]
            # A read without the favorite's colour keeps the one last seen.
            if game and has_color(game, self._live.team):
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

    def _track_final(
        self, ctx: Context, live: dict | None, elapsed: float
    ) -> dict | None:
        """Keeps the final to show, and returns it as this frame's data has it.

        The kept one can have scores from earlier reads, which are not news.
        """
        if self._final and elapsed >= self._final[1]:
            self._final = self._game = None
        if live:
            if not self._unconfirmed(live):
                self._game = identity(live, self._game)
            self._final = None
        elif self._game is not None and not ctx.nfl_scoreboard_stale:
            # Every fresh read: the final score can still change.
            # The tracked id beats a compatible final listed before it.
            game = min(
                (
                    game
                    for game in self._live.favorite_games(ctx)
                    if game.get("state") == "post"
                    and same_game(self._game, game)
                    and not self._unconfirmed(game)
                ),
                key=lambda g: not (g.get("id") and g["id"] == self._game["id"]),
                default=None,
            )
            if game:
                self._game = identity(game, self._game)
                last, expires = self._final or (game, elapsed + 30 * 60)
                self._final = keep_scores(game, last), expires
                return game
        return None

    def freeze(self) -> None:
        """Reads every provider once more, and keeps those readings from now on."""
        self._frozen = self.poll(0.0)

    def cycle_seconds(self, fps: int) -> float:
        """How long one turn of every screen takes at `fps`, with the data as it is.

        A turn ends on a frame, so it can last longer than the screen asks.
        """
        ctx, failed = self.poll(0.0)
        live = self._live.live_game(ctx) if self._live else None
        league = live_games(ctx) if not live else []
        entries, slate = self._turns(live, league)
        if self._final and not live:
            ctx = replace(ctx, nfl_final=self._final[0])
        turns = []
        for entry in entries:
            turn_ctx = ctx
            if entries is self._featured_entries and entry is self._live_entries[0]:
                turn_ctx = replace(
                    ctx, nfl_featured=closest_game(league), nfl_final=None
                )
            turns.append(self._turn_frames(entry, turn_ctx, failed, fps))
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
                if flagged:
                    # One look decides both: a second could see a recovery
                    # that the value does not have.
                    stale = provider.stale
                    # A read that finished in between: the value may be the old
                    # one, which must not pass as fresh.
                    if was_stale and not stale:
                        data[name] = provider.fetch()
                        stale = provider.stale
                    data[f"{name}_stale"] = stale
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
