from dataclasses import replace
from datetime import UTC, datetime, time, timedelta, timezone
from types import SimpleNamespace

import pytest
from matrixd.celebrations import Celebration, ScoreWatch, frame_rate
from matrixd.render.fonts import NORMAL, SMALL, TINY
from matrixd.render.text import text, text_width
from matrixd.scheduler import Rotation, build_entries
from matrixd.screens.base import WHITE, Context
from matrixd.screens.nfl_live import NflLive, NflSlate
from matrixd.screens.nfl_next import SILVER, team_color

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


def test_live_three_digit_scores_fit_beside_timeouts_and_possession():
    ctx = Context(32, 16, NOW)
    game = GAME | {
        "away": {"abbr": "JAX", "score": 999},
        "home": {"abbr": "DAL", "score": 888},
        "away_timeouts": 3,
        "home_timeouts": 2,
        "red_zone": True,
    }
    frame = NflLive("PHI").render_game(ctx, game)
    expected = ctx.canvas()
    for y, side, dots in ((1, "away", (1, 3, 5)), (8, "home", (9, 11))):
        team = game[side]
        color = team_color(team)
        text(expected, 4, y, team["abbr"], TINY, color)
        text(expected, 18, y, str(team["score"]), TINY, color)
        for dot in dots:
            expected.putpixel((30, dot), WHITE)
    expected.putpixel((2, 3), WHITE)
    bounds = (1, 1, 31, 15)
    assert frame.crop(bounds).tobytes() == expected.crop(bounds).tobytes()
    assert frame.getpixel((31, 3)) == (255, 0, 0)


@pytest.mark.parametrize(
    ("yard", "possession", "marker", "red_zone", "shown"),
    [
        (0, "home", 2, False, "RUN +100"),
        (50, "home", 16, True, "RUN+100"),
        (100, "home", 29, True, "RUN+100"),
        (100, "away", 2, True, "RUN+100"),
    ],
)
def test_live_field_details_fit_at_full_width(
    yard, possession, marker, red_zone, shown
):
    ctx = Context(32, 16, NOW, 10)
    game = GAME | {
        "yard_text": "DAL 49",
        "yard_line": yard,
        "possession": possession,
        "last_play": {"kind": "RUN", "yards": 100},
        "red_zone": red_zone,
    }
    frame = NflLive("PHI").render_game(ctx, game)
    expected = ctx.canvas()
    inset = int(red_zone)
    for y, label in ((1, "DAL 49"), (9, shown)):
        assert text_width(label, TINY) <= ctx.width - 2 * inset
        assert all(char in TINY.glyphs for char in label)
        text(expected, 16, y, label, TINY, WHITE, "center")
    for x in range(2, 30):
        expected.putpixel((x, 7), WHITE if x == marker else (0, 80, 0))
    bounds = (inset, inset, ctx.width - inset, ctx.height - inset)
    assert frame.crop(bounds).tobytes() == expected.crop(bounds).tobytes()
    if red_zone:
        assert frame.getpixel((0, 7)) == (255, 0, 0)
        assert frame.getpixel((31, 10)) == (255, 0, 0)


@pytest.mark.parametrize(
    ("details", "expected_rows"),
    [
        ({"yard_text": "50"}, [(1, "50")]),
        ({"last_play": {"kind": "SACK", "yards": None}}, [(9, "SACK")]),
        ({"last_play": {"kind": "PASS", "yards": -19}}, [(9, "PASS -19")]),
        ({"last_play": {"kind": "NO PLAY", "yards": 5}}, [(9, "NO PLAY")]),
        ({"yard_text": "50", "yard_line": 50, "possession": None}, [(1, "50")]),
        (
            {"yard_text": "50", "last_play": {"kind": "UNKNOWN PLAY TYPE"}},
            [(1, "50")],
        ),
    ],
)
def test_live_field_page_omits_missing_details(details, expected_rows):
    ctx = Context(32, 16, NOW, 10)
    frame = NflLive("PHI").render_game(ctx, GAME | details)
    expected = ctx.canvas()
    for y, label in expected_rows:
        text(expected, 16, y, label, TINY, WHITE, "center")
    assert frame.tobytes() == expected.tobytes()


