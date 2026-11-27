"""Snake: the rules, how a game looks on the panel, and the high score file.

One cell is one panel pixel. The edges are walls.
"""

import json
import os
import tempfile
from collections import deque
from pathlib import Path
from random import Random

from PIL import Image

from matrixd.render.canvas import new_canvas
from matrixd.render.fonts import TINY
from matrixd.render.text import text

UP, DOWN, LEFT, RIGHT = (0, -1), (0, 1), (-1, 0), (1, 0)

# Seconds per step: it gets shorter with every food eaten, down to the minimum.
START_STEP_S = 0.16
STEP_FASTER_S = 0.004
MIN_STEP_S = 0.06

HEAD_COLOUR = (160, 255, 60)
BODY_COLOUR = (0, 160, 40)
FOOD_COLOUR = (255, 30, 30)
SCORE_COLOUR = (255, 255, 255)
BEST_COLOUR = (255, 180, 0)

Cell = tuple[int, int]


class Game:
    """One game on a `width` x `height` board; step() moves one cell."""

    def __init__(self, width: int, height: int, rng: Random) -> None:
        if width < 4:
            raise ValueError(f"the panel must be at least 4 pixels wide, not {width}")
        self.width = width
        self.height = height
        self._rng = rng
        x, y = max(2, width // 2), height // 2
        self.body: deque[Cell] = deque((x - i, y) for i in range(3))  # head first
        self.direction = RIGHT
        self._turns: deque[Cell] = deque()
        self.score = 0
        self.over = False
        self.food = self._free_cell()

    def turn(self, direction: Cell) -> None:
        """Queues a turn; each step takes one. A reversal is ignored."""
        last = self._turns[-1] if self._turns else self.direction
        # The same direction again changes nothing, so key repeat does not queue.
        if direction not in (last, (-last[0], -last[1])):
            self._turns.append(direction)

    def step(self) -> None:
        """Moves one cell; hitting a wall or the snake ends the game."""
        if self.over:
            return
        if self._turns:
            self.direction = self._turns.popleft()
        head = (
            self.body[0][0] + self.direction[0],
            self.body[0][1] + self.direction[1],
        )
        ate = head == self.food
        # Unless the snake grows, its tail moves out of the way.
        blocked = list(self.body)[: None if ate else -1]
        if not (0 <= head[0] < self.width and 0 <= head[1] < self.height) or (
            head in blocked
        ):
            self.over = True
            return
        self.body.appendleft(head)
        if not ate:
            self.body.pop()
            return
        self.score += 1
        self.food = self._free_cell()
        self.over = self.food is None  # the snake fills the board

    @property
    def step_seconds(self) -> float:
        return max(MIN_STEP_S, START_STEP_S - STEP_FASTER_S * self.score)

    def _free_cell(self) -> Cell | None:
        taken = set(self.body)
        free = [
            (x, y)
            for y in range(self.height)
            for x in range(self.width)
            if (x, y) not in taken
        ]
        return self._rng.choice(free) if free else None


def draw(game: Game) -> Image.Image:
    canvas = new_canvas(game.width, game.height)
    if game.food is not None:
        canvas.putpixel(game.food, FOOD_COLOUR)
    for cell in game.body:
        canvas.putpixel(cell, BODY_COLOUR)
    canvas.putpixel(game.body[0], HEAD_COLOUR)
    return canvas


def draw_over(width: int, height: int, score: int, best: int) -> Image.Image:
    """The game-over screen: this score above the high score."""
    canvas = new_canvas(width, height)
    middle, top = width // 2, height // 2 - 6
    text(canvas, middle, top, f"PTS {score}", TINY, SCORE_COLOUR, "center")
    text(canvas, middle, top + 7, f"BEST {best}", TINY, BEST_COLOUR, "center")
    return canvas


def load_best(path: Path) -> int:
    """The saved high score; 0 if there is none or the file is unusable."""
    try:
        best = json.loads(path.read_bytes())["best"]
    # RecursionError: JSON nested too deeply.
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return 0
    return best if type(best) is int and best >= 0 else 0


def save_best(path: Path, best: int) -> None:
    """Replaces the file in one step; OSError if it cannot be written."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as file:
            json.dump({"best": best}, file)
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)
