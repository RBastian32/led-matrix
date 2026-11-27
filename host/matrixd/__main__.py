"""Command-line entry point: python -m matrixd <command>."""

import argparse
import math
import sys
import time
import tomllib
from pathlib import Path

from serial.tools import list_ports as serial_list_ports

from matrixd import protocol
from matrixd.animations import ANIMATIONS, Demo
from matrixd.patterns import PATTERNS
from matrixd.render.canvas import new_canvas, pixels
from matrixd.render.scroll import message_marquee
from matrixd.showcase import Showcase
from matrixd.sim import largest_scale, show_window, write_pngs
from matrixd.transport import Transport, is_matrix, open_serial, usb_product

DEFAULT_CONFIG = Path(__file__).resolve().parent.parent / "config.example.toml"
# send-test run time; demo and showcase run one full cycle instead
DEFAULT_SECONDS = 10
TEXT_COLOUR = (255, 255, 255)


def _positive_int(text: str) -> int:
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return value


def _positive_float(text: str) -> float:
    value = float(text)
    if not (math.isfinite(value) and value > 0):
        raise argparse.ArgumentTypeError("must be a finite number more than 0")
    return value


def _percent(text: str) -> int:
    value = int(text)
    if not 0 <= value <= 100:
        raise argparse.ArgumentTypeError("must be 0 to 100")
    return value


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="matrixd", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="normal mode: drive the panel")
    run.add_argument("--config", help="path to the config TOML")

    sim = sub.add_parser("sim", help="no hardware: render to a window or PNGs")
    sim.add_argument("--scale", type=_positive_int, default=12, help="pixel scale")
    sim.add_argument("--out", help="directory for a PNG sequence, instead of a window")
    sim.add_argument(
        "--fps", type=_positive_int, default=10, help="frames per second (default 10)"
    )
    sim.add_argument(
        "--seconds",
        type=_positive_float,
        help="run time (default: until the window closes; with --out, one full cycle)",
    )

    send_test = sub.add_parser("send-test", help="send a test pattern")
    send_test.add_argument(
        "pattern",
        choices=[*PATTERNS, *ANIMATIONS, "demo", "showcase", "text"],
        help="pattern or animation; demo cycles the animations, showcase the "
        "fonts, widgets and icons; text shows MESSAGE, scrolling if it is long",
    )
    send_test.add_argument(
        "text", nargs="?", metavar="MESSAGE", help="message for the text pattern"
    )
    send_test.add_argument(
        "--fps", type=_positive_int, default=10, help="frames per second (default 10)"
    )
    send_test.add_argument(
        "--seconds",
        type=_positive_float,
        help=f"run time (default {DEFAULT_SECONDS}; "
        f"demo: one full cycle, {Demo.CYCLE_SECONDS}; showcase: one full cycle)",
    )
    send_test.add_argument(
        "--brightness", type=_percent, help="set the brightness, 0-100 percent"
    )
    send_test.add_argument(
        "--seed", type=int, help="animation random seed (default random)"
    )

    ports = sub.add_parser("list-ports", help="list serial ports")
    for command in (sim, send_test, ports):
        command.add_argument(
            "--config", default=DEFAULT_CONFIG, help="path to the config TOML"
        )
    return parser


def load_config(path: str | Path) -> tuple[str, int, int]:
    """(serial_port, panel width, panel height); ValueError if unusable."""
    try:
        with open(path, "rb") as f:
            config = tomllib.load(f)
        width, height = config["panel"]["width"], config["panel"]["height"]
    except (OSError, tomllib.TOMLDecodeError, KeyError, TypeError) as error:
        raise ValueError(f"bad config {path}: {error!r}") from error
    # FRAME's length field is a u16.
    if not (
        type(width) is int
        and type(height) is int
        and width > 0
        and height > 0
        and protocol.frame_len(width, height) <= 0xFFFF
    ):
        raise ValueError(f"bad config {path}: bad [panel] size")
    serial_port = config.get("serial_port", "auto")
    if not isinstance(serial_port, str):
        # ValueError like every other unusable config.
        raise ValueError(  # noqa: TRY004
            f"bad config {path}: serial_port must be a string"
        )
    return serial_port, width, height


