"""Ralph and Alice on the panel, with a queue of short loop takeovers."""

from collections import deque
from datetime import UTC, datetime

from PIL import Image, ImageDraw

from matrixd.providers.agent_loop import NEEDS_YOU, Bead, Pause
from matrixd.render.fonts import TINY
from matrixd.render.text import text
from matrixd.screens.base import Context, Screen

RALPH = (80, 230, 160)
ALICE = (201, 146, 255)
SKIN = (255, 207, 146)
DARK = (44, 28, 50)
FRAMES = (115, 63, 169)
INK = (220, 237, 255)
GOLD = (255, 191, 62)
RED = (255, 115, 110)
ALERT_SECONDS = 4
REMINDER_SECONDS = 600
_WORKING = ("coding", "returned", "review")


def _character(canvas, x, y, color, pose, beat, *, glasses=False):
    draw = ImageDraw.Draw(canvas)
    draw.rectangle((x + 1, y + 2, x + 5, y + 6), fill=SKIN)
    draw.line((x + 2, y + 1, x + 4, y + 1), fill=color)
    draw.line((x + 1, y + 2, x + 5, y + 2), fill=color)
    if pose == "sleep":
        draw.line((x + 1, y + 4, x + 2, y + 4), fill=DARK)
        draw.line((x + 4, y + 4, x + 5, y + 4), fill=DARK)
        draw.point((x + 3, y + 6), fill=DARK)
    else:
        draw.point([(x + 2, y + 4), (x + 4, y + 4)], fill=DARK)
        if pose == "sad":
            draw.point([(x + 3, y + 5), (x + 2, y + 6), (x + 4, y + 6)], fill=DARK)
            draw.point((x + 4, y + 5 + beat), fill=(48, 130, 255))
        else:
            draw.line((x + 2, y + 6, x + 4, y + 6), fill=DARK)
    if glasses:
        for left in (x, x + 4):
            draw.rectangle((left, y + 3, left + 2, y + 5), outline=FRAMES)
            draw.point((left + 1, y + 4), fill=SKIN if pose == "sleep" else INK)
        draw.point((x + 3, y + 4), fill=FRAMES)

    draw.rectangle((x + 1, y + 7, x + 5, y + 8), fill=color)
    if pose == "type":
        draw.line((x, y + 10, x + 6, y + 10), fill=INK)
        draw.point([(x + 1 + beat * 3, y + 9), (x + 5 - beat * 3, y + 8)], fill=SKIN)
    elif pose == "read":
        draw.line((x, y + 8 + beat, x + 6, y + 8 + beat), fill=INK)
        draw.line((x + 1, y + 9 + beat, x + 5, y + 9 + beat), fill=INK)
        draw.point((x + 3, y + 8 + beat), fill=DARK)
    elif pose == "party":
        draw.line((x, y + 5 + beat, x, y + 8), fill=color)
        draw.line((x + 6, y + 5 + beat, x + 6, y + 8), fill=color)
        draw.point([(x, y + 5 + beat), (x + 6, y + 5 + beat)], fill=SKIN)
    else:
        draw.point([(x + 2, y + 9), (x + 4, y + 9)], fill=color)


def _characters(canvas, ralph, alice, beat, *, y=4):
    _character(canvas, 1, y, RALPH, ralph, beat)
    _character(canvas, canvas.width - 8, y, ALICE, alice, beat, glasses=True)


