"""'matrixd run' and the sim rotation, with a fake board, clock and providers."""

import itertools
from datetime import UTC, datetime, time, timedelta

import pytest
from matrixd import protocol
from matrixd.__main__ import build_rotation, load_settings, main
from matrixd.providers.gpu import NO_GPU
from matrixd.render.canvas import pixels
from matrixd.screens.base import Context
from matrixd.screens.clock import Clock
from matrixd.screens.local_ai import LocalAi
from matrixd.screens.vitals import Vitals
from PIL import Image

START = datetime(2026, 11, 26, 9, 41, 0)
GIB = 1024**3

SYSTEM = {"cpu_percent": 40.0, "ram_used": 8 * GIB, "ram_total": 16 * GIB}
GPU = {
    "status": "ok",
    "util_percent": 70,
    "vram_used": 6 * GIB,
    "vram_total": 24 * GIB,
    "temp_c": 55,
}
MODELS = {"models": [{"name": "qwen", "size": GIB, "size_vram": GIB}]}


class FakeProvider:
    def __init__(self, value):
        self.value = value
        self.stale = False
        self.error = None
        self.fetches = 0

    def fetch(self):
        self.fetches += 1
        if self.error:
            raise self.error
        return self.value


@pytest.fixture
def providers():
    return {
        "system": FakeProvider(dict(SYSTEM)),
        "gpu": FakeProvider(dict(GPU)),
        "ollama": FakeProvider(dict(MODELS)),
    }


@pytest.fixture
def now(clock):
    """Local time that follows the fake clock."""
    start = clock()
    return lambda: START + timedelta(seconds=clock() - start)


def expected(screen, elapsed, at, providers, **data):
    """The pixels of `screen`, `elapsed` seconds into its turn."""
    values = {name: p.value for name, p in providers.items()} | data
    ctx = Context(32, 16, START + timedelta(seconds=at), elapsed, **values)
    return protocol.pack_frame(pixels(screen.render(ctx)))


def write_config(tmp_path, rotation="", top="", ollama=""):
    path = tmp_path / "c.toml"
    path.write_text(
        f"{top}\n[panel]\nwidth = 32\nheight = 16\n[ollama]\n{ollama}\n"
        f"[rotation]\n{rotation}\n"
    )
    return str(path)


class Run:
    """Runs 'matrixd run' until `seconds` pass, then presses Ctrl+C."""

    def __init__(self, board, clock, now, providers):
        self.board, self.clock, self.now = board, clock, now
        self.providers = providers
        self.start = clock()
        self.events = []  # (seconds in, function)

    def __call__(self, seconds, *argv):
        def sleep(duration):
            self.clock.sleep(duration)
            into = self.clock() - self.start
            while self.events and into >= self.events[0][0] - 1e-6:
                self.events.pop(0)[1]()
            if into >= seconds - 1e-6:
                raise KeyboardInterrupt

        return main(
            ["run", *argv],
            clock=self.clock,
            sleep=sleep,
            list_ports=self.board.list_ports,
            open_port=self.board.open_port,
            providers=self.providers,
            now=self.now,
        )

    def at(self, seconds, action):
        self.events.append((seconds, action))

    def frame_at(self, seconds):
        """The payload on the panel `seconds` into the run."""
        shown = None
        for when, type_, payload in self.board.packets:
            if type_ == protocol.TYPE_FRAME and when - self.start <= seconds + 1e-6:
                shown = payload
        return shown


@pytest.fixture
def run(board, clock, now, providers):
    return Run(board, clock, now, providers)


def test_rotation_order_and_default_durations(run, providers):
    assert run(30) == 0
    # Clock 10 s, two vitals pages of 5 s, local_ai 8 s, then round again.
    for at, screen, elapsed in [
        (3.0, Clock(), 3.0),
        (9.9, Clock(), 9.9),
        (10.0, Vitals(), 0.0),
        (15.0, Vitals(), 5.0),
        (19.9, Vitals(), 9.9),
        (20.0, LocalAi(), 0.0),
        (27.9, LocalAi(), 7.9),
        (28.0, Clock(), 0.0),
    ]:
        assert run.frame_at(at) == expected(screen, elapsed, at, providers), at


