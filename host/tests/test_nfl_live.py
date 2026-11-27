from dataclasses import replace
from datetime import UTC, datetime, time, timedelta
from types import SimpleNamespace

import pytest
from matrixd.celebrations import Celebration, ScoreWatch, frame_rate
from matrixd.render.fonts import TINY
from matrixd.render.text import text, text_width
from matrixd.scheduler import Rotation, build_entries
from matrixd.screens.base import Context
from matrixd.screens.nfl_live import NflLive, NflSlate
from matrixd.screens.nfl_next import team_color

NOW = datetime(2026, 11, 27, 20, tzinfo=UTC)
GREEN = (0, 200, 40)  # config.example.toml's favorite colour
OURS = team_color({"abbr": "PHI"})  # with no colour from ESPN or config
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
    screen = NflLive("PHI", color=GREEN)
    golden(screen.render_game(ctx, GAME | changes), f"nfl_live_{name}")


@pytest.mark.parametrize(
    ("period", "clock", "prefix", "down", "shown_down"),
    [
        (1, "15:00", "Q1", "3rd & 10", "3RD&10"),
        (5, "10:00", "OT", "4th & Goal", "4&GOAL"),
        (6, "10:00", "2OT", "4th & Goal", "4&GOAL"),
        (6, "7:42", "2OT", "3rd & 10", "3RD&10"),
        (3, None, "Q3", None, ""),
        (5, None, "OT", None, ""),
        (0, "7:42", "", None, ""),
    ],
)
@pytest.mark.parametrize("red_zone", [False, True])
def test_live_situation_fits(period, clock, prefix, down, shown_down, red_zone):
    ctx = Context(32, 16, NOW, 5)
    game = GAME | {
        "period": period,
        "clock": clock,
        "down_distance": down,
        "red_zone": red_zone,
    }
    frame = NflLive("PHI").render_game(ctx, game)
    inset = int(red_zone)
    width = ctx.width - 2 * inset
    expected = ctx.canvas()
    label = " ".join(filter(None, (prefix, clock)))
    if text_width(label, TINY) <= width:
        text(expected, 16, 1, label, TINY, (255, 255, 255), "center")
    else:
        prefix_width = text_width(prefix, TINY)
        clock_width = text_width(clock, TINY)
        gap = min(3, width - prefix_width - clock_width)
        left = 16 - (prefix_width + gap + clock_width) // 2
        text(expected, left, 1, prefix, TINY, (255, 255, 255))
        text(expected, left + prefix_width + gap, 1, clock, TINY, (255, 255, 255))
    text(expected, 16, 8, shown_down, TINY, (255, 255, 255), "center")
    bounds = (inset, inset, ctx.width - inset, ctx.height - inset)
    assert frame.crop(bounds).tobytes() == expected.crop(bounds).tobytes()


@pytest.mark.parametrize(("away", "home"), [("KC 7", "SF 3"), ("JAX 38", "DAL 17")])
def test_live_scores_fit_with_possession_dot(away, home):
    ctx = Context(32, 16, NOW)
    game = GAME | {
        side: {"abbr": label.split()[0], "score": int(label.split()[1])}
        for side, label in (("away", away), ("home", home))
    }
    frame = NflLive("PHI").render_game(ctx, game)
    glyphs = ctx.canvas()
    text(glyphs, 17, 1, away, TINY, (255, 255, 255), "center")
    text(glyphs, 17, 8, home, TINY, (255, 255, 255), "center")
    glyphs.putpixel((2, 3), (255, 255, 255))
    assert frame.convert("L").point(lambda value: bool(value) * 255).tobytes() == (
        glyphs.convert("L").tobytes()
    )


def test_slate_scroll_renders_complete_rows():
    game = GAME | {
        "away": {"abbr": "JAX", "score": 38},
        "period": 6,
        "clock": "10:00",
    }
    ctx = Context(32, 16, NOW, nfl_scoreboard={"games": [game]})
    row = "JAX 38-17 DAL 2OT 10:00"
    screen = NflSlate()
    for step in range(len(row) - 8 + 1):
        expected = ctx.canvas()
        text(expected, 0, 1, row[step : step + 8], TINY, (255, 255, 255))
        actual = screen.render(replace(ctx, elapsed=step * 0.5))
        assert actual.tobytes() == expected.tobytes()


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


