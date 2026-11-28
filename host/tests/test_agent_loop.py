"""The panel's loop screen, read-only inputs and takeover order."""

import json
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from matrixd.__main__ import build_rotation, load_settings, main
from matrixd.dnd import BUSY, draw_sign
from matrixd.providers.agent_loop import AgentLoopProvider, Bead, Pause
from matrixd.screens.agent_loop import (
    LOOP_SCENES,
    AgentLoopPreview,
    AgentLoopScreen,
    draw_alert,
)
from matrixd.screens.base import Context
from PIL import Image

NOW = datetime(2026, 11, 27, 20, tzinfo=UTC)
FIXTURES = Path(__file__).parent / "fixtures"
ID = "sbx-6ja.127"


def reading(*beads, pause=None):
    return {"beads": beads, "pause": pause}


def issue(bead_id, state, kind="task", round_=1):
    return {
        "id": bead_id,
        "issue_type": kind,
        "labels": [f"loop:{state}", f"round:{round_}"],
    }


def provider(tmp_path, rows=(), **kwargs):
    return AgentLoopProvider(
        tmp_path,
        tmp_path,
        submit=lambda job: job(),
        run=lambda *a, **kw: SimpleNamespace(stdout=json.dumps(rows)),
        **kwargs,
    )


def test_bds_read_only_query_ignores_epics_and_events(tmp_path):
    def run(command, *, cwd, timeout, check, capture_output, text):
        assert command[:2] == ["bd", "list"]
        assert {"--readonly", "--json", "--all", "--brief"} <= set(command)
        assert (
            "loop:coding,loop:review,loop:returned,loop:escalated,loop:accept,loop:done"
            in command
        )
        assert cwd == tmp_path
        assert 0 < timeout < 5 and check and capture_output and text
        return SimpleNamespace(
            stdout=json.dumps(
                [
                    issue(ID, "coding"),
                    issue("sbx-parent", "review", "epic"),
                    issue(f"{ID}.1", "review", "event"),
                    issue("sbx-other", "done"),
                ]
            )
        )

    source = AgentLoopProvider(tmp_path, tmp_path, run=run, submit=lambda job: job())
    assert source.fetch() == reading(
        Bead(ID, "coding", 1), Bead("sbx-other", "done", 1)
    )
    assert not source.stale


@pytest.mark.parametrize(
    "error",
    [
        FileNotFoundError(),
        subprocess.CalledProcessError(1, "bd"),
        subprocess.TimeoutExpired("bd", 3),
    ],
)
def test_missing_failing_or_timed_out_bd_is_stale(tmp_path, error):
    def run(*args, **kwargs):
        raise error

    source = AgentLoopProvider(tmp_path, tmp_path, run=run, submit=lambda job: job())
    assert not source.fetch()
    assert source.stale


def test_poll_uses_worker_and_five_second_interval(tmp_path):
    elapsed, jobs = [0], []
    source = AgentLoopProvider(
        tmp_path,
        tmp_path,
        clock=lambda: elapsed[0],
        submit=jobs.append,
        run=lambda *a, **kw: SimpleNamespace(stdout="[]"),
    )
    assert not source.fetch() and source.stale
    assert len(jobs) == 1
    jobs.pop()()
    assert source.fetch() == reading()
    elapsed[0] = 4.9
    source.fetch()
    assert not jobs
    elapsed[0] = 5
    source.fetch()
    assert len(jobs) == 1


@pytest.mark.parametrize(
    ("fixture", "reset"),
    [
        ("loop_claude_rate_limit.jsonl", datetime(2026, 11, 26, 11, 50, tzinfo=UTC)),
        ("loop_claude_reset_text.jsonl", datetime(2026, 11, 28, 4, 20, tzinfo=UTC)),
        ("loop_codex_rate_limit.jsonl", datetime(2026, 11, 2, 0, 13)),
        ("loop_codex_no_reset.jsonl", None),
    ],
)
def test_recorded_limit_logs(tmp_path, fixture, reset):
    # Claude excerpts are from Ralph's logs. The dated Codex error is from
    # https://github.com/paperclipai/paperclip/issues/16271
    # (Nov 2 follow-up). The undated case exercises the CLI's "try again later".
    log = tmp_path / "session.jsonl"
    log.write_bytes((FIXTURES / fixture).read_bytes())
    (tmp_path / "current.jsonl").symlink_to(log)
    if reset is not None:
        reset = reset.astimezone(UTC)
    assert provider(tmp_path).read() == reading(pause=Pause(reset))