@pytest.mark.parametrize(
    "details",
    [
        {"yard_line": 50, "possession": None},
        {"last_play": {"kind": "UNKNOWN PLAY TYPE"}},
        {"last_play": {"kind": "FG BLOCK"}, "red_zone": True},
    ],
)
def test_live_rotation_skips_field_page_without_drawable_details(details):
    game = GAME | details
    ctx = Context(32, 16, NOW, 16, nfl_scoreboard={"games": [game]})
    live = NflLive("PHI", page_seconds=8)
    assert live.live_seconds(ctx) == 20
    assert live.render(ctx).tobytes() == live.render(replace(ctx, elapsed=0)).tobytes()


@pytest.mark.parametrize("changes", [{"detail": "Halftime"}, {"state": "post"}])
def test_live_field_page_does_not_replace_halftime_or_final(changes):
    ctx = Context(32, 16, NOW, 15)
    game = GAME | changes
    live = NflLive("PHI")
    assert live.render_game(ctx, game | {"yard_line": 30}).tobytes() == (
        live.render_game(ctx, game).tobytes()
    )


def test_live_rotation_gives_the_field_page_its_configured_time():
    game = GAME | {"yard_text": "DAL 49"}
    provider = SimpleNamespace(fetch=lambda: {"games": [game]}, stale=False)
    entries = build_entries(["clock"], {"nfl_live_page": 8}, 24, print, nfl_team="PHI")
    rotation = Rotation(
        entries, {"nfl_scoreboard": provider}, 32, 16, lambda _: NOW, print
    )
    rotation.render(0)
    ctx = Context(32, 16, NOW)
    expected = ctx.canvas()
    text(expected, 16, 1, "DAL 49", TINY, WHITE, "center")
    assert rotation.render(16).tobytes() == expected.tobytes()
    assert rotation.render(23.9).tobytes() == expected.tobytes()
    assert rotation.render(24).tobytes() == entries[0].screen.render(ctx).tobytes()


@pytest.mark.parametrize(
    ("changes", "home", "home_score", "status", "status_y"),
    [
        ({"period": 4, "clock": "15:00"}, "DAL", 888, "Q4", 1),
        ({"detail": "Halftime"}, "DAL", 888, "HT", 1),
        ({"detail": "Halftime"}, "SF", 8, "HALF", 9),
        ({"state": "post"}, "DAL", 888, "F", 1),
        ({"period": 5}, "DAL", 888, "OT", 1),
        ({"period": 6}, "DAL", 888, "OT", 1),
        ({"period": 6}, "SF", 88, "2OT", 9),
        ({"state": "pre"}, "DAL", 888, "12:59", 1),
    ],
)
def test_slate_game_fits_at_full_width(changes, home, home_score, status, status_y):
    away_color = (180, 70, 20)
    kickoff = NOW.replace(hour=17, minute=59)
    game = (
        GAME
        | {
            "kickoff": kickoff,
            "away": {"abbr": "JAX", "score": 999, "color": away_color},
            "home": {"abbr": home, "score": home_score, "color": (20, 40, 180)},
        }
        | changes
    )
    local = NOW.astimezone(timezone(timedelta(hours=-5)))
    ctx = Context(32, 16, local, nfl_scoreboard={"games": [game]})
    items = [(0, 1, "JAX", away_color), (0, 9, home, GREEN)]
    if game["state"] != "pre":
        items += [
            (13, 1, "999", away_color),
            (13, 9, str(home_score), GREEN),
        ]
    items.append((32 - text_width(status, TINY), status_y, status, WHITE))
    _assert_slate_frame(ctx, NflSlate(home, GREEN), items)


def _assert_slate_frame(ctx, screen, items):
    expected = ctx.canvas()
    for y in (1, 9):
        end = -1
        for x, _, label, color in sorted(item for item in items if item[1] == y):
            assert x > end  # at least one empty column between fields
            end = x + text_width(label, TINY)
            assert end <= ctx.width
            text(expected, x, y, label, TINY, color)
    assert screen.render(ctx).tobytes() == expected.tobytes()


def test_slate_aligns_scores_for_abbreviations_of_different_widths():
    kc, buf = {"abbr": "KC", "score": 21}, {"abbr": "BUF", "score": 17}
    game = GAME | {"away": kc, "home": buf, "period": 4}
    ctx = Context(32, 16, NOW, nfl_scoreboard={"games": [game]})
    _assert_slate_frame(
        ctx,
        NflSlate("KC", GREEN),
        [
            (0, 1, "KC", GREEN),
            (13, 1, "21", GREEN),
            (25, 1, "Q4", WHITE),
            (0, 9, "BUF", team_color(buf)),
            (13, 9, "17", team_color(buf)),
        ],
    )