def _scoring_rotation(team="PHI", quiet_hours=None, now=NOW, eagle=False):
    provider = SimpleNamespace(stale=False, game=GAME)
    provider.fetch = lambda: {"games": [provider.game]}
    entries = build_entries(["clock"], {}, 24, print, nfl_team=team)
    rotation = Rotation(
        entries,
        {"nfl_scoreboard": provider},
        32,
        16,
        lambda _: now,
        print,
        quiet_hours=quiet_hours,
        eagle=eagle,
    )
    return rotation, provider


@pytest.mark.parametrize("td", [6, 7, 8])
def test_score_celebration_replay(td):
    rotation, provider = _scoring_rotation()
    live = NflLive("PHI")
    timeline = [
        (0, 0, 0, False, "first", None),
        (21, td, 0, False, "first", "td"),
        (22, td + 1, 0, False, "first", "td"),
        (25, td + 1, 0, False, "first", None),
        (26, td + 4, 0, False, "first", "fg"),
        (30, td + 6, 0, False, "first", "safety"),
        (34, td + 6, 7, False, "first", "opponent"),
        (38, td + 3, 7, False, "first", None),
        (42, td + 6, 7, True, "first", None),
        (43, td + 6, 7, False, "first", None),
        (44, 17, 10, False, "second", None),
        (48, 23, 10, False, "second", "td"),
        (52, 25, 10, False, "second", None),
    ]
    starts = {}
    for at, away, home, stale, game_id, kind in timeline:
        game = _scored(away, home, id=game_id)
        provider.game, provider.stale = game, stale
        frame = rotation.render(at)
        assert rotation.celebrating == bool(kind)
        if kind:
            start = starts.get(kind, at) if at == 22 else at
            starts[kind] = start
            expected = Celebration(kind, 32, 16, OURS, opponent=("DAL", 7))
            assert frame.tobytes() == expected.draw(at - start).tobytes()
        elif not stale:
            assert (
                frame.tobytes()
                == live.render_game(Context(32, 16, NOW), game).tobytes()
            )


@pytest.mark.parametrize(
    ("kind", "at", "eagle", "name"),
    [
        ("td", 0, False, "td"),
        ("fg", 0.75, False, "fg_kick"),
        ("fg", 2, False, "fg_good"),
        ("safety", 0.5, False, "safety_run"),
        ("safety", 1.2, False, "safety_tackle"),
        ("safety", 2, False, "safety_points"),
        ("opponent", 0, False, "opponent"),
        ("opponent", 0.75, True, "opponent_eagle"),
        ("opponent", 2, True, "opponent_eagle_score"),
    ],
)
def test_celebration_golden(kind, at, eagle, name, golden):
    celebration = Celebration(kind, 32, 16, GREEN, eagle=eagle, opponent=("DAL", 21))
    golden(celebration.draw(at), f"celebration_{name}")


@pytest.mark.parametrize(("at", "name"), [(0.6, "eagle"), (1.8, "marquee")])
def test_eagle_celebration_golden(at, name, golden):
    celebration = Celebration("td", 32, 16, GREEN, eagle=True)
    golden(celebration.draw(at), f"celebration_{name}")


@pytest.mark.parametrize("eagle", [False, True])
def test_another_favorites_touchdown_shows_the_configured_takeover(eagle):
    rotation, provider = _scoring_rotation("DAL", eagle=eagle)
    colour = (10, 90, 200)
    home = {"abbr": "DAL", "score": 0, "color": colour}
    provider.game = GAME | {"away": {"abbr": "NYG", "score": 0}, "home": home}
    rotation.render(0)
    provider.game = provider.game | {"home": home | {"score": 6}}
    expected = Celebration("td", 32, 16, colour, eagle=eagle)
    for since in (0, 0.25, 1.2):
        frame = rotation.render(1 + since)
        assert rotation.celebrating
        assert frame.tobytes() == expected.draw(since).tobytes()
    rotation.render(1 + expected.seconds)
    assert not rotation.celebrating


def test_the_generic_touchdown_does_not_flash_in_quiet_hours():
    celebration = Celebration("td", 32, 16, GREEN)
    first = celebration.draw(0, steady=True).tobytes()
    assert celebration.draw(0.25, steady=True).tobytes() == first
    assert celebration.draw(0.25).tobytes() != first


