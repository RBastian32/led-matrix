"""What every screen shares (SPEC §5.5, §5.6).

A screen has render(ctx), is_relevant(ctx) and priority(ctx). It reads
everything from ctx, so the caller injects the time and the data.
"""

import math
from dataclasses import dataclass, field
from datetime import datetime

from PIL import Image

from matrixd.render.canvas import new_canvas

# Fixed abbreviations, independent of the system locale.
DAYS = ("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")
WHITE = (255, 255, 255)
CYAN = (0, 255, 255)
RAMP = ((0, 255, 0), (255, 200, 0), (255, 0, 0))


@dataclass
class Context:
    """One frame's inputs.

    system, gpu, ollama and nfl_* are what the providers' fetch() returns, and
    the *_stale flags are their `stale` properties.
    """

    width: int
    height: int
    now: datetime  # local time
    elapsed: float = 0.0  # seconds since the screen came up
    system: dict = field(default_factory=dict)
    system_stale: bool = False
    gpu: dict = field(default_factory=dict)
    gpu_stale: bool = False
    ollama: dict = field(default_factory=dict)
    nfl_scoreboard: dict = field(default_factory=dict)
    nfl_scoreboard_stale: bool = False
    nfl_schedule: dict = field(default_factory=dict)
    nfl_schedule_stale: bool = False
    nfl_standings: dict = field(default_factory=dict)
    nfl_standings_stale: bool = False
    nfl_final: dict | None = None
    nfl_featured: dict | None = None
    weather: dict = field(default_factory=dict)
    weather_stale: bool = False
    bambu: dict = field(default_factory=dict)
    bambu_stale: bool = False
    agent_loop: dict = field(default_factory=dict)
    agent_loop_stale: bool = True

    @property
    def fresh_system(self) -> dict:
        """system, or nothing if it is stale."""
        return {} if self.system_stale else self.system

    @property
    def fresh_gpu(self) -> dict:
        """The GPU readings, or nothing if they are stale."""
        return {} if self.gpu_stale else self.gpu

    @property
    def fresh_weather(self) -> dict:
        """The weather readings, or nothing if they are stale."""
        return {} if self.weather_stale else self.weather

    @property
    def fresh_bambu(self) -> dict:
        """The printer readings, or nothing if they are stale."""
        return {} if self.bambu_stale else self.bambu

    @property
    def models(self) -> list[dict]:
        """The models Ollama has loaded."""
        return self.ollama.get("models", [])

    def canvas(self) -> Image.Image:
        return new_canvas(self.width, self.height)


class Screen:
    """A screen that is always relevant, at the ordinary priority."""

    animated = False  # True: its turn runs at the animation frame rate

    def is_relevant(self, ctx: Context) -> bool:
        return True

    def priority(self, ctx: Context) -> int:
        return 0

    def render(self, ctx: Context) -> Image.Image:
        raise NotImplementedError


def ratio(used: float | None, total: float | None) -> float | None:
    """used / total, or None if either is unknown or the total is not positive."""
    if used is None or total is None or not math.isfinite(total) or total <= 0:
        return None
    return used / total
