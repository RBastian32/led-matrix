"""The ESPN NFL providers (SPEC §5.4). No network.

The nfl_*.json fixtures are trimmed real replies. The live scoreboards were
recorded 2026-11-27 at 14:06:42 and 14:12:20 Central (DEN @ PIT); the others
on 2026-11-26.
"""

import copy
import io
import itertools
import json
import math
import re
from dataclasses import replace
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest
from matrixd.__main__ import DEFAULT_CONFIG, build_rotation, load_settings, stream
from matrixd.celebrations import Celebration
from matrixd.providers.base import MAX_TIMEOUT_S
from matrixd.providers.nfl import (
    IDLE_POLL_S,
    LIVE_POLL_S,
    SCHEDULE_URL,
    SCOREBOARD_URL,
    STANDINGS_URL,
    nfl_providers,
)
from matrixd.render.color import ensure_visible
from matrixd.render.fonts import BIG, NORMAL, TINY
from matrixd.render.text import text, text_width
from matrixd.scheduler import Entry, Rotation, build_entries
from matrixd.screens import nfl_next
from matrixd.screens.base import Context, Screen
from matrixd.screens.clock import Clock
from matrixd.screens.nfl_live import NflLive
from matrixd.screens.nfl_next import NflNext, game_day_color, team_color
from matrixd.sim import show_window
from matrixd.transport import Transport

FIXTURES = Path(__file__).resolve().parent / "fixtures"
NAMES = ("nfl_scoreboard", "nfl_schedule", "nfl_standings")
WHITE = (255, 255, 255)
EMPTY = {
    "nfl_scoreboard": {"games": []},
    "nfl_schedule": {
        "next": None,
        "last": None,
        "bye_week": None,
        "record": None,
    },
    "nfl_standings": {"division": None, "teams": [], "records": {}},
}


def fixture(name):
    return json.loads((FIXTURES / f"{name}.json").read_text())


def inline(job):
    job()


class FakeEspn:
    """Answers each URL from its fixture; set data[name] or error to change it."""

    def __init__(self, team="PHI"):
        self.urls = {
            SCOREBOARD_URL: "nfl_scoreboard",
            SCHEDULE_URL.format(team=team): "nfl_schedule",
            STANDINGS_URL: "nfl_standings",
        }
        self.data = {name: fixture(name) for name in NAMES}
        self.error = None
        self.requests = []

    def __call__(self, url, timeout):
        self.requests.append((url, timeout))
        if self.error:
            raise self.error
        data = self.data[self.urls[url]]
        body = data if isinstance(data, bytes) else json.dumps(data).encode()
        return io.BytesIO(body)


@pytest.fixture
def espn():
    return FakeEspn()


@pytest.fixture
def providers(espn, clock):
    return nfl_providers("PHI", urlopen=espn, clock=clock, submit=inline)


def read(providers, name):
    return providers[name].fetch()


def event(data, short_name):
    return next(e for e in data["events"] if e["shortName"] == short_name)


def set_status(item, state, period=0, clock="0:00", detail=""):
    status = {
        "period": period,
        "displayClock": clock,
        "type": {"state": state, "shortDetail": detail, "completed": state == "post"},
    }
    item["status"] = status
    item["competitions"][0]["status"] = status


def live_event(period=3, clock="7:42", detail="7:42 - 3rd", **situation):
    """PHI @ DAL, derived into a live game."""
    item = event(fixture("nfl_scoreboard"), "PHI @ DAL")
    set_status(item, "in", period, clock, detail)
    item["competitions"][0]["situation"] = {
        "possession": "21",
        "downDistanceText": "3rd & 7 at DAL 14",
        "isRedZone": False,
        **situation,
    }
    return item


def scoreboard_games(espn, providers, *events):
    espn.data["nfl_scoreboard"] = {"events": list(events)}
    return read(providers, "nfl_scoreboard")["games"]


# -- scoreboard ------------------------------------------------------------


def test_scoreboard_pre_and_post_games(providers):
    games = {g["id"]: g for g in read(providers, "nfl_scoreboard")["games"]}
    assert len(games) == 4

    pre = games["401873083"]
    assert pre["state"] == "pre"
    assert pre["kickoff"] == datetime(2026, 11, 27, 20, 0, tzinfo=UTC)
    assert pre["detail"] == "11/27 - 3:00 PM EST"
    assert pre["week"] == 12
    assert pre["channel"] == "Prime Video"
    assert (pre["away"]["abbr"], pre["home"]["abbr"]) == ("DEN", "PIT")
    assert pre["home"]["color"] == ensure_visible("000000")
    assert pre["home"]["alt_color"] == ensure_visible("ffb612")
    assert pre["home"]["record"] == "6-4"
    assert pre["possession"] is None
    assert pre["down_distance"] is None
    assert pre["red_zone"] is False

    post = games["401873080"]
    assert post["state"] == "post"
    assert post["detail"] == "Final"
    assert (post["away"]["abbr"], post["away"]["score"]) == ("PHI", 39)
    assert (post["home"]["abbr"], post["home"]["score"]) == ("DAL", 38)


def test_scoreboard_live_game(espn, providers):
    [game] = scoreboard_games(espn, providers, live_event())
    assert game["state"] == "in"
    assert (game["period"], game["clock"]) == (3, "7:42")
    assert game["possession"] == "away"
    assert game["down_distance"] == "3rd & 7 at DAL 14"
    assert game["red_zone"] is False


@pytest.mark.parametrize(
    (
        "capture",
        "possession",
        "yard_text",
        "yard_line",
        "marker",
        "kind",
        "yards",
        "label",
    ),
    [
        ("nfl_live_scoreboard", "home", "DEN 46", 54, 17, "RUN", 4, "RUN +4"),
        (
            "nfl_live_away_scoreboard",
            "away",
            "DEN 5",
            95,
            3,
            "NO CATCH",
            None,
            "NO CATCH",
        ),
    ],
)
def test_captured_live_scoreboard_reaches_the_panel(
    espn,
    providers,
    capture,
    possession,
    yard_text,
    yard_line,
    marker,
    kind,
    yards,
    label,
):
    espn.data["nfl_scoreboard"] = fixture(capture)
    scoreboard = read(providers, "nfl_scoreboard")
    [game] = scoreboard["games"]
    assert (game["away"]["abbr"], game["home"]["abbr"]) == ("DEN", "PIT")
    assert game["possession"] == possession
    assert (game["away_timeouts"], game["home_timeouts"]) == (3, 3)
    assert game["yard_text"] == yard_text
    assert game["yard_line"] == yard_line
    assert game["last_play"] == {"kind": kind, "yards": yards}
    ctx = Context(32, 16, game["kickoff"], 10, nfl_scoreboard=scoreboard)
    frame = NflLive("PIT").render(ctx)
    expected = ctx.canvas()
    assert text_width(label, TINY) <= ctx.width
    assert all(char in TINY.glyphs for char in label)
    text(expected, 16, 1, yard_text, TINY, WHITE, "center")
    text(expected, 16, 9, label, TINY, WHITE, "center")
    assert frame.crop((0, 0, 32, 6)).tobytes() == expected.crop((0, 0, 32, 6)).tobytes()
    assert (
        frame.crop((0, 9, 32, 16)).tobytes() == expected.crop((0, 9, 32, 16)).tobytes()
    )
    assert frame.getpixel((marker, 7)) == WHITE


