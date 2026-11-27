"""matrixd sim: the frames in a window or as PNG files, with no board."""

import math
import re
import signal
import sys
import time
from collections.abc import Callable
from pathlib import Path

from PIL import Image, PngImagePlugin

Render = Callable[[float], Image.Image]  # seconds in -> frame

# A PNG text chunk that marks the frames sim wrote, and so may replace.
MARK = ("Software", "matrixd sim")
FRAME_NAME = re.compile(r"frame_(\d{5,})\.png", re.IGNORECASE)


def _enlarge(frame: Image.Image, scale: int) -> Image.Image:
    size = (frame.width * scale, frame.height * scale)
    return frame.resize(size, Image.Resampling.NEAREST)  # no smoothing


def largest_scale(width: int, height: int) -> int:
    """The largest scale whose image Pillow reads back without complaint."""
    return math.isqrt(Image.MAX_IMAGE_PIXELS // (width * height))


def _written_by_sim(path: Path) -> bool:
    try:
        with Image.open(path) as image:
            return image.info.get(MARK[0]) == MARK[1]
    except (OSError, ValueError, Image.DecompressionBombError):
        return False


def write_pngs(render: Render, out: str, scale: int, fps: int, seconds: float) -> int:
    """Writes frame_00000.png onwards into `out`, as fast as it can.

    Higher-numbered frames left there by an earlier run are deleted. Writes
    nothing if a file with a frame name is not one that sim wrote.
    """
    directory = Path(out)
    try:
        directory.mkdir(parents=True, exist_ok=True)
        # Any case: on macOS FRAME_00000.PNG and frame_00000.png are one file.
        earlier = {
            path: int(match[1])
            for path in directory.iterdir()
            if (match := FRAME_NAME.fullmatch(path.name))
        }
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
        # At least one frame; the margin keeps float error from adding one.
        while number == 0 or number / fps < seconds - 1e-6:
            image = _enlarge(render(number / fps), scale)
            image.save(directory / f"frame_{number:05d}.png", pnginfo=info)
            number += 1
        for path, old in earlier.items():
            if old >= number:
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