@pytest.mark.parametrize(
    ("game", "items"),
    [
        ({"away": {"score": 0}}, [(0, 1, "0", WHITE)]),
        (
            {"state": "in", "away": {"abbr": "KC"}, "home": None, "period": None},
            [(0, 1, "KC", team_color({"abbr": "KC"}))],
        ),
        ({"state": "post"}, [(29, 1, "F", WHITE)]),
        ({"detail": "Halftime"}, [(17, 1, "HALF", WHITE)]),
        (
            {"state": "pre", "home": {"abbr": "DAL", "score": 0}},
            [(0, 9, "DAL", team_color({"abbr": "DAL"}))],
        ),
    ],
)
def test_slate_omits_missing_fields(game, items):
    ctx = Context(32, 16, NOW, nfl_scoreboard={"games": [game]})
    screen = NflSlate()
    assert screen.is_relevant(ctx)
    _assert_slate_frame(ctx, screen, items)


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


def test_slate_window_and_page_order(golden):
    games = [
        GAME | {"kickoff": NOW - timedelta(hours=36), "state": "post"},
        GAME | {"kickoff": NOW + timedelta(hours=36), "state": "pre"},
        GAME | {"kickoff": NOW + timedelta(hours=36, seconds=1), "state": "pre"},
        GAME | {"kickoff": NOW - timedelta(hours=36, seconds=1), "state": "post"},
    ]
    screen = NflSlate()
    ctx = Context(32, 16, NOW, nfl_scoreboard={"games": games})
    assert screen.is_relevant(ctx)
    assert screen.seconds(ctx) == 10
    golden(screen.render(ctx), "nfl_slate_top")
    assert (
        screen.render(replace(ctx, elapsed=4.9)).tobytes()
        == screen.render(ctx).tobytes()
    )
    golden(
        screen.render(replace(ctx, elapsed=5)),
        "nfl_slate_bottom",
    )
    assert screen.render(replace(ctx, elapsed=10)).getbbox() is None
    assert not screen.is_relevant(replace(ctx, nfl_scoreboard={"games": games[-2:]}))
    assert not screen.is_relevant(replace(ctx, nfl_scoreboard={"games": [{}]}))
    assert not screen.is_relevant(replace(ctx, nfl_scoreboard_stale=True))


OTHER_GAME = GAME | {
    "id": "other",
    "kickoff": NOW + timedelta(hours=1),
    "away": {"abbr": "DEN", "score": 24},
    "home": {"abbr": "PIT", "score": 10},
    "period": 4,
}


@pytest.mark.parametrize("live_games", [[GAME], [GAME, OTHER_GAME]])
def test_slate_pages_only_through_live_games(live_games):
    screen = NflSlate()
    games = [
        GAME | {"state": "post", "kickoff": NOW - timedelta(hours=1)},
        *reversed(live_games),
        GAME | {"state": "pre", "kickoff": NOW + timedelta(hours=2)},
    ]
    ctx = Context(32, 16, NOW, nfl_scoreboard={"games": games})
    assert screen.is_relevant(ctx)
    assert screen.seconds(ctx) == 5 * len(live_games)
    for index, game in enumerate(live_games):
        expected = screen.render(replace(ctx, nfl_scoreboard={"games": [game]}))
        assert expected.getbbox() is not None
        assert (
            screen.render(replace(ctx, elapsed=5 * index)).tobytes()
            == expected.tobytes()
        )
    assert screen.render(replace(ctx, elapsed=screen.seconds(ctx))).getbbox() is None
    stale = replace(ctx, nfl_scoreboard_stale=True)
    assert not screen.is_relevant(stale)
    assert screen.seconds(stale) == 0
    assert screen.render(stale).getbbox() is None