@pytest.mark.parametrize(
    ("play_type", "stat_yards", "kind", "yards", "label"),
    [
        ({"text": "Pass Reception", "abbreviation": "REC"}, 0, "PASS", 0, "PASS +0"),
        ({"text": "Rush", "abbreviation": "RUSH"}, 4, "RUN", 4, "RUN +4"),
        ({"text": "Sack"}, -13, "SACK", -13, "SACK -13"),
        ({"text": "Kickoff", "abbreviation": "K"}, 20, "KICKOFF", 20, "KICKOFF"),
        ({"abbreviation": "PUNT"}, 32, "PUNT", 32, "PUNT +32"),
        ({"abbreviation": "INT"}, "0", "TURNOVER", None, "TURNOVER"),
        ({"text": "Fumble Recovery (Opponent)"}, 0, "TURNOVER", None, "TURNOVER"),
        ({"text": "Fumble", "abbreviation": "FUM"}, 0, "FUMBLE", None, "FUMBLE"),
        ({"text": "No Play"}, None, "NO PLAY", None, "NO PLAY"),
        ({"text": "Penalty"}, None, "PENALTY", None, "PENALTY"),
        ({"text": "Timeout"}, None, "TIMEOUT", None, "TIMEOUT"),
    ],
)
def test_last_play_labels_on_the_live_panel(
    espn, providers, play_type, stat_yards, kind, yards, label
):
    item = live_event(lastPlay={"type": play_type, "statYardage": stat_yards})
    [game] = scoreboard_games(espn, providers, item)
    assert game["last_play"] == {"kind": kind, "yards": yards}
    ctx = Context(32, 16, game["kickoff"], 10, nfl_scoreboard={"games": [game]})
    assert text_width(label, TINY) <= ctx.width
    assert all(char in TINY.glyphs for char in label)
    expected = ctx.canvas()
    text(expected, 16, 9, label, TINY, WHITE, "center")
    assert NflLive("PHI").render(ctx).tobytes() == expected.tobytes()


@pytest.mark.parametrize(
    "play_type",
    [
        {"text": "Official Timeout", "abbreviation": "Off TO"},
        {"text": "Official Timeout", "abbreviation": "TIMEOUT"},
        {"text": "Timeout", "abbreviation": "Off TO"},
        {"abbreviation": "Off TO"},
        {"text": "End Period", "abbreviation": "EP"},
        {"abbreviation": "XYZ"},
    ],
)
@pytest.mark.parametrize("yard_text", [None, "50"])
def test_hidden_last_play_keeps_the_field_page_only_with_other_details(
    espn, providers, play_type, yard_text
):
    item = live_event(
        possessionText=yard_text, lastPlay={"type": play_type, "statYardage": 0}
    )
    [game] = scoreboard_games(espn, providers, item)
    assert game["last_play"] is None
    ctx = Context(32, 16, game["kickoff"], 10, nfl_scoreboard={"games": [game]})
    live = NflLive("PHI")
    if yard_text:
        expected = ctx.canvas()
        text(expected, 16, 1, yard_text, TINY, WHITE, "center")
    else:
        expected = live.render(replace(ctx, elapsed=0))
    assert live.render(ctx).tobytes() == expected.tobytes()


@pytest.mark.parametrize(
    ("situation", "expected"),
    [
        ({}, (None, None, None, None, None)),
        (
            {"awayTimeouts": 0, "yardLine": 0, "lastPlay": {"type": {"text": "Sack"}}},
            (0, None, None, 0, {"kind": "SACK", "yards": None}),
        ),
        (
            {
                "awayTimeouts": False,
                "homeTimeouts": 4,
                "yardLine": 101,
                "possessionText": "unknown",
                "lastPlay": {"statYardage": 6},
            },
            (None, None, None, None, None),
        ),
        (
            {
                "homeTimeouts": "2",
                "awayTimeouts": -1,
                "possessionText": "50",
                "yardLine": 50.5,
                "lastPlay": {"type": {"abbreviation": "PUNT"}, "statYardage": "bad"},
            },
            (None, 2, "50", None, {"kind": "PUNT", "yards": None}),
        ),
    ],
)
def test_scoreboard_live_detail_fields_are_independent(
    espn, providers, situation, expected
):
    item = event(fixture("nfl_live_scoreboard"), "DEN @ PIT")
    item["competitions"][0]["situation"] = situation
    [game] = scoreboard_games(espn, providers, item)
    keys = ("away_timeouts", "home_timeouts", "yard_text", "yard_line", "last_play")
    assert tuple(game[key] for key in keys) == expected


def test_scoreboard_red_zone(espn, providers):
    item = live_event(possession="6", isRedZone=True)
    [game] = scoreboard_games(espn, providers, item)
    assert game["possession"] == "home"
    assert game["red_zone"] is True


def test_scoreboard_overtime(espn, providers):
    item = live_event(period=5, clock="8:12", detail="8:12 - OT")
    [game] = scoreboard_games(espn, providers, item)
    assert (game["period"], game["clock"], game["detail"]) == (5, "8:12", "8:12 - OT")


def test_scoreboard_live_game_without_a_situation(espn, providers):
    item = live_event(detail="Halftime")
    del item["competitions"][0]["situation"]
    [game] = scoreboard_games(espn, providers, item)
    assert game["detail"] == "Halftime"
    assert (game["possession"], game["down_distance"]) == (None, None)
    assert game["red_zone"] is False


def test_scoreboard_with_no_games(espn, providers):
    assert scoreboard_games(espn, providers) == []
    assert not providers["nfl_scoreboard"].stale


def test_scoreboard_event_with_every_field_missing(espn, providers):
    [game] = scoreboard_games(espn, providers, {"competitions": [{}]})
    side = {
        "id": None,
        "abbr": None,
        "score": None,
        "color": None,
        "alt_color": None,
        "record": None,
    }
    assert game == {
        "id": None,
        "kickoff": None,
        "state": None,
        "period": None,
        "clock": None,
        "detail": None,
        "week": None,
        "channel": None,
        "home": side,
        "away": side,
        "possession": None,
        "down_distance": None,
        "red_zone": False,
        "home_timeouts": None,
        "away_timeouts": None,
        "yard_text": None,
        "yard_line": None,
        "last_play": None,
    }


@pytest.mark.parametrize("junk", [None, 5, "x", [], [None], {}, True])
def test_scoreboard_malformed_fields(espn, providers, junk):
    item = live_event()
    item["date"] = junk
    item["status"] = junk
    comp = item["competitions"][0]
    comp["status"] = junk
    comp["situation"] = junk
    comp["broadcasts"] = [junk, {"names": junk, "media": junk}, {"names": [" "]}]
    item["week"] = junk
    for competitor in comp["competitors"]:
        competitor["score"] = junk
        competitor["records"] = junk
        competitor["team"]["color"] = junk
        competitor["team"]["abbreviation"] = None if junk == "x" else junk
    broken = {"competitions": junk}
    games = scoreboard_games(espn, providers, junk, broken, item)
    assert not providers["nfl_scoreboard"].stale
    game = games[-1]
    assert (game["kickoff"], game["state"], game["period"]) == (None, None, None)
    assert game["home"]["color"] is None
    assert game["home"]["abbr"] is None
    assert game["home"]["record"] is None
    assert game["week"] is None
    assert game["channel"] is None


@pytest.mark.parametrize("score", ["-", "", "²", {"value": float("inf")}])
def test_scoreboard_bad_score_is_unknown(espn, providers, score):
    item = live_event()
    for competitor in item["competitions"][0]["competitors"]:
        competitor["score"] = score
    [game] = scoreboard_games(espn, providers, item)
    assert game["home"]["score"] is None


# -- schedule --------------------------------------------------------------


def test_schedule_next_and_last(providers):
    value = read(providers, "nfl_schedule")
    assert value["record"] == "4-7"
    assert value["bye_week"] == 10

    upcoming = value["next"]
    assert upcoming["state"] == "pre"
    assert upcoming["kickoff"] == datetime(2026, 12, 6, 21, 5, tzinfo=UTC)
    assert (upcoming["away"]["abbr"], upcoming["home"]["abbr"]) == ("PHI", "ARI")
    assert upcoming["away"]["score"] is None
    assert upcoming["channel"] == "FOX"

    last = value["last"]
    assert last["state"] == "post"
    assert (last["away"]["abbr"], last["away"]["score"]) == ("PHI", 39)
    assert (last["home"]["abbr"], last["home"]["score"]) == ("DAL", 38)
    assert last["away"]["record"] == "4-7"
    assert last["week"] == 12
    assert last["channel"] is None


def test_schedule_keeps_a_single_result_without_a_date(espn, providers):
    item = event(espn.data["nfl_schedule"], "PHI @ DAL")
    del item["date"]
    del item["week"]
    espn.data["nfl_schedule"]["events"] = [item]
    last = read(providers, "nfl_schedule")["last"]
    assert last["kickoff"] is None
    assert last["week"] is None
    assert last["away"]["score"] == 39


