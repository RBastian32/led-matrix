"""NFL scores, the favorite's schedule and its division, from ESPN (SPEC §5.4).

The API is unofficial and needs no key, so every field is optional here: a
missing or malformed one is None. A reply without its main list fails the read.
"""

import json
import re
import threading
from datetime import UTC, datetime
from operator import itemgetter

from matrixd.providers.base import Provider
from matrixd.providers.web import get
from matrixd.render.color import ensure_visible

_SITE = "https://site.api.espn.com/apis"
SCOREBOARD_URL = f"{_SITE}/site/v2/sports/football/nfl/scoreboard"
SCHEDULE_URL = f"{_SITE}/site/v2/sports/football/nfl/teams/{{team}}/schedule"
STANDINGS_URL = f"{_SITE}/v2/sports/football/nfl/standings?level=3"

LIVE_POLL_S = 30  # the scoreboard while a game is on
IDLE_POLL_S = 15 * 60

_PLAY_LABELS = {
    "FUM": "FUMBLE",
    "FUMBLE": "FUMBLE",
    "FUMBLE RECOVERY (OPPONENT)": "TURNOVER",
    "FUMBLE RECOVERY (OWN)": "FUMBLE",
    "INC": "NO CATCH",
    "INT": "TURNOVER",
    "INTERCEPTION": "TURNOVER",
    "K": "KICKOFF",
    "KICKOFF": "KICKOFF",
    "NO PLAY": "NO PLAY",
    "PASS": "PASS",
    "PASS INCOMPLETION": "NO CATCH",
    "PASS INTERCEPTION": "TURNOVER",
    "PASS RECEPTION": "PASS",
    "PENALTY": "PENALTY",
    "PUNT": "PUNT",
    "REC": "PASS",
    "RUSH": "RUN",
    "SACK": "SACK",
    "TIMEOUT": "TIMEOUT",
}


def _dict(value) -> dict:
    return value if isinstance(value, dict) else {}


def _list(value) -> list:
    return value if isinstance(value, list) else []


def _first(value) -> dict:
    return _dict(next(iter(_list(value)), None))


def _text(value) -> str | None:
    return value if isinstance(value, str) and value else None


def _int(value) -> int | None:
    """value as a whole number, which may be wrapped as {"value": ...}."""
    if isinstance(value, dict):
        value = value.get("value")
    if isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return None


def _time(value) -> datetime | None:
    """The aware datetime of an ISO-8601 string, taken as UTC if it has no zone."""
    try:
        when = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    return when if when.tzinfo else when.replace(tzinfo=UTC)


def _colour(value) -> tuple[int, int, int] | None:
    try:
        return ensure_visible(value) if isinstance(value, str) else None
    except ValueError:
        return None


def _side(competitor: dict) -> dict:
    team = _dict(competitor.get("team"))
    # The scoreboard has records[].summary, the schedule record[].displayValue.
    record = _first(competitor.get("records")).get("summary")
    if record is None:
        record = _first(competitor.get("record")).get("displayValue")
    return {
        "id": _text(competitor.get("id")) or _text(team.get("id")),
        "abbr": _text(team.get("abbreviation")),
        "score": _int(competitor.get("score")),
        "color": _colour(team.get("color")),
        "alt_color": _colour(team.get("alternateColor")),
        "record": _text(record),
    }


def _status(event: dict, competition: dict) -> dict:
    """The scoreboard has it on the event, the schedule only on the competition."""
    return _dict(event.get("status")) or _dict(competition.get("status"))


def _channel(competition: dict) -> str | None:
    for broadcast in map(_dict, _list(competition.get("broadcasts"))):
        names = _list(broadcast.get("names"))
        names = [*names, _dict(broadcast.get("media")).get("shortName")]
        for name in names:
            if (name := _text(name)) and name.strip():
                return name.strip()
    return None


def _bounded_int(value, maximum: int) -> int | None:
    number = _int(value) if isinstance(value, (int, str)) else None
    return number if number is not None and 0 <= number <= maximum else None


