"""Frames of the field goal, safety and opponent-score celebrations."""

import pytest
from matrixd import protocol
from matrixd.celebrations import PREVIEW_OPPONENT, Celebration
from matrixd.render.canvas import new_canvas, pixels
from matrixd.render.color import ensure_visible
from matrixd.render.fonts import NORMAL, SMALL, TINY
from matrixd.render.text import text, text_width
from matrixd.screens.base import WHITE
from matrixd.screens.nfl_next import SILVER

GREEN = (0, 200, 40)
BLUE = (10, 90, 200)


def frame(kind, at, color=GREEN, steady=False, **options):
    return Celebration(kind, 32, 16, color, **options).draw(at, steady)


def lines(*rows, canvas=None):
    """`rows` of (y, label, font, colour), each centred."""
    canvas = canvas or new_canvas(32, 16)
    for y, label, font, color in rows:
        assert text_width(label, font) <= 30  # nothing touches an edge
        text(canvas, 16, y, label, font, color, "center")
    return canvas


def red_screen():
    """The opponent's pulse at its brightest."""
    canvas = new_canvas(32, 16)
    canvas.paste((128, 0, 0), (0, 0, 32, 16))
    return canvas


def colors(image):
    return set(pixels(image))


def where(image, color):
    return [
        (x, y)
        for y in range(image.height)
        for x in range(image.width)
        if image.getpixel((x, y)) == color
    ]


@pytest.mark.parametrize("color", [GREEN, BLUE])
def test_field_goal_ends_with_good_in_the_teams_colour(color):
    expected = lines((4, "GOOD!", NORMAL, color))
    for at in (1.5, 2.9):
        assert frame("fg", at, color).tobytes() == expected.tobytes()


@pytest.mark.parametrize("color", [GREEN, BLUE])
def test_safety_ends_with_safety_and_2_points(color):
    expected = lines((1, "SAFETY", SMALL, color), (9, "+2", SMALL, WHITE))
    for at in (1.5, 2.9):
        assert frame("safety", at, color).tobytes() == expected.tobytes()


def test_the_generic_touchdown_lasts_3_seconds():
    assert Celebration("td", 32, 16, GREEN).seconds == 3


def test_the_other_flashes_keep_their_length():
    assert Celebration("td", 32, 16, GREEN, short=True).seconds == 1.5
    assert Celebration("td", 32, 16, GREEN, eagle=True).seconds != 3


@pytest.mark.parametrize("color", [(0, 0, 0), (0, 0, 60)])
def test_the_result_words_stay_legible_in_a_dark_colour(color):
    visible = ensure_visible(bytes(color).hex())
    expected = lines((4, "GOOD!", NORMAL, visible))
    assert frame("fg", 2, color).tobytes() == expected.tobytes()
    expected = lines((1, "SAFETY", SMALL, visible), (9, "+2", SMALL, WHITE))
    assert frame("safety", 2, color).tobytes() == expected.tobytes()


@pytest.mark.parametrize("kind", ["fg", "safety"])
def test_the_scenes_move_in_the_teams_colour_and_do_not_flash(kind):
    celebration = Celebration(kind, 32, 16, GREEN)
    assert celebration.seconds == 3
    times = [0, 0.5, 1.0]
    frames = [celebration.draw(at).tobytes() for at in times]
    assert len(set(frames)) == len(times)
    assert frames == [celebration.draw(at, steady=True).tobytes() for at in times]
    for at in times:
        assert GREEN in colors(celebration.draw(at))
        assert BLUE in colors(frame(kind, at, BLUE))
        assert GREEN not in colors(frame(kind, at, BLUE))


def test_the_football_arcs_between_the_uprights():
    ball = (200, 100, 30)
    spots = [where(frame("fg", n / 30), ball) for n in range(45)]
    assert all(spots)
    tops = [min(y for _, y in spot) for spot in spots]
    lefts = [min(x for x, _ in spot) for spot in spots]
    assert lefts == sorted(lefts)
    assert min(tops) < tops[-1] < tops[0]  # up, then coming down
    # It ends above the crossbar (row 9), between the uprights (24 and 30).
    assert all(24 < x < 30 and y < 9 for x, y in spots[-1])


def test_the_field_goal_fits_a_narrower_canvas():
    ball, posts = (200, 100, 30), (255, 200, 0)
    scene = Celebration("fg", 24, 16, GREEN)
    spots = [where(scene.draw(n / 30), ball) for n in range(45)]
    assert all(spots)
    # Both uprights are on the canvas, and the ball ends between them.
    assert {x for x, y in where(scene.draw(0), posts) if y == 0} == {16, 22}
    assert all(16 < x < 22 and y < 9 for x, y in spots[-1])


