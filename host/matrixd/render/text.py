"""The text widget (SPEC §5.3). No antialiasing: only the exact colour is set."""

from PIL import Image

from matrixd.render.fonts import Font

_SPACING = 1  # blank columns between glyphs


def text_width(s: str, font: Font) -> int:
    return max(0, len(s) * (font.width + _SPACING) - _SPACING)


def text(
    canvas: Image.Image,
    x: int,
    y: int,
    s: str,
    font: Font,
    color: tuple[int, int, int],
    align: str = "left",
) -> None:
    """Draws s with its top row at y, clipped at the canvas edges.

    x is the first column of the text for "left", its last column for "right",
    and its middle column for "center" (for an even width, the right one of
    the middle two).
    """
    width = text_width(s, font)
    if align == "left":
        left = x
    elif align == "center":
        left = x - width // 2
    elif align == "right":
        left = x - width + 1
    else:
        raise ValueError(f"unknown align {align!r}")
    for char in s:
        for row, dots in enumerate(font.glyph(char)):
            for column, dot in enumerate(dots):
                px, py = left + column, y + row
                if dot == "#" and 0 <= px < canvas.width and 0 <= py < canvas.height:
                    canvas.putpixel((px, py), color)
        left += font.width + _SPACING