def _yard_text(value) -> str | None:
    label = " ".join((_text(value) or "").upper().split())
    return label if re.fullmatch(r"(?:[A-Z]{2,3} )?[0-9]{1,2}", label) else None


def _last_play(value) -> dict | None:
    play = _dict(value)
    play_type = _dict(play.get("type"))
    labels = [
        " ".join((_text(play_type.get(key)) or "").upper().split())
        for key in ("text", "abbreviation")
    ]
    if "OFFICIAL TIMEOUT" in labels or "OFF TO" in labels:
        return None
    for label in labels:
        if kind := _PLAY_LABELS.get(label):
            stat_yards = play.get("statYardage")
            yards = _int(stat_yards) if isinstance(stat_yards, (int, str)) else None
            if yards == 0 and kind in ("NO CATCH", "TURNOVER", "FUMBLE"):
                yards = None
            return {"kind": kind, "yards": yards}
    return None


def _game(event) -> dict | None:
    """One game of the scoreboard or a schedule, or None if event is not one.

    keys: id, kickoff (aware datetime), state ("pre", "in" or "post"), period
    (5 and up is overtime), clock, detail (ESPN's short text, such as
    "Halftime"), week, channel, home and away (each: id, abbr, score, color, alt_color,
    record), possession ("home" or "away"), down_distance, red_zone,
    home_timeouts, away_timeouts, yard_text, yard_line (0 at the home goal line,
    100 at the away goal line), and last_play (kind, yards).
    """
    event = _dict(event)
    competitions = _list(event.get("competitions"))
    if not competitions or not isinstance(competitions[0], dict):
        return None
    competition = competitions[0]
    status = _status(event, competition)
    status_type = _dict(status.get("type"))
    state = status_type.get("state")
    state = state if state in ("pre", "in", "post") else None
    competitors = [_dict(c) for c in _list(competition.get("competitors"))]
    sides = {
        where: _side(next((c for c in competitors if c.get("homeAway") == where), {}))
        for where in ("home", "away")
    }
    situation = _dict(competition.get("situation")) if state == "in" else {}
    holder = _text(situation.get("possession"))
    return {
        "id": _text(event.get("id")),
        "kickoff": _time(event.get("date")),
        "state": state,
        "period": _int(status.get("period")),
        "clock": _text(status.get("displayClock")),
        "detail": _text(status_type.get("shortDetail")),
        "week": _int(_dict(event.get("week")).get("number")),
        "channel": _channel(competition),
        **sides,
        "possession": next(
            (where for where, side in sides.items() if holder and side["id"] == holder),
            None,
        ),
        "down_distance": _text(situation.get("downDistanceText")),
        "red_zone": situation.get("isRedZone") is True,
        "home_timeouts": _bounded_int(situation.get("homeTimeouts"), 3),
        "away_timeouts": _bounded_int(situation.get("awayTimeouts"), 3),
        "yard_text": _yard_text(situation.get("possessionText")),
        "yard_line": _bounded_int(situation.get("yardLine"), 100),
        "last_play": _last_play(situation.get("lastPlay")),
    }


def _required_list(data, key: str) -> list:
    value = data.get(key) if isinstance(data, dict) else None
    if not isinstance(value, list):
        raise TypeError(f"no {key} list in the reply")
    return value