def _center(canvas, y, label, color):
    text(canvas, canvas.width // 2, y, label, TINY, color, "center")


def _bead_text(canvas, bead, *, notice=False):
    _center(canvas, 2, bead.short_id, INK)
    _center(canvas, 9, "!" if notice else f"R{bead.round}", GOLD)


def _paused(canvas, pause, now, beat):
    _character(canvas, 1, 5, RALPH, "sleep", beat)
    ImageDraw.Draw(canvas).line([(1, 1), (3, 1), (3, 2), (1, 4), (3, 4)], fill=RALPH)
    text(canvas, canvas.width - 2, 1, "PAUSED", TINY, GOLD, "right")
    if pause.reset is not None:
        reset = pause.reset.astimezone(now.tzinfo)
        hour = reset.hour % 12 or 12
        label = f"{hour}:{reset.minute:02}{'A' if reset.hour < 12 else 'P'}"
        text(canvas, canvas.width - 2, 8, label, TINY, INK, "right")


class AgentLoopScreen(Screen):
    animated = True

    def is_relevant(self, ctx: Context) -> bool:
        return not ctx.agent_loop_stale and bool(ctx.agent_loop)

    def render(self, ctx: Context) -> Image.Image:
        canvas = ctx.canvas()
        beat = int(ctx.elapsed * 2) % 2
        pause = ctx.agent_loop.get("pause")
        if pause is not None and (
            pause.reset is None or ctx.now.astimezone(UTC) < pause.reset
        ):
            _paused(canvas, pause, ctx.now, beat)
            return canvas

        beads = ctx.agent_loop.get("beads", ())
        work = next((bead for bead in beads if bead.state in _WORKING), None)
        if work:
            poses = ("wait", "read") if work.state == "review" else ("type", "wait")
            _characters(canvas, *poses, beat)
            _bead_text(canvas, work)
        else:
            waiting = next((bead for bead in beads if bead.state in NEEDS_YOU), None)
            if waiting:
                _characters(canvas, "wait", "wait", beat)
                _bead_text(canvas, waiting, notice=True)
            else:
                _characters(canvas, "sleep", "sleep", beat)
                text(canvas, 8 + beat, 1, "Z", TINY, RALPH)
                text(canvas, canvas.width - 11 - beat, 1, "Z", TINY, ALICE)
        return canvas


def draw_alert(
    ctx: Context, kind: str, bead: Bead, elapsed: float, *, steady=False
) -> Image.Image:
    canvas = ctx.canvas()
    beat = 0 if steady else int(elapsed * 2) % 2
    if kind == "merged":
        _characters(canvas, "party", "party", beat, y=5 - beat)
        _center(canvas, 2, bead.short_id, INK)
        draw = ImageDraw.Draw(canvas)
        for offset, color in enumerate((RED, ALICE, RALPH)):
            left = 2 + offset * 2 + beat
            for x in (left, canvas.width - 1 - left):
                draw.point((x, 1 + (offset + beat) % 3), fill=color)
        _center(canvas, 9, "YAY", GOLD)
    elif kind == "returned":
        _characters(canvas, "sad", "wait", beat)
        _bead_text(canvas, bead)
    else:
        color = RED if beat else GOLD
        ImageDraw.Draw(canvas).rectangle(
            (0, 0, canvas.width - 1, canvas.height - 1), outline=color
        )
        _center(canvas, 2, "NEEDS", color)
        _center(canvas, 8, bead.short_id + "!", INK)
    return canvas


class AgentLoopAlerts:
    """Detect transitions and spend animation time only when the panel can show them."""

    def __init__(self):
        self._previous = None
        self._queue = deque()
        self._remind_at = None
        self._shown = 0.0
        self._last_visible = None

    def observe(self, beads: tuple[Bead, ...], elapsed: float) -> None:
        pending = [bead for bead in beads if bead.state in NEEDS_YOU]
        current = {bead.id: bead for bead in beads}
        noticed = False
        if self._previous is not None:
            for bead in beads:
                old = self._previous.get(bead.id)
                if (
                    old is not None
                    and old.state == bead.state
                    and (bead.state != "returned" or old.round == bead.round)
                ):
                    continue
                if bead.state == "accept" or (
                    bead.state == "done" and old is not None and old.state == "review"
                ):
                    self._queue.append(("merged", bead))
                    self._queue.append(("needs-you", bead))
                    noticed |= bead.state == "accept"
                elif bead.state == "escalated":
                    self._queue.append(("needs-you", bead))
                    noticed = True
                elif bead.state == "returned":
                    self._queue.append(("returned", bead))
        self._previous = current
        if not pending:
            self._remind_at = None
        elif noticed or self._remind_at is None:
            self._remind_at = elapsed + REMINDER_SECONDS
        elif elapsed >= self._remind_at:
            if not any(kind == "needs-you" for kind, _ in self._queue):
                self._queue.append(("needs-you", None))
            self._remind_at = elapsed + REMINDER_SECONDS

    def render(
        self, ctx: Context, elapsed: float, *, covered: bool, steady: bool
    ) -> Image.Image | None:
        if self._last_visible is not None:
            self._shown += elapsed - self._last_visible
            if self._shown + 1e-6 >= ALERT_SECONDS:
                self._queue.popleft()
                self._shown = 0.0
        self._last_visible = None
        if ctx.agent_loop_stale:
            return None
        beads = ctx.agent_loop.get("beads", ())
        self.observe(beads, elapsed)
        if covered:
            return None
        while self._queue:
            kind, bead = self._queue[0]
            if bead is None:  # Pick a still-pending bead when the reminder can show.
                bead = next((bead for bead in beads if bead.state in NEEDS_YOU), None)
                if bead is None:
                    self._queue.popleft()
                    self._shown = 0.0
                    continue
            self._last_visible = elapsed
            return draw_alert(ctx, kind, bead, self._shown, steady=steady)
        return None


_PREVIEW_BEAD = Bead("sbx-6ja.127", "coding", 1)
_PREVIEW_WORK = {
    "idle": None,
    "coding": "coding",
    "review": "review",
    "returned": "returned",
    "needs-you": "escalated",
}
_PREVIEW_ALERTS = {
    "merged": "merged",
    "returned-alert": "returned",
    "needs-you-alert": "needs-you",
}
LOOP_SCENES = (*_PREVIEW_WORK, "paused", "paused-no-time", *_PREVIEW_ALERTS)


class AgentLoopPreview:
    """Show each loop screen and takeover using fixed inputs."""

    def __init__(self, width: int, height: int, scene: str = "cycle"):
        self.width, self.height = width, height
        self.scenes = LOOP_SCENES if scene == "cycle" else (scene,)
        self.cycle_seconds = ALERT_SECONDS * len(self.scenes)
        self._screen = AgentLoopScreen()

    def draw(self, elapsed: float) -> Image.Image:
        now = datetime(2026, 11, 28, 20, tzinfo=UTC)
        index, age = divmod(elapsed, ALERT_SECONDS)
        scene = self.scenes[int(index) % len(self.scenes)]
        ctx = Context(self.width, self.height, now, age)
        if scene in _PREVIEW_ALERTS:
            return draw_alert(ctx, _PREVIEW_ALERTS[scene], _PREVIEW_BEAD, age)
        if scene in _PREVIEW_WORK:
            state = _PREVIEW_WORK[scene]
            bead = Bead(_PREVIEW_BEAD.id, state, _PREVIEW_BEAD.round) if state else None
            ctx.agent_loop = {"beads": (bead,) if bead else ()}
        else:
            reset = now.replace(hour=22, minute=20) if scene == "paused" else None
            ctx.agent_loop = {"pause": Pause(reset)}
        return self._screen.render(ctx)
