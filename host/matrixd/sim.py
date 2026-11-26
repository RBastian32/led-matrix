"""matrixd sim: the frames in a window or as PNG files, with no board."""

import re
import signal
import sys
import time
from collections.abc import Callable
from pathlib import Path

from PIL import Image

Render = Callable[[float], Image.Image]  # seconds in -> frame


def _enlarge(frame: Image.Image, scale: int) -> Image.Image:
    size = (frame.width * scale, frame.height * scale)
    return frame.resize(size, Image.Resampling.NEAREST)  # no smoothing


def write_pngs(render: Render, out: str, scale: int, fps: int, seconds: float) -> int:
    """Writes frame_00000.png onwards into `out`, as fast as it can.

    Higher-numbered frames left there by an earlier run are deleted.
    """
    directory = Path(out)
    try:
        directory.mkdir(parents=True, exist_ok=True)
        number = 0
        # At least one frame; the margin keeps float error from adding one.
        while number == 0 or number / fps < seconds - 1e-6:
            image = _enlarge(render(number / fps), scale)
            image.save(directory / f"frame_{number:05d}.png")
            number += 1
        for path in directory.glob("frame_*.png"):
            match = re.fullmatch(r"frame_(\d{5,})\.png", path.name)
            if match and int(match[1]) >= number:
                path.unlink()
    except OSError as error:
        print(f"matrixd sim: cannot write to {out}: {error}", file=sys.stderr)
        return 2
    print(f"wrote {number} frames to {out}")
    return 0


def show_window(
    render: Render,
    scale: int,
    fps: int,
    seconds: float | None,
    clock=time.monotonic,
) -> int:
    """Shows the frames until the window closes or `seconds` pass."""
    try:
        # Imported here: only the window needs Tk.
        import tkinter

        from PIL import ImageTk
    except ImportError as error:
        return _no_window(error)
    try:
        root = tkinter.Tk()
    except tkinter.TclError as error:  # No usable display, or a broken Tk.
        return _no_window(error)

    root.title("matrixd sim")
    root.resizable(False, False)
    label = tkinter.Label(root, borderwidth=0)
    label.pack()
    stop = False
    start = clock()
    due = 0.0  # when the current frame was due, in seconds from the start

    def tick() -> None:
        nonlocal due
        elapsed = clock() - start
        if stop or (seconds is not None and elapsed >= seconds - 1e-6):
            root.destroy()
            return
        photo = ImageTk.PhotoImage(_enlarge(render(elapsed), scale), master=root)
        label.configure(image=photo)
        label.image = photo  # Tk keeps no reference of its own.
        now = clock() - start  # after the time it took to render and show
        due = max(due + 1 / fps, now)  # a late frame is not made up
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
    return 0


def _no_window(error: Exception) -> int:
    print(
        f"matrixd sim: cannot open a window ({error}); "
        "use --out DIR to write PNG files instead",
        file=sys.stderr,
    )
    return 1