def test_schedule_order_does_not_matter(espn, providers):
    espn.data["nfl_schedule"]["events"].reverse()
    value = read(providers, "nfl_schedule")
    assert value["next"]["home"]["abbr"] == "ARI"
    assert value["last"]["home"]["abbr"] == "DAL"


def test_schedule_in_the_bye_week_skips_to_the_next_game(espn, providers):
    data = espn.data["nfl_schedule"]
    # As it was during week 10: nothing after week 9 had been played.
    for item in data["events"]:
        if item["week"]["number"] > 9:
            set_status(item, "pre")
    value = read(providers, "nfl_schedule")
    assert value["bye_week"] == 10
    assert value["next"]["home"]["abbr"] == "PHI"  # week 11, against PIT
    assert value["next"]["away"]["abbr"] == "PIT"
    assert value["last"]["home"]["abbr"] == "PHI"  # week 9, against NYG


def test_schedule_with_no_next_game(espn, providers):
    data = espn.data["nfl_schedule"]
    data["events"] = [
        e for e in data["events"] if e["competitions"][0]["status"]["type"]["completed"]
    ]
    value = read(providers, "nfl_schedule")
    assert value["next"] is None
    assert value["last"]
    assert not providers["nfl_schedule"].stale


def test_schedule_game_that_was_not_played_is_neither(espn, providers):
    data = espn.data["nfl_schedule"]
    postponed = data["events"][-1]
    set_status(postponed, "post")
    postponed["competitions"][0]["status"]["type"]["completed"] = False
    data["events"] = [postponed]
    value = read(providers, "nfl_schedule")
    assert (value["next"], value["last"]) == (None, None)


@pytest.mark.parametrize("junk", [None, 5, "x", [], True])
def test_schedule_malformed_fields(espn, providers, junk):
    espn.data["nfl_schedule"] = {
        "team": junk,
        "byeWeek": junk if junk != 5 else None,
        "events": [junk, {}, {"competitions": junk}, {"competitions": [{}]}],
    }
    assert read(providers, "nfl_schedule") == EMPTY["nfl_schedule"]
    assert not providers["nfl_schedule"].stale


# -- standings -------------------------------------------------------------


def test_standings_sorts_the_favorites_division(providers):
    value = read(providers, "nfl_standings")
    assert value["division"] == "NFC East"
    assert [t["abbr"] for t in value["teams"]] == ["NYG", "WSH", "DAL", "PHI"]
    assert value["teams"][-1] == {
        "abbr": "PHI",
        "wins": 4,
        "losses": 7,
        "ties": 0,
        "record": "4-7",
        "division_record": None,
        "games_behind": None,
        "point_differential": None,
        "streak": "W1",
        "color": None,
        "alt_color": None,
    }
    assert value["records"]["BUF"] == "10-1"  # every team, for opponents
    assert value["teams"][0]["streak"] is None


def test_standings_reads_optional_detail_stats(espn, providers):
    division = espn.data["nfl_standings"]["children"][1]["children"][0]
    division["standings"]["entries"][0]["stats"] += [
        {"name": "divisionRecord", "value": 0.0, "displayValue": "2-1-1"},
        {"name": "gamesBehind", "value": 0.0, "displayValue": "-"},
        {"name": "pointDifferential", "value": 108.0, "displayValue": "+108"},
    ]
    division["standings"]["entries"][1]["stats"] += [
        {"name": "divisionRecord", "value": 0.0},
        {"name": "gamesBehind", "value": 2.5, "displayValue": "2.5"},
        {"name": "pointDifferential", "value": -132.0, "displayValue": "-132"},
    ]
    division["standings"]["entries"][2]["stats"] += [
        {"name": "divisionRecord", "displayValue": "unknown"},
        {"name": "gamesBehind", "displayValue": {}},
        {"name": "pointDifferential", "value": 0.0, "displayValue": "0"},
    ]
    teams = read(providers, "nfl_standings")["teams"]
    assert [
        (
            team["abbr"],
            team["division_record"],
            team["games_behind"],
            team["point_differential"],
        )
        for team in teams
    ] == [
        ("NYG", "2-1-1", "-", "+108"),
        ("WSH", None, "2.5", "-132"),
        ("DAL", None, None, "0"),
        ("PHI", None, None, None),
    ]


def test_standings_finds_the_division_from_the_data(clock, espn):
    value = read(
        nfl_providers("NYJ", urlopen=espn, clock=clock, submit=inline),
        "nfl_standings",
    )
    assert value["division"] == "AFC East"
    assert "NYJ" in [t["abbr"] for t in value["teams"]]


def test_standings_without_seeds_sorts_by_win_percentage(espn, providers):
    for conference in espn.data["nfl_standings"]["children"]:
        for division in conference["children"]:
            for entry in division["standings"]["entries"]:
                entry["stats"] = [
                    s for s in entry["stats"] if s["name"] != "playoffSeed"
                ]
    teams = read(providers, "nfl_standings")["teams"]
    assert [t["abbr"] for t in teams] == ["NYG", "WSH", "DAL", "PHI"]


@pytest.mark.parametrize("junk", [None, 5, "x", [], True])
def test_standings_malformed_fields(espn, providers, junk):
    entries = [
        junk,
        {"team": junk},
        {"team": {"abbreviation": "PHI"}, "stats": junk},
        {"team": {"abbreviation": "DAL"}, "stats": [junk, {"name": "wins"}]},
    ]
    espn.data["nfl_standings"] = {
        "children": [
            junk,
            {"standings": {"entries": entries}, "name": None if junk == "x" else junk},
        ]
    }
    value = read(providers, "nfl_standings")
    assert not providers["nfl_standings"].stale
    assert value["division"] is None
    assert [t["abbr"] for t in value["teams"]] == ["DAL", "PHI"]
    assert value["teams"][0]["wins"] is None
    assert value["records"] == {}


# -- colours ---------------------------------------------------------------


def test_colours_seen_on_the_scoreboard_fill_in_the_others(providers):
    assert read(providers, "nfl_schedule")["next"]["home"]["color"] is None
    read(providers, "nfl_scoreboard")

    sides = {
        side["abbr"]: side
        for game in read(providers, "nfl_scoreboard")["games"]
        for side in (game["home"], game["away"])
    }
    arizona = read(providers, "nfl_schedule")["next"]["home"]
    assert arizona["color"] == sides["ARI"]["color"] != WHITE
    assert arizona["alt_color"] == sides["ARI"]["alt_color"]

    teams = {t["abbr"]: t for t in read(providers, "nfl_standings")["teams"]}
    assert teams["DAL"]["color"] == sides["DAL"]["color"] != WHITE


def test_schedule_gives_the_favorites_colour(providers):
    teams = {t["abbr"]: t for t in read(providers, "nfl_standings")["teams"]}
    assert teams["PHI"]["color"] is None
    colour = ensure_visible("06424d")
    assert read(providers, "nfl_schedule")["next"]["away"]["color"] == colour
    teams = {t["abbr"]: t for t in read(providers, "nfl_standings")["teams"]}
    assert teams["PHI"]["color"] == colour


def test_a_partial_reply_does_not_hide_the_other_colour(espn, providers):
    for item in espn.data["nfl_scoreboard"]["events"]:
        for competitor in item["competitions"][0]["competitors"]:
            if competitor["team"]["abbreviation"] == "PHI":
                del competitor["team"]["color"]
                competitor["team"]["alternateColor"] = "a5acaf"
    read(providers, "nfl_scoreboard")
    away = read(providers, "nfl_schedule")["next"]["away"]
    assert away["color"] == ensure_visible("06424d")
    assert away["alt_color"] == ensure_visible("a5acaf")


def test_an_explicit_white_scoreboard_colour_is_preserved(espn, providers):
    for item in espn.data["nfl_scoreboard"]["events"]:
        for competitor in item["competitions"][0]["competitors"]:
            if competitor["team"]["abbreviation"] == "PHI":
                competitor["team"]["color"] = "ffffff"
    read(providers, "nfl_scoreboard")
    away = read(providers, "nfl_schedule")["next"]["away"]
    assert away["color"] == WHITE