def test_the_tackler_reaches_the_carrier_in_the_end_zone():
    start = where(frame("safety", 0), GREEN)
    down = where(frame("safety", 1.4), GREEN)
    assert min(x for x, _ in start) > 20
    assert max(x for x, _ in down) < 11  # left of the goal line (column 11)
    assert min(y for _, y in down) > min(y for _, y in start)  # on the ground


BALL = (200, 100, 30)
FIELD = (0, 60, 0)
SMALL_CANVASES = [(24, 16), (24, 12), (21, 16), (32, 12)]


@pytest.mark.parametrize("color", [(0, 0, 0), (0, 0, 60)])
@pytest.mark.parametrize(("kind", "at"), [("fg", 0), ("safety", 0), ("safety", 1.4)])
def test_the_kicker_and_tackler_stay_visible_in_a_dark_colour(kind, at, color):
    visible = ensure_visible(bytes(color).hex())
    assert where(frame(kind, at, color), visible) == where(frame(kind, at), GREEN)


@pytest.mark.parametrize(("width", "height"), SMALL_CANVASES)
@pytest.mark.parametrize(("kind", "at"), [("fg", 0), ("safety", 0), ("safety", 1.4)])
def test_the_opening_figures_and_ball_fit_a_small_canvas(kind, at, width, height):
    small = Celebration(kind, width, height, GREEN).draw(at)
    full = frame(kind, at)
    # Nothing of the players or the ball is off the canvas.
    for color in (GREEN, SILVER, BALL):
        assert len(where(small, color)) == len(where(full, color))
    # The ground is the bottom row, and the figures stand above it.
    assert small.getpixel((width - 1, height - 1)) == FIELD
    assert all(y < height - 1 for _, y in where(small, GREEN) + where(small, BALL))


@pytest.mark.parametrize(("width", "height"), SMALL_CANVASES)
def test_the_whole_kick_fits_a_small_canvas(width, height):
    scene = Celebration("fg", width, height, GREEN)
    spots = [where(scene.draw(n / 30), BALL) for n in range(45)]
    assert all(len(spot) == 6 for spot in spots)
    posts = where(scene.draw(0), (255, 200, 0))
    left, right = min(x for x, _ in posts), max(x for x, _ in posts)
    crossbar = max(y for x, y in posts if x == left)
    assert all(left < x < right and y < crossbar for x, y in spots[-1])