@pytest.mark.parametrize(
    ("games", "team", "stale", "timeline", "cycle"),
    [
        (
            [GAME | {"state": "post"}, OTHER_GAME | {"state": "pre"}],
            "PHI",
            False,
            [(0, "clock"), (10, "vitals"), (20, "nfl_slate"), (30, "clock")],
            30,
        ),
        (
            [OTHER_GAME, GAME | {"state": "post"}],
            "PHI",
            False,
            [
                (0, "nfl_live"),
                (20, "nfl_slate"),
                (25, "clock"),
                (30, "nfl_slate"),
                (35, "vitals"),
                (40, "nfl_slate"),
                (45, "nfl_live"),
            ],
            45,
        ),
        (
            [GAME, OTHER_GAME],
            "",
            False,
            [
                (0, "nfl_slate"),
                (10, "clock"),
                (20, "nfl_slate"),
                (30, "vitals"),
                (40, "nfl_slate"),
            ],
            40,
        ),
        (
            [GAME, OTHER_GAME],
            "PHI",
            False,
            [(0, "nfl_live"), (20, "clock"), (25, "vitals"), (30, "nfl_live")],
            30,
        ),
        (
            [GAME, OTHER_GAME],
            "PHI",
            True,
            [(0, "clock"), (10, "vitals"), (20, "clock")],
            20,
        ),
    ],
    ids=["no-live", "one", "several", "favorite", "stale"],
)
def test_rotation_interleaves_live_league_scores(games, team, stale, timeline, cycle):
    provider = SimpleNamespace(fetch=lambda: {"games": games}, stale=stale)
    entries = build_entries(
        ["clock", "local_ai", "vitals", "nfl_slate"], {}, 24, print, nfl_team=team
    )
    rotation = Rotation(
        entries, {"nfl_scoreboard": provider}, 32, 16, lambda _: NOW, print
    )
    assert rotation.cycle_seconds(10) == cycle
    screens = {entry.name: entry.screen for entry in entries}
    ctx, _ = rotation.poll(0)
    for at, name in timeline:
        screen = screens[name]
        if name == "nfl_live":
            expected = screen.render_game(ctx, GAME if GAME in games else OTHER_GAME)
        else:
            expected = screen.render(ctx)
        assert rotation.render(at).tobytes() == expected.tobytes()


@pytest.mark.parametrize("screens", [["nfl_slate"], ["local_ai", "nfl_slate"]])
def test_rotation_keeps_showing_the_slate_when_no_other_screen_is_relevant(screens):
    provider = SimpleNamespace(fetch=lambda: {"games": [OTHER_GAME]}, stale=False)
    entries = build_entries(screens, {}, 24, print)
    rotation = Rotation(
        entries, {"nfl_scoreboard": provider}, 32, 16, lambda _: NOW, print
    )
    ctx, _ = rotation.poll(0)
    expected = NflSlate().render(ctx).tobytes()
    assert rotation.cycle_seconds(10) == 5
    assert rotation.render(0).tobytes() == expected
    assert rotation.render(5).tobytes() == expected


def test_rotation_leaves_live_league_mode_when_the_scoreboard_goes_stale():
    provider = SimpleNamespace(fetch=lambda: {"games": [OTHER_GAME]}, stale=False)
    entries = build_entries(["clock", "nfl_slate", "vitals"], {}, 24, print)
    rotation = Rotation(
        entries, {"nfl_scoreboard": provider}, 32, 16, lambda _: NOW, print
    )
    ctx, _ = rotation.poll(0)
    clock, slate, vitals = (entry.screen.render(ctx).tobytes() for entry in entries)
    assert rotation.render(0).tobytes() == slate
    provider.stale = True
    assert rotation.render(1).tobytes() == clock
    assert rotation.render(11).tobytes() == vitals
    provider.stale = False
    assert rotation.render(12).tobytes() == slate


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


def _identified(away, home, abbrs=("PHI", "DAL"), ids=("21", "6"), **changes):
    """A read whose sides have competitor ids; None leaves a field out."""
    sides = {
        side: {"id": competitor, "abbr": abbr, "score": score}
        for side, competitor, abbr, score in zip(
            ("away", "home"), ids, abbrs, (away, home), strict=True
        )
    }
    return GAME | sides | changes


# No event id and no abbreviations: the competitor ids are what is left.
_ONLY_IDS = {"abbrs": (None, None), "id": None}


@pytest.mark.parametrize("kickoff", [NOW, None])
@pytest.mark.parametrize("scores_on", ["the partial read", "the next read"])
def test_competitor_ids_keep_the_game_without_event_id_or_abbrs(kickoff, scores_on):
    rotation, provider = _scoring_rotation()
    provider.game = _identified(0, 0)
    rotation.render(0)
    first = 7 if scores_on == "the partial read" else 0
    provider.game = _identified(0, first, **_ONLY_IDS, kickoff=kickoff)
    rotation.render(1)
    assert rotation.celebrating == bool(first)
    provider.game = _identified(0, 7)
    frame = rotation.render(1.5)
    assert rotation.celebrating
    expected = Celebration("opponent", 32, 16, OURS, opponent=("DAL", 7))
    assert frame.tobytes() == expected.draw(0.5 if first else 0).tobytes()
    rotation.render(10)
    rotation.render(20)
    assert not rotation.celebrating