def test_newer_log_clears_pause_only_when_it_progresses(tmp_path):
    old = tmp_path / "old.jsonl"
    old.write_bytes((FIXTURES / "loop_codex_no_reset.jsonl").read_bytes())
    current = tmp_path / "current.jsonl"
    current.symlink_to(old)
    source = provider(tmp_path)
    assert source.read()["pause"] == Pause(None)
    new = tmp_path / "new.jsonl"
    new.write_text(
        '{"type":"loop.session","engine":"codex","started":"2026-11-03T00:01:00+00:00"}\n'
        '{"type":"thread.started"}\n{"type":"turn.started"}\n'
        '{"type":"error","message":"Reconnecting... 1/5"}\n'
        '{"type":"turn.failed","error":{"message":"connection closed"}}\n'
    )
    current.unlink()
    current.symlink_to(new)
    assert source.read()["pause"] == Pause(None)
    with new.open("a") as stream:
        stream.write('{"type":"item.completed","item":{"type":"reason')
        stream.flush()
        assert source.read()["pause"] == Pause(None)
        stream.write('ing","text":"New work"}}\n')
    assert source.read()["pause"] is None


def rotation(tmp_path, *, configured=True, team="", sign=lambda: None):
    config = tmp_path / "config.toml"
    paths = 'repo_path = "."\nralph_log_dir = "./logs"' if configured else ""
    config.write_text(
        f'[rotation]\nscreens = ["clock", "nfl_slate"]\n'
        f'[favorites]\nnfl_team = "{team}"\n[agent_loop]\n{paths}\n'
    )
    loop = SimpleNamespace(stale=False, value=reading())
    loop.fetch = lambda: loop.value
    scoreboard = SimpleNamespace(stale=False, games=[])
    scoreboard.fetch = lambda: {"games": scoreboard.games}
    active = build_rotation(
        load_settings(config),
        32,
        16,
        {"agent_loop": loop, "nfl_scoreboard": scoreboard},
        lambda _: NOW,
        sign,
    )
    return active, loop, scoreboard


def alert(kind, elapsed=0, round_=1):
    return draw_alert(
        Context(32, 16, NOW), kind, Bead(ID, "accept", round_), elapsed
    ).tobytes()


def test_rotation_configuration_and_stale(tmp_path):
    active, source, _ = rotation(tmp_path)
    assert "agent_loop" in active.providers
    assert active.cycle_seconds(10) > 10
    source.stale = True
    assert active.cycle_seconds(10) == 10
    disabled, _, _ = rotation(tmp_path, configured=False)
    assert "agent_loop" not in disabled.providers
    assert disabled.cycle_seconds(10) == 10


def test_pause_expires_at_reset_without_waiting_for_another_poll():
    screen = AgentLoopScreen()
    ctx = Context(
        32, 16, NOW - timedelta(seconds=1), agent_loop=reading(pause=Pause(NOW))
    )
    sleeping = AgentLoopPreview(32, 16, "idle").draw(0).tobytes()
    assert screen.render(ctx).tobytes() != sleeping
    ctx.now = NOW
    assert screen.render(ctx).tobytes() == sleeping


def test_party_then_needs_you_and_returned_once(tmp_path):
    active, source, _ = rotation(tmp_path)
    source.value = reading(Bead(ID, "review", 1))
    assert active.render(0).tobytes() != alert("merged")
    source.value = reading(Bead(ID, "accept", 1))
    assert active.render(1).tobytes() == alert("merged")
    assert active.render(5).tobytes() == alert("needs-you")
    assert active.render(9).tobytes() != alert("needs-you")
    source.value = reading(Bead(ID, "returned", 2))
    assert active.render(10).tobytes() == alert("returned", round_=2)
    assert active.render(14).tobytes() != alert("returned", round_=2)
    assert active.render(15).tobytes() != alert("returned", round_=2)


def test_review_to_done_plays_party_then_notice(tmp_path):
    active, source, _ = rotation(tmp_path)
    source.value = reading(Bead(ID, "review", 1))
    active.render(0)
    source.value = reading(Bead(ID, "done", 1))
    assert active.render(1).tobytes() == alert("merged")
    assert active.render(5).tobytes() == alert("needs-you")
    assert active.render(605).tobytes() != alert("needs-you")