class _EspnProvider(Provider):
    """colors: shared team-colour cache between the three ESPN providers.

    Only some replies carry team colours, so each fetch() fills in missing ones
    that an accepted scoreboard or schedule read has seen. Keys are
    ("abbr", abbr), ("id", team_id), and ("id_abbr", team_id) -> abbr. A team's
    colour dict is replaced, never changed: other threads read it.
    """

    poll_interval = IDLE_POLL_S
    retry_interval = LIVE_POLL_S
    _colors_lock = threading.Lock()

    def __init__(self, colors: dict, *, urlopen=get, **kwargs):
        super().__init__(**kwargs)
        self._colors = colors
        self._urlopen = urlopen

    def _get(self, url: str):
        with self._urlopen(url, timeout=self.timeout) as reply:
            return json.load(reply)

    def _remember(
        self,
        abbr: str | None,
        team_id: str | None,
        seen: dict,
        *,
        overwrite: bool = True,
    ) -> None:
        with self._colors_lock:
            if team_id and abbr:
                self._colors[("id_abbr", team_id)] = abbr
                if known_id := self._colors.get(("id", team_id)):
                    self._colors[("abbr", abbr)] = known_id | self._colors.get(
                        ("abbr", abbr), {}
                    )
            elif team_id and not abbr:
                abbr = self._colors.get(("id_abbr", team_id))
            if not seen:
                return
            for key in (("abbr", abbr), ("id", team_id)):
                if key[1]:
                    known = self._colors.get(key, {})
                    self._colors[key] = (known | seen) if overwrite else (seen | known)

    def _paint(self, team: dict) -> None:
        team_id = team.get("id")
        with self._colors_lock:
            abbr = team.get("abbr") or (
                self._colors.get(("id_abbr", team_id)) if team_id else None
            )
            sources = [
                self._colors.get(key)
                for key in (("abbr", abbr), ("id", team_id))
                if key[1]
            ]
        for cached in sources:
            if not cached:
                continue
            for field, value in cached.items():
                if team.get(field) is None:
                    team[field] = value

    def _paint_game(self, game: dict) -> None:
        self._paint(game["home"])
        self._paint(game["away"])


class ScoreboardProvider(_EspnProvider):
    """fetch() -> {"games": [game, ...]}, in ESPN's order; see _game().

    Read every 30 s while a game is on, else every 15 min.
    """

    def empty(self) -> dict:
        return {"games": []}

    def read(self) -> dict:
        events = _required_list(self._get(SCOREBOARD_URL), "events")
        games = [game for game in map(_game, events) if game]
        return {"games": games}

    def on_success(self, value: dict) -> None:
        games = value["games"]
        for game in games:
            for side in (game["home"], game["away"]):
                seen = {
                    key: side[key]
                    for key in ("color", "alt_color")
                    if side[key] is not None
                }
                self._remember(side["abbr"], side["id"], seen)
        live = any(game["state"] == "in" for game in games)
        self.poll_interval = LIVE_POLL_S if live else IDLE_POLL_S

    def fetch(self) -> dict:
        value = super().fetch()
        for game in value["games"]:
            self._paint_game(game)
        return value


class ScheduleProvider(_EspnProvider):
    """fetch() -> {"next": game, "last": game, "bye_week": int, "record": str}.

    next is the earliest game that is not over (it may be on now), last the
    latest one that was played; each is None if there is none. A bye week has no
    game, so next skips it. An undated game can only be selected if it is
    the sole candidate.
    """

    def __init__(self, team: str, colors: dict, **kwargs):
        super().__init__(colors, **kwargs)
        self._team = team
        self._pending_team: tuple[str | None, tuple[int, int, int] | None] = (
            None,
            None,
        )

    def empty(self) -> dict:
        return {"next": None, "last": None, "bye_week": None, "record": None}

    def read(self) -> dict:
        self._pending_team = (None, None)
        if not self._team:
            return self.empty()
        data = self._get(SCHEDULE_URL.format(team=self._team))
        upcoming, played = [], []
        for event in _required_list(data, "events"):
            game = _game(event)
            if not game:
                continue
            if game["state"] in ("pre", "in"):
                upcoming.append(game)
            elif game["state"] == "post":
                competition = _first(event.get("competitions"))
                status = _status(event, competition)
                # False for a game that was postponed or canceled.
                if _dict(status.get("type")).get("completed") is not False:
                    played.append(game)
        team = _dict(data.get("team"))
        self._pending_team = (_text(team.get("id")), _colour(team.get("color")))
        return {
            "next": _scheduled_game(upcoming, min),
            "last": _scheduled_game(played, max),
            "bye_week": _int(data.get("byeWeek")),
            "record": _text(team.get("recordSummary")),
        }

    def on_success(self, value: dict) -> None:
        team_id, color = self._pending_team
        self._pending_team = (None, None)
        if self._team:
            seen = {"color": color} if color else {}
            self._remember(self._team, team_id, seen, overwrite=False)

    def fetch(self) -> dict:
        value = super().fetch()
        for game in (value["next"], value["last"]):
            if game:
                self._paint_game(game)
        return value