def test_another_favorite_gets_celebrations_in_its_colour():
    rotation, provider = _scoring_rotation("dal")
    rotation.render(0)
    colour = (10, 90, 200)
    provider.game = GAME | {"home": {"abbr": "DAL", "score": 20, "color": colour}}
    frame = rotation.render(1)
    assert rotation.celebrating
    assert frame.tobytes() == Celebration("fg", 32, 16, colour).draw(0).tobytes()


def test_the_opponent_is_named_when_a_read_lacks_its_abbreviation():
    watch = ScoreWatch("PHI")
    watch.update(_scored(0, 0))
    nameless = _scored(0, 7) | {"home": {"score": 7}}
    assert watch.update(nameless) == ["opponent"]
    assert watch.opponent == ("DAL", 7)
    # The favorite is still the favorite without its abbreviation.
    nameless = _scored(3, 7) | {"away": {"score": 3}}
    assert watch.update(nameless) == ["fg"]


def _nameless(away, home, **changes):
    """A read that lacks the favorite's abbreviation."""
    return _scored(away, home, **changes) | {"away": {"score": away}}


@pytest.mark.parametrize(("score", "kind"), [((3, 0), "fg"), ((0, 7), "opponent")])
@pytest.mark.parametrize("state", ["in", "post"])
@pytest.mark.parametrize("scores_on", ["the partial read", "the next read"])
def test_a_read_without_the_favorites_abbreviation_drops_no_score(
    score, kind, state, scores_on
):
    rotation, provider = _scoring_rotation()
    provider.game = _scored(0, 0)
    rotation.render(0)
    first = score if scores_on == "the partial read" else (0, 0)
    provider.game = _nameless(*first, state=state)
    rotation.render(1)
    assert rotation.celebrating == (first == score)
    provider.game = _scored(*score, state=state)
    frame = rotation.render(1.5)
    assert rotation.celebrating
    since = 0.5 if first == score else 0
    expected = Celebration(kind, 32, 16, OURS, opponent=("DAL", 7))
    assert frame.tobytes() == expected.draw(since).tobytes()
    # Once only.
    rotation.render(10)
    rotation.render(20)
    assert not rotation.celebrating


def test_the_live_screen_stays_through_a_read_without_the_abbreviation():
    rotation, provider = _scoring_rotation()
    provider.game = _scored(21, 17)
    full = rotation.render(0).tobytes()
    provider.game = _nameless(21, 17)
    assert rotation.render(1).tobytes() == full


def test_a_waiting_celebration_keeps_the_score_it_was_called_for():
    rotation, provider = _scoring_rotation()
    provider.game = _scored(0, 0)
    rotation.render(0)
    provider.game = _scored(3, 3)  # ours plays first
    rotation.render(1)
    provider.game = _scored(3, 10)
    rotation.render(2)
    start = 1 + Celebration("fg", 32, 16).seconds
    for score in (3, 10):
        expected = Celebration("opponent", 32, 16, OURS, opponent=("DAL", score))
        assert rotation.render(start).tobytes() == expected.draw(0).tobytes()
        start += expected.seconds


def _scored(away, home, **changes):
    return (
        GAME
        | {
            "away": GAME["away"] | {"score": away},
            "home": GAME["home"] | {"score": home},
        }
        | changes
    )


@pytest.mark.parametrize(
    "plays",
    [
        # The two-point try, however late the clock says it is.
        [(8, 0, 2, "7:23", [])],
        [(8, 0, 3, "6:10", [])],
        [(8, 0, 2, None, [])],
        # The other team's score does not end the wait for the try.
        [(6, 3, 2, "7:30", ["opponent"]), (8, 3, 2, "7:30", [])],
        # The team's own next score does.
        [(7, 0, 2, "7:30", []), (9, 0, 2, "6:10", ["safety"])],
        [(9, 0, 2, "6:10", ["fg"]), (11, 0, 2, "5:00", ["safety"])],
    ],
)
def test_plus_two_after_a_touchdown_is_the_try(plays):
    watch = ScoreWatch("PHI")
    watch.update(_scored(0, 0, period=2, clock="7:30"))
    assert watch.update(_scored(6, 0, period=2, clock="7:30")) == ["td"]
    for away, home, period, clock, kinds in plays:
        game = _scored(away, home, period=period, clock=clock)
        assert watch.update(game) == kinds


def test_safety_after_a_touchdown_with_its_extra_point():
    watch = ScoreWatch("PHI")
    watch.update(_scored(0, 0))
    assert watch.update(_scored(7, 0)) == ["td"]
    assert watch.update(_scored(9, 0)) == ["safety"]