def test_preexisting_state_and_single_reminder_for_multiple_beads(tmp_path):
    active, source, _ = rotation(tmp_path)
    source.value = reading(
        Bead(ID, "escalated", 3),
        Bead("sbx-6ja.126", "accept", 1),
        Bead("sbx-6ja.125", "returned", 2),
    )
    assert active.render(0).tobytes() != alert("needs-you")
    assert active.render(599.9).tobytes() != alert("needs-you")
    assert active.render(600).tobytes() == alert("needs-you")
    assert active.render(604).tobytes() != alert("needs-you")
    assert active.render(1200).tobytes() == alert("needs-you")
    assert active.render(1204).tobytes() != alert("needs-you")
    source.value = reading()
    assert active.render(1800).tobytes() != alert("needs-you")


def game(score, away="PHI"):
    return {
        "id": "game",
        "state": "in",
        "kickoff": NOW,
        "period": 2,
        "clock": "9:00",
        "away": {"abbr": away, "score": score},
        "home": {"abbr": "DAL", "score": 0},
    }


def test_dnd_defers_loop_animation(tmp_path):
    sign = [None]
    active, source, _ = rotation(tmp_path, sign=lambda: sign[0])
    active.render(0)
    source.value = reading(Bead(ID, "escalated", 1))
    sign[0] = BUSY
    assert active.render(1).tobytes() == draw_sign(BUSY, 32, 16).tobytes()
    assert not active.animating
    assert active.render(10).tobytes() == draw_sign(BUSY, 32, 16).tobytes()
    sign[0] = None
    assert active.render(11).tobytes() == alert("needs-you")
    assert active.animating


def test_dnd_discards_a_reminder_if_the_bead_is_resolved_before_it_shows(tmp_path):
    sign = [BUSY]
    active, source, _ = rotation(tmp_path, sign=lambda: sign[0])
    source.value = reading(Bead(ID, "accept", 1))
    active.render(0)
    active.render(600)
    source.value = reading(Bead(ID, "done", 1))
    sign[0] = None
    assert active.render(601).tobytes() != alert("needs-you")


@pytest.mark.parametrize("away", ["PHI", "CHI"])
def test_nfl_celebration_precedes_loop_animation(tmp_path, away):
    active, source, board = rotation(tmp_path, team="PHI")
    board.games = [game(0, away)]
    active.render(0)
    source.value = reading(Bead(ID, "escalated", 1))
    board.games = [game(6, away)]
    assert active.render(2).tobytes() != alert("needs-you")
    assert active.celebrating
    assert active.render(25).tobytes() == alert("needs-you")
    assert active.animating


def test_agent_loop_keeps_its_turn_during_a_live_favorite_game(tmp_path):
    active, _, board = rotation(tmp_path, team="PHI")
    board.games = [game(0)]
    active.render(0)
    active.render(20)  # The clock follows the four five-second game pages.
    active.render(25)  # The vitals turn follows the clock.
    idle = AgentLoopPreview(32, 16, "idle").draw(0).tobytes()
    assert active.render(30).tobytes() == idle


@pytest.mark.parametrize("scene", LOOP_SCENES)
def test_sim_scenes_at_panel_resolution(scene, golden):
    preview = AgentLoopPreview(32, 16, scene)
    frame = preview.draw(0)
    assert frame.size == (32, 16)
    content = frame
    if scene == "needs-you-alert":
        assert frame.getbbox() == (0, 0, 32, 16)
        content = frame.crop((1, 1, 31, 15))
    width, height = content.size
    x1, y1, x2, y2 = content.getbbox()
    assert 0 < x1 < x2 < width and 0 < y1 < y2 < height
    if scene in {"paused", "paused-no-time"}:
        assert frame.crop((0, 5, 8, 6)).getbbox() is None  # Gap above Ralph's hair.
        assert frame.crop((4, 1, 8, 5)).getbbox() is None  # Gap beside PAUSED.
    golden(frame, f"agent_loop_{scene}")
    if scene in {
        "idle",
        "coding",
        "review",
        "merged",
        "returned-alert",
        "needs-you-alert",
    }:
        moved = preview.draw(0.5)
        assert moved.tobytes() != frame.tobytes()
        golden(moved, f"agent_loop_{scene}_phase2")


def test_sim_option_exports_deterministic_frames(tmp_path):
    assert (
        main(
            [
                "sim",
                "--agent-loop",
                "paused",
                "--scale",
                "1",
                "--fps",
                "1",
                "--out",
                str(tmp_path),
            ]
        )
        == 0
    )
    with Image.open(tmp_path / "frame_00000.png") as frame:
        assert frame.tobytes() == AgentLoopPreview(32, 16, "paused").draw(0).tobytes()
