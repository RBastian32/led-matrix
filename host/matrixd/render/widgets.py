"""The bar and graph widgets (SPEC §5.3). Both draw nothing into an empty box."""

import math
from collections.abc import Iterable, Sequence

from PIL import Image, ImageDraw

Color = tuple[int, int, int]


def hbar(
    canvas: Image.Image,
    x: int,
    y: int,
    w: int,
    h: int,
    frac: float | None,
    color_ramp: Sequence[Color],
) -> None:
    """Fills the left `frac` of the w x h box; None and NaN draw empty.

    The ramp colours are equal zones along the whole width, so a column keeps
    its colour whatever the value.
    """
    if frac is None or math.isnan(frac) or h <= 0:
        return
    filled = math.floor(min(max(frac, 0), 1) * w + 0.5)
    draw = ImageDraw.Draw(canvas)
    for column in range(filled):
        color = color_ramp[column * len(color_ramp) // w]
        draw.line([(x + column, y), (x + column, y + h - 1)], color)


def sparkline(
    canvas: Image.Image,
    x: int,
    y: int,
    w: int,
    h: int,
    series: Iterable[float | None],
    color: Color,
) -> None:
    """A line graph of the newest w samples, one column each, newest at the right.

    The box spans their minimum to maximum; a flat series is a middle line.
    None and non-finite samples leave a gap.
    """
    if w <= 0 or h <= 0:
        return
    shown = [
        v if v is not None and math.isfinite(v) else None for v in list(series)[-w:]
    ]
    finite = [v for v in shown if v is not None]
    if not finite:
        return
    low, high = min(finite), max(finite)
    # Halve only a span that overflows; halving a tiny one would flatten it.
    scale = 1 if math.isfinite(high - low) else 0.5
    low *= scale
    span = high * scale - low
    draw = ImageDraw.Draw(canvas)
    previous = None
    for column, value in enumerate(shown, start=x + w - len(shown)):
        if value is None:
            previous = None
            continue
        if span:
            row = y + h - 1 - round((value * scale - low) / span * (h - 1))
        else:
            row = y + h // 2
        # Reach back to the row next to the previous sample's, to leave no gap.
        start = row
        if previous is not None and previous != row:
            start = previous + (1 if row > previous else -1)
        draw.line([(column, start), (column, row)], color)
        previous = row