def test_durations_come_from_the_config(run, providers, tmp_path):
    config = write_config(
        tmp_path,
        'screens = ["local_ai", "vitals"]\n'
        "[rotation.durations]\nlocal_ai = 2\nvitals_page = 1\n",
    )
    assert run(5, "--config", config) == 0
    assert run.frame_at(1.9) == expected(LocalAi(), 1.9, 1.9, providers)
    assert run.frame_at(2.0) == expected(Vitals(1), 0.0, 2.0, providers)
    assert run.frame_at(3.0) == expected(Vitals(1), 1.0, 3.0, providers)
    assert run.frame_at(4.0) == expected(LocalAi(), 0.0, 4.0, providers)


def test_vitals_with_no_gpu_has_one_page(run, providers, tmp_path):
    providers["gpu"].value = {"status": NO_GPU}
    config = write_config(tmp_path, 'screens = ["vitals", "clock"]')
    assert run(6, "--config", config) == 0
    assert run.frame_at(5.0) == expected(Clock(), 0.0, 5.0, providers)


def test_irrelevant_and_unbuilt_screens_are_skipped(run, providers, capsys):
    providers["ollama"].value = {"models": []}
    assert run(21) == 0
    assert run.frame_at(20.0) == expected(Clock(), 0.0, 20.0, providers)
    err = capsys.readouterr().err
    assert err.count("weather") == 1 and "not built" in err


def test_a_screen_that_stops_being_relevant_gives_up_its_turn(run, providers):
    run.at(21, lambda: providers["ollama"].__setattr__("value", {"models": []}))
    assert run(23) == 0
    assert run.frame_at(21.5) == expected(Clock(), 0.5, 21.5, providers)


def test_stale_flags_reach_the_screens(run, providers, tmp_path):
    providers["system"].stale = providers["gpu"].stale = True
    config = write_config(tmp_path, 'screens = ["vitals"]')
    assert run(1, "--config", config) == 0
    frame = expected(Vitals(), 0.0, 0.0, providers, system_stale=True, gpu_stale=True)
    assert run.frame_at(0) == frame


def test_providers_are_polled_every_frame(run, providers):
    assert run(2) == 0
    assert all(p.fetches == 20 for p in providers.values())


def test_vram_total_comes_from_the_config(run, providers, tmp_path):
    providers["gpu"].value = {"status": NO_GPU}
    config = write_config(
        tmp_path, 'screens = ["local_ai"]', ollama="vram_total_gb = 2"
    )
    assert run(1, "--config", config) == 0
    assert run.frame_at(0) == expected(LocalAi(2), 0.0, 0.0, providers)


def test_frames_are_sent_at_10_fps_with_a_keepalive(run, board, tmp_path):
    config = write_config(tmp_path, 'screens = ["clock"]')
    assert run(3, "--config", config) == 0
    times = board.times(protocol.TYPE_FRAME)
    # The colon blinks, so the clock changes twice a second.
    assert [round(t - run.start, 6) for t in times] == [n / 2 for n in range(6)]


def test_time_sync_on_connect_and_every_10_minutes(run, board):
    assert run(1201) == 0
    times = [t - run.start for t in board.times(protocol.TYPE_TIME_SYNC)]
    assert times == pytest.approx([0, 600, 1200], abs=0.2)


def test_brightness_is_set_on_every_connect(run, board, tmp_path):
    config = write_config(tmp_path, top="brightness = 70")
    run.at(1, lambda: setattr(board, "broken", True))
    assert run(3, "--config", config) == 0
    assert len(board.opened) == 2
    assert board.payloads(protocol.TYPE_BRIGHTNESS) == [bytes([70])] * 2


def test_the_example_config_sets_full_brightness(run, board):
    assert run(1) == 0
    assert board.payloads(protocol.TYPE_BRIGHTNESS) == [bytes([100])]


