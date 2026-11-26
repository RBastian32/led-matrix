"""Host-side animations for send-test.

Each animation is built from the panel size and a seed (None for a random one).
step() returns the next frame: width * height (r, g, b) pixels, row-major from
the top-left. The same seed gives the same frames.
"""

import colorsys
import math
import random
from collections import Counter, deque

from matrixd.patterns import Pixels

BLACK = (0, 0, 0)


class Plasma:
    """Rainbow waves: summed sines of x, y and time, mapped through the hues."""

    _HUES = tuple(
        tuple(round(c * 255) for c in colorsys.hsv_to_rgb(i / 256, 1, 1))
        for i in range(256)
    )

    def __init__(self, width: int, height: int, seed: int | None = None):
        rng = random.Random(seed)
        self.width, self.height = width, height
        self.phases = [rng.uniform(0, math.tau) for _ in range(4)]
        self.radii = [
            math.hypot(x - (width - 1) / 2, y - (height - 1) / 2)
            for y in range(height)
            for x in range(width)
        ]
        self.frame = 0

    def step(self) -> Pixels:
        t = self.frame
        self.frame += 1
        a, b, c, d = self.phases
        columns = [math.sin(x * 0.35 + t * 0.11 + a) for x in range(self.width)]
        rows = [math.sin(y * 0.45 - t * 0.07 + b) for y in range(self.height)]
        diagonals = [
            math.sin(s * 0.22 + t * 0.05 + c) for s in range(self.width + self.height)
        ]
        pixels = []
        for y in range(self.height):
            for x in range(self.width):
                ring = math.sin(self.radii[y * self.width + x] * 0.5 - t * 0.13 + d)
                wave = columns[x] + rows[y] + diagonals[x + y] + ring  # -4 to 4
                pixels.append(self._HUES[int((wave / 8 + t * 0.004) * 256) % 256])
        return pixels


def _ramp(stops, size: int = 256) -> tuple[tuple[int, ...], ...]:
    """`size` colours blending evenly through `stops`."""
    colours = []
    for i in range(size):
        at = i * (len(stops) - 1) / (size - 1)
        low = min(int(at), len(stops) - 2)
        pair = zip(stops[low], stops[low + 1])
        colours.append(tuple(round(a + (b - a) * (at - low)) for a, b in pair))
    return tuple(colours)


class Fire:
    """'Doom fire': sparks in the bottom row rise, spread and cool."""

    _COLOURS = _ramp(
        [BLACK, (180, 0, 0), (255, 110, 0), (255, 220, 0), (255, 255, 210)]
    )

    def __init__(self, width: int, height: int, seed: int | None = None):
        self.rng = random.Random(seed)
        self.width = width
        self.heat = [[0.0] * width for _ in range(height)]
        # The mean cooling per row grows as the panel gets shorter.
        self.cooling = 2 * 220 / height

    def step(self) -> Pixels:
        rng, width, heat = self.rng, self.width, self.heat
        heat[-1] = [
            rng.uniform(200, 255) if rng.random() < 0.6 else rng.uniform(0, 120)
            for _ in range(width)
        ]
        # Top down, so each row reads the rows below before they change.
        for y in range(len(heat) - 1):
            below = heat[y + 1]
            deeper = heat[min(y + 2, len(heat) - 1)]
            heat[y] = [
                max(
                    0.0,
                    (below[x - 1] + below[x] + below[(x + 1) % width] + deeper[x]) / 4
                    - rng.uniform(0, self.cooling),
                )
                for x in range(width)
            ]
        return [self._COLOURS[int(h)] for row in heat for h in row]