def test_another_game_against_the_same_opponent_borrows_no_abbreviation():
    rotation, provider = _scoring_rotation()
    provider.game = _identified(0, 0)
    rotation.render(0)
    # NYG at DAL, without an event id, kickoff or the NYG abbreviation.
    provider.game = _identified(
        3, 0, abbrs=(None, "DAL"), ids=("19", "6"), id=None, kickoff=None
    )
    rotation.render(1)
    assert not rotation.celebrating


@pytest.mark.parametrize(
    ("abbrs", "ids"),
    [
        ((None, None), (None, "6")),
        ((None, "DAL"), (None, "6")),
        ((None, "DAL"), (None, None)),
        ((None, None), ("21", None)),
    ],
)
def test_a_lone_competitor_id_without_corroboration_borrows_no_team(abbrs, ids):
    rotation, provider = _scoring_rotation()
    provider.game = _identified(0, 0)
    rotation.render(0)
    provider.game = _identified(3, 0, abbrs=abbrs, ids=ids, id=None, kickoff=None)
    rotation.render(1)
    assert not rotation.celebrating
    provider.game = _identified(0, 0)
    rotation.render(2)
    assert not rotation.celebrating


@pytest.mark.parametrize(
    ("abbrs", "ids", "kickoff"),
    [
        ((None, "DAL"), (None, None), None),
        ((None, None), (None, "6"), None),
        ((None, None), ("21", None), None),
        ((None, None), (None, None), NOW),
    ],
)
@pytest.mark.parametrize("mid_score", [(0, 0), (3, 0)])
@pytest.mark.parametrize("final_state", ["in", "post"])
def test_an_unconfirmed_compatible_poll_preserves_the_score_baseline(
    abbrs, ids, kickoff, mid_score, final_state
):
    rotation, provider = _scoring_rotation()
    provider.game = _identified(0, 0)
    confirmed = rotation.render(0).tobytes()
    provider.game = _identified(
        *mid_score, abbrs=abbrs, ids=ids, id=None, kickoff=kickoff
    )
    mid = rotation.render(1).tobytes()
    assert not rotation.celebrating
    # Team names are not restored onto the unconfirmed snapshot.
    assert mid != confirmed
    provider.game = _identified(3, 0, state=final_state)
    frame = rotation.render(2)
    assert rotation.celebrating
    assert frame.tobytes() == Celebration("fg", 32, 16, OURS).draw(0).tobytes()


# Only the favorite is named: nothing else says which matchup it is.
_ONLY_PHI = {"abbrs": ("PHI", None), "id": None, "kickoff": None}


@pytest.mark.parametrize("mid_state", ["in", "post"])
@pytest.mark.parametrize("final_state", ["in", "post"])
def test_an_unconfirmed_favorite_read_does_not_change_the_tracked_identity(
    mid_state, final_state
):
    rotation, provider = _scoring_rotation()
    provider.game = _identified(0, 0, ids=("21", None))
    rotation.render(0)
    # NYG's competitor id, on a read that may not be of this game.
    provider.game = _identified(0, 0, ids=("21", "19"), state=mid_state, **_ONLY_PHI)
    rotation.render(1)
    provider.game = _identified(3, 0, state=final_state)
    frame = rotation.render(2)
    assert rotation.celebrating
    assert frame.tobytes() == Celebration("fg", 32, 16, OURS).draw(0).tobytes()


@pytest.mark.parametrize("state", ["in", "post"])
def test_an_unconfirmed_favorite_read_celebrates_nothing(state):
    rotation, provider = _scoring_rotation()
    provider.game = _identified(0, 0)
    rotation.render(0)
    provider.game = _identified(0, 0, ids=(None, "6"), **_ONLY_IDS, kickoff=None)
    rotation.render(1)
    provider.game = _identified(3, 0, ids=(None, None), state=state, **_ONLY_PHI)
    rotation.render(2)
    assert not rotation.celebrating
    provider.game = _identified(0, 0)
    rotation.render(3)
    assert not rotation.celebrating


