"""Animated test patterns for send-test.

Each takes the panel size and a frame number and returns width * height
(r, g, b) pixels, row-major from the top-left. Consecutive frames differ.
"""

from collections.abc import Callable

Pixels = list[tuple[int, int, int]]

# White, yellow, cyan, green, magenta, red, blue, black.
_BARS = [
    (255, 255, 255),
    (255, 255, 0),
    (0, 255, 255),
    (0, 255, 0),
    (255, 0, 255),
    (255, 0, 0),
    (0, 0, 255),
    (0, 0, 0),
]
_GRID_STEP = 4


def bars(width: int, height: int, frame: int) -> Pixels:
    """Vertical color bars scrolling left 1 px per frame."""
    bar = max(1, width // len(_BARS))
    row = [_BARS[(x + frame) % width // bar % len(_BARS)] for x in range(width)]
    return row * height


def gradient(width: int, height: int, frame: int) -> Pixels:
    """Red across, green down, blue opposite red; shifts left 1 px per frame."""
    reds = [(x + frame) % width * 255 // max(1, width - 1) for x in range(width)]
    return [
        (r, y * 255 // max(1, height - 1), 255 - r) for y in range(height) for r in reds
    ]


def grid(width: int, height: int, frame: int) -> Pixels:
    """White grid lines on black, moving diagonally 1 px per frame."""
    return [
        (255, 255, 255)
        if (x + frame) % _GRID_STEP == 0 or (y + frame) % _GRID_STEP == 0
        else (0, 0, 0)
        for y in range(height)
        for x in range(width)
    ]


PATTERNS: dict[str, Callable[[int, int, int], Pixels]] = {
    "bars": bars,
    "gradient": gradient,
    "grid": grid,
}
