"""The do-not-disturb sign: ON AIR from mic or camera use, BUSY from a toggle."""

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from matrixd.dnd import BUSY, ON_AIR, DoNotDisturb, draw_sign
from matrixd.scheduler import Rotation, build_entries

NOW = datetime(2026, 11, 27, 20, tzinfo=UTC)


def game(away="PHI", home="DAL", away_score=21, home_score=17, **changes):
    return {
        "id": f"{away}-{home}",
        "kickoff": NOW,
        "state": "in",
        "away": {"abbr": away, "score": away_score},
        "home": {"abbr": home, "score": home_score},
        "period": 3,
        "clock": "7:42",
    } | changes


GAME = game()
SCORED = game(away_score=27)  # the favorite's touchdown
OTHER_GAME = game("KC", "BUF", 28, 3)
OTHER_SCORED = game("KC", "BUF", 35, 3)


class FakeDetector:
    def __init__(self):
        self.mic = self.camera = False

    def fetch(self):
        return {"mic": self.mic, "camera": self.camera}


@pytest.fixture
def detector():
    return FakeDetector()


@pytest.fixture
def dnd(detector):
    return DoNotDisturb(detector)


def test_no_sign_by_default(dnd):
    assert dnd.sign() is None


@pytest.mark.parametrize("device", ["mic", "camera"])
def test_on_air_while_a_device_is_in_use(dnd, detector, device):
    setattr(detector, device, True)
    assert dnd.sign() == ON_AIR
    setattr(detector, device, False)
    assert dnd.sign() is None


def test_busy_is_toggled(dnd):
    assert dnd.toggle_busy() is True
    assert dnd.sign() == BUSY
    assert dnd.toggle_busy() is False
    assert dnd.sign() is None


def test_on_air_wins_over_busy(dnd, detector):
    dnd.toggle_busy()
    detector.mic = True
    assert dnd.sign() == ON_AIR
    detector.mic = False
    assert dnd.sign() == BUSY


def test_busy_works_without_a_detector():
    dnd = DoNotDisturb(None)
    assert dnd.sign() is None
    dnd.toggle_busy()
    assert dnd.sign() == BUSY


def test_a_detector_with_no_reading_shows_nothing():
    assert DoNotDisturb(SimpleNamespace(fetch=dict)).sign() is None


@pytest.mark.parametrize("kind", [ON_AIR, BUSY])
def test_sign_golden(kind, golden):
    golden(draw_sign(kind, 32, 16), f"dnd_{kind}")


def sign_bytes(kind):
    return draw_sign(kind, 32, 16).tobytes()


def rotation_with(sign, first=GAME):
    provider = SimpleNamespace(stale=False, games=[first])
    provider.fetch = lambda: {"games": provider.games}
    entries = build_entries(["clock"], {}, 24, print, nfl_team="PHI")
    providers = {"nfl_scoreboard": provider}
    rotation = Rotation(entries, providers, 32, 16, lambda _: NOW, print, sign=sign)
    return rotation, provider


def plain_frame(shown, elapsed=0):
    """What a rotation that never had a sign shows for `game`."""
    return rotation_with(lambda: None, shown)[0].render(elapsed).tobytes()


@pytest.mark.parametrize("kind", [ON_AIR, BUSY])
def test_the_sign_replaces_the_live_takeover_and_it_resumes(kind):
    shown = [None]
    rotation, _ = rotation_with(lambda: shown[0])
    assert rotation.render(0).tobytes() == plain_frame(GAME)
    shown[0] = kind
    assert rotation.render(1).tobytes() == sign_bytes(kind)
    assert rotation.render(100).tobytes() == sign_bytes(kind)
    shown[0] = None
    assert rotation.render(101).tobytes() == plain_frame(GAME)


@pytest.mark.parametrize("kind", [ON_AIR, BUSY])
def test_the_sign_over_the_sky_is_not_animating(kind):
    shown = [None]
    entries = build_entries(["sky"], {}, 24, print, lat=45.0)
    rotation = Rotation(
        entries, {}, 32, 16, lambda _: NOW, print, sign=lambda: shown[0]
    )
    rotation.render(0)
    assert rotation.animating
    shown[0] = kind
    assert rotation.render(1).tobytes() == sign_bytes(kind)
    assert not rotation.animating
    shown[0] = None
    rotation.render(2)
    assert rotation.animating


def test_a_score_behind_the_sign_is_never_celebrated(dnd, detector):
    rotation, provider = rotation_with(dnd.sign)
    rotation.render(0)
    detector.camera = True
    provider.games = [SCORED]
    assert rotation.render(1).tobytes() == sign_bytes(ON_AIR)
    assert not rotation.celebrating
    detector.camera = False
    assert rotation.render(2).tobytes() == plain_frame(SCORED)
    assert not rotation.celebrating


def test_the_sign_ends_a_running_celebration_for_good(dnd):
    rotation, provider = rotation_with(dnd.sign)
    rotation.render(0)
    provider.games = [SCORED]
    rotation.render(1)
    assert rotation.celebrating
    dnd.toggle_busy()
    assert rotation.render(1.1).tobytes() == sign_bytes(BUSY)
    assert not rotation.celebrating
    dnd.toggle_busy()
    assert rotation.render(1.2).tobytes() == plain_frame(SCORED)
    assert not rotation.celebrating


def test_a_score_after_the_sign_is_celebrated_again(dnd):
    rotation, provider = rotation_with(dnd.sign)
    rotation.render(0)
    dnd.toggle_busy()
    rotation.render(1)
    dnd.toggle_busy()
    rotation.render(2)
    provider.games = [SCORED]
    rotation.render(3)
    assert rotation.celebrating


def test_a_walk_off_behind_the_sign_leaves_only_the_final(dnd):
    rotation, provider = rotation_with(dnd.sign)
    rotation.render(0)
    dnd.toggle_busy()
    provider.games = [game(away_score=24, state="post")]
    assert rotation.render(1).tobytes() == sign_bytes(BUSY)
    dnd.toggle_busy()
    rotation.render(2)
    assert not rotation.celebrating


def test_a_league_flash_behind_the_sign_is_never_shown(dnd):
    rotation, provider = rotation_with(dnd.sign, OTHER_GAME)
    rotation.render(0)
    dnd.toggle_busy()
    provider.games = [OTHER_SCORED]
    assert rotation.render(1).tobytes() == sign_bytes(BUSY)
    assert not rotation.celebrating
    dnd.toggle_busy()
    assert rotation.render(2).tobytes() == plain_frame(OTHER_SCORED)
    assert not rotation.celebrating
