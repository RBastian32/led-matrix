import itertools
import time

import pytest
from matrixd import protocol
from matrixd.__main__ import main
from matrixd.animations import ANIMATIONS, Fire, Life, Plasma, Rain, life_next

NAMES = ["plasma", "fire", "rain", "life"]
SIZES = [(32, 16), (8, 4)]
# The CLI tests' config: the simulated board and the expected frames both use it.
PANEL = {"width": 12, "height": 8}

BLINKER = {(3, 2), (3, 3), (3, 4)}
GLIDER = {(1, 0), (2, 1), (0, 2), (1, 2), (2, 2)}


def frames_of(name, count, width=32, height=16, seed=7):
    animation = ANIMATIONS[name](width, height, seed)
    return [animation.step() for _ in range(count)]


def mean_level(pixels):
    return sum(sum(pixel) for pixel in pixels) / len(pixels)


def test_the_four_animations_are_registered():
    assert list(ANIMATIONS) == NAMES


@pytest.mark.parametrize("name", NAMES)
@pytest.mark.parametrize(("width", "height"), SIZES)
def test_frames_have_the_panel_size_and_valid_channels(name, width, height):
    for frame in frames_of(name, 60, width, height):
        assert len(frame) == width * height
        for pixel in frame:
            assert len(pixel) == 3
            assert all(type(c) is int and 0 <= c <= 255 for c in pixel)


@pytest.mark.parametrize("name", NAMES)
def test_the_same_seed_gives_the_same_frames(name):
    assert frames_of(name, 10, seed=3) == frames_of(name, 10, seed=3)


@pytest.mark.parametrize("name", NAMES)
def test_another_seed_gives_other_frames(name):
    assert frames_of(name, 30, seed=3) != frames_of(name, 30, seed=4)


@pytest.mark.parametrize("name", NAMES)
def test_a_frame_takes_well_under_a_30_fps_period(name):
    animation = ANIMATIONS[name](32, 16, 1)
    start = time.perf_counter()
    for _ in range(100):
        animation.step()
    assert (time.perf_counter() - start) / 100 < 0.020


def test_plasma_moves_and_covers_the_colour_range():
    plasma = Plasma(32, 16, 1)
    first, second = plasma.step(), plasma.step()
    assert first != second
    pixels = [p for _ in range(100) for p in plasma.step()]
    for channel in range(3):
        values = [p[channel] for p in pixels]
        assert min(values) == 0 and max(values) == 255


def test_fire_is_hotter_at_the_bottom():
    fire = Fire(32, 16, 1)
    for _ in range(30):
        frame = fire.step()
    quarter = len(frame) // 4
    assert mean_level(frame[-quarter:]) > mean_level(frame[:quarter])


def test_fire_goes_from_black_through_red_to_near_white():
    fire = Fire(32, 16, 1)
    pixels = [p for _ in range(60) for p in fire.step()]
    assert (0, 0, 0) in pixels
    assert all(r >= g >= b for r, g, b in pixels)
    assert any(r > 150 and g < 60 for r, g, _ in pixels)  # red
    assert any(r == 255 and g >= 240 and b >= 120 for r, g, b in pixels)


def test_rain_heads_are_the_brightest_green_pixel_of_their_column():
    rain = Rain(32, 16, 1)
    seen = 0
    for _ in range(100):
        frame = rain.step()
        for x, y in rain.heads().items():
            column = frame[x::32]
            r, g, b = column[y]
            assert g > r and g > b
            assert all(sum(p) < r + g + b for i, p in enumerate(column) if i != y)
            seen += 1
    assert seen > 100


def test_rain_tails_are_green_and_fade_away_from_the_head():
    rain = Rain(32, 16, 1)
    full_tails = 0
    for _ in range(100):
        frame = rain.step()
        for x, y in rain.heads().items():
            tail = frame[x::32][max(0, y - 6) : y][::-1]  # nearest first
            assert all(r == 0 and b == 0 and g > 0 for r, g, b in tail)
            assert all(a[1] > b[1] for a, b in itertools.pairwise(tail))
            if y >= 7:
                assert frame[x::32][y - 7] == (0, 0, 0)
                full_tails += 1
    assert full_tails > 0


def test_rain_streaks_start_at_different_times_and_fall_at_different_speeds():
    rain = Rain(32, 16, 1)
    starts, falls = {}, {}
    previous = {}
    for n in range(200):
        rain.step()
        heads = rain.heads()
        for x, y in heads.items():
            if x not in previous:
                starts.setdefault(x, n)
            else:
                falls.setdefault(x, []).append(y - previous[x])
        previous = heads
    assert len(set(starts.values())) > 5
    assert all(step >= 0 for steps in falls.values() for step in steps)
    assert len({sum(s) / len(s) for s in falls.values()}) > 5