@pytest.mark.parametrize(
    ("width", "height", "y", "font"),
    [
        (24, 16, 5, SMALL),
        (24, 12, 3, SMALL),
        (21, 16, 5, TINY),
        (32, 12, 2, NORMAL),
    ],
)
def test_good_fits_a_small_canvas(width, height, y, font):
    expected = new_canvas(width, height)
    text(expected, width // 2, y, "GOOD!", font, GREEN, "center")
    assert text_width("GOOD!", font) <= width
    drawn = Celebration("fg", width, height, GREEN).draw(2)
    assert drawn.tobytes() == expected.tobytes()


@pytest.mark.parametrize(
    ("width", "height", "rows"),
    [
        (24, 16, [(1, "SAFETY", TINY, GREEN), (8, "+2", SMALL, WHITE)]),
        (24, 12, [(0, "SAFETY", TINY, GREEN), (6, "+2", SMALL, WHITE)]),
        # Too narrow for SAFETY in any font: fall back to SFTY.
        (21, 16, [(1, "SFTY", SMALL, GREEN), (9, "+2", SMALL, WHITE)]),
        # Too short for two rows of SMALL with a gap.
        (32, 12, [(0, "SAFETY", TINY, GREEN), (7, "+2", TINY, WHITE)]),
    ],
)
def test_safety_and_2_points_fit_a_small_canvas(width, height, rows):
    expected = new_canvas(width, height)
    for y, label, font, color in rows:
        assert text_width(label, font) <= width
        assert y + font.height <= height
        text(expected, width // 2, y, label, font, color, "center")
    drawn = Celebration("safety", width, height, GREEN).draw(2)
    assert drawn.tobytes() == expected.tobytes()


@pytest.mark.parametrize(
    ("width", "height", "label", "font"),
    [
        (32, 16, "SAFETY", SMALL),
        (32, 12, "SAFETY", SMALL),
        (24, 16, "SFTY", SMALL),
        (24, 12, "SFTY", SMALL),
        (21, 16, "SFTY", SMALL),
    ],
)
def test_short_safety_flash_fits_inside_the_border(width, height, label, font):
    assert text_width(label, font) <= width - 2
    assert font.height <= height - 2
    celebration = Celebration("safety", width, height, GREEN, short=True)
    text_only = new_canvas(width, height)
    text(
        text_only,
        width // 2,
        (height - font.height) // 2,
        label,
        font,
        SILVER,
        "center",
    )
    assert celebration.draw(0.25).tobytes() == text_only.tobytes()
    with_border = celebration.draw(0)
    assert where(with_border, SILVER) == where(text_only, SILVER)
    assert with_border.getpixel((0, 0)) == GREEN
    assert with_border.getpixel((width - 1, height - 1)) == GREEN


@pytest.mark.parametrize("eagle", [False, True])
@pytest.mark.parametrize("width", [24, 32])
def test_the_opponent_and_score_fit_a_short_canvas(width, eagle):
    celebration = Celebration("opponent", width, 12, eagle=eagle, opponent=("DAL", 21))
    expected = new_canvas(width, 12)
    if not eagle:
        expected.paste((128, 0, 0), (0, 0, width, 12))
    for y, label in ((0, "DAL"), (6, "21")):
        text(expected, width // 2, y, label, TINY, WHITE, "center")
    drawn = celebration.draw(2 if eagle else 0)
    assert drawn.tobytes() == expected.tobytes()


@pytest.mark.parametrize(
    "opponent", [("DAL", 7), ("WSH", 100), ("NYG", 59), ("OPP", 0)]
)
def test_opponent_pulse_shows_who_scored_and_the_new_score(opponent):
    abbr, score = opponent
    expected = lines(
        (0, abbr, NORMAL, WHITE), (8, str(score), NORMAL, WHITE), canvas=red_screen()
    )
    assert frame("opponent", 0, opponent=opponent).tobytes() == expected.tobytes()
    later = frame("opponent", 0.5, opponent=opponent)
    assert later.getpixel((0, 0)) == (32, 0, 0)
    assert where(later, WHITE) == where(expected, WHITE)
    steady = frame("opponent", 0.5, steady=True, opponent=opponent)
    assert steady.tobytes() == expected.tobytes()
    assert Celebration("opponent", 32, 16, opponent=opponent).seconds == 1.5


@pytest.mark.parametrize(
    ("opponent", "label"), [((None, 7), "7"), (("DAL", None), "DAL")]
)
def test_what_is_missing_of_the_opponent_is_left_out(opponent, label):
    expected = lines((4, label, NORMAL, WHITE), canvas=red_screen())
    assert frame("opponent", 0, opponent=opponent).tobytes() == expected.tobytes()


@pytest.mark.parametrize("eagle", [False, True])
def test_a_label_too_wide_for_the_canvas_is_left_out(eagle):
    options = {"eagle": eagle, "opponent": ("Washington", 21)}
    canvas = new_canvas(32, 16) if eagle else red_screen()
    expected = lines((4, "21", NORMAL, WHITE), canvas=canvas)
    at = 2 if eagle else 0
    assert frame("opponent", at, **options).tobytes() == expected.tobytes()


def test_an_unknown_opponent_still_pulses():
    assert colors(frame("opponent", 0)) == {(128, 0, 0)}


def test_the_eagle_droops_in_dim_colours_instead_of_the_red_screen():
    options = {"eagle": True, "opponent": ("DAL", 7)}
    first, last = frame("opponent", 0, **options), frame("opponent", 1.4, **options)
    for image in (first, last):
        assert not any(r and not g and not b for r, g, b in colors(image))
        assert all(max(pixel) <= 127 for pixel in colors(image))
        assert (0, 100, 20) in colors(image)  # the team's colour, dimmed
        assert image.getpixel((0, 0)) == (0, 0, 0)
    # It sinks.
    assert min(y for _, y in where(last, (0, 100, 20))) > min(
        y for _, y in where(first, (0, 100, 20))
    )


def test_then_the_sad_eagle_shows_the_new_score():
    celebration = Celebration(
        "opponent", 32, 16, GREEN, eagle=True, opponent=("DAL", 21)
    )
    assert celebration.seconds == 3
    expected = lines((0, "DAL", NORMAL, WHITE), (8, "21", NORMAL, WHITE))
    for at in (1.5, 2.9):
        assert celebration.draw(at).tobytes() == expected.tobytes()


@pytest.mark.parametrize(
    ("kind", "eagle"),
    [("fg", False), ("safety", False), ("opponent", False), ("opponent", True)],
)
def test_send_test_plays_the_scene(kind, eagle, board, run, tmp_path):
    config = tmp_path / "config.toml"
    celebration = 'celebration = "eagle"' if eagle else ""
    panel = "[panel]\nwidth = 32\nheight = 16\n"
    config.write_text(
        f'{panel}[favorites]\nnfl_team = "DAL"\ncolor = "00C828"\n{celebration}\n'
    )
    assert run("send-test", kind, "--config", str(config)) == 0
    played = Celebration(kind, 32, 16, GREEN, eagle=eagle, opponent=PREVIEW_OPPONENT)
    sent = board.payloads(protocol.TYPE_FRAME)
    for at, payload in ((0, sent[0]), (played.seconds - 1 / 30, sent[-1])):
        assert payload == protocol.pack_frame(pixels(played.draw(at)))