@pytest.mark.parametrize(
    "reads",
    [
        # The try is still to come when the data returns.
        [(6, []), (8, [])],
        # The touchdown happened during the outage.
        [(12, []), (14, [])],
        # The try happened during the outage, so this is a safety.
        [(7, []), (9, ["safety"])],
    ],
)
def test_the_try_is_remembered_across_stale_data(reads):
    watch = ScoreWatch("PHI")
    watch.update(_scored(0, 0))
    watch.update(_scored(6, 0))
    assert watch.update(None) == []
    for away, kinds in reads:
        assert watch.update(_scored(away, 0)) == kinds


@pytest.mark.parametrize("omitted", [{0}, {1}, {2}, {0, 1}, {1, 2}])
def test_missing_game_id_drops_no_score(omitted):
    watch = ScoreWatch("PHI")
    found = [
        watch.update(_scored(away, 0, id=None if read in omitted else "eagles"))
        for read, away in enumerate((0, 3, 3))
    ]
    assert found == [[], ["fg"], []]


def test_another_game_id_after_a_missing_one_is_a_first_sight():
    watch = ScoreWatch("PHI")
    watch.update(_scored(0, 0))
    watch.update(_scored(0, 0, id=None))
    assert watch.update(_scored(3, 0, id="next")) == []


@pytest.mark.parametrize(
    ("live_id", "final_id"),
    [("eagles", "eagles"), ("eagles", None), (None, "eagles")],
)
def test_score_that_ends_the_game_is_celebrated(live_id, final_id):
    rotation, provider = _scoring_rotation()
    provider.game = _scored(21, 17, id=live_id)
    rotation.render(0)
    provider.game = _scored(24, 17, id=final_id, state="post")
    frame = rotation.render(1)
    assert rotation.celebrating
    assert frame.tobytes() == Celebration("fg", 32, 16, OURS).draw(0).tobytes()
    frame = rotation.render(1 + Celebration("fg", 32, 16).seconds)
    final = NflLive("PHI").render_game(Context(32, 16, NOW), provider.game)
    assert frame.tobytes() == final.tobytes()


def test_both_teams_scoring_between_reads_celebrates_both():
    rotation, provider = _scoring_rotation()
    provider.game = _scored(0, 0)
    rotation.render(0)
    provider.game = _scored(3, 3)
    seconds = Celebration("fg", 32, 16).seconds
    for at, kind, since in [
        (1, "fg", 0),
        (1 + seconds, "opponent", 0),
        (1.5 + seconds, "opponent", 0.5),
    ]:
        frame = rotation.render(at)
        assert rotation.celebrating
        expected = Celebration(kind, 32, 16, OURS, opponent=("DAL", 3))
        assert frame.tobytes() == expected.draw(since).tobytes()
    rotation.render(1 + seconds + Celebration("opponent", 32, 16).seconds)
    assert not rotation.celebrating


@pytest.mark.parametrize(
    ("now", "quiet"),
    [
        ((22, 59), False),
        ((23, 0), True),
        ((2, 0), True),
        ((7, 29), True),
        ((7, 30), False),
    ],
)
@pytest.mark.parametrize(
    ("score", "kind"),
    [((3, 0), "fg"), ((2, 0), "safety"), ((0, 7), "opponent")],
)
def test_no_flashing_in_quiet_hours(now, quiet, score, kind):
    hours = time(23), time(7, 30)
    at = NOW.replace(hour=now[0], minute=now[1])
    rotation, provider = _scoring_rotation(quiet_hours=hours, now=at)
    provider.game = _scored(0, 0)
    rotation.render(0)
    provider.game = _scored(*score)
    frames = [rotation.render(1 + step / 4).tobytes() for step in range(5)]
    assert rotation.celebrating
    # The scenes move but never flash, so quiet hours leave them as they are.
    assert (len(set(frames)) == 1) == (quiet and kind == "opponent")
    expected = Celebration(kind, 32, 16, OURS, opponent=("DAL", 7))
    assert frames == [expected.draw(step / 4, quiet).tobytes() for step in range(5)]


@pytest.mark.parametrize(("configured", "animating"), [(10, 30), (30, 30), (60, 30)])
def test_celebrations_run_at_30_fps(configured, animating):
    assert frame_rate(configured, True) == animating
    assert frame_rate(configured, False) == configured