class Rain:
    """'Matrix rain': one falling streak at a time in each column."""

    # The head, then the fading tail.
    _STREAK = ((180, 255, 180), *((0, 210 - 33 * i, 0) for i in range(6)))
    _START_CHANCE = 0.08  # per idle column per frame

    def __init__(self, width: int, height: int, seed: int | None = None):
        self.rng = random.Random(seed)
        self.width, self.height = width, height
        # Per column: None, or [head row as a float, rows per frame].
        self.streaks: list[list[float] | None] = [None] * width

    def heads(self) -> dict[int, int]:
        """Column -> row of each head that is on the panel."""
        return {
            x: int(streak[0])
            for x, streak in enumerate(self.streaks)
            if streak and streak[0] < self.height
        }

    def step(self) -> Pixels:
        pixels = [BLACK] * (self.width * self.height)
        for x, streak in enumerate(self.streaks):
            if streak:
                streak[0] += streak[1]
                if int(streak[0]) - len(self._STREAK) + 1 >= self.height:
                    streak = self.streaks[x] = None
            elif self.rng.random() < self._START_CHANCE:
                streak = self.streaks[x] = [0.0, self.rng.uniform(0.25, 1.0)]
            if not streak:
                continue
            head = int(streak[0])
            for i, colour in enumerate(self._STREAK):
                if 0 <= head - i < self.height:
                    pixels[(head - i) * self.width + x] = colour
        return pixels


Cells = set[tuple[int, int]]


def life_next(cells: Cells, width: int, height: int) -> Cells:
    """One generation of Conway's Game of Life on a wrapping board."""
    neighbours: Counter[tuple[int, int]] = Counter()
    for x, y in cells:
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                if dx or dy:
                    neighbours[(x + dx) % width, (y + dy) % height] += 1
    return {c for c, n in neighbours.items() if n == 3 or (n == 2 and c in cells)}


class Life:
    """Game of Life, cells coloured by age, reseeded when it dies or repeats."""

    _FRAMES_PER_GENERATION = 3
    _HISTORY = 16  # generations a repeat is looked for in
    _DENSITY = 0.3
    # Newborn cyan, then blue, then purple for the oldest.
    _COLOURS = _ramp([(0, 255, 255), (0, 90, 255), (150, 0, 220)], 12)

    def __init__(self, width: int, height: int, seed: int | None = None):
        self.rng = random.Random(seed)
        self.width, self.height = width, height
        self.history: deque[int] = deque(maxlen=self._HISTORY)
        self._reseed()

    def seed_cells(self, cells: Cells) -> None:
        """Starts over from the live `cells`, all newborn."""
        self.cells = dict.fromkeys(cells, 0)  # (x, y) -> age in generations
        self.history.clear()
        self.history.append(hash(frozenset(self.cells)))
        self.frame = 0

    def _reseed(self) -> None:
        self.seed_cells(
            {
                (x, y)
                for y in range(self.height)
                for x in range(self.width)
                if self.rng.random() < self._DENSITY
            }
        )

    def _advance(self) -> None:
        alive = life_next(set(self.cells), self.width, self.height)
        state = hash(frozenset(alive))
        if not alive or state in self.history:
            self._reseed()
            return
        self.history.append(state)
        self.cells = {c: self.cells[c] + 1 if c in self.cells else 0 for c in alive}

    def step(self) -> Pixels:
        if self.frame == self._FRAMES_PER_GENERATION:
            self.frame = 0
            self._advance()
        self.frame += 1
        pixels = [BLACK] * (self.width * self.height)
        oldest = len(self._COLOURS) - 1
        for (x, y), age in self.cells.items():
            pixels[y * self.width + x] = self._COLOURS[min(age, oldest)]
        return pixels


ANIMATIONS = {"plasma": Plasma, "fire": Fire, "rain": Rain, "life": Life}


class Demo:
    """Cycles through the animations, DEMO_SECONDS each."""

    DEMO_SECONDS = 10
    CYCLE_SECONDS = DEMO_SECONDS * len(ANIMATIONS)

    def __init__(self, width: int, height: int, seed: int | None = None):
        self.animations = [cls(width, height, seed) for cls in ANIMATIONS.values()]

    def step(self, elapsed: float) -> Pixels:
        """The next frame of the animation shown `elapsed` seconds in."""
        # The margin absorbs float error in a time summed from frame periods.
        turn = int((elapsed + 1e-6) // self.DEMO_SECONDS)
        return self.animations[turn % len(self.animations)].step()
