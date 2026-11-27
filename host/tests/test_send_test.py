import itertools

import pytest
from matrixd import protocol
from matrixd.__main__ import main, stream
from matrixd.celebrations import KINDS
from matrixd.patterns import PATTERNS
from matrixd.transport import Transport


@pytest.mark.parametrize("name", ["bars", "gradient", "grid"])
@pytest.mark.parametrize(("width", "height"), [(32, 16), (8, 4)])
def test_every_pattern_frame_differs_from_the_one_before(name, width, height):
    frames = [PATTERNS[name](width, height, n) for n in range(2 * width + 1)]
    for frame in frames:
        assert len(frame) == width * height
        assert all(0 <= channel <= 255 for pixel in frame for channel in pixel)
    assert all(a != b for a, b in itertools.pairwise(frames))


def test_bars_scroll_one_pixel_per_frame():
    first, second = (PATTERNS["bars"](32, 16, n) for n in (0, 1))
    assert second[:31] == first[1:32]


def test_summary_line(board, run, capsys):
    assert run("send-test", "bars", "--seconds", "2") == 0
    assert capsys.readouterr().out == "sent 20 frames, 0 NAKs, 0 reconnects\n"
    assert len(board.payloads(protocol.TYPE_FRAME)) == 20
    assert board.ports[0].closed


def test_fps_sets_the_frame_rate(board, run, capsys):
    assert run("send-test", "grid", "--fps", "30", "--seconds", "2") == 0
    times = board.times(protocol.TYPE_FRAME)
    assert len(times) in (60, 61)
    assert times[1] - times[0] == pytest.approx(1 / 30)


def test_brightness_option(board, run):
    assert run("send-test", "bars", "--seconds", "1", "--brightness", "15") == 0
    assert board.payloads(protocol.TYPE_BRIGHTNESS) == [bytes([15])]


def test_summary_counts_naks_and_reconnects(board, clock, run, capsys):
    ticks = []

    def sleep(seconds):
        clock.sleep(seconds)
        ticks.append(seconds)
        if len(ticks) == 5:
            board.broken = True
        if len(ticks) == 20:
            board.reply(protocol.encode(protocol.TYPE_NAK, bytes([1])))

    run("send-test", "gradient", "--seconds", "3", sleep=sleep)
    sent = len(board.payloads(protocol.TYPE_FRAME))
    assert capsys.readouterr().out == f"sent {sent} frames, 1 NAKs, 1 reconnects\n"
    assert sent > 15


def test_without_a_board_it_waits_then_exits_cleanly(board, clock, run, capsys):
    board.plugged = False
    start = clock()
    assert run("send-test", "bars", "--seconds", "3") == 0
    captured = capsys.readouterr()
    assert captured.out == "sent 0 frames, 0 NAKs, 0 reconnects\n"
    assert "waiting" in captured.err
    assert 2.9 < clock() - start < 3.2


def test_a_run_shorter_than_one_frame_period_lasts_its_duration(
    board, clock, run, capsys
):
    board.plugged = False
    start = clock()
    assert run("send-test", "bars", "--fps", "1", "--seconds", "0.2") == 0
    captured = capsys.readouterr()
    assert "waiting" in captured.err
    assert captured.out == "sent 0 frames, 0 NAKs, 0 reconnects\n"
    assert clock() - start == pytest.approx(0.2)


def test_the_run_does_not_sleep_past_its_duration(board, clock, run):
    start = clock()
    assert run("send-test", "bars", "--fps", "1", "--seconds", "1.2") == 0
    assert len(board.payloads(protocol.TYPE_FRAME)) == 2
    # The handshake takes no fake time, so only the pacing moves the clock;
    # the last read of the fake port does not wait.
    assert clock() - start == pytest.approx(1.2)


def test_a_clock_read_just_short_of_the_end_adds_no_frame(board, clock, run):
    def early(seconds):
        clock.sleep(seconds * 0.999)

    assert run("send-test", "bars", "--seconds", "0.6", sleep=early) == 0
    assert len(board.payloads(protocol.TYPE_FRAME)) == 6


@pytest.mark.parametrize(("fps", "seconds"), [("1", 0.2), ("30", 0.22), ("1", 1.3)])
def test_a_silent_device_does_not_stretch_the_run(
    board, clock, run, capsys, fps, seconds
):
    board.answers = False
    start = clock()
    assert run("send-test", "bars", "--fps", fps, "--seconds", str(seconds)) == 0
    assert clock() - start == pytest.approx(seconds)
    assert "waiting" in capsys.readouterr().err
    assert board.payloads(protocol.TYPE_FRAME) == []


def test_nothing_is_sent_after_the_deadline(board, clock, run, capsys):
    # Connects, but only after the deadline.
    board.write_delay[protocol.TYPE_TIME_SYNC] = 0.5
    assert run("send-test", "bars", "--seconds", "0.2", "--brightness", "15") == 0
    assert board.types() == [protocol.TYPE_HELLO, protocol.TYPE_TIME_SYNC]
    assert capsys.readouterr().out == "sent 0 frames, 0 NAKs, 0 reconnects\n"