@pytest.mark.parametrize("final_state", ["in", "post"])
def test_a_feed_that_only_ever_names_the_favorite_still_celebrates(final_state):
    rotation, provider = _scoring_rotation()
    provider.game = _identified(0, 0, ids=(None, None), **_ONLY_PHI)
    rotation.render(0)
    provider.game = _identified(3, 0, ids=(None, None), state=final_state, **_ONLY_PHI)
    rotation.render(1)
    assert rotation.celebrating


@pytest.mark.parametrize(
    ("stale", "mid_game"),
    [
        (
            True,
            _identified(
                0, 0, abbrs=(None, "DAL"), ids=(None, None), id=None, kickoff=None
            ),
        ),
        (
            False,
            _identified(
                0, 0, abbrs=(None, "DAL"), ids=("19", "6"), id=None, kickoff=None
            ),
        ),
        (
            False,
            _identified(
                0,
                0,
                abbrs=(None, "DAL"),
                ids=(None, None),
                id=None,
                kickoff=None,
                state="pre",
            ),
        ),
        (
            False,
            _identified(
                0, 0, abbrs=(None, None), ids=(None, None), id=None, kickoff=None
            ),
        ),
        (False, OTHER_GAME),
    ],
    ids=["stale", "conflicting-id", "pregame", "anonymous", "other-game"],
)
def test_unusable_polls_still_clear_the_score_baseline(stale, mid_game):
    rotation, provider = _scoring_rotation()
    provider.game = _identified(0, 0)
    rotation.render(0)
    provider.stale = stale
    provider.game = mid_game
    rotation.render(1)
    assert not rotation.celebrating
    provider.stale = False
    provider.game = _identified(3, 0)
    rotation.render(2)
    assert not rotation.celebrating


def test_a_competitor_id_with_matching_kickoff_keeps_the_game():
    rotation, provider = _scoring_rotation()
    provider.game = _identified(0, 0)
    rotation.render(0)
    provider.game = _identified(3, 0, **_ONLY_IDS, ids=(None, "6"), kickoff=NOW)
    rotation.render(1)
    assert rotation.celebrating


def test_other_competitor_ids_are_a_first_sight():
    watch = ScoreWatch("PHI")
    watch.update(_identified(0, 0))
    other = _identified(3, 0, ids=("19", "28"), **_ONLY_IDS, kickoff=None)
    assert watch.update(other) == []


def test_competitor_ids_are_remembered_through_a_read_without_them():
    watch = ScoreWatch("PHI")
    watch.update(_identified(0, 0))
    watch.update(_identified(0, 0, ids=(None, None)))
    other = _identified(3, 0, ids=("19", "28"), **_ONLY_IDS, kickoff=None)
    assert watch.update(other) == []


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


def test_favorite_takeover_can_start_and_end_while_the_league_is_live():
    current = {"games": [OTHER_GAME]}
    provider = SimpleNamespace(fetch=lambda: current, stale=False)
    entries = build_entries(["clock", "nfl_slate"], {}, 24, print, nfl_team="PHI")
    rotation = Rotation(
        entries, {"nfl_scoreboard": provider}, 32, 16, lambda _: NOW, print
    )
    ctx, _ = rotation.poll(0)
    slate = NflSlate().render(ctx).tobytes()
    live = NflLive("PHI")
    assert rotation.render(0).tobytes() == live.render_game(ctx, OTHER_GAME).tobytes()
    current["games"] = [GAME, OTHER_GAME]
    assert rotation.render(1).tobytes() == live.render_game(ctx, GAME).tobytes()

    final = _scored(24, 17, state="post")
    current["games"] = [final, OTHER_GAME]
    celebration = Celebration("fg", 32, 16, OURS)
    assert rotation.render(2).tobytes() == celebration.draw(0).tobytes()
    after = 2 + celebration.seconds
    assert rotation.render(after).tobytes() == live.render_game(ctx, final).tobytes()
    assert rotation.render(after + 10).tobytes() == slate
    assert (
        rotation.render(after + 15).tobytes()
        == live.render_game(ctx, OTHER_GAME).tobytes()
    )


def _league_rotation(*games, team="PHI", quiet_hours=None):
    provider = SimpleNamespace(stale=False, games=list(games))
    provider.fetch = lambda: {"games": provider.games}
    entries = build_entries(["clock"], {}, 24, print, nfl_team=team)
    return (
        Rotation(
            entries,
            {"nfl_scoreboard": provider},
            32,
            16,
            lambda _: NOW,
            print,
            quiet_hours=quiet_hours,
            eagle=True,
        ),
        provider,
        entries[0].screen,
    )


