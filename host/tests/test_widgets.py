"""hbar, sparkline, scroll_text, icons and ensure_visible (SPEC §5.3)."""

import colorsys
import math

import pytest
from matrixd.render.canvas import new_canvas, pixels
from matrixd.render.color import MIN_LUMA, ensure_visible
from matrixd.render.fonts import NORMAL, TINY
from matrixd.render.icons import ICONS, PLACEHOLDER, icon
from matrixd.render.scroll import GAP, SPEED, ScrollText
from matrixd.render.text import text, text_width
from matrixd.render.widgets import hbar, sparkline

BLACK = (0, 0, 0)
WHITE = (255, 255, 255)
GREEN = (0, 255, 0)
YELLOW = (255, 255, 0)
RED = (255, 0, 0)
BLUE = (0, 0, 255)
RAMP = (GREEN, YELLOW, RED)
NAN = float("nan")
INF = float("inf")
NAMES = [
    "sun",
    "cloud",
    "rain",
    "snow",
    "football",
    "gpu",
    "cpu",
    "brain",
    "clock",
    "bell",
]


def lit(image):
    """{(x, y): color} of every pixel that is not black."""
    return {
        (i % image.width, i // image.width): px
        for i, px in enumerate(pixels(image))
        if px != BLACK
    }


# hbar


def bar(frac, w=10, h=2, ramp=RAMP):
    image = new_canvas(w + 2, h + 2)
    hbar(image, 1, 1, w, h, frac, ramp)
    return image


@pytest.mark.parametrize(
    ("frac", "columns"),
    [
        (0, 0),
        (0.04, 0),
        (0.05, 1),  # half a column rounds up
        (0.5, 5),
        (1, 10),
        (-0.5, 0),
        (7, 10),
        (INF, 10),
        (-INF, 0),
        (NAN, 0),
        (None, 0),
    ],
)
def test_hbar_fills_the_clamped_fraction_from_the_left(frac, columns):
    expected = {(x, y) for x in range(1, 1 + columns) for y in (1, 2)}
    assert set(lit(bar(frac))) == expected


def test_hbar_ramp_colors_are_equal_zones_along_the_whole_width():
    row = [bar(1, w=9, h=1).getpixel((x, 1)) for x in range(1, 10)]
    assert row == [GREEN] * 3 + [YELLOW] * 3 + [RED] * 3
    # A shorter bar keeps the colour of each column.
    assert set(lit(bar(0.3, w=9, h=1)).values()) == {GREEN}


def test_hbar_empty_leaves_the_canvas_alone():
    image = new_canvas(4, 1)
    image.putpixel((2, 0), WHITE)
    hbar(image, 0, 0, 4, 1, None, RAMP)
    assert lit(image) == {(2, 0): WHITE}


@pytest.mark.parametrize(("w", "h"), [(0, 2), (4, 0), (-3, 2), (4, -1)])
def test_hbar_with_no_area_draws_nothing(w, h):
    image = new_canvas(8, 8)
    hbar(image, 2, 2, w, h, 1, RAMP)
    assert not lit(image)


def test_golden_hbar(golden):
    image = new_canvas(32, 16)
    for row, frac in enumerate([None, NAN, -1, 0, 0.25, 0.5, 1, 2]):
        hbar(image, 1, row * 2, 30, 1, frac, RAMP)
    golden(image, "hbar")


def test_golden_hbar_clipped(golden):
    image = new_canvas(32, 16)
    hbar(image, -8, 1, 24, 3, 1, RAMP)
    hbar(image, 20, 6, 24, 3, 1, RAMP)
    hbar(image, 4, 14, 24, 5, 0.75, RAMP)
    golden(image, "hbar_clipped")


# sparkline


def spark(series, w=6, h=4):
    image = new_canvas(w, h)
    sparkline(image, 0, 0, w, h, series, WHITE)
    return image


def test_sparkline_scales_the_series_to_the_box_with_the_newest_at_the_right():
    # Short: one column per sample, against the right edge.
    assert set(lit(spark([0, 3]))) == {(4, 3), (5, 0), (5, 1), (5, 2)}


def test_sparkline_joins_steps_without_gaps():
    # Each column reaches from beside the previous value to its own.
    assert set(lit(spark([3, 0, 0, 1], w=4))) == {
        (0, 0),
        (1, 1),
        (1, 2),
        (1, 3),
        (2, 3),
        (3, 2),
    }


def test_sparkline_long_series_shows_and_scales_only_the_newest_samples():
    assert spark([1000, -1000, 0, 1, 2, 3], w=4) == spark([0, 1, 2, 3], w=4)


@pytest.mark.parametrize(
    "series",
    [[], [None], [NAN, INF, -INF, None]],
    ids=["empty", "none", "non-finite"],
)
def test_sparkline_without_values_draws_nothing(series):
    assert not lit(spark(series))


@pytest.mark.parametrize("value", [0, 42, -7.5])
def test_sparkline_flat_series_is_a_middle_line(value):
    assert set(lit(spark([value] * 6))) == {(x, 2) for x in range(6)}
    assert set(lit(spark([value]))) == {(5, 2)}


def test_sparkline_leaves_a_gap_for_a_missing_sample():
    image = spark([0, None, 3, NAN, 0, 3], w=6)
    assert {x for x, _ in lit(image)} == {0, 2, 4, 5}


@pytest.mark.parametrize("series", [[-1e308, 1e308], [0.0, 5e-324]])
def test_sparkline_extreme_values_do_not_raise(series):
    assert lit(spark(series))


def test_sparkline_takes_any_iterable():
    assert spark(iter([0, 1, 2])) == spark([0, 1, 2])


@pytest.mark.parametrize(("w", "h"), [(0, 4), (6, 0), (-1, 4), (6, -1)])
def test_sparkline_with_no_area_draws_nothing(w, h):
    image = new_canvas(8, 8)
    sparkline(image, 1, 1, w, h, [1, 2, 3], WHITE)
    assert not lit(image)


def test_golden_sparkline(golden):
    image = new_canvas(32, 16)
    wave = [math.sin(i / 3) for i in range(100)]
    sparkline(image, 0, 0, 32, 7, wave, GREEN)  # long
    sparkline(image, 0, 8, 10, 8, [1, 5, 2, 8], YELLOW)  # short
    sparkline(image, 11, 8, 10, 8, [4] * 20, RED)  # flat
    sparkline(image, 22, 8, 10, 8, [], WHITE)  # empty
    golden(image, "sparkline")


# scroll_text

LONG = "Hello, world"


def scrolled(marquee, elapsed, size=(32, 16)):
    image = new_canvas(*size)
    marquee.draw(image, elapsed)
    return image


def plain(x, y, s, size=(32, 16), font=NORMAL, color=WHITE):
    image = new_canvas(*size)
    text(image, x, y, s, font, color)
    return image


@pytest.mark.parametrize("elapsed", [0, 0.4, 3, 1000])
def test_scroll_text_that_fits_is_centred_and_still(elapsed):
    marquee = ScrollText("Hi", NORMAL, WHITE, x=0, y=4, width=32)
    assert text_width("Hi", NORMAL) == 11
    assert scrolled(marquee, elapsed) == plain(10, 4, "Hi")


def test_scroll_text_exactly_as_wide_as_the_box_is_still():
    width = text_width("Hi", NORMAL)
    marquee = ScrollText("Hi", NORMAL, WHITE, x=3, y=0, width=width)
    assert scrolled(marquee, 5) == plain(3, 0, "Hi")


@pytest.mark.parametrize("pixels_moved", [0, 1, 7, 40])
def test_long_text_scrolls_left_with_elapsed_time(pixels_moved):
    marquee = ScrollText(LONG, NORMAL, WHITE, x=0, y=4, width=32)
    period = text_width(LONG, NORMAL) + GAP
    expected = plain(-pixels_moved, 4, LONG)
    text(expected, period - pixels_moved, 4, LONG, NORMAL, WHITE)
    assert scrolled(marquee, pixels_moved / SPEED) == expected


def test_long_text_moves_whole_pixels_only():
    marquee = ScrollText(LONG, NORMAL, WHITE, x=0, y=0, width=32, speed=4)
    assert scrolled(marquee, 0.24) == scrolled(marquee, 0)
    assert scrolled(marquee, 0.25) == plain(-1, 0, LONG)


def test_long_text_repeats_with_a_gap():
    marquee = ScrollText(LONG, NORMAL, WHITE, x=0, y=0, width=32)
    period = text_width(LONG, NORMAL) + GAP
    for moved in (0, 5, period - 1):
        again = scrolled(marquee, (moved + 3 * period) / SPEED)
        assert again == scrolled(marquee, moved / SPEED)
    # The second copy enters from the right before the first has gone.
    expected = plain(10, 0, LONG)
    text(expected, -(text_width(LONG, NORMAL) - 10 + GAP), 0, LONG, NORMAL, WHITE)
    assert scrolled(marquee, (period - 10) / SPEED) == expected


def test_scroll_text_stays_in_its_box_and_keeps_the_background():
    marquee = ScrollText(LONG, TINY, WHITE, x=8, y=2, width=12)
    for elapsed in (0, 0.3, 2.5):
        image = new_canvas(32, 16)
        image.paste(BLUE, (0, 0, 32, 16))
        marquee.draw(image, elapsed)
        changed = {
            (i % 32, i // 32) for i, px in enumerate(pixels(image)) if px != BLUE
        }
        assert changed
        assert all(8 <= x < 20 and 2 <= y < 7 for x, y in changed)


@pytest.mark.parametrize("s", ["", "Hi", LONG])
@pytest.mark.parametrize("width", [0, -4])
def test_scroll_text_with_no_width_draws_nothing(s, width):
    marquee = ScrollText(s, NORMAL, WHITE, x=4, y=0, width=width)
    assert not lit(scrolled(marquee, 1))


@pytest.mark.parametrize("elapsed", [0, 1, 4])
def test_golden_scroll_text(golden, elapsed):
    image = new_canvas(32, 16)
    ScrollText("Hi!", NORMAL, GREEN, x=0, y=0, width=32).draw(image, elapsed)
    ScrollText(LONG, NORMAL, WHITE, x=0, y=9, width=32).draw(image, elapsed)
    golden(image, f"scroll_text_{elapsed}s")


# icons


def drawn_icon(name, color=WHITE):
    image = new_canvas(8, 8)
    icon(image, 0, 0, name, color)
    return image


def test_the_icons_are_the_ten_of_the_spec():
    assert sorted(ICONS) == sorted(NAMES)


def test_icons_are_8x8_and_distinct():
    shapes = [*ICONS.values(), PLACEHOLDER]
    for rows in shapes:
        assert len(rows) == 8
        assert all(len(row) == 8 and set(row) <= {"#", "."} for row in rows)
        assert "#" in "".join(rows)
    assert len(set(shapes)) == len(shapes)


def test_icon_draws_only_its_dots_in_the_colour():
    image = new_canvas(12, 12)
    icon(image, 2, 3, "bell", RED)
    assert lit(image) == {
        (2 + x, 3 + y): RED
        for y, row in enumerate(ICONS["bell"])
        for x, dot in enumerate(row)
        if dot == "#"
    }


@pytest.mark.parametrize("name", ["moon", "", "SUN"])
def test_unknown_icon_draws_the_placeholder(name):
    assert set(lit(drawn_icon(name))) == {
        (x, y)
        for y, row in enumerate(PLACEHOLDER)
        for x, dot in enumerate(row)
        if dot == "#"
    }


def test_icon_clips_at_the_canvas_edges():
    image = new_canvas(8, 8)
    icon(image, -4, 5, "cpu", WHITE)
    whole = new_canvas(16, 16)
    icon(whole, 4, 5, "cpu", WHITE)
    assert image == whole.crop((8, 0, 16, 8))


@pytest.mark.parametrize("name", [*NAMES, "unknown"])
def test_golden_icon(golden, name):
    golden(drawn_icon(name), f"icon_{name}")


# ensure_visible


def luma(rgb):
    return sum(w * c for w, c in zip((0.2126, 0.7152, 0.0722), rgb, strict=True))


def hue(rgb):
    return colorsys.rgb_to_hsv(*(c / 255 for c in rgb))[0]


def test_ensure_visible_brightens_navy_and_keeps_its_hue():
    navy = (0x0B, 0x16, 0x2A)
    result = ensure_visible("#0B162A")
    assert luma(navy) < MIN_LUMA <= luma(result) < MIN_LUMA + 2
    assert hue(result) == pytest.approx(hue(navy), abs=0.01)


def test_ensure_visible_leaves_a_bright_colour_unchanged():
    assert ensure_visible("#FFB000") == (255, 176, 0)
    assert ensure_visible("#FFFFFF") == WHITE


def test_ensure_visible_turns_black_into_a_dim_grey():
    assert ensure_visible("#000000") == (MIN_LUMA,) * 3


@pytest.mark.parametrize("value", ["#0000FF", "#000001", "#200000"])
def test_ensure_visible_whitens_when_scaling_alone_cannot_reach_the_minimum(value):
    original = tuple(bytes.fromhex(value[1:]))
    result = ensure_visible(value)
    assert MIN_LUMA <= luma(result) < MIN_LUMA + 2
    assert hue(result) == pytest.approx(hue(original), abs=0.01)


def test_ensure_visible_takes_hex_without_a_hash_and_in_any_case():
    assert ensure_visible("0b162a") == ensure_visible("#0B162A")


@pytest.mark.parametrize("value", ["", "#FFF", "#GGGGGG", "#0B162A00", "##0B162A"])
def test_ensure_visible_rejects_what_is_not_rrggbb(value):
    with pytest.raises(ValueError):
        ensure_visible(value)