def test_a_winning_score_after_the_final_is_celebrated_and_shown():
    rotation, provider = _scoring_rotation()
    provider.game = _scored(21, 21)
    rotation.render(0)
    provider.game = _scored(21, 21, state="post")
    rotation.render(1)
    assert not rotation.celebrating
    provider.game = _scored(24, 21, state="post")
    frame = rotation.render(2)
    assert frame.tobytes() == Celebration("fg", 32, 16, OURS).draw(0).tobytes()
    final = NflLive("PHI").render_game(Context(32, 16, NOW), provider.game).tobytes()
    after = 2 + Celebration("fg", 32, 16).seconds
    assert rotation.render(after).tobytes() == final
    # A partial read of the final keeps the scores.
    provider.game = _scored(None, 21, state="post")
    assert rotation.render(after + 0.1).tobytes() == final
    # Updates do not extend the final's 30 minutes.
    rotation.render(1 + 30 * 60)
    assert rotation.render(2 + 30 * 60).tobytes() != final


@pytest.mark.parametrize(
    "reads",
    [
        [(0, []), (None, []), (3, ["fg"])],
        [(0, []), (6, ["td"]), (None, []), (9, ["fg"]), (11, ["safety"])],
        # Scored during an outage, however partial the first read after it.
        [(0, []), ("stale", []), (None, []), (3, []), (6, ["fg"])],
    ],
)
def test_a_missing_score_drops_no_score(reads):
    watch = ScoreWatch("PHI")
    for away, kinds in reads:
        game = None if away == "stale" else _scored(away, 0)
        assert watch.update(game) == kinds


def test_a_recovery_during_a_read_celebrates_nothing_from_the_outage():
    rotation, provider = _scoring_rotation()
    provider.game = _scored(0, 0)
    rotation.render(0)
    provider.stale = True
    rotation.render(1)

    def recovers_after_the_read():
        value = {"games": [provider.game]}  # still the cache
        provider.stale = False
        provider.game = _scored(3, 0)
        provider.fetch = lambda: {"games": [provider.game]}
        return value

    provider.fetch = recovers_after_the_read
    rotation.render(2)
    rotation.render(3)
    assert not rotation.celebrating


def _unnamed(away, home, opponent, **changes):
    """A read with neither an id nor a kickoff."""
    game = _scored(away, home, id=None, kickoff=None, **changes)
    return game | {"home": game["home"] | {"abbr": opponent}}


def test_another_opponent_is_a_first_sight():
    watch = ScoreWatch("PHI")
    watch.update(_unnamed(0, 0, "DAL"))
    assert watch.update(_unnamed(3, 0, "CHI")) == []
    assert watch.update(_unnamed(6, 0, "CHI")) == ["fg"]


def test_the_final_of_another_matchup_is_not_taken():
    rotation, provider = _scoring_rotation()
    current = {"games": [GAME]}
    provider.fetch = lambda: current
    rotation.render(0)
    final = GAME | {"state": "post"}
    current["games"] = [_unnamed(28, 17, "CHI", state="post"), final]
    rotation.render(1)
    assert not rotation.celebrating
    # The final takes the live screen's turn, after the clock's.
    frame = rotation.render(11)
    expected = NflLive("PHI").render_game(Context(32, 16, NOW), final)
    assert frame.tobytes() == expected.tobytes()


def test_slate_shows_halftime():
    game = GAME | {"period": 2, "clock": "0:00", "detail": "Halftime"}
    ctx = Context(32, 16, NOW, nfl_scoreboard={"games": [game]})
    [(row, _)] = NflSlate()._rows(ctx)
    assert row == "PHI 21-17 DAL HALF"


def test_slate_draws_the_favorite_in_its_colour():
    ctx = Context(32, 16, NOW, nfl_scoreboard={"games": [GAME]})
    screen = NflSlate("DAL", GREEN)
    row = "PHI 21-17 DAL Q3 7:42"
    for step in (0, 5, 11):
        expected = ctx.canvas()
        for column, char in enumerate(row[step : step + 8]):
            colour = GREEN if 10 <= step + column < 13 else (255, 255, 255)
            text(expected, column * 4, 1, char, TINY, colour)
        actual = screen.render(replace(ctx, elapsed=step * 0.5))
        assert actual.tobytes() == expected.tobytes()