def _league_game(away, home, **changes):
    return (
        OTHER_GAME
        | {
            "away": OTHER_GAME["away"] | {"score": away},
            "home": OTHER_GAME["home"] | {"score": home},
        }
        | changes
    )


@pytest.mark.parametrize(
    ("rival_score", "rival_period", "rival_clock", "featured_wins"),
    [
        (1, 5, "0:01", True),  # margin beats quarter and time
        (0, 3, "0:01", True),  # quarter beats time
        (0, 4, "9:00", False),  # compare minutes numerically
        (0, 4, "13:00", True),
        (0, 4, None, True),
        (None, 5, "0:00", True),  # missing score does not imply a tie
    ],
)
def test_league_takeover_chooses_closest_then_latest(
    rival_score, rival_period, rival_clock, featured_wins
):
    featured = _league_game(0, 0, clock="10:00")
    rival = _scored(0, rival_score, period=rival_period, clock=rival_clock)
    rotation, _, _ = _league_rotation(rival, featured, team="SEA")
    expected = featured if featured_wins else rival
    ctx = Context(32, 16, NOW)
    screen = NflLive("SEA")
    assert rotation.render(0).tobytes() == screen.render_game(ctx, expected).tobytes()


def test_league_takeover_keeps_one_game_through_its_pages_then_repicks():
    game = _league_game(
        0, 0, yard_text="PIT 30", yard_line=70, last_play={"kind": "RUN", "yards": 4}
    )
    challenger = _scored(3, 0)
    rotation, provider, clock = _league_rotation(game, challenger, team="SEA")
    ctx = Context(32, 16, NOW)
    screen = NflLive("SEA")
    assert rotation.render(0).tobytes() == screen.render_game(ctx, game).tobytes()
    # A newer read updates the featured game, even after another ranks higher.
    game = game | {"clock": "2:30"}
    challenger = _scored(3, 3, period=5)
    provider.games = [challenger, game]
    for at in (5, 10):
        expected = screen.render_game(replace(ctx, elapsed=at), game)
        assert rotation.render(at).tobytes() == expected.tobytes()
    assert rotation.render(20).tobytes() == clock.render(ctx).tobytes()
    rotation.render(25)  # vitals
    expected = screen.render_game(ctx, challenger)
    assert rotation.render(30).tobytes() == expected.tobytes()
    assert not rotation.celebrating  # both sides differ by three across games