def list_ports_command(serial_port: str, list_ports) -> int:
    ports = sorted(list_ports(), key=lambda p: p.device)
    if not ports:
        print("no serial ports found")
        return 0
    for p in ports:
        usb_id = f"{p.vid:04x}:{p.pid:04x}" if p.vid is not None else "----:----"
        matrix = is_matrix(p) if serial_port == "auto" else p.device == serial_port
        mark = "  <- matrix" if matrix else ""
        print(f"{p.device}  {usb_id}  {usb_product(p) or '-'}{mark}")
    return 0


def frame_source(
    name: str, width: int, height: int, seed: int | None, message: str | None = None
):
    """A (frame number, seconds in) -> pixels function for the named pattern."""
    if name == "text":
        marquee = message_marquee(message, TEXT_COLOUR, width, height)

        def text_frame(frame, elapsed):
            canvas = new_canvas(width, height)
            # The margin absorbs float error in a time summed from frame periods.
            marquee.draw(canvas, elapsed + 1e-6)
            return pixels(canvas)

        return text_frame
    if name == "showcase":
        showcase = Showcase(width, height)
        return lambda frame, elapsed: pixels(showcase.draw(elapsed))
    if name in PATTERNS:
        return lambda frame, elapsed: PATTERNS[name](width, height, frame)
    if name == "demo":
        demo = Demo(width, height, seed)
        return lambda frame, elapsed: demo.step(elapsed)
    animation = ANIMATIONS[name](width, height, seed)
    return lambda frame, elapsed: animation.step()


def send_test_command(
    args: argparse.Namespace, link: Transport, width: int, height: int, clock, sleep
) -> int:
    """Streams the pattern for args.seconds, then prints the summary."""
    render = frame_source(args.pattern, width, height, args.seed, args.text)
    period = 1 / args.fps
    start = next_tick = clock()
    end = next_tick + args.seconds
    frame = sent = 0
    try:
        # The schedule, not the clock, ends the run: a coarse clock or float
        # error must not add a last frame.
        # The first pass always runs, so even a tiny duration polls once.
        while frame == 0 or next_tick < end - 1e-6:
            link.poll(end)
            payload = protocol.pack_frame(render(frame, next_tick - start))
            if clock() < end:  # Checked after rendering, just before the write.
                sent += link.send_frame(payload, period)
            frame += 1
            next_tick += period
            now = clock()
            if next_tick > now:
                sleep(max(0.0, min(next_tick, end) - now))
            else:
                next_tick = now  # Fell behind: do not burst to catch up.
        link.read()  # A NAK for the last frames.
    except KeyboardInterrupt:
        pass
    finally:
        link.close()
    print(f"sent {sent} frames, {link.naks} NAKs, {link.reconnects} reconnects")
    return 0


def sim_command(args: argparse.Namespace, width: int, height: int, clock) -> int:
    showcase = Showcase(width, height)
    if args.out is None:
        return show_window(showcase.draw, args.scale, args.fps, args.seconds, clock)
    seconds = args.seconds or showcase.cycle_seconds
    return write_pngs(showcase.draw, args.out, args.scale, args.fps, seconds)


def main(
    argv: list[str] | None = None,
    *,
    clock=time.monotonic,
    sleep=time.sleep,
    list_ports=serial_list_ports.comports,
    open_port=open_serial,
) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if getattr(args, "pattern", None) == "text" and not args.text:
        parser.error("send-test text needs a message")
    if args.command == "run":
        print(f"matrixd {args.command}: not implemented yet", file=sys.stderr)
        return 2
    try:
        serial_port, width, height = load_config(args.config)
    except ValueError as error:
        print(f"matrixd: {error}", file=sys.stderr)
        return 2
    if args.command == "list-ports":
        return list_ports_command(serial_port, list_ports)
    if args.command == "sim":
        largest = largest_scale(width, height)
        if args.scale > largest:
            parser.error(
                f"--scale {args.scale} makes too large an image; "
                f"the largest scale for this panel is {largest}"
            )
        return sim_command(args, width, height, clock)
    if args.seconds is None:
        if args.pattern == "demo":
            args.seconds = Demo.CYCLE_SECONDS
        elif args.pattern == "showcase":
            args.seconds = Showcase(width, height).cycle_seconds
        else:
            args.seconds = DEFAULT_SECONDS
    link = Transport(
        width,
        height,
        serial_port,
        args.brightness,
        clock=clock,
        list_ports=list_ports,
        open_port=open_port,
        log=lambda message: print(message, file=sys.stderr),
    )
    return send_test_command(args, link, width, height, clock, sleep)


if __name__ == "__main__":
    sys.exit(main())