@pytest.mark.parametrize("stalled", [protocol.TYPE_HELLO, protocol.TYPE_FRAME])
def test_a_stalled_write_does_not_stretch_the_run(board, clock, run, stalled):
    board.stalled_write = stalled
    start = clock()
    assert run("send-test", "bars", "--seconds", "0.3") == 0
    assert clock() - start <= 0.3 + 0.1  # one frame interval at 10 FPS


def test_a_stall_near_the_deadline_is_bounded_above_100_fps(board, clock, run):
    board.write_delay[protocol.TYPE_HELLO] = 0.002
    board.stalled_write = protocol.TYPE_FRAME
    start = clock()
    assert run("send-test", "bars", "--fps", "1000", "--seconds", "0.0025") == 0
    assert clock() - start == pytest.approx(0.0025)


@pytest.mark.parametrize("seconds", ["5e-7", "1e-300"])
def test_a_tiny_duration_still_polls_once(board, run, capsys, seconds):
    board.plugged = False
    assert run("send-test", "bars", "--seconds", seconds) == 0
    assert "waiting" in capsys.readouterr().err


def test_config_sets_the_panel_size_and_port(board, run, tmp_path):
    config = tmp_path / "c.toml"
    config.write_text('serial_port = "COM9"\n[panel]\nwidth = 8\nheight = 4\n')
    board.width, board.height = 8, 4
    assert run("send-test", "bars", "--seconds", "1", "--config", str(config)) == 0
    assert board.opened == ["COM9"]
    assert len(board.payloads(protocol.TYPE_FRAME)[0]) == protocol.frame_len(8, 4)


@pytest.mark.parametrize(
    "content",
    [
        None,
        "not toml [",
        'serial_port = "auto"\n',
        "[panel]\nwidth = 0\n",
        "serial_port = 42\n[panel]\nwidth = 32\nheight = 16\n",
    ],
)
def test_a_bad_config_is_an_error(run, tmp_path, capsys, content):
    config = tmp_path / "c.toml"
    if content is not None:
        config.write_text(content)
    assert run("send-test", "bars", "--config", str(config)) == 2
    assert "config" in capsys.readouterr().err


@pytest.mark.parametrize(
    "option",
    [
        ["--fps", "0"],
        ["--seconds", "0"],
        ["--seconds", "inf"],
        ["--seconds", "nan"],
        ["--brightness", "101"],
        ["--brightness", "-1"],
    ],
)
def test_out_of_range_options_are_rejected(run, option):
    with pytest.raises(SystemExit) as exc:
        run("send-test", "bars", *option)
    assert exc.value.code == 2


def test_list_ports_marks_the_matrix(make_port_info, capsys):
    ports = [
        make_port_info("/dev/b", pid=0x000C, product="Debug Probe (CMSIS-DAP)"),
        make_port_info("/dev/a"),
        make_port_info("/dev/c", vid=None, pid=None, product=None),
    ]
    assert main(["list-ports"], list_ports=lambda: ports) == 0
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 3
    assert "/dev/a" in lines[0] and "2e8a:0009" in lines[0]
    assert "matrix_fw" in lines[0] and "<- matrix" in lines[0]
    assert "2e8a:000c" in lines[1] and "Debug Probe" in lines[1]
    assert "<- matrix" not in lines[1]
    assert "/dev/c" in lines[2] and "<- matrix" not in lines[2]


def test_list_ports_marks_a_configured_port(make_port_info, tmp_path, capsys):
    config = tmp_path / "c.toml"
    config.write_text('serial_port = "COM9"\n[panel]\nwidth = 32\nheight = 16\n')
    ports = [make_port_info("COM3"), make_port_info("COM9", product=None)]
    assert main(["list-ports", "--config", str(config)], list_ports=lambda: ports) == 0
    lines = capsys.readouterr().out.splitlines()
    assert "<- matrix" not in lines[0]
    assert "<- matrix" in lines[1]


def test_list_ports_with_no_ports(capsys):
    assert main(["list-ports"], list_ports=list) == 0
    assert "no serial ports" in capsys.readouterr().out


@pytest.mark.parametrize("kind", KINDS)
def test_panel_celebration_preview(kind, board, run, clock):
    start = clock()
    assert run("send-test", kind, "--seconds", "0.2") == 0
    assert clock() - start == pytest.approx(0.2)
    assert len(board.payloads(protocol.TYPE_FRAME)) >= 1


@pytest.mark.parametrize("fps", [10, 60])
def test_stream_runs_at_30_fps_only_while_animating(fps, board, clock):
    link = Transport(
        32,
        16,
        "auto",
        None,
        clock=clock,
        list_ports=board.list_ports,
        open_port=board.open_port,
        log=print,
    )
    black = [(0, 0, 0)] * 512

    animating = True

    def render(frame, elapsed):
        nonlocal animating
        animating = elapsed < 0.5 - 1e-6
        # RGB565 keeps red in steps of 8, and an identical frame is not sent.
        return [(frame * 8 % 256, 0, 0), *black[1:]]

    stream(render, link, fps, 1, clock, clock.sleep, lambda: animating)
    times = board.times(protocol.TYPE_FRAME)
    assert times[1] - times[0] == pytest.approx(1 / 30)
    assert times[-1] - times[-2] == pytest.approx(1 / fps)
