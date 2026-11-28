"""Read the loop's bead labels and the Ralph session log in the provider worker."""

import json
import os
import re
import subprocess
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from matrixd.providers.base import Provider

NEEDS_YOU = ("escalated", "accept")
_STATES = ("coding", "review", "returned", *NEEDS_YOU, "done")
_BD_TIMEOUT = 3
_BD_COMMAND = [
    "bd",
    "list",
    "--all",
    "--brief",
    "--readonly",
    "--json",
    "--limit=0",
    "--exclude-type=epic,event",
    "--sort=updated",
    "--label-any",
    ",".join(f"loop:{state}" for state in _STATES),
]
_MONTHS = [
    "jan",
    "feb",
    "mar",
    "apr",
    "may",
    "jun",
    "jul",
    "aug",
    "sep",
    "oct",
    "nov",
    "dec",
]
_RESET = re.compile(
    r"(?:\bresets?\s+|\btry again at\s+)"
    r"(?:(?P<month>[a-z]{3}) (?P<day>\d{1,2})(?:st|nd|rd|th)?,? "
    r"(?P<year>\d{4}),? )?"
    r"(?P<hour>\d{1,2}):(?P<minute>\d{2})\s*(?P<meridiem>[ap]m)"
    r"(?:\s*\((?P<zone>[\w+/-]+)\))?",
    re.IGNORECASE,
)
_LIMIT = re.compile(r"^you['’]ve hit your usage limit\b", re.IGNORECASE)


@dataclass(frozen=True)
class Bead:
    id: str
    state: str
    round: int = 0

    @property
    def short_id(self) -> str:
        suffix = self.id.rpartition(".")[2]
        if "." in self.id and suffix.isdecimal():
            return f".{suffix}"
        return self.id.rsplit("-", 1)[-1].upper()


@dataclass(frozen=True)
class Pause:
    reset: datetime | None  # UTC; None means the limit did not give a usable time.


def _beads(rows: object) -> tuple[Bead, ...]:
    if not isinstance(rows, list):
        raise TypeError("expected a list of beads")
    beads = []
    for row in rows:
        if row.get("issue_type") in {"epic", "event"}:
            continue
        labels = row.get("labels") or []
        state = next((state for state in _STATES if f"loop:{state}" in labels), "")
        if state:
            round_ = next(
                (
                    int(label[6:])
                    for label in labels
                    if label.startswith("round:") and label[6:].isdecimal()
                ),
                0,
            )
            beads.append(Bead(row["id"], state, round_))
    return tuple(beads)


def _instant(value) -> datetime | None:
    try:
        if isinstance(value, str):
            return datetime.fromisoformat(value).astimezone(UTC)
        if type(value) in (int, float):
            return datetime.fromtimestamp(value, UTC)
    except (ValueError, OverflowError, OSError):
        pass
    return None


def _text_reset(message, occurred: datetime) -> datetime | None:
    match = _RESET.search(message) if isinstance(message, str) else None
    if match is None:
        return None
    try:
        zone = ZoneInfo(match["zone"]) if match["zone"] else None
        local = occurred.astimezone(zone)
        date = local.date()
        if match["month"]:
            date = date.replace(
                year=int(match["year"]),
                month=_MONTHS.index(match["month"].lower()) + 1,
                day=int(match["day"]),
            )
        hour = int(match["hour"])
        if not 1 <= hour <= 12:
            return None
        reset = datetime(
            date.year,
            date.month,
            date.day,
            hour % 12 + 12 * (match["meridiem"].lower() == "pm"),
            int(match["minute"]),
            tzinfo=zone,
        )
        # Claude's short reset is relative to the error and may cross midnight.
        # Codex includes the date whenever the retry is on a different day.
        if zone is not None and not match["month"] and reset < occurred:
            reset += timedelta(days=1)
        return reset.astimezone(UTC)
    except (ValueError, OverflowError, ZoneInfoNotFoundError):
        return None


class _SessionLog:
    """Only read complete records appended to the current log."""

    def __init__(self, path: Path):
        self._path = path
        self._file = None
        self._offset = 0
        self._started = None
        self._new_session = True
        self._pause = None

    def read(self) -> Pause | None:
        try:
            stream = self._path.open("rb")
        except FileNotFoundError:
            # The directory or current.jsonl may not exist until the first run.
            return self._pause
        with stream:
            stat = os.fstat(stream.fileno())
            identity = (stat.st_dev, stat.st_ino)
            if identity != self._file or stat.st_size < self._offset:
                self._file, self._offset = identity, 0
                self._started = datetime.fromtimestamp(stat.st_mtime, UTC)
                self._new_session = True
            stream.seek(self._offset)
            for line in stream:
                if not line.endswith(b"\n"):
                    break
                self._offset += len(line)
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                if isinstance(event, dict):
                    self._consume(event)
        return self._pause

    def _consume(self, event: dict) -> None:
        kind = event.get("type")
        occurred = _instant(event.get("timestamp")) or self._started
        if kind == "loop.session":
            self._started = _instant(event.get("started")) or self._started
            return

        limit, reset = False, None
        if kind == "rate_limit_event" and isinstance(
            info := event.get("rate_limit_info"), dict
        ):
            limit = info.get("status") == "rejected"
            reset = _instant(info.get("resetsAt")) if limit else None
        elif (
            kind in ("assistant", "result")
            and event.get("api_error") == "usage_limit_reached"
        ):
            limit = True
            message = event.get("result")
            if kind == "assistant":
                blocks = (event.get("message") or {}).get("content") or []
                message = next(
                    (
                        block.get("text")
                        for block in blocks
                        if block.get("type") == "text"
                    ),
                    None,
                )
            reset = _text_reset(message, occurred)
        elif kind in ("error", "turn.failed"):
            error = event if kind == "error" else event.get("error")
            message = error.get("message") if isinstance(error, dict) else None
            limit = isinstance(message, str) and _LIMIT.match(message) is not None
            reset = _text_reset(message, occurred) if limit else None

        if limit:
            # The terminal event may repeat a preceding rate-limit event
            # without its time. A limit in a newer session replaces the old one.
            if reset is None and self._pause is not None and not self._new_session:
                reset = self._pause.reset
            self._pause = Pause(reset)
            self._new_session = False
        elif self._new_session and (
            kind in ("assistant", "item.started", "item.completed", "turn.completed")
            or (kind == "result" and event.get("is_error") is False)
        ):
            self._pause = None
            self._new_session = False


class AgentLoopProvider(Provider):
    poll_interval = 5.0

    def __init__(
        self, repo_path: Path, ralph_log_dir: Path, *, run=subprocess.run, **kwargs
    ):
        super().__init__(**kwargs)
        self._repo_path = repo_path
        self._run = run
        self._log = _SessionLog(ralph_log_dir / "current.jsonl")

    def read(self) -> dict:
        result = self._run(
            _BD_COMMAND,
            cwd=self._repo_path,
            timeout=_BD_TIMEOUT,
            check=True,
            capture_output=True,
            text=True,
        )
        beads = _beads(json.loads(result.stdout))
        return {"beads": beads, "pause": self._log.read()}