def test_a_raising_screen_is_logged_and_skipped(run, providers, monkeypatch, capsys):
    def broken(self, ctx):
        raise RuntimeError("bad pixels")

    monkeypatch.setattr(Vitals, "render", broken)
    assert run(40) == 0
    assert run.frame_at(10.0) == expected(LocalAi(), 0.0, 10.0, providers)
    assert run.frame_at(18.0) == expected(Clock(), 0.0, 18.0, providers)
    err = capsys.readouterr().err
    assert err.count("bad pixels") == 1 and "vitals" in err


def test_a_screen_that_always_raises_leaves_a_black_panel(
    run, board, monkeypatch, tmp_path, capsys
):
    def broken(self, ctx):
        raise RuntimeError("bad pixels")

    monkeypatch.setattr(Clock, "render", broken)
    config = write_config(tmp_path, 'screens = ["clock"]')
    assert run(2, "--config", config) == 0
    assert set(board.payloads(protocol.TYPE_FRAME)) == {bytes(32 * 16 * 2)}
    assert capsys.readouterr().err.count("bad pixels") == 1


def test_a_raising_provider_skips_the_screens_that_use_it(run, providers, capsys):
    providers["ollama"].error = RuntimeError("no ollama")
    assert run(21) == 0
    assert run.frame_at(20.0) == expected(Clock(), 0.0, 20.0, providers, ollama={})
    err = capsys.readouterr().err
    assert err.count("no ollama") == 1


def test_ctrl_c_closes_the_port_and_exits_cleanly(run, board, capsys):
    assert run(1) == 0
    assert board.ports[0].closed
    captured = capsys.readouterr()
    assert "Traceback" not in captured.err
    assert "sent " in captured.out


def test_run_waits_for_a_board(run, board):
    board.plugged = False
    run.at(2, lambda: setattr(board, "plugged", True))
    assert run(4) == 0
    assert board.payloads(protocol.TYPE_FRAME)


@pytest.mark.parametrize(
    ("rotation", "top"),
    [
        ('screens = "clock"', ""),
        ("screens = [1]", ""),
        ("[rotation.durations]\nclock = 0", ""),
        ("[rotation.durations]\nclock = true", ""),
        ('[rotation.durations]\nlocal_ai = "8"', ""),
        ("", "brightness = 101"),
        ("", "fps = 0"),
    ],
)
def test_bad_run_settings_are_an_error(run, tmp_path, capsys, rotation, top):
    config = write_config(tmp_path, rotation, top)
    assert run(1, "--config", config) == 2
    assert "config" in capsys.readouterr().err


def sim(argv, clock, now, providers):
    return main(
        ["sim", *argv],
        clock=clock,
        sleep=clock.sleep,
        providers=providers,
        now=now,
    )


def exported(directory):
    frames = []
    for path in sorted(directory.iterdir()):
        with Image.open(path) as image:
            frames.append(protocol.pack_frame(pixels(image.convert("RGB"))))
    return frames


def test_sim_exports_one_cycle_of_the_rotation(tmp_path, clock, now, providers):
    out = tmp_path / "frames"
    argv = ["--out", str(out), "--scale", "1"]
    assert sim(argv, clock, now, providers) == 0
    frames = exported(out)
    assert len(frames) == 28 * 10
    # The export starts at the time after the providers' first reads.
    first = (now() - START).total_seconds()
    for n, screen, elapsed in [
        (0, Clock(), 0.0),
        (100, Vitals(), 0.0),
        (150, Vitals(), 5.0),
        (200, LocalAi(), 0.0),
    ]:
        assert frames[n] == expected(screen, elapsed, first + n / 10, providers), n


def test_sim_export_waits_for_the_first_readings(tmp_path, clock, now, providers):
    """A provider's first fetch only starts the read, and CPU needs two."""
    start = clock()

    def late():
        providers["system"].fetches += 1
        return dict(SYSTEM) if clock() - start > 1 else {}

    providers["system"].fetch = late
    config = write_config(tmp_path, 'screens = ["vitals"]')
    out = tmp_path / "frames"
    argv = ["--out", str(out), "--scale", "1", "--config", config]
    assert sim(argv, clock, now, providers) == 0
    first = (now() - START).total_seconds()
    assert exported(out)[0] == expected(Vitals(), 0.0, first, providers)


