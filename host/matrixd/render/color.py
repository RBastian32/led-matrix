"""Colour helpers (SPEC §5.3)."""

import math
import re

# The lowest luma (0-255, Rec. 709 weights) that ensure_visible returns.
MIN_LUMA = 64

_WEIGHTS = (0.2126, 0.7152, 0.0722)


def _luma(rgb):
    return sum(weight * c for weight, c in zip(_WEIGHTS, rgb, strict=True))


def parse_rgb(value: str) -> tuple[int, int, int]:
    """The (r, g, b) of "RRGGBB" or "#RRGGBB"; ValueError for any other string."""
    digits = value.removeprefix("#")
    if not re.fullmatch("[0-9a-fA-F]{6}", digits):
        raise ValueError(f"not an RRGGBB colour: {value!r}")
    return tuple(bytes.fromhex(digits))


def ensure_visible(value: str) -> tuple[int, int, int]:
    """The (r, g, b) of "RRGGBB" or "#RRGGBB", bright enough to see on black.

    A colour below MIN_LUMA is scaled up; if a channel reaches 255 first, it is
    then mixed with white. Both keep the hue. Black becomes a dim grey. Raises
    ValueError for any other string.
    """
    rgb = parse_rgb(value)
    luma = _luma(rgb)
    if luma >= MIN_LUMA:
        return rgb
    if not luma:
        return (MIN_LUMA,) * 3
    scale = min(MIN_LUMA / luma, 255 / max(rgb))
    scaled = [c * scale for c in rgb]
    luma = _luma(scaled)
    white = max(0, (MIN_LUMA - luma) / (255 - luma))
    # Rounding up keeps the result at or above the minimum.
    return tuple(min(255, math.ceil(c + (255 - c) * white)) for c in scaled)
