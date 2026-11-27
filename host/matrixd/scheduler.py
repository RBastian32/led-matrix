"""The screen rotation (SPEC §5.5): one screen at a time, each for its turn.

Takeovers, quiet hours and wipes are not here yet.
"""

import math
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime

from PIL import Image

from matrixd.screens.base import Context, Screen
from matrixd.screens.clock import Clock
from matrixd.screens.local_ai import LocalAi
from matrixd.screens.nfl_next import PAGE_SECONDS as NFL_PAGE_SECONDS
from matrixd.screens.nfl_next import NflNext
from matrixd.screens.vitals import PAGE_SECONDS, Vitals

DEFAULT_SCREENS = ("clock", "vitals", "local_ai", "nfl_next")
# Seconds; config.example.toml [rotation.durations] overrides them.
DEFAULT_DURATIONS = {
    "clock": 10,
    "vitals_page": PAGE_SECONDS,
    "local_ai": 8,
    "nfl_next_page": NFL_PAGE_SECONDS,
}


@dataclass
class Entry:
    name: str
    screen: Screen
    seconds: Callable[[Context], float]  # how long its turn lasts
    needs: tuple[str, ...] = ()  # providers whose failures skip the screen
    optional: tuple[str, ...] = ()  # providers whose data can be omitted


def build_entries(
    names,
    durations: dict,
    vram_total_gb: float,
    log: Callable[[str], None],
    *,
    nfl_team: str = "",
) -> list[Entry]:
    """The entries for `names`, in order; a name with no screen is left out."""
    durations = DEFAULT_DURATIONS | durations
    vitals = Vitals(durations["vitals_page"])
    team = nfl_team.upper()
    nfl_next = NflNext(team, durations["nfl_next_page"])
    built = {
        entry.name: entry
        for entry in (
            Entry(
                "clock",
                Clock(team),
                lambda ctx: durations["clock"],
                optional=("nfl_schedule",) if team == "PHI" else (),
            ),
            Entry(
                "nfl_next",
                nfl_next,
                nfl_next.seconds,
                optional=("nfl_scoreboard", "nfl_schedule", "nfl_standings")
                if team
                else (),
            ),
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
    ):
        self.entries = entries
        # Only the providers that a screen reads are polled.
        needed = {name for entry in entries for name in (*entry.needs, *entry.optional)}
        self.providers = {n: p for n, p in providers.items() if n in needed}
        self.size = (width, height)
        self._now = now
        self._log = log
        self._index = 0
        self._since: float | None = None  # when the current turn began
        self._frozen: tuple[Context, set[str]] | None = None  # see freeze()
        self._problems: dict[str, str] = {}  # source -> its last error logged

    def render(self, elapsed: float) -> Image.Image:
        base, failed = self.poll(elapsed)
        count = len(self.entries)
        # Every entry once, and the current one again from the start of a turn.
        for _ in range(count + 1):
            if not count:
                break
            entry = self.entries[self._index]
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
            self._index = (self._index + 1) % count
            self._since = None
        return base.canvas()

    def freeze(self) -> None:
        """Reads every provider once more, and keeps those readings from now on."""
        self._frozen = self.poll(0.0)

    def cycle_seconds(self, fps: int) -> float:
        """How long one turn of every screen takes at `fps`, with the data as it is.

        A turn ends on a frame, so it can last longer than the screen asks.
        """
        ctx, failed = self.poll(0.0)
        frames = 0
        for entry in self.entries:
            try:
                if self._shows(entry, ctx, failed):
                    # render()'s margin; every turn shows at least one frame.
                    frames += max(1, math.ceil((entry.seconds(ctx) - 1e-6) * fps))
            except Exception as error:  # noqa: BLE001 - as in render()
                self._report(entry.name, error)
        return frames / fps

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
                data[name] = provider.fetch()
                if name != "ollama":  # a failed Ollama read just has no models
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