def test_a_blinker_oscillates_with_period_2():
    turned = life_next(BLINKER, 8, 8)
    assert turned == {(2, 3), (3, 3), (4, 3)}
    assert life_next(turned, 8, 8) == BLINKER


def test_a_glider_moves_and_wraps_around_the_edges():
    cells = GLIDER
    for generation in range(1, 33):
        cells = life_next(cells, 8, 8)
        if generation % 4 == 0:
            shift = generation // 4
            assert cells == {((x + shift) % 8, (y + shift) % 8) for x, y in GLIDER}
    assert cells == GLIDER


def generation(life):
    """Steps through one generation's worth of frames."""
    for _ in range(3):
        frame = life.step()
    return frame


def test_life_advances_once_every_3_frames():
    life = Life(32, 16, 1)
    life.seed_cells(GLIDER)
    frames = [life.step() for _ in range(7)]
    assert frames[0] == frames[1] == frames[2] != frames[3]
    assert frames[3] == frames[4] == frames[5] != frames[6]


def test_life_colours_new_cells_cyan_and_ages_them_toward_blue():
    life = Life(8, 8, 1)
    life.seed_cells(BLINKER)
    first = life.step()
    r, g, b = first[3 * 8 + 3]
    assert g > 200 and b > 200 and r < 60
    second = generation(life)
    survivor, newborn = second[3 * 8 + 3], second[3 * 8 + 2]
    assert newborn == (r, g, b)
    assert survivor[1] < newborn[1] and survivor[2] >= survivor[1]
    assert second[0] == (0, 0, 0)


def test_life_reseeds_after_extinction():
    life = Life(32, 16, 1)
    life.seed_cells({(5, 5)})
    life.step()
    generation(life)
    assert 0.2 < len(life.cells) / (32 * 16) < 0.4


@pytest.mark.parametrize("still", [BLINKER, {(1, 1), (1, 2), (2, 1), (2, 2)}])
def test_life_reseeds_after_a_repeated_state(still):
    life = Life(32, 16, 1)
    life.seed_cells(still)
    life.step()
    for _ in range(2):
        generation(life)
    assert len(life.cells) > 50


@pytest.fixture
def sent(board, run, tmp_path):
    config = tmp_path / "config.toml"
    config.write_text("[panel]\n" + "".join(f"{k} = {v}\n" for k, v in PANEL.items()))
    board.width, board.height = PANEL["width"], PANEL["height"]

    def sent(*argv):
        assert run("send-test", *argv, "--config", str(config)) == 0
        payloads = board.payloads(protocol.TYPE_FRAME)
        board.packets.clear()
        return payloads

    return sent


def packed(frames):
    return [protocol.pack_frame(frame) for frame in frames]


def cli_frames(name, count):
    return frames_of(name, count, seed=5, **PANEL)


def demo_cycle():
    """The first 40 s of demo at 10 FPS: 100 frames of each animation."""
    return [frame for name in NAMES for frame in cli_frames(name, 100)]


def changes(payloads):
    """What the link sends of them: it skips a repeat of the last frame."""
    return [payload for payload, _ in itertools.groupby(payloads)]


@pytest.mark.parametrize("name", NAMES)
def test_send_test_streams_an_animation_with_a_seed(sent, capsys, name):
    payloads = sent(name, "--seed", "5", "--seconds", "1")
    assert payloads == changes(packed(cli_frames(name, 10)))
    summary = f"sent {len(payloads)} frames, 0 NAKs, 0 reconnects\n"
    assert capsys.readouterr().out == summary


def test_send_test_picks_a_random_seed_by_default(sent):
    assert sent("plasma", "--seconds", "1") != sent("plasma", "--seconds", "1")


def test_demo_shows_a_full_cycle_by_default(sent):
    assert sent("demo", "--seed", "5") == changes(packed(demo_cycle()))


def test_demo_cycles_the_four_animations_every_10_seconds(sent):
    payloads = sent("demo", "--seed", "5", "--seconds", "50")
    # After the cycle, back to the first one, which carries on.
    expected = demo_cycle() + cli_frames("plasma", 200)[100:]
    assert payloads == changes(packed(expected))


def test_demo_switches_on_time_at_another_frame_rate(sent):
    payloads = sent("demo", "--seed", "5", "--fps", "30", "--seconds", "11")
    expected = cli_frames("plasma", 300) + cli_frames("fire", 30)
    assert payloads == changes(packed(expected))


def test_help_lists_the_animations(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["send-test", "--help"])
    assert exc.value.code == 0
    out = capsys.readouterr().out
    for name in [*NAMES, "demo", "--seed"]:
        assert name in out
