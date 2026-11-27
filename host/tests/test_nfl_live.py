from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from matrixd.scheduler import Rotation, build_entries
from matrixd.screens.base import Context
from matrixd.screens.nfl_live import NflLive, NflSlate

NOW = datetime(2026, 11, 27, 20, tzinfo=UTC)
GAME = {
    "id": "eagles",
    "kickoff": NOW,
    "state": "in",
    "away": {"abbr": "PHI", "score": 21},
    "home": {"abbr": "DAL", "score": 17},
    "period": 3,
    "clock": "7:42",
    "possession": "away",
    "down_distance": "3rd & 7 at DAL 25",
}


@pytest.mark.parametrize(
    ("name", "elapsed", "changes"),
    [
        ("scores", 0, {}),
        ("situation", 5, {}),
        ("red_zone", 5, {"red_zone": True, "down_distance": "4th & Goal at DAL 1"}),
        ("halftime", 5, {"detail": "Halftime", "down_distance": None}),
        ("ot", 5, {"period": 5, "down_distance": None}),
        ("final", 0, {"state": "post"}),
    ],
)
def test_live_golden(name, elapsed, changes, golden):
    ctx = Context(32, 16, NOW, elapsed)
    golden(NflLive("PHI").render_game(ctx, GAME | changes), f"nfl_live_{name}")


def test_pulse_and_configurable_page_duration():
    screen = NflLive("PHI", 2)
    ctx = Context(32, 16, NOW)
    game = GAME | {"red_zone": True}
    score = screen.render_game(ctx, game)
    later = screen.render_game(replace(ctx, elapsed=0.5), game)
    assert score.getpixel((0, 0))[0] > later.getpixel((0, 0))[0] > 0
    assert score.crop((1, 1, 31, 15)).tobytes() == later.crop((1, 1, 31, 15)).tobytes()
    situation = screen.render_game(replace(ctx, elapsed=2), game)
    assert (
        score.crop((1, 1, 31, 15)).tobytes() != situation.crop((1, 1, 31, 15)).tobytes()
    )


def test_slate_window_and_scroll(golden):
    games = [
        GAME | {"kickoff": NOW - timedelta(hours=36), "state": "post"},
        GAME | {"kickoff": NOW + timedelta(hours=36), "state": "pre"},
        GAME,
        GAME | {"kickoff": NOW + timedelta(hours=36, seconds=1)},
        GAME | {"kickoff": NOW - timedelta(hours=36, seconds=1)},
    ]
    screen = NflSlate()
    ctx = Context(32, 16, NOW, nfl_scoreboard={"games": games})
    assert screen.is_relevant(ctx)
    golden(screen.render(ctx), "nfl_slate_top")
    golden(
        screen.render(replace(ctx, elapsed=screen.seconds(ctx) - 0.1)),
        "nfl_slate_bottom",
    )
    assert not screen.is_relevant(replace(ctx, nfl_scoreboard={"games": games[-2:]}))


def test_rotation_starts_and_ends_live_mode_and_expires_final():
    current = {"games": [GAME | {"state": "pre"}]}
    provider = SimpleNamespace(fetch=lambda: current, stale=False)
    entries = build_entries(["clock", "vitals"], {}, 24, print, nfl_team="PHI")
    rotation = Rotation(
        entries,
        {"nfl_scoreboard": provider},
        32,
        16,
        lambda elapsed: NOW + timedelta(seconds=elapsed),
        print,
    )

    def frame(at):
        return rotation.render(at).tobytes()

    def expected(name, at, since):
        ctx, _ = rotation.poll(at)
        ctx = replace(ctx, elapsed=at - since)
        entry = next(entry for entry in entries if entry.name == name)
        return entry.screen.render(ctx).tobytes()

    assert frame(0) == expected("clock", 0, 0)
    current["games"] = [GAME]
    live = NflLive("PHI")

    def score(at, since, game):
        return live.render_game(Context(32, 16, NOW, at - since), game).tobytes()

    assert frame(1) == score(1, 1, GAME)
    assert frame(6) == score(6, 1, GAME)
    assert frame(21) == expected("clock", 21, 21)
    assert frame(26) == expected("vitals", 26, 26)
    assert frame(31) == score(31, 31, GAME)
    final = GAME | {"state": "post"}
    current["games"] = [final]
    assert frame(32) == expected("clock", 32, 32)
    assert frame(42) == expected("vitals", 42, 42)
    assert frame(52) == score(52, 52, final)
    assert frame(1811.9) == expected("clock", 1811.9, 1811.9)
    assert frame(1821.9) == expected("vitals", 1821.9, 1821.9)
    assert frame(1831.9) == score(1831.9, 1831.9, final)
    assert frame(1832) == expected("clock", 1832, 1832)
    assert frame(1842) == expected("vitals", 1842, 1842)
    assert frame(1852) == expected("clock", 1852, 1852)