@pytest.mark.parametrize(("points", "label"), [(6, "TD!"), (3, "FG"), (2, "SAFETY")])
@pytest.mark.parametrize("side", ["away", "home"])
def test_league_takeover_flashes_in_the_scoring_teams_colour(points, label, side):
    game = _league_game(0, 0)
    rotation, provider, _ = _league_rotation(game)
    rotation.render(0)
    color = (180, 100, 20) if side == "away" else (40, 160, 210)
    provider.games = [game | {side: game[side] | {"score": points, "color": color}}]
    frame = rotation.render(1)
    assert rotation.celebrating
    assert frame.getpixel((0, 0)) == color
    assert rotation.render(1.25).getpixel((0, 0)) == (0, 0, 0)
    expected = Context(32, 16, NOW).canvas()
    font = NORMAL if text_width(label, NORMAL) <= 30 else SMALL
    text(expected, 16, (16 - font.height) // 2, label, font, SILVER, "center")
    assert (
        frame.crop((1, 1, 31, 15)).tobytes() == expected.crop((1, 1, 31, 15)).tobytes()
    )
    rotation.render(2.5)
    assert not rotation.celebrating


@pytest.mark.parametrize("stale", [False, True])
def test_league_takeover_leaves_no_live_screen_and_restarts_without_a_flash(stale):
    rotation, provider, clock = _league_rotation(_league_game(0, 0))
    rotation.render(0)
    provider.stale = stale
    provider.games = [
        _league_game(3 if stale else 0, 0, state="in" if stale else "post")
    ]
    ctx = Context(32, 16, NOW)
    assert rotation.render(1).tobytes() == clock.render(ctx).tobytes()
    assert not rotation.celebrating
    provider.stale = False
    game = _league_game(6, 0)
    provider.games = [game]
    assert (
        rotation.render(2).tobytes() == NflLive("PHI").render_game(ctx, game).tobytes()
    )
    assert not rotation.celebrating


def test_league_takeover_flashes_a_walk_off_then_returns_to_the_rotation():
    game = _league_game(0, 0)
    rotation, provider, clock = _league_rotation(game)
    rotation.render(0)
    provider.games = [_league_game(0, 3, state="post")]
    assert rotation.render(1).getpixel((0, 0)) == team_color(game["home"])
    assert rotation.celebrating
    assert (
        rotation.render(2.5).tobytes() == clock.render(Context(32, 16, NOW)).tobytes()
    )
    assert not rotation.celebrating


def test_league_takeover_follows_a_game_by_its_competitor_ids():
    game = _league_game(0, 0)
    game |= {
        side: game[side] | {"id": number}
        for side, number in (("away", "23"), ("home", "33"))
    }
    rotation, provider, _ = _league_rotation(game)
    rotation.render(0)
    nameless = {
        side: {"id": game[side]["id"], "score": score}
        for side, score in (("away", 3), ("home", 0))
    }
    provider.games = [game | nameless | {"id": None, "kickoff": None}]
    frame = rotation.render(1)
    assert rotation.celebrating
    assert frame.getpixel((0, 0)) == team_color(game["away"])


def test_league_takeover_cancels_a_flash_when_the_scoreboard_goes_stale():
    rotation, provider, clock = _league_rotation(_league_game(0, 0))
    rotation.render(0)
    provider.games = [_league_game(0, 3)]
    rotation.render(1)
    assert rotation.celebrating
    provider.stale = True
    assert (
        rotation.render(1.25).tobytes() == clock.render(Context(32, 16, NOW)).tobytes()
    )
    assert not rotation.celebrating


def test_league_takeover_queues_both_colours_without_flashing_in_quiet_hours():
    game = _league_game(0, 0)
    rotation, provider, _ = _league_rotation(game, quiet_hours=(time(19), time(21)))
    rotation.render(0)
    provider.games = [_league_game(3, 6)]
    for at, side in ((1, "away"), (2.5, "home")):
        frame = rotation.render(at)
        assert frame.getpixel((0, 0)) == team_color(game[side])
        assert rotation.render(at + 0.25).tobytes() == frame.tobytes()
        assert rotation.celebrating
    rotation.render(4)
    assert not rotation.celebrating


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


def test_a_recovery_after_the_stale_check_leaves_the_cache_stale():
    rotation, _ = _scoring_rotation()

    class RecoversAfterTheCheck:
        """The next look at `stale` after a read still says so, then it is over."""

        down = False
        recovering = False
        game = _scored(0, 0)

        def fetch(self):
            self.recovering = self.down
            return {"games": [self.game]}

        @property
        def stale(self):
            stale = self.down
            if self.recovering:
                self.down = self.recovering = False
                self.game = _scored(3, 0)
            return stale

    provider = rotation.providers["nfl_scoreboard"] = RecoversAfterTheCheck()
    rotation.render(0)
    provider.down = True
    rotation.render(1)
    for at in (2, 3):
        rotation.render(at)
        assert not rotation.celebrating


@pytest.mark.parametrize(
    ("partial", "full"), [((None, 21), (24, 21)), ((21, None), (21, 24))]
)
def test_a_cached_final_score_is_not_a_fresh_one(partial, full):
    rotation, provider = _scoring_rotation()
    provider.game = _scored(21, 21)
    rotation.render(0)
    provider.game = _scored(21, 21, state="post")
    rotation.render(1)
    provider.stale = True
    rotation.render(2)
    provider.stale = False
    provider.game = _scored(*partial, state="post")
    rotation.render(3)
    provider.game = _scored(*full, state="post")
    rotation.render(4)
    assert not rotation.celebrating


@pytest.mark.parametrize("tracked_id", ["eagles", None])
def test_the_final_with_the_tracked_id_beats_a_compatible_one(tracked_id):
    rotation, provider = _scoring_rotation()
    current = {"games": [_scored(21, 17, id=tracked_id)]}
    provider.fetch = lambda: current
    rotation.render(0)
    incomplete = _scored(28, 17, id=None, state="post")
    final = _scored(21, 17, state="post")
    # With no id tracked there is none to prefer: the first listed is taken.
    current["games"] = [incomplete, final] if tracked_id else [final, incomplete]
    rotation.render(1)
    assert not rotation.celebrating
    # The final takes the live screen's turn, after the clock's.
    frame = rotation.render(11)
    expected = NflLive("PHI").render_game(Context(32, 16, NOW), final)
    assert frame.tobytes() == expected.tobytes()
