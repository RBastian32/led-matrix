"""Canvas, pixel fonts and the text widget (SPEC §5.3), with golden images."""

import pytest
from matrixd import protocol
from matrixd.__main__ import DEFAULT_CONFIG, load_config
from matrixd.render.canvas import new_canvas, pixels
from matrixd.render.fonts import BIG, NORMAL, SMALL, TINY
from matrixd.render.text import text, text_width

BLACK = (0, 0, 0)
WHITE = (255, 255, 255)
AMBER = (255, 176, 0)

PRINTABLE = "".join(map(chr, range(32, 127))) + "°"
FONTS = {
    "tiny": (TINY, 3, 5, PRINTABLE),
    "small": (SMALL, 4, 6, PRINTABLE),
    "normal": (NORMAL, 5, 7, PRINTABLE),
    "big": (BIG, 7, 13, " 0123456789:-"),
}
_, WIDTH, HEIGHT = load_config(DEFAULT_CONFIG)


def lit(image):
    """The (x, y) of every pixel that is not black."""
    return {
        (i % image.width, i // image.width)
        for i, px in enumerate(pixels(image))
        if px != BLACK
    }


def drawn(x, y, s, font, align="left", size=(WIDTH, HEIGHT), color=WHITE):
    image = new_canvas(*size)
    text(image, x, y, s, font, color, align)
    return image


def test_canvas_is_a_black_rgb_image_of_the_panel_size():
    image = new_canvas(WIDTH, HEIGHT)
    assert (image.mode, image.size) == ("RGB", (32, 16))
    assert pixels(image) == [BLACK] * 512


def test_pixels_are_row_major_and_pack_into_a_frame():
    image = new_canvas(3, 2)
    image.putpixel((2, 0), (255, 0, 0))
    image.putpixel((0, 1), (0, 255, 0))
    expected = [BLACK, BLACK, (255, 0, 0), (0, 255, 0), BLACK, BLACK]
    assert pixels(image) == expected
    assert protocol.pack_frame(pixels(image)) == protocol.pack_frame(expected)


@pytest.mark.parametrize("name", FONTS)
def test_every_character_has_a_glyph_of_the_font_size(name):
    font, width, height, charset = FONTS[name]
    assert (font.width, font.height) == (width, height)
    assert set(font.glyphs) == set(charset)
    for char, rows in [*font.glyphs.items(), ("placeholder", font.placeholder)]:
        assert len(rows) == height, char
        assert all(len(row) == width and set(row) <= {"#", "."} for row in rows), char


@pytest.mark.parametrize("name", FONTS)
def test_glyphs_are_distinct_and_only_space_is_blank(name):
    font = FONTS[name][0]
    shapes = [*font.glyphs.values(), font.placeholder]
    assert len(set(shapes)) == len(shapes)
    blank = [c for c, rows in font.glyphs.items() if "#" not in "".join(rows)]
    assert blank == [" "]


@pytest.mark.parametrize("name", FONTS)
@pytest.mark.parametrize("char", ["é", "\n", "\x00", "€"])
def test_unknown_character_draws_the_placeholder(name, char):
    font = FONTS[name][0]
    expected = {
        (x, y)
        for y, row in enumerate(font.placeholder)
        for x, dot in enumerate(row)
        if dot == "#"
    }
    assert expected
    assert lit(drawn(0, 0, char, font)) == expected


def test_big_font_draws_the_placeholder_for_letters():
    assert lit(drawn(0, 0, "A", BIG)) == lit(drawn(0, 0, "é", BIG))


def test_text_width_counts_one_column_between_glyphs():
    assert text_width("", NORMAL) == 0
    assert text_width("A", NORMAL) == 5
    assert text_width("AB", NORMAL) == 11
    assert text_width("12:34", TINY) == 19


def test_only_the_exact_colour_and_black_are_used():
    image = drawn(0, 0, "Ag8°", SMALL, color=AMBER)
    assert set(pixels(image)) == {BLACK, AMBER}


@pytest.mark.parametrize(
    ("align", "x", "left"),
    [
        ("left", 4, 4),
        ("right", 31, 21),  # x is the last column of the text
        ("center", 16, 11),  # 11 px wide: 5 left of x, x, 5 right of it
        ("center", 15, 10),
    ],
)
def test_alignment_places_the_text(align, x, left):
    assert text_width("HH", NORMAL) == 11
    assert drawn(x, 0, "HH", NORMAL, align) == drawn(left, 0, "HH", NORMAL)


def test_unknown_alignment_is_rejected():
    with pytest.raises(ValueError, match="align"):
        text(new_canvas(WIDTH, HEIGHT), 0, 0, "A", TINY, WHITE, "middle")


@pytest.mark.parametrize(
    ("x", "y"), [(-3, 0), (29, 0), (0, -4), (0, 12), (-3, -4), (200, 0), (0, -200)]
)
def test_text_clips_at_the_canvas_edges(x, y):
    pad = 256
    whole = drawn(x + pad, y + pad, "Wg8", NORMAL, size=(512, 512))
    window = whole.crop((pad, pad, pad + WIDTH, pad + HEIGHT))
    assert drawn(x, y, "Wg8", NORMAL) == window


# Golden images. Every glyph of every font appears on one of these sheets.
def sheets(font, charset):
    """The charset split into 32x16 pages of (x, y, line) rows."""
    per_row = (WIDTH + 1) // (font.width + 1)
    row_step = font.height + 1
    rows = max(1, (HEIGHT + 1) // row_step)
    per_page = per_row * rows
    for page in range(0, len(charset), per_page):
        chunk = charset[page : page + per_page]
        yield [
            (0, row * row_step, chunk[row * per_row : (row + 1) * per_row])
            for row in range(rows)
        ]


SHEETS = [
    (f"font_{name}_{number:02}", font, lines)
    for name, (font, _, _, charset) in FONTS.items()
    for number, lines in enumerate(sheets(font, charset), start=1)
]


@pytest.mark.parametrize(
    ("name", "font", "lines"), SHEETS, ids=[sheet[0] for sheet in SHEETS]
)
def test_golden_glyphs(golden, name, font, lines):
    image = new_canvas(WIDTH, HEIGHT)
    for x, y, line in lines:
        text(image, x, y, line, font, WHITE)
    golden(image, name)


def test_golden_sheets_hold_every_glyph():
    for name, (_, _, _, charset) in FONTS.items():
        shown = "".join(
            line
            for sheet, _, lines in SHEETS
            if sheet.startswith(f"font_{name}_")
            for _, _, line in lines
        )
        assert shown == charset


def test_golden_placeholders(golden):
    image = new_canvas(WIDTH, HEIGHT)
    text(image, 0, 0, "é", BIG, WHITE)
    text(image, 9, 0, "é", NORMAL, WHITE)
    text(image, 16, 0, "é", SMALL, WHITE)
    text(image, 22, 0, "é", TINY, WHITE)
    golden(image, "placeholders")


# One image per alignment: a line that fits, then lines clipped at the edges.
# Each line is (x, y, string, color).
ALIGNED = {
    # Clipped at the top, the right and the bottom.
    "left": [(2, -2, "Top", WHITE), (2, 6, "Right edge", AMBER), (2, 13, "Low", WHITE)],
    # Centred on x=16: the middle line is clipped at both sides.
    "center": [
        (16, -2, "Top", WHITE),
        (16, 6, "Both edges", AMBER),
        (16, 13, "Low", WHITE),
    ],
    # Ending at x=29: the middle line is clipped at the left.
    "right": [
        (29, -2, "Top", WHITE),
        (29, 6, "Left edge", AMBER),
        (29, 13, "Low", WHITE),
    ],
}


@pytest.mark.parametrize("align", ALIGNED)
def test_golden_alignment(golden, align):
    image = new_canvas(WIDTH, HEIGHT)
    for x, y, line, color in ALIGNED[align]:
        text(image, x, y, line, SMALL, color, align)
    golden(image, f"align_{align}")
