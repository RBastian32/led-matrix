"""matrixd sim: the frames in a window or as PNG files, with no board."""

import math
import re
import signal
import stat
import sys
import time
from collections.abc import Callable
from pathlib import Path

from PIL import Image, PngImagePlugin

from matrixd import celebrations

Render = Callable[[float], Image.Image]  # seconds in -> frame

# A PNG text chunk that marks the frames sim wrote, and so may replace.
MARK = ("Software", "matrixd sim")
FRAME_NAME = re.compile(r"frame_\d{5,}\.png", re.IGNORECASE)


def _enlarge(frame: Image.Image, scale: int) -> Image.Image:
    size = (frame.width * scale, frame.height * scale)
    return frame.resize(size, Image.Resampling.NEAREST)  # no smoothing


def largest_scale(width: int, height: int) -> int:
    """The largest scale whose image Pillow reads back without complaint."""
    return math.isqrt(Image.MAX_IMAGE_PIXELS // (width * height))


def _written_by_sim(path: Path) -> bool:
    try:
        # sim makes no links, and a link may lead to a file outside --out.
        info = path.lstat()
        if not (stat.S_ISREG(info.st_mode) and info.st_nlink == 1):
            return False
        with Image.open(path) as image:
            return image.info.get(MARK[0]) == MARK[1]
    except (OSError, ValueError, Image.DecompressionBombError):
        return False


def write_pngs(render: Render, out: str, scale: int, fps: int, seconds: float) -> int:
    """Writes frame_00000.png onwards into `out`, as fast as it can.

    Other frames left there by an earlier run are deleted. Writes
    nothing if a file with a frame name is not one that sim wrote.
    """
    directory = Path(out)
    try:
        directory.mkdir(parents=True, exist_ok=True)
        # Any case: on macOS FRAME_00000.PNG and frame_00000.png are one file.
        earlier = [p for p in directory.iterdir() if FRAME_NAME.fullmatch(p.name)]
        for path in sorted(earlier):
            if not _written_by_sim(path):
                print(
                    f"matrixd sim: {path} was not written by matrixd sim; "
                    "nothing written or deleted. Use another --out directory",
                    file=sys.stderr,
                )
                return 2
        info = PngImagePlugin.PngInfo()
        info.add_text(*MARK)
        number = 0
        written = set()
        # At least one frame; the margin keeps float error from adding one.
        while number == 0 or number / fps < seconds - 1e-6:
            image = _enlarge(render(number / fps), scale)
            path = directory / f"frame_{number:05d}.png"
            # A new file each time: never write through what is already there.
            path.unlink(missing_ok=True)
            with path.open("xb") as file:
                image.save(file, "PNG", pnginfo=info)
            written.add(path.name)
            number += 1
        # Listed again: on macOS a new frame replaces its other-case spelling.
        stale = {p.name for p in earlier} - written
        for path in list(directory.iterdir()):
            if path.name in stale:
                path.unlink()
    except OSError as error:
        print(f"matrixd sim: cannot write to {out}: {error}", file=sys.stderr)
        return 2
    print(f"wrote {number} frames to {out}")
    return 0


def _report(reason: str, hint: str) -> None:
    print(f"matrixd sim: {reason}{hint}", file=sys.stderr)


def show_window(
    render: Render,
    scale: int,
    fps: int,
    seconds: float | None,
    clock=time.monotonic,
    animating: Callable[[], bool] = lambda: False,
    done: Callable[[], bool] = lambda: False,
    report: Callable[[str, str], None] = _report,
) -> int:
    """Shows the frames until the window closes, `seconds` pass or done().

    While animating() is true, the frame rate is the animation one.
    Returns 1 if a frame cannot be rendered or shown, after report(reason,
    hint), where the hint is advice that only 'sim' can follow.
    """
    try:
        # Imported here: only the window needs Tk.
        import tkinter

        from PIL import ImageTk
    except ImportError as error:
        return _no_window(error, report)
    try:
        root = tkinter.Tk()
    except tkinter.TclError as error:  # No usable display, or a broken Tk.
        return _no_window(error, report)

    root.title("matrixd sim")
    root.resizable(False, False)
    label = tkinter.Label(root, borderwidth=0)
    label.pack()
    stop = False
    failure = None
    start = clock()
    due = 0.0  # when the current frame was due, in seconds from the start

    def tick() -> None:
        nonlocal due, failure
        elapsed = clock() - start
        if stop or done() or (seconds is not None and elapsed >= seconds - 1e-6):
            root.destroy()
            return
        try:
            image = _enlarge(render(elapsed), scale)
            photo = ImageTk.PhotoImage(image, master=root)
            label.configure(image=photo)
        except Exception as error:  # noqa: BLE001 (whatever failed, close)
            # Tk would print it and wait for a next tick that never comes.
            failure = error
            root.destroy()
            return
        label.image = photo  # Tk keeps no reference of its own.
        now = clock() - start  # after the time it took to render and show
        period = 1 / celebrations.frame_rate(fps, animating())
        due = max(due + period, now)  # a late frame is not made up
        wake = due if seconds is None else min(due, seconds)
        root.after(max(1, round((wake - now) * 1000)), tick)

    def interrupt(*_) -> None:
        nonlocal stop
        stop = True  # The next tick closes the window.

    root.protocol("WM_DELETE_WINDOW", root.destroy)
    # Tk would print a KeyboardInterrupt raised in a callback and carry on.
    previous = signal.signal(signal.SIGINT, interrupt)
    try:
        root.after(0, tick)
        root.mainloop()
    finally:
        signal.signal(signal.SIGINT, previous)
    if failure is not None:
        report(f"cannot show a frame: {failure!r}", "")
        return 1
    return 0


def _no_window(error: Exception, report: Callable[[str, str], None]) -> int:
    report(
        f"cannot open a window ({error})", "; use --out DIR to write PNG files instead"
    )
    return 1