def test_sim_export_ends_turns_on_frame_boundaries(tmp_path, clock, now, providers):
    """0.11 s turns last 2 frames at 10 FPS, so the sum of durations is short."""
    config = write_config(
        tmp_path,
        "[rotation.durations]\nclock = 0.11\nvitals_page = 0.11\nlocal_ai = 0.11",
    )
    out = tmp_path / "frames"
    argv = ["--out", str(out), "--scale", "1", "--config", config]
    assert sim(argv, clock, now, providers) == 0
    first = (now() - START).total_seconds()
    vitals = Vitals(0.11)
    turns = [
        (Clock(), (0.0, 0.1)),
        (vitals, (0.0, 0.1, 0.2)),
        (LocalAi(), (0.0, 0.1)),
    ]
    shown = [(screen, elapsed) for screen, times in turns for elapsed in times]
    assert exported(out) == [
        expected(screen, elapsed, first + n / 10, providers)
        for n, (screen, elapsed) in enumerate(shown)
    ]


# A turn that appears mid-export would push the last one out of it.
@pytest.mark.parametrize(
    ("source", "early", "screens", "seconds", "vitals_at", "last"),
    [
        # No models: no Local AI turn.
        (
            "ollama",
            {"models": []},
            '["clock", "local_ai", "vitals"]',
            10 + 10,
            10,
            (Vitals(), 9.9),
        ),
        # No GPU: one Vitals page.
        (
            "gpu",
            {"status": NO_GPU},
            '["vitals", "clock"]',
            5 + 10,
            0,
            (Clock(), 9.9),
        ),
    ],
)
def test_sim_export_renders_the_readings_it_was_sized_for(
    tmp_path, clock, now, providers, source, early, screens, seconds, vitals_at, last
):
    """A result that lands mid-export must not change the cycle."""
    provider = providers[source]
    late, provider.value = provider.value, early
    fetch = provider.fetch

    def arrives_late():
        value = fetch()
        # Two priming reads and one for the export come first.
        if provider.fetches == 3:
            provider.value = late
        return value

    provider.fetch = arrives_late
    config = write_config(tmp_path, f"screens = {screens}")
    out = tmp_path / "frames"
    argv = ["--out", str(out), "--scale", "1", "--config", config]
    assert sim(argv, clock, now, providers) == 0
    frames = exported(out)
    assert len(frames) == seconds * 10
    first = (now() - START).total_seconds()
    seen = {source: early}
    assert frames[vitals_at * 10] == expected(
        Vitals(), 0.0, first + vitals_at, providers, **seen
    )
    assert frames[-1] == expected(*last, first + seconds - 0.1, providers, **seen)


def test_sim_window_shows_the_rotation(fake_tk, clock, now, providers):
    argv = ["--scale", "1", "--seconds", "12", "--fps", "1"]
    assert sim(argv, clock, now, providers) == 0
    [root] = fake_tk.roots
    shown = [protocol.pack_frame(pixels(image)) for image in root.shown]
    assert len(shown) == 12
    for n, screen, elapsed in [(0, Clock(), 0.0), (11, Vitals(), 1.0)]:
        assert shown[n] == expected(screen, elapsed, n, providers), n
    assert all(len(frame) == 32 * 16 * 2 for frame in shown)
    assert any(a != b for a, b in itertools.pairwise(shown))


def test_sim_showcase_uses_no_providers(tmp_path, clock, now, providers):
    out = tmp_path / "frames"
    argv = ["--showcase", "--out", str(out), "--scale", "1", "--seconds", "1"]
    assert sim(argv, clock, now, providers) == 0
    assert all(p.fetches == 0 for p in providers.values())


def test_the_favorite_team_comes_from_the_config(run, monkeypatch, tmp_path):
    teams = []
    monkeypatch.setattr(
        "matrixd.__main__.nfl_providers", lambda team: teams.append(team) or {}
    )
    path = write_config(tmp_path, top='favorites = { nfl_team = "PHI" }')
    settings = load_settings(path)
    build_rotation(settings, 32, 16, None, lambda elapsed: datetime(2026, 11, 26))
    assert teams == ["PHI"]