def _scheduled_game(games: list, choose) -> dict | None:
    if len(games) == 1:
        return games[0]
    return choose(
        (game for game in games if game["kickoff"]),
        key=itemgetter("kickoff"),
        default=None,
    )


def _groups(node):
    """node and every group under it: the league, conferences and divisions."""
    node = _dict(node)
    yield node
    for child in _list(node.get("children")):
        yield from _groups(child)


def _display_stat(stats: dict, name: str, pattern: str) -> str | None:
    value = _text(stats.get(name, {}).get("displayValue"))
    return value if value and re.fullmatch(pattern, value) else None


class StandingsProvider(_EspnProvider):
    """fetch() -> {"division": str, "teams": [...], "records": {abbr: record}}.

    teams is the favorite's division in place order, each with abbr, wins,
    losses, ties, record, division_record, games_behind, point_differential,
    streak, color and alt_color. records has every team, for opponents.
    """

    def __init__(self, team: str, colors: dict, **kwargs):
        super().__init__(colors, **kwargs)
        self._team = team

    def empty(self) -> dict:
        return {"division": None, "teams": [], "records": {}}

    def read(self) -> dict:
        if not self._team:
            return self.empty()
        data = self._get(STANDINGS_URL)
        _required_list(data, "children")
        value = self.empty()
        for group in _groups(data):
            rows = []
            for entry in _list(_dict(group.get("standings")).get("entries")):
                entry = _dict(entry)
                abbr = _text(_dict(entry.get("team")).get("abbreviation"))
                if not abbr:
                    continue
                stats = {
                    name: stat
                    for stat in map(_dict, _list(entry.get("stats")))
                    if (name := _text(stat.get("name")))
                }
                record = _text(stats.get("overall", {}).get("displayValue"))
                if record:
                    value["records"][abbr] = record
                team = {
                    "abbr": abbr,
                    **{key: _int(stats.get(key)) for key in ("wins", "losses", "ties")},
                    "record": record,
                    "division_record": _display_stat(
                        stats, "divisionRecord", r"[0-9](?:-[0-9]){1,2}"
                    ),
                    "games_behind": _display_stat(
                        stats, "gamesBehind", r"-|-?[0-9]{1,2}(?:\.[0-9])?"
                    ),
                    "point_differential": _display_stat(
                        stats, "pointDifferential", r"[+-]?[0-9]{1,4}"
                    ),
                    "streak": _display_stat(stats, "streak", r"[WLT][0-9]{1,2}"),
                    "color": None,
                    "alt_color": None,
                }
                rows.append((_place(stats, abbr), team))
            if any(team["abbr"] == self._team for _, team in rows):
                value["division"] = _text(group.get("name"))
                value["teams"] = [team for _, team in sorted(rows, key=lambda r: r[0])]
        return value

    def fetch(self) -> dict:
        value = super().fetch()
        for team in value["teams"]:
            self._paint(team)
        return value


def _place(stats: dict, abbr: str) -> tuple:
    """Sort key within a division. ESPN's conference seed has the tiebreakers."""

    def number(name, missing):
        value = stats.get(name, {}).get("value")
        return value if type(value) in (int, float) else missing

    return (
        number("playoffSeed", 0) or float("inf"),  # 0 before the season
        -number("winPercent", 0),
        abbr,
    )


def team_abbr(team) -> str:
    """`team` as ESPN abbreviates it, or "" if it is unset or a placeholder."""
    valid = isinstance(team, str) and re.fullmatch("[A-Za-z]{2,4}", team)
    return team.upper() if valid else ""


def nfl_providers(team, **kwargs) -> dict:
    """The three providers by name, for the favorite team's ESPN abbreviation.

    With none set, only the scoreboard reads anything. kwargs go to each one.
    """
    team = team_abbr(team)
    colors = {}
    return {
        "nfl_scoreboard": ScoreboardProvider(colors, **kwargs),
        "nfl_schedule": ScheduleProvider(team, colors, **kwargs),
        "nfl_standings": StandingsProvider(team, colors, **kwargs),
    }