def set_team_colour(espn, abbr, colour):
    """Sets `abbr`'s colour in the scoreboard reply, or omits it for None."""
    for item in espn.data["nfl_scoreboard"]["events"]:
        for competitor in item["competitions"][0]["competitors"]:
            team = competitor["team"]
            if team["abbreviation"] == abbr:
                team.pop("color", None)
                if colour:
                    team["color"] = colour


def scoreboard_colour(providers, abbr):
    return next(
        side["color"]
        for game in read(providers, "nfl_scoreboard")["games"]
        for side in (game["home"], game["away"])
        if side["abbr"] == abbr
    )


@pytest.mark.parametrize(
    ("later", "expected"),
    [(None, "1234d0"), ("ffffff", "ffffff"), ("d01234", "d01234")],
)
def test_a_reply_without_a_colour_keeps_the_one_seen_before(
    espn, providers, clock, later, expected
):
    set_team_colour(espn, "DAL", "1234d0")
    assert scoreboard_colour(providers, "DAL") == ensure_visible("1234d0")
    set_team_colour(espn, "DAL", later)
    clock.now += IDLE_POLL_S
    assert scoreboard_colour(providers, "DAL") == ensure_visible(expected)


def test_the_scoreboard_takes_a_colour_from_the_schedule(espn, providers):
    set_team_colour(espn, "PHI", None)
    read(providers, "nfl_schedule")
    assert scoreboard_colour(providers, "PHI") == ensure_visible("06424d")


def test_the_takeover_uses_the_colour_an_earlier_reply_gave(espn, clock):
    providers = nfl_providers("DAL", urlopen=espn, clock=clock, submit=inline)
    item = live_event()
    espn.data["nfl_scoreboard"] = {"events": [item]}
    home = next(
        c for c in item["competitions"][0]["competitors"] if c["homeAway"] == "home"
    )
    assert home["team"]["abbreviation"] == "DAL"
    set_team_colour(espn, "DAL", "1234d0")
    home["score"] = "0"
    settings = load_settings(DEFAULT_CONFIG) | {
        "nfl_team": "DAL",
        "nfl_color": None,
        "eagle": False,
        "quiet_hours": None,
    }
    scoreboard = {"nfl_scoreboard": providers["nfl_scoreboard"]}
    rotation = build_rotation(settings, 32, 16, scoreboard, lambda elapsed: START)
    rotation.render(0)

    set_team_colour(espn, "DAL", None)
    home["score"] = "6"
    clock.now += LIVE_POLL_S
    frame = rotation.render(1)
    assert rotation.celebrating
    expected = Celebration("td", 32, 16, ensure_visible("1234d0"))
    assert frame.tobytes() == expected.draw(0).tobytes()


def test_a_timed_out_poll_does_not_poison_the_colour_cache(espn, clock):
    slow = False

    def urlopen(url, timeout):
        if slow:
            clock.now += MAX_TIMEOUT_S + 1
        return espn(url, timeout)

    providers = nfl_providers("DAL", urlopen=urlopen, clock=clock, submit=inline)
    item = live_event()
    espn.data["nfl_scoreboard"] = {"events": [item]}
    home = next(
        c for c in item["competitions"][0]["competitors"] if c["homeAway"] == "home"
    )
    set_team_colour(espn, "DAL", "ffffff")
    home["score"] = "0"
    settings = load_settings(DEFAULT_CONFIG) | {
        "nfl_team": "DAL",
        "nfl_color": None,
        "eagle": False,
        "quiet_hours": None,
    }
    scoreboard = {"nfl_scoreboard": providers["nfl_scoreboard"]}
    rotation = build_rotation(settings, 32, 16, scoreboard, lambda elapsed: START)
    rotation.render(0)
    assert not providers["nfl_scoreboard"].stale

    # A timed-out poll supplies blue; Provider rejects it, so white stays cached.
    set_team_colour(espn, "DAL", "1234d0")
    slow = True
    clock.now += LIVE_POLL_S
    providers["nfl_scoreboard"].fetch()
    assert providers["nfl_scoreboard"].stale

    # The next valid reply omits colour and scores a touchdown: flash white.
    slow = False
    set_team_colour(espn, "DAL", None)
    home["score"] = "6"
    clock.now += 2 * LIVE_POLL_S
    frame = rotation.render(1)
    assert rotation.celebrating
    assert frame.tobytes() == Celebration("td", 32, 16, WHITE).draw(0).tobytes()


@pytest.mark.parametrize("keep_team_id", [True, False])
def test_the_takeover_uses_cached_colour_when_abbr_and_colour_are_missing(
    espn, clock, keep_team_id
):
    providers = nfl_providers("DAL", urlopen=espn, clock=clock, submit=inline)
    item = live_event()
    espn.data["nfl_scoreboard"] = {"events": [item]}
    home = next(
        c for c in item["competitions"][0]["competitors"] if c["homeAway"] == "home"
    )
    espn_blue = ensure_visible("153cee")
    assert espn_blue == (21, 60, 238)
    assert espn_blue != team_color({"abbr": "DAL"})
    set_team_colour(espn, "DAL", "153cee")
    home["score"] = "0"
    settings = load_settings(DEFAULT_CONFIG) | {
        "nfl_team": "DAL",
        "nfl_color": None,
        "eagle": False,
        "quiet_hours": None,
    }
    scoreboard = {"nfl_scoreboard": providers["nfl_scoreboard"]}
    rotation = build_rotation(settings, 32, 16, scoreboard, lambda elapsed: START)
    rotation.render(0)

    home["team"].pop("color", None)
    home["team"].pop("abbreviation", None)
    if not keep_team_id:
        home.pop("id", None)
        home["team"].pop("id", None)
    home["score"] = "6"
    clock.now += LIVE_POLL_S
    frame = rotation.render(1)
    assert rotation.celebrating
    assert frame.tobytes() == Celebration("td", 32, 16, espn_blue).draw(0).tobytes()
    if keep_team_id:
        assert (
            providers["nfl_scoreboard"].fetch()["games"][0]["home"]["color"]
            == espn_blue
        )


def test_explicit_colours_are_not_overwritten_when_filling_missing_ones(
    espn, providers
):
    first = live_event()
    second = copy.deepcopy(first)
    third = copy.deepcopy(first)
    second["id"] = "401873081"
    third["id"] = "401873082"

    def set_home_colour(item, colour):
        home = next(
            c for c in item["competitions"][0]["competitors"] if c["homeAway"] == "home"
        )
        home["team"].pop("color", None)
        if colour is not None:
            home["team"]["color"] = colour

    set_home_colour(first, "ffffff")
    set_home_colour(second, "153cee")
    set_home_colour(third, None)
    games = scoreboard_games(espn, providers, first, second, third)
    assert [game["home"]["color"] for game in games] == [
        WHITE,
        ensure_visible("153cee"),
        ensure_visible("153cee"),
    ]


# -- screens ---------------------------------------------------------------


def test_the_rotation_gives_screens_the_data_and_stale_flags(clock, espn, providers):
    seen = []

    class Fake(Screen):
        def render(self, ctx):
            seen.append(ctx)
            return ctx.canvas()

    rotation = Rotation(
        [Entry("fake", Fake(), lambda ctx: 10, NAMES)],
        providers,
        64,
        32,
        lambda elapsed: datetime(2026, 11, 26, tzinfo=UTC),
        pytest.fail,
    )
    rotation.render(0.0)
    ctx = seen[-1]
    assert ctx.nfl_scoreboard["games"]
    assert ctx.nfl_schedule["next"]
    assert ctx.nfl_standings["division"] == "NFC East"
    assert not any(getattr(ctx, f"{name}_stale") for name in NAMES)

    espn.error = OSError("offline")
    clock.now += IDLE_POLL_S
    rotation.render(1.0)
    assert all(getattr(seen[-1], f"{name}_stale") for name in NAMES)


# -- polling and failures --------------------------------------------------


def test_requests_have_a_timeout_and_no_key(espn, providers):
    for name in NAMES:
        read(providers, name)
    assert [url for url, _ in espn.requests] == list(espn.urls)
    assert all(timeout <= MAX_TIMEOUT_S for _, timeout in espn.requests)