def test_a_favorite_team_that_is_not_a_string_is_a_bad_config(tmp_path):
    path = write_config(tmp_path, top="favorites = { nfl_team = 5 }")
    with pytest.raises(ValueError, match="nfl_team"):
        load_settings(path)


def test_nfl_next_in_run_and_sim(run, providers, tmp_path, clock, now):
    kickoff = START.astimezone(UTC) + timedelta(days=3, minutes=5)
    providers["nfl_schedule"] = FakeProvider(
        {
            "record": "8-3",
            "next": {
                "kickoff": kickoff,
                "home": {"abbr": "PHI", "record": "8-3"},
                "away": {"abbr": "CHI", "record": "7-4"},
            },
        }
    )
    providers["nfl_standings"] = FakeProvider({})
    providers["nfl_standings"].error = OSError("offline")
    config = write_config(
        tmp_path,
        'screens = ["nfl_next", "clock"]\n[rotation.durations]\nnfl_next_page = 1\n',
        top='favorites = { nfl_team = "phi" }',
    )
    assert run(3, "--config", config) == 0
    out = tmp_path / "nfl_frames"
    argv = ["--config", config, "--out", str(out), "--scale", "1", "--seconds", "3"]
    assert sim(argv, clock, now, providers) == 0
    frames = exported(out)
    assert frames[0] == run.frame_at(0)
    assert frames[10] == run.frame_at(1)
    assert frames[0] != frames[10]
    assert frames[20] != frames[10]


@pytest.mark.parametrize(
    ("table", "hours"),
    [
        ("", None),
        ('[quiet_hours]\nstart = "23:00"\nend = "07:30"', (time(23), time(7, 30))),
    ],
)
def test_quiet_hours_reach_the_rotation(table, hours, tmp_path, providers, now):
    settings = load_settings(write_config(tmp_path, top=table))
    assert build_rotation(settings, 32, 16, providers, now).quiet_hours == hours


@pytest.mark.parametrize(
    "table",
    [
        "quiet_hours = 1",
        '[quiet_hours]\nstart = "23:00"',
        '[quiet_hours]\nstart = "late"\nend = "07:30"',
        '[quiet_hours]\nstart = "23:00"\nend = 7',
    ],
)
def test_bad_quiet_hours_are_rejected(table, tmp_path):
    with pytest.raises(ValueError, match="quiet_hours"):
        load_settings(write_config(tmp_path, top=table))


@pytest.mark.parametrize(
    ("table", "colour"),
    [
        ("", None),
        ('color = "00C828"', (0, 200, 40)),
        ('color = "#00c828"', (0, 200, 40)),
    ],
)
def test_the_favorite_colour_comes_from_the_config(table, colour, tmp_path):
    path = write_config(tmp_path, top=f"[favorites]\n{table}")
    assert load_settings(path)["nfl_color"] == colour


@pytest.mark.parametrize("value", ['"green"', '"00C82"', "5"])
def test_a_bad_favorite_colour_is_rejected(value, tmp_path):
    path = write_config(tmp_path, top=f"favorites = {{ color = {value} }}")
    with pytest.raises(ValueError, match="color"):
        load_settings(path)


@pytest.mark.parametrize(
    ("table", "eagle"), [("", False), ('celebration = "eagle"', True)]
)
def test_the_eagle_celebration_comes_from_the_config(table, eagle, tmp_path):
    path = write_config(tmp_path, top=f"[favorites]\nnfl_team = 'DAL'\n{table}")
    settings = load_settings(path)
    assert settings["eagle"] is eagle
    rotation = build_rotation(settings, 32, 16, {}, lambda _: START)
    assert rotation.eagle is eagle


@pytest.mark.parametrize("value", ['"hawk"', '""', "true"])
def test_a_bad_celebration_is_rejected(value, tmp_path):
    path = write_config(tmp_path, top=f"favorites = {{ celebration = {value} }}")
    with pytest.raises(ValueError, match="celebration"):
        load_settings(path)
