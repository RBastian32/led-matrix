"""The showcase pages and the send-test text and showcase frames."""

import pytest
from matrixd import protocol, showcase
from matrixd.render.canvas import new_canvas, pixels
from matrixd.render.fonts import BIG, NORMAL, SMALL, TINY
from matrixd.render.icons import ICONS, icon
from matrixd.render.scroll import ScrollText
from matrixd.showcase import PAGE_SECONDS, Showcase


def expected_text(message, elapsed=0.0, width=32, height=16):
    canvas = new_canvas(width, height)
    y = (height - NORMAL.height) // 2
    ScrollText(message, NORMAL, (255, 255, 255), 0, y, width).draw(canvas, elapsed)
    return protocol.pack_frame(pixels(canvas))


def every_page(show):
    return [show.draw(n * PAGE_SECONDS) for n in range(len(show.pages))]


def test_the_showcase_uses_every_font_widget_and_icon(monkeypatch):
    fonts, widgets, icons = set(), set(), set()

    def record(name, seen=None, argument=None):
        real = getattr(showcase, name)

        def wrapper(*args):
            widgets.add(name)
            if seen is not None:
                seen.add(args[argument])
            return real(*args)

        monkeypatch.setattr(showcase, name, wrapper)

    record("text", fonts, 4)
    record("icon", icons, 3)
    record("hbar")
    record("sparkline")
    record("message_marquee")
    every_page(Showcase(32, 16))
    assert fonts == {TINY, SMALL, NORMAL, BIG}
    assert widgets == {"text", "icon", "hbar", "sparkline", "message_marquee"}
    assert icons == set(ICONS)


def test_every_showcase_page_is_lit_and_differs_from_the_others():
    frames = every_page(Showcase(32, 16))
    assert all(frame.size == (32, 16) and frame.getbbox() for frame in frames)
    assert len({frame.tobytes() for frame in frames}) == len(frames)


def test_an_icon_page_shows_the_icons_without_touching():
    show = Showcase(32, 16)
    expected = new_canvas(32, 16)
    for n, name in enumerate(list(ICONS)[:6]):
        x, y = 1 + n % 3 * 11, n // 3 * 8
        icon(expected, x, y, name, showcase.ICON_COLOURS[name])
    assert expected.tobytes() in {frame.tobytes() for frame in every_page(show)}


def test_the_showcase_follows_the_elapsed_time():
    show = Showcase(32, 16)
    cycle = show.cycle_seconds
    assert cycle == len(show.pages) * PAGE_SECONDS
    first = show.draw(0).tobytes()
    assert show.draw(PAGE_SECONDS - 0.1).tobytes() == first  # a still page
    assert show.draw(PAGE_SECONDS).tobytes() != first
    assert show.draw(cycle).tobytes() == first
    # A page boundary summed from frame periods lands just short of it.
    assert show.draw(PAGE_SECONDS - 1e-9).tobytes() == show.draw(PAGE_SECONDS).tobytes()


@pytest.mark.parametrize("page", ["bars", "graph", "marquee"])
def test_the_widget_pages_move(page):
    show = Showcase(32, 16)
    start = show.pages.index(getattr(show, f"_{page}")) * PAGE_SECONDS
    assert show.draw(start).tobytes() != show.draw(start + 1).tobytes()


def test_a_short_message_is_centred_and_still(board, run):
    assert run("send-test", "text", "HI", "--seconds", "3") == 0
    frames = board.payloads(protocol.TYPE_FRAME)
    assert frames
    assert set(frames) == {expected_text("HI")}


def test_a_long_message_scrolls(board, clock, run):
    message = "HELLO FROM THE MATRIX"
    start = clock()
    assert run("send-test", "text", message, "--seconds", "2") == 0
    frames = board.payloads(protocol.TYPE_FRAME)
    times = board.times(protocol.TYPE_FRAME)
    assert len(frames) == 20
    assert len(set(frames)) == 20  # 10 px/s at 10 FPS: every frame moves
    assert frames[0] == expected_text(message)
    assert frames[10] == expected_text(message, times[10] - start + 1e-6)


@pytest.mark.parametrize("message", [[], [""]])
def test_a_missing_message_is_a_usage_error(board, run, capsys, message):
    with pytest.raises(SystemExit) as exc:
        run("send-test", "text", *message)
    assert exc.value.code == 2
    err = capsys.readouterr().err
    assert "usage:" in err and "message" in err
    assert board.opened == []


def test_send_test_showcase_streams_one_full_cycle(board, run):
    show = Showcase(32, 16)
    assert run("send-test", "showcase") == 0
    frames = board.payloads(protocol.TYPE_FRAME)
    assert frames[0] == protocol.pack_frame(pixels(show.draw(0)))
    assert frames[-1] != frames[0]
    times = board.times(protocol.TYPE_FRAME)
    assert times[-1] - times[0] == pytest.approx(show.cycle_seconds, abs=1.5)