def test_scoreboard_poll_interval_switches(clock, espn, providers):
    provider = providers["nfl_scoreboard"]

    def reads_after(seconds):
        before = len(espn.requests)
        clock.now += seconds - 1
        provider.fetch()
        assert len(espn.requests) == before
        clock.now += 1
        provider.fetch()
        assert len(espn.requests) == before + 1

    assert (LIVE_POLL_S, IDLE_POLL_S) == (30, 15 * 60)
    provider.fetch()  # no game live
    espn.data["nfl_scoreboard"] = {"events": [live_event()]}
    reads_after(IDLE_POLL_S)
    reads_after(LIVE_POLL_S)
    espn.data["nfl_scoreboard"] = {"events": []}
    reads_after(LIVE_POLL_S)
    reads_after(IDLE_POLL_S)


def test_first_failure_is_retried_soon(clock, espn, providers):
    provider = providers["nfl_scoreboard"]
    espn.error = OSError("offline")
    provider.fetch()
    espn.error = None
    clock.now += 2 * LIVE_POLL_S
    assert provider.fetch()["games"]


@pytest.mark.parametrize("name", NAMES)
def test_repeated_failures_back_off_from_the_live_interval(
    clock, espn, providers, name
):
    provider = providers[name]
    provider.fetch()  # a good read first: the scoreboard is then idle
    espn.error = OSError("offline")
    clock.now += IDLE_POLL_S
    provider.fetch()
    for wait in (60, 120, 240, 480, IDLE_POLL_S, IDLE_POLL_S):
        before = len(espn.requests)
        clock.now += wait - 1
        provider.fetch()
        assert len(espn.requests) == before
        clock.now += 1
        provider.fetch()
        assert len(espn.requests) == before + 1


@pytest.mark.parametrize("name", NAMES)
@pytest.mark.parametrize(
    "bad",
    [
        pytest.param(OSError("offline"), id="offline"),
        pytest.param(b"<html>", id="not-json"),
        pytest.param([], id="not-an-object"),
        pytest.param({}, id="empty-object"),
    ],
)
def test_failure_keeps_the_last_data_and_marks_it_stale(
    clock, espn, providers, name, bad
):
    provider = providers[name]
    assert provider.stale
    good = copy.deepcopy(provider.fetch())
    assert not provider.stale
    if isinstance(bad, Exception):
        espn.error = bad
    else:
        espn.data[name] = bad
    clock.now += IDLE_POLL_S
    assert provider.fetch() == good
    assert provider.stale


@pytest.mark.parametrize("name", NAMES)
def test_every_key_is_there_before_the_first_read(clock, espn, name):
    providers = nfl_providers("PHI", urlopen=espn, clock=clock, submit=lambda job: None)
    assert providers[name].fetch() == EMPTY[name]


@pytest.mark.parametrize("team", ["OWNER_FILL_ME", "", "../x", None])
def test_without_a_favorite_only_the_scoreboard_is_read(clock, espn, team):
    providers = nfl_providers(team, urlopen=espn, clock=clock, submit=inline)
    for name in NAMES[1:]:
        assert providers[name].fetch() == EMPTY[name]
    assert espn.requests == []
    assert providers["nfl_scoreboard"].fetch()["games"]


def test_favorite_is_not_case_sensitive(clock, espn):
    providers = nfl_providers("phi", urlopen=espn, clock=clock, submit=inline)
    assert providers["nfl_standings"].fetch()["division"] == "NFC East"


# -- everyday Eagles screen -----------------------------------------------

EASTERN = timezone(timedelta(hours=-5))
START = datetime(2026, 11, 27, 21, 5, tzinfo=EASTERN)
GREEN = (0, 200, 40)  # config.example.toml's favorite colour


@pytest.fixture
def context(providers):
    values = {name: p.fetch() for name, p in providers.items()}
    # The recorded standings are trimmed to two divisions, so add Arizona.
    values["nfl_standings"]["records"]["ARI"] = "3-8"
    return Context(32, 16, START, **values)


@pytest.mark.parametrize(
    ("elapsed", "name"),
    [
        (0, "countdown"),
        (4, "kickoff"),
        (8, "next_date"),
        (12, "records"),
        (16, "last"),
        (20, "last_scores"),
        (24, "last_season"),
        (28, "east_top"),
        (31.7, "east_middle"),
        (34, "east_bottom"),
    ],
)
def test_pages(context, elapsed, name, golden):
    frame = NflNext("PHI", color=GREEN).render(replace(context, elapsed=elapsed))
    assert frame.getbbox() is not None
    golden(frame, f"nfl_{name}")


def test_bye_and_missing_data(context, golden):
    schedule = context.nfl_schedule | {"next": None, "bye_week": 10}
    bye = replace(context, nfl_schedule=schedule)
    screen = NflNext("PHI", page_seconds=2, color=GREEN)
    # Three result pages, then the standings: two holds and 18 steps of 1 px.
    standings = 2 + 17 * 0.2 + 2
    assert screen.seconds(bye) == pytest.approx(6 + standings)
    golden(screen.render(bye), "nfl_bye")
    assert not screen.is_relevant(
        replace(bye, nfl_schedule_stale=True, nfl_standings_stale=True)
    )
    assert screen.seconds(replace(context, nfl_schedule_stale=True)) == (
        pytest.approx(standings)
    )
    assert screen.seconds(replace(context, nfl_standings_stale=True)) == 14
    assert screen.seconds(context) == pytest.approx(14 + standings)


def test_detail_pages_omit_missing_channel_week_and_streak(espn, providers, golden):
    schedule = espn.data["nfl_schedule"]
    del event(schedule, "PHI @ ARI")["competitions"][0]["broadcasts"]
    del event(schedule, "PHI @ DAL")["week"]
    entries = espn.data["nfl_standings"]["children"][1]["children"][0]["standings"][
        "entries"
    ]
    for entry in entries:
        entry["stats"] = [stat for stat in entry["stats"] if stat["name"] != "streak"]
    ctx = Context(32, 16, START, **{name: p.fetch() for name, p in providers.items()})
    assert ctx.nfl_schedule["next"]["channel"] is None
    assert ctx.nfl_schedule["last"]["week"] is None
    assert ctx.nfl_standings["teams"][-1]["streak"] is None

    screen = NflNext("PHI")
    for elapsed, name, missing_area in (
        (8, "next_date_no_channel", (0, 10, 32, 16)),
        (16, "last_no_week", (9, 0, 32, 9)),
        (24, "last_no_streak", (0, 10, 32, 16)),
    ):
        frame = screen.render(replace(ctx, elapsed=elapsed))
        assert frame.getbbox() is not None
        assert frame.crop(missing_area).getbbox() is None
        golden(frame, f"nfl_{name}")


def test_last_scores_use_team_colors(context):
    ctx = replace(context, elapsed=20)
    last = ctx.nfl_schedule["last"]
    expected = ctx.canvas()
    for y, abbr, score, color in (
        (1, "PHI", "39", GREEN),
        (10, "DAL", "38", last["home"]["color"]),
    ):
        text(expected, 0, y, abbr, TINY, color, "left")
        text(expected, 31, y, score, TINY, color, "right")
    assert NflNext("PHI", color=GREEN).render(ctx).tobytes() == expected.tobytes()


def test_channel_falls_back_to_a_fresh_scoreboard_match(espn, providers):
    schedule = espn.data["nfl_schedule"]
    upcoming = event(schedule, "PHI @ ARI")
    del upcoming["competitions"][0]["broadcasts"]
    scoreboard = espn.data["nfl_scoreboard"]
    event(scoreboard, "DEN @ PIT")["id"] = upcoming["id"]
    ctx = Context(32, 16, START, **{name: p.fetch() for name, p in providers.items()})
    screen = NflNext("PHI")
    ctx = replace(ctx, elapsed=8)
    expected = ctx.canvas()
    text(expected, 16, 1, "12/6", NORMAL, WHITE, "center")
    without_channel = expected.tobytes()
    text(expected, 16, 10, "PRIME", TINY, WHITE, "center")
    assert screen.render(ctx).tobytes() == expected.tobytes()
    assert (
        screen.render(replace(ctx, nfl_scoreboard_stale=True)).tobytes()
        == without_channel
    )


def test_game_day_is_local_and_continues_after_final(context, golden):
    kickoff = context.nfl_schedule["next"]["kickoff"].astimezone(EASTERN)
    morning = replace(context, now=kickoff.replace(hour=0, minute=0, second=30))
    golden(Clock("PHI", GREEN).render(morning), "clock_eagles_game_day")
    golden(NflNext("PHI", color=GREEN).render(morning), "nfl_game_day")
    final = replace(morning, nfl_schedule={"last": context.nfl_schedule["next"]})
    assert (
        Clock("PHI", GREEN).render(final).tobytes()
        == Clock("PHI", GREEN).render(morning).tobytes()
    )
    previous = replace(morning, now=morning.now - timedelta(hours=1))
    assert (
        Clock("PHI", GREEN).render(previous).tobytes()
        == Clock().render(previous).tobytes()
    )
    late = kickoff.replace(hour=20, minute=30).astimezone(UTC)
    schedule = {"next": {"kickoff": late}}
    assert late.date() != morning.now.date()
    offline = replace(morning, nfl_schedule=schedule, nfl_schedule_stale=True)
    assert (
        Clock("PHI", GREEN).render(offline).tobytes()
        == Clock("PHI", GREEN).render(morning).tobytes()
    )


def test_long_pages_fit(context, monkeypatch, golden):
    game = context.nfl_schedule["next"]
    game["away"].update(abbr="LONG", record="10-6-1")
    game["home"].update(abbr="PHI", record="11-5-1")
    game["channel"] = "NFL Network"
    kickoff = datetime(2026, 12, 31, 10, 15, tzinfo=EASTERN)
    game["kickoff"] = kickoff
    context.nfl_schedule["record"] = "11-5-1"
    last = context.nfl_schedule["last"]
    last.update(kickoff=kickoff.replace(hour=21).astimezone(UTC), week=18)
    last["home"].update(abbr="LONG", score=100)
    last["away"]["score"] = 101
    teams = context.nfl_standings["teams"]
    records = {"NYG": "10-6-1", "WSH": "10-5-1", "DAL": "10-7", "PHI": "14-3"}
    for team in teams:
        team["record"] = records[team["abbr"]]
        if team["abbr"] == "PHI":
            team["streak"] = "W17"

    draw = nfl_next.text
    rendered = []

    def check_text(canvas, x, y, label, font, color, align):
        width = text_width(label, font)
        left = {"left": x, "center": x - width // 2, "right": x - width + 1}[align]
        assert 0 <= left <= left + width <= canvas.width
        assert 0 <= y <= y + font.height <= canvas.height
        assert all(char in font.glyphs for char in label)
        rendered.append((x, y, label, font, align))
        draw(canvas, x, y, label, font, color, align)

    monkeypatch.setattr(nfl_next, "text", check_text)
    screen = NflNext("PHI", color=GREEN)

    def check_frame(elapsed, labels, now=None):
        rendered.clear()
        frame = screen.render(replace(context, elapsed=elapsed, now=now or context.now))
        assert [label for _, _, label, _, _ in rendered] == labels
        return frame

    def check_rows(elapsed, rows, ys=(1, 10)):
        check_frame(elapsed, [part for row in rows for part in row])
        for (abbr, record), y, left, right in zip(
            rows, ys, rendered[::2], rendered[1::2], strict=False
        ):
            assert left == (0, y, abbr, TINY, "left")
            assert right == (31, y, record, TINY, "right")
            assert 32 - text_width(record, TINY) - text_width(abbr, TINY) >= 2

    def check_compact_rows(elapsed, rows, ys=(1, 10)):
        rendered.clear()
        frame = screen.render(replace(context, elapsed=elapsed))
        assert {item[1] for item in rendered} == set(ys)
        for (abbr, record), y in zip(rows, ys, strict=True):
            items = [item for item in rendered if item[1] == y]
            assert items[0] == (0, y, abbr, TINY, "left")
            parts = items[1:]
            assert "".join(label for _, _, label, _, _ in parts) == record
            assert parts[0][0] - text_width(abbr, TINY) >= 2
            x = parts[0][0]
            for px, _, label, font, align in parts:
                assert align == "left"
                assert px == x
                assert font.width == (1 if label == "-" else TINY.width)
                x += text_width(label, font) + 1
            assert x - 1 == 32
        return frame

    check_frame(0, ["VS LONG", "12D23H"], kickoff - timedelta(days=12, hours=23))
    check_frame(0, ["VS LONG", "23H59M"], kickoff - timedelta(hours=23, minutes=59))
    golden(check_frame(4, ["THU", "10:15"]), "nfl_long_kickoff")
    check_frame(8, ["12/31", "NFL NET"])
    game["channel"] = "ESPN/ABC"
    check_frame(8, ["12/31", "ESPN/ABC"])
    golden(
        check_compact_rows(12, [("PHI", "11-5-1"), ("LONG", "10-6")]),
        "nfl_long_records",
    )
    check_frame(16, ["W", "WK 18", "12/31"])
    assert rendered[0] == (0, 1, "W", BIG, "left")
    assert all(
        x - text_width(label, font) // 2 >= BIG.width + 2
        for x, _, label, font, _ in rendered[1:]
    )
    check_rows(20, [("PHI", "101"), ("LONG", "100")])
    check_frame(24, ["11-5-1", "W17"])

    expected = {
        "NYG": ("NYG", "10-6"),
        "WSH": ("WSH", "10-5"),
        "DAL": ("DAL", "10-7"),
        "PHI": ("PHI", "14-3"),
    }
    rows = [expected[team["abbr"]] for team in teams]
    check_rows(28, rows[:2])
    check_rows(28 + 2 + 17 * 0.2 + 1, rows[2:])

    # A tie record that fits with 2 px to spare keeps its ties.
    teams[0]["record"] = "9-6-1"
    check_rows(28, [(teams[0]["abbr"], "9-6-1"), rows[1]])


def test_records_page_keeps_two_digit_ties_with_1px_hyphens(context):
    game = context.nfl_schedule["next"]
    game["away"].update(abbr="PHI", record="10-6-1")
    game["home"].update(abbr="SF", record="10-6-1")
    teams = context.nfl_standings["teams"]
    teams[0]["record"] = "10-6-1"
    teams[1]["record"] = "9-6-1"

    screen = NflNext("PHI", color=GREEN)
    frame = screen.render(replace(context, elapsed=12))
    expected = context.canvas()
    for y, abbr in ((1, "PHI"), (10, "SF")):
        text(expected, 0, y, abbr, TINY, WHITE, "left")
        text(expected, 13, y, "10", TINY, WHITE, "left")
        expected.putpixel((21, y + 2), WHITE)
        text(expected, 23, y, "6", TINY, WHITE, "left")
        expected.putpixel((27, y + 2), WHITE)
        text(expected, 29, y, "1", TINY, WHITE, "left")
    assert frame.tobytes() == expected.tobytes()

    # Standings rows stay unchanged: normal 3 px hyphens, dropping ties that don't fit.
    standings_frame = screen.render(replace(context, elapsed=28))
    expected_standings = context.canvas()
    for y, team, shown in ((1, teams[0], "10-6"), (10, teams[1], "9-6-1")):
        color = team_color(team, "PHI", GREEN)
        text(expected_standings, 0, y, team["abbr"], TINY, color, "left")
        text(expected_standings, 31, y, shown, TINY, color, "right")
    assert standings_frame.tobytes() == expected_standings.tobytes()


@pytest.mark.parametrize(
    ("score", "result", "color"),
    [(40, "L", (255, 16, 16)), (39, "T", WHITE)],
)
def test_last_outcome_for_another_favorite(context, score, result, color):
    last = context.nfl_schedule["last"]
    last["away"]["score"] = score
    # Dallas scored 38. A win by Philadelphia is a loss for Dallas.
    if result == "T":
        last["home"]["score"] = score
    ctx = replace(context, nfl_schedule={"last": last}, nfl_standings_stale=True)
    frame = NflNext("DAL").render(ctx)
    expected = ctx.canvas()
    text(expected, 0, 1, result, BIG, color, "left")
    assert (
        frame.crop((0, 0, BIG.width, 16)).tobytes()
        == expected.crop((0, 0, BIG.width, 16)).tobytes()
    )


def test_countdown_uses_the_panel_width(context):
    kickoff = context.nfl_schedule["next"]["kickoff"]
    now = (kickoff - timedelta(days=12, hours=23)).astimezone(EASTERN)
    wide = replace(context, width=64, now=now)
    expected = wide.canvas()
    opponent = context.nfl_schedule["next"]["home"]
    text(expected, 32, 1, "@ ARI", NORMAL, team_color(opponent), "center")
    text(expected, 32, 10, "IN 12D23H", TINY, (255, 255, 255), "center")
    assert NflNext("PHI").render(wide).tobytes() == expected.tobytes()


def test_standings_scroll_up_one_pixel_at_a_time(context):
    screen = NflNext("PHI")
    ctx = replace(context, nfl_schedule_stale=True)
    # 2 s still, 18 px at 0.2 s each (the last one held for 2 s).
    times = [0, *(2 + step * 0.2 for step in range(18))]
    frames = [screen.render(replace(ctx, elapsed=at)) for at in times]
    for before, after in itertools.pairwise(frames):
        assert after.crop((0, 0, 32, 15)).tobytes() == (
            before.crop((0, 1, 32, 16)).tobytes()
        )
    last = screen.render(replace(ctx, elapsed=screen.seconds(ctx) - 0.1))
    assert last.tobytes() == frames[-1].tobytes()


def test_standings_detail_titles_and_scroll_frames(context):
    ctx = replace(context, nfl_schedule_stale=True)
    teams = ctx.nfl_standings["teams"]
    screen = NflNext("PHI", color=GREEN)
    start = screen.seconds(ctx)
    sections = (
        ("DIV REC", "division_record", ("2-1-1", "2-2-1", "2-2", "2-3")),
        ("GB", "games_behind", ("-", "2", "2.5", "10.5")),
        ("+/-", "point_differential", ("+108", "-132", "0", "-69")),
    )
    for _, key, values in sections:
        for team, value in zip(teams, values, strict=True):
            team[key] = value

    def render(elapsed):
        return screen.render(replace(ctx, elapsed=elapsed)).tobytes()

    for title, _, values in sections:
        expected = ctx.canvas()
        font = TINY if title == "DIV REC" else NORMAL
        assert text_width(title, font) <= ctx.width
        assert all(char in font.glyphs for char in title)
        text(expected, 16, (16 - font.height) // 2, title, font, WHITE, "center")
        assert render(start) == expected.tobytes()
        start += 4
        for offset in range(19):
            expected = ctx.canvas()
            for i, (team, value) in enumerate(zip(teams, values, strict=True)):
                abbr = team["abbr"]
                assert ctx.width - text_width(abbr, TINY) - text_width(value, TINY) >= 2
                assert all(char in TINY.glyphs for char in value)
                color = team_color(team, "PHI", GREEN)
                y = 1 + i * 9 - offset
                text(expected, 0, y, abbr, TINY, color)
                text(expected, 31, y, value, TINY, color, "right")
            elapsed = start if offset == 0 else start + 2 + (offset - 1) * 0.2
            assert render(elapsed) == expected.tobytes(), (title, offset)
        start += 2 + 17 * 0.2 + 2
    assert screen.seconds(ctx) == pytest.approx(start)


def test_standings_detail_omits_unavailable_stats_and_teams(context):
    ctx = replace(context, nfl_schedule_stale=True)
    screen = NflNext("PHI")
    records_duration = screen.seconds(ctx)
    nyg, wsh, dal, phi = ctx.nfl_standings["teams"]
    wsh["games_behind"] = None
    dal["point_differential"] = None
    nyg["games_behind"] = "-"
    phi["games_behind"] = "3"
    phi["record"] = None  # A detail can be present without an overall record.
    records_duration -= 9 * 0.2  # One fewer record row to scroll.

    expected = ctx.canvas()
    text(expected, 16, 4, "GB", NORMAL, WHITE, "center")
    assert screen.render(replace(ctx, elapsed=records_duration)).tobytes() == (
        expected.tobytes()
    )

    expected = ctx.canvas()
    for y, team in ((1, nyg), (10, phi)):
        text(expected, 0, y, team["abbr"], TINY, team_color(team))
        text(expected, 31, y, team["games_behind"], TINY, team_color(team), "right")
    assert screen.render(replace(ctx, elapsed=records_duration + 4)).tobytes() == (
        expected.tobytes()
    )
    assert screen.seconds(ctx) == pytest.approx(records_duration + 4 + 2)


@pytest.mark.parametrize("team", ["DAL", "dal"])
def test_another_favorite_gets_game_day_colours(context, team):
    kickoff = context.nfl_schedule["next"]["kickoff"].astimezone(EASTERN)
    colour = (10, 90, 200)
    game = {"kickoff": kickoff, "home": {"abbr": "DAL", "color": colour}}
    ctx = replace(context, now=kickoff, nfl_schedule={"next": game})
    entries = build_entries(["clock"], {}, 24, print, nfl_team=team)
    colours = {c for _, c in entries[0].screen.render(ctx).getcolors()}
    assert colour in colours
    assert (0, 255, 255) not in colours  # the everyday accent
    override = build_entries(["clock"], {}, 24, print, nfl_team=team, nfl_color=GREEN)[
        0
    ].screen.render(ctx)
    colours = {c for _, c in override.getcolors()}
    assert GREEN in colours
    assert colour not in colours


@pytest.mark.parametrize("fps", [1, 2, 3, 7, 30])
def test_standings_scroll_1_px_per_frame_at_any_frame_rate(context, fps):
    entry = build_entries(["nfl_next"], {}, 24, print, nfl_team="PHI", fps=fps)[0]
    ctx = replace(context, nfl_schedule_stale=True)
    seen = []
    for frame in range(math.ceil(entry.seconds(ctx) * fps - 1e-6)):
        image = entry.screen.render(replace(ctx, elapsed=frame / fps)).tobytes()
        if not seen or image != seen[-1]:
            seen.append(image)
    offsets = NflNext("PHI")._pages(ctx)
    assert len(seen) == sum(1 for _ in offsets) == 19


def test_the_daemon_passes_its_frame_rate_to_the_standings(context):
    settings = load_settings(DEFAULT_CONFIG) | {"fps": 2, "nfl_team": "PHI"}
    rotation = build_rotation(settings, 32, 16, {}, lambda elapsed: START)
    screen = next(e.screen for e in rotation.entries if e.name == "nfl_next")
    ctx = replace(context, nfl_schedule_stale=True)
    # 2 s still, 17 steps of one frame each, 2 s still.
    assert screen.seconds(ctx) == pytest.approx(2 + 17 * 0.5 + 2)


def shown_offsets(ctx, frames):
    """Each frame's place in the standings scroll, 0 to 18."""
    screen = NflNext("PHI")
    times = [0, *(2 + step * 0.2 for step in range(18))]
    steps = [screen.render(replace(ctx, elapsed=at)).tobytes() for at in times]
    assert len(set(steps)) == 19
    return [steps.index(frame) for frame in frames]


def assert_scrolls_1_px_at_a_time(offsets):
    assert all(
        after - before in (0, 1) for before, after in itertools.pairwise(offsets)
    )
    assert offsets[0] == 0
    assert offsets[-1] == 18


def test_the_sim_window_scrolls_the_standings_1_px_at_a_time(context, fake_tk, clock):
    # At 3 FPS Tk's whole milliseconds wake it just before or after each step.
    screen = NflNext("PHI", fps=3)
    ctx = replace(context, nfl_schedule_stale=True)
    frames = []

    def render(elapsed):
        frame = screen.render(replace(ctx, elapsed=elapsed))
        frames.append(frame.tobytes())
        return frame

    show_window(render, 1, 3, screen.seconds(ctx) - 0.1, clock)
    assert_scrolls_1_px_at_a_time(shown_offsets(ctx, frames))


def test_a_late_stream_frame_does_not_skip_a_scroll_pixel(context, board, clock):
    screen = NflNext("PHI", fps=2)
    ctx = replace(context, nfl_schedule_stale=True)
    # Render times that put the frames at 2.49 s and 3.01 s, not 2 s and 2.5 s.
    delays = {1.5: 0.99, 2.49: 0.52}
    frames = []

    def render(frame, elapsed):
        frames.append(screen.render(replace(ctx, elapsed=elapsed)).tobytes())
        clock.sleep(delays.get(round(elapsed, 2), 0))
        return [(0, 0, 0)] * 512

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
    stream(render, link, 2, screen.seconds(ctx) - 0.1, clock, clock.sleep)
    assert_scrolls_1_px_at_a_time(shown_offsets(ctx, frames))


def test_the_standings_scroll_starts_over_on_a_new_turn(context):
    screen = NflNext("PHI")
    ctx = replace(context, nfl_schedule_stale=True)
    top = screen.render(replace(ctx, elapsed=0)).tobytes()
    screen.render(replace(ctx, elapsed=3))
    assert screen.render(replace(ctx, elapsed=0)).tobytes() == top


def next_then_clock(context, fps, clock_seconds, *, schedule=False, **durations):
    """A rotation of nfl_next and the clock; `schedule` adds its pages to nfl_next."""

    class StaticProvider:
        def __init__(self, value, *, stale=False):
            self._value = value
            self.stale = stale

        def fetch(self):
            return copy.deepcopy(self._value)

    providers = {
        "nfl_scoreboard": StaticProvider({"games": []}, stale=True),
        "nfl_schedule": StaticProvider(context.nfl_schedule, stale=not schedule),
        "nfl_standings": StaticProvider(context.nfl_standings),
    }
    settings = load_settings(DEFAULT_CONFIG) | {
        "fps": fps,
        "nfl_team": "PHI",
        "nfl_color": None,
        "screens": ["nfl_next", "clock"],
        "durations": {"clock": clock_seconds, **durations},
    }
    return build_rotation(settings, 32, 16, providers, lambda elapsed: START)


@pytest.mark.parametrize(
    ("fps", "frame_period"), [(3, 0.46), (2, 0.70), (2, 0.56), (30, 0.7)]
)
def test_sustained_delay_keeps_the_turn_active_through_the_final_hold(
    context, fps, frame_period
):
    ctx = replace(context, nfl_schedule_stale=True)
    rotation = next_then_clock(context, fps, 2)
    clock_frame = Clock("PHI").render(replace(ctx, elapsed=0)).tobytes()

    nfl_frames = []
    switched_at = None
    for step in range(80):
        elapsed = step * frame_period
        frame = rotation.render(elapsed).tobytes()
        if frame == clock_frame:
            switched_at = elapsed
            break
        nfl_frames.append(frame)

    assert switched_at is not None
    offsets = shown_offsets(ctx, nfl_frames)
    assert_scrolls_1_px_at_a_time(offsets)
    # The final offset shows for the whole hold, from its first frame on.
    assert switched_at - offsets.index(18) * frame_period >= 2 - 1e-6

    # Next rotation back to nfl_next starts cleanly at offset 0.
    returned = rotation.render(switched_at + 2.5).tobytes()
    assert shown_offsets(ctx, [returned]) == [0]


@pytest.mark.parametrize("page_seconds", [0.25, 4])
@pytest.mark.parametrize("fps", [1, 2, 3, 7, 30])
def test_one_cycle_of_frames_ends_with_the_whole_clock_turn(context, fps, page_seconds):
    rotation = next_then_clock(
        context, fps, 1, schedule=True, nfl_next_page=page_seconds
    )
    clock_frame = Clock("PHI").render(replace(context, elapsed=0)).tobytes()
    # As a PNG export does: one cycle_seconds() of frames.
    count = round(rotation.cycle_seconds(fps) * fps)
    frames = [rotation.render(number / fps).tobytes() for number in range(count)]
    assert frames.index(clock_frame) == count - fps
    assert frames[-fps:] == [clock_frame] * fps


@pytest.mark.parametrize("fps", [2, 3, 7])
def test_frames_on_time_hold_the_final_offset_for_the_whole_hold(context, fps):
    ctx = replace(context, nfl_schedule_stale=True)
    screen = NflNext("PHI", fps=fps)
    count = math.ceil(screen.seconds(ctx) * fps - 1e-6)
    frames = [
        screen.render(replace(ctx, elapsed=number / fps)).tobytes()
        for number in range(count)
    ]
    offsets = shown_offsets(ctx, frames)
    assert offsets.count(18) == 2 * fps


def test_a_frame_still_skips_text_pages_shorter_than_it(context):
    screen = NflNext("PHI", page_seconds=0.25, fps=2)
    screen.render(replace(context, elapsed=0))
    later = screen.render(replace(context, elapsed=0.5)).tobytes()
    # A screen that drew no earlier frame has nothing to hold it back.
    fresh = NflNext("PHI", page_seconds=0.25, fps=2)
    assert later == fresh.render(replace(context, elapsed=0.5)).tobytes()


@pytest.mark.parametrize("today", ["next", "last"])
def test_a_game_without_a_colour_does_not_hide_espns(context, today):
    kickoff = context.nfl_schedule["next"]["kickoff"].astimezone(EASTERN)
    colour = ensure_visible("1234d0")
    other = "last" if today == "next" else "next"
    schedule = {
        today: {"kickoff": kickoff, "home": {"abbr": "DAL", "color": None}},
        other: {
            "kickoff": kickoff + timedelta(days=7),
            "home": {"abbr": "DAL", "color": colour},
        },
    }
    ctx = replace(context, now=kickoff, nfl_schedule=schedule)
    assert game_day_color(ctx, "DAL", None) == colour


def test_todays_game_gives_the_game_day_colour(context):
    kickoff = context.nfl_schedule["next"]["kickoff"].astimezone(EASTERN)
    todays, later = (10, 90, 200), (200, 90, 10)
    schedule = {
        "next": {
            "kickoff": kickoff + timedelta(days=7),
            "home": {"abbr": "DAL", "color": later},
        },
        "last": {"kickoff": kickoff, "home": {"abbr": "DAL", "color": todays}},
    }
    ctx = replace(context, now=kickoff, nfl_schedule=schedule)
    assert game_day_color(ctx, "DAL", None) == todays


def test_a_supplied_white_is_drawn_white(clock):
    espn = FakeEspn("DAL")
    for item in espn.data["nfl_scoreboard"]["events"]:
        for competitor in item["competitions"][0]["competitors"]:
            if competitor["team"]["abbreviation"] == "DAL":
                competitor["team"]["color"] = "ffffff"
    espn.data["nfl_schedule"]["team"].pop("color", None)
    providers = nfl_providers("DAL", urlopen=espn, clock=clock, submit=inline)
    read(providers, "nfl_scoreboard")
    game = next(
        g
        for g in read(providers, "nfl_scoreboard")["games"]
        if "DAL" in (g["home"]["abbr"], g["away"]["abbr"])
    )
    side = next(game[s] for s in ("home", "away") if game[s]["abbr"] == "DAL")
    assert team_color(side) == WHITE
    kickoff = game["kickoff"].astimezone(EASTERN)
    context = Context(32, 16, kickoff, nfl_schedule={"next": game})
    assert game_day_color(context, "DAL", None) == WHITE


@pytest.mark.parametrize("team", ["", "OWNER_FILL_ME"])
def test_an_unset_team_gets_no_live_screen(team):
    entries = build_entries(["clock"], {}, 24, print, nfl_team=team)
    assert [entry.name for entry in entries] == ["clock"]
    assert not entries[0].optional
    assert not entries[0].live_rotation


def test_no_team_is_hard_coded():
    package = Path(nfl_next.__file__).resolve().parents[1]
    for path in package.rglob("*.py"):
        source = path.read_text()
        # The fallback colour table is the one place a team is named.
        source = re.sub(r"_TEAM_COLORS = \{.*?\n\}\n", "", source, flags=re.DOTALL)
        assert not re.search(r"\bPHI\b|EAGLES_", source), path
