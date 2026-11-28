"""Command-line entry point: python -m matrixd <command>."""

import argparse
import math
import sys
import time
import tomllib
from datetime import datetime, timedelta
from datetime import time as day_time
from pathlib import Path

from serial.tools import list_ports as serial_list_ports

from matrixd import celebrations, control, protocol
from matrixd.animations import ANIMATIONS, Demo
from matrixd.celebrations import Celebration
from matrixd.control import ControlError, ControlServer, request_busy_toggle
from matrixd.dnd import DoNotDisturb
from matrixd.patterns import PATTERNS
from matrixd.providers.agent_loop import AgentLoopProvider
from matrixd.providers.bambu import DEFAULT_PORT as BAMBU_PORT
from matrixd.providers.bambu import BambuProvider
from matrixd.providers.gpu import GpuProvider
from matrixd.providers.in_use import in_use_provider
from matrixd.providers.nfl import nfl_providers, team_abbr
from matrixd.providers.ollama import DEFAULT_BASE_URL, OllamaProvider
from matrixd.providers.system import SystemProvider
from matrixd.providers.weather import VALID_UNITS, WeatherProvider
from matrixd.render.canvas import new_canvas, pixels
from matrixd.render.color import parse_rgb
from matrixd.render.scroll import message_marquee
from matrixd.scheduler import DEFAULT_SCREENS, Rotation, build_entries
from matrixd.screens.agent_loop import LOOP_SCENES, AgentLoopPreview
from matrixd.screens.bambu import PRINTER_SCENES, BambuPreview
from matrixd.screens.local_ai import DEFAULT_VRAM_TOTAL_GB
from matrixd.screens.nfl_next import favorite_color
from matrixd.screens.sky import SKY_SCENES, SkyPreview
from matrixd.showcase import Showcase
from matrixd.sim import largest_scale, show_window, write_pngs
from matrixd.snake_play import DEFAULT_HIGHSCORE, Terminal, snake_command
from matrixd.transport import Transport, is_matrix, open_serial, usb_product

_HOST_DIR = Path(__file__).resolve().parent.parent
LOCAL_CONFIG = _HOST_DIR / "config.toml"
DEFAULT_CONFIG = _HOST_DIR / "config.example.toml"


def default_config() -> Path:
    """host/config.toml when it exists, else config.example.toml."""
    return LOCAL_CONFIG if LOCAL_CONFIG.exists() else DEFAULT_CONFIG


# send-test run time; demo and showcase run one full cycle instead
DEFAULT_SECONDS = 10
TEXT_COLOUR = (255, 255, 255)
DEFAULT_FPS = 10
# Before 'sim --out' renders: CPU % needs two reads a second apart, and a read
# that was started needs a moment to finish.
PRIME_SECONDS = (1.1, 0.2)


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

    sim = sub.add_parser("sim", help="no hardware: render to a window or PNGs")
    shown = sim.add_mutually_exclusive_group()
    shown.add_argument(
        "--showcase",
        action="store_true",
        help="show the fonts, widgets and icons instead of the screen rotation",
    )
    shown.add_argument(
        "--celebration",
        choices=celebrations.KINDS,
        help="preview a score celebration instead of the screen rotation",
    )
    shown.add_argument(
        "--sky",
        nargs="?",
        const="cycle",
        choices=("cycle", *SKY_SCENES),
        help="preview the sky screen (cycles all scenes by default, or pick one)",
    )
    shown.add_argument(
        "--printer",
        nargs="?",
        const="cycle",
        choices=("cycle", *PRINTER_SCENES),
        help="preview the Bambu printer screen (cycles all states by default)",
    )
    shown.add_argument(
        "--agent-loop",
        nargs="?",
        const="cycle",
        choices=("cycle", *LOOP_SCENES),
        help="preview the loop screen and alerts (cycles all states by default)",
    )
    sim.add_argument("--scale", type=_positive_int, default=12, help="pixel scale")
    sim.add_argument("--out", help="directory for a PNG sequence, instead of a window")
    sim.add_argument(
        "--fps",
        type=_positive_int,
        help=f"frames per second (default 10; --celebration: {celebrations.FPS})",
    )
    sim.add_argument(
        "--seconds",
        type=_positive_float,
        help="run time (default: until the window closes; with --out, one full cycle)",
    )

    send_test = sub.add_parser("send-test", help="send a test pattern")
    send_test.add_argument(
        "pattern",
        choices=[
            *PATTERNS,
            *ANIMATIONS,
            "demo",
            "showcase",
            "text",
            *celebrations.KINDS,
        ],
        help="pattern or animation; demo cycles the animations, showcase the "
        "fonts, widgets and icons; text shows MESSAGE, scrolling if it is long; "
        f"{', '.join(celebrations.KINDS)} preview a score celebration",
    )
    send_test.add_argument(
        "text", nargs="?", metavar="MESSAGE", help="message for the text pattern"
    )
    send_test.add_argument(
        "--fps",
        type=_positive_int,
        help=f"frames per second (default 10; celebrations: {celebrations.FPS})",
    )
    send_test.add_argument(
        "--seconds",
        type=_positive_float,
        help=f"run time (default {DEFAULT_SECONDS}; "
        f"demo: one full cycle, {Demo.CYCLE_SECONDS}; showcase: one full cycle; "
        "celebrations: once)",
    )
    send_test.add_argument(
        "--brightness", type=_percent, help="set the brightness, 0-100 percent"
    )
    send_test.add_argument(
        "--seed", type=int, help="animation random seed (default random)"
    )

    snake = sub.add_parser("snake", help="play Snake on the panel")
    snake.add_argument(
        "--sim", action="store_true", help="no hardware: show the game in a window"
    )
    snake.add_argument(
        "--scale", type=_positive_int, default=12, help="pixel scale for --sim"
    )

    busy = sub.add_parser("busy", help="toggle the BUSY sign of a running 'run'")

    ports = sub.add_parser("list-ports", help="list serial ports")
    for command in (run, sim, send_test, snake, busy, ports):
        command.add_argument(
            "--config",
            default=None,
            help="path to the config TOML (default: host/config.toml or config.example.toml)",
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


def _positive_number(value) -> bool:
    return type(value) in (int, float) and math.isfinite(value) and value > 0


def _quiet_hours(table) -> tuple[day_time, day_time] | None:
    """(start, end) from [quiet_hours] "HH:MM" times; None without the table."""
    if table is None:
        return None
    start, end = (
        datetime.strptime(table[key], "%H:%M").time() for key in ("start", "end")
    )
    return start, end


def _coordinate(value, limit: float) -> bool:
    return (
        type(value) in (int, float)
        and math.isfinite(value)
        and -limit <= value <= limit
    )


def _example_weather_url() -> str:
    """[weather] url of config.example.toml, for a config that does not set it."""
    with open(DEFAULT_CONFIG, "rb") as f:
        return tomllib.load(f)["weather"]["url"]


def _bambu_settings(table, path: str | Path) -> dict:
    if not isinstance(table, dict):
        raise ValueError(f"bad config {path}: bad [bambu]")  # noqa: TRY004 - invalid config
    credentials = {key: table.get(key, "") for key in ("host", "serial", "access_code")}
    if any(not isinstance(value, str) for value in credentials.values()):
        raise ValueError(
            f"bad config {path}: [bambu] host, serial and access_code must be strings"
        )
    if any(credentials.values()) and not all(credentials.values()):
        raise ValueError(
            f"bad config {path}: [bambu] requires host, serial and access_code together"
        )
    port = table.get("port", BAMBU_PORT)
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError(
            f"bad config {path}: [bambu] port must be an integer from 1 to 65535"
        )
    return credentials | {"port": port}


def load_settings(path: str | Path) -> dict:
    """What run, sim, snake and busy need besides load_config.

    ValueError if unusable.

    load_config must have accepted the file first.
    """
    with open(path, "rb") as f:
        config = tomllib.load(f)
    try:
        rotation = config.get("rotation", {})
        ollama = config.get("ollama", {})
        favorites = config.get("favorites", {})
        location = config.get("location", {})
        weather_url = config.get("weather", {}).get("url")
        if not isinstance(location, dict):
            # ValueError like every other unusable config.
            raise ValueError(f"bad config {path}: bad [location]")  # noqa: TRY004
        settings = {
            "fps": config.get("fps", DEFAULT_FPS),
            "brightness": config.get("brightness"),
            "control_port": config.get("control_port", control.DEFAULT_PORT),
            "screens": rotation.get("screens", list(DEFAULT_SCREENS)),
            "durations": rotation.get("durations", {}),
            "vram_total_gb": ollama.get("vram_total_gb", DEFAULT_VRAM_TOTAL_GB),
            "base_url": ollama.get("base_url", DEFAULT_BASE_URL),
            "nfl_team": favorites.get("nfl_team", ""),
            "lat": location.get("lat", 0.0),
            "lon": location.get("lon", 0.0),
            "units": location.get("units", "imperial"),
            "weather_url": _example_weather_url()
            if weather_url is None
            else weather_url,
        }
        screens, brightness = settings["screens"], settings["brightness"]
        checks = {
            "fps": type(settings["fps"]) is int and settings["fps"] > 0,
            "brightness": brightness is None
            or (type(brightness) is int and 0 <= brightness <= 100),
            "control_port": type(settings["control_port"]) is int
            and 0 < settings["control_port"] <= 0xFFFF,
            "[rotation] screens": isinstance(screens, list)
            and all(isinstance(name, str) for name in screens),
            "[rotation.durations]": all(
                map(_positive_number, settings["durations"].values())
            ),
            "[ollama] vram_total_gb": _positive_number(settings["vram_total_gb"]),
            "[ollama] base_url": isinstance(settings["base_url"], str),
            "[favorites] nfl_team": isinstance(settings["nfl_team"], str),
            "[location] lat": _coordinate(settings["lat"], 90.0),
            "[location] lon": _coordinate(settings["lon"], 180.0),
            "[location] units": settings["units"] in VALID_UNITS,
            "[weather] url": isinstance(settings["weather_url"], str),
        }
    except AttributeError as error:  # a table that is not a table
        raise ValueError(f"bad config {path}: {error}") from error
    for key, good in checks.items():
        if not good:
            raise ValueError(f"bad config {path}: bad {key}")
    # One coordinate alone is not a location.
    complete = {"lat", "lon"} <= location.keys()
    settings["lat"] = float(settings["lat"]) if complete else 0.0
    settings["lon"] = float(settings["lon"]) if complete else 0.0
    try:
        color = favorites.get("color")
        settings["nfl_color"] = None if color is None else parse_rgb(color)
    except (AttributeError, ValueError) as error:  # AttributeError: not a string
        raise ValueError(f"bad config {path}: bad [favorites] color") from error
    celebration = favorites.get("celebration")
    if celebration not in (None, "eagle"):
        raise ValueError(f"bad config {path}: bad [favorites] celebration")
    settings["eagle"] = celebration == "eagle"
    try:
        settings["quiet_hours"] = _quiet_hours(config.get("quiet_hours"))
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError(f"bad config {path}: bad [quiet_hours]") from error
    settings["bambu"] = _bambu_settings(config.get("bambu", {}), path)
    agent_loop = config.get("agent_loop", {})
    if not isinstance(agent_loop, dict):
        raise ValueError(f"bad config {path}: bad [agent_loop]")  # noqa: TRY004 - invalid config
    paths = tuple(agent_loop.get(key, "") for key in ("repo_path", "ralph_log_dir"))
    if any(not isinstance(value, str) for value in paths):
        raise ValueError(f"bad config {path}: [agent_loop] paths must be strings")
    settings["agent_loop"] = (
        tuple(Path(path).parent / Path(value).expanduser() for value in paths)
        if all(paths)
        else ()
    )
    return settings


def build_rotation(
    settings: dict,
    width: int,
    height: int,
    providers: dict | None,
    now,
    sign=lambda: None,
) -> Rotation:
    """The rotation; providers None means the real ones."""
    lat, lon = settings.get("lat", 0.0), settings.get("lon", 0.0)
    agent_loop = settings.get("agent_loop", ())
    if providers is None:
        providers = {
            "system": SystemProvider(),
            "gpu": GpuProvider(),
            "ollama": OllamaProvider(settings["base_url"]),
            "weather": WeatherProvider(
                settings["weather_url"], lat, lon, settings.get("units", "imperial")
            ),
            **nfl_providers(settings["nfl_team"]),
        }
        if (bambu := settings.get("bambu", {})).get("host"):
            providers["bambu"] = BambuProvider(**bambu)
        if agent_loop:
            providers["agent_loop"] = AgentLoopProvider(*agent_loop)
    entries = build_entries(
        settings["screens"],
        settings["durations"],
        settings["vram_total_gb"],
        _log,
        nfl_team=settings["nfl_team"],
        nfl_color=settings["nfl_color"],
        fps=settings["fps"],
        lat=lat,
        lon=lon,
        agent_loop=bool(agent_loop),
    )
    return Rotation(
        entries,
        providers,
        width,
        height,
        now,
        _log,
        quiet_hours=settings["quiet_hours"],
        eagle=settings["eagle"],
        sign=sign,
    )


def _log(message: str) -> None:
    print(message, file=sys.stderr)


def busy_command(port: int) -> int:
    try:
        on = request_busy_toggle(port)
    except ControlError as error:
        print(f"matrixd busy: {error}", file=sys.stderr)
        return 1
    if on is None:
        print("matrixd busy: 'matrixd run' is not running", file=sys.stderr)
        return 1
    print(f"BUSY sign {'on' if on else 'off'}")
    return 0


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


def preview_color(settings: dict) -> tuple[int, int, int]:
    """The colour that celebration previews draw the favorite in."""
    return favorite_color(team_abbr(settings["nfl_team"]), settings["nfl_color"])


def frame_source(
    name: str,
    width: int,
    height: int,
    seed: int | None,
    message: str | None = None,
    color: tuple[int, int, int] = TEXT_COLOUR,
    eagle: bool = False,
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
    if name in celebrations.KINDS:
        preview = celebrations.preview(name, width, height, color, eagle)
        return lambda frame, elapsed: pixels(preview.loop(elapsed))
    if name in PATTERNS:
        return lambda frame, elapsed: PATTERNS[name](width, height, frame)
    if name == "demo":
        demo = Demo(width, height, seed)
        return lambda frame, elapsed: demo.step(elapsed)
    animation = ANIMATIONS[name](width, height, seed)
    return lambda frame, elapsed: animation.step()


def stream(
    render,
    link: Transport,
    fps: int,
    seconds: float,
    clock,
    sleep,
    animating=lambda: False,
    lent: ControlServer | None = None,
) -> int:
    """Streams render's frames for `seconds` or until Ctrl+C, then sums up.

    While animating() is true, the frame rate is the animation one. While
    `lent` has lent out the serial port, nothing is rendered or sent.
    """
    start = next_tick = clock()
    end = next_tick + seconds
    frame = sent = 0
    try:
        # The schedule, not the clock, ends the run: a coarse clock or float
        # error must not add a last frame.
        # The first pass always runs, so even a tiny duration polls once.
        while frame == 0 or next_tick < end - 1e-6:
            if lent is not None and lent.poll(link.close):
                period = 1 / fps
            else:
                link.poll(end)
                payload = protocol.pack_frame(render(frame, next_tick - start))
                period = 1 / celebrations.frame_rate(fps, animating())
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


def sim_command(
    args: argparse.Namespace,
    width: int,
    height: int,
    settings: dict | None,  # None for previews that need no settings
    clock,
    sleep,
    providers: dict | None,
    now,
) -> int:
    animating = lambda: False
    rotation = None
    if args.celebration:
        color = preview_color(settings)
        preview = celebrations.preview(
            args.celebration, width, height, color, settings["eagle"]
        )
        render = preview.loop
        cycle_seconds = lambda: preview.seconds
    elif args.sky:
        preview = SkyPreview(width, height, args.sky)
        render, cycle_seconds = preview.draw, lambda: preview.cycle_seconds
    elif args.printer:
        preview = BambuPreview(width, height, args.printer)
        render, cycle_seconds = preview.draw, lambda: preview.cycle_seconds
    elif args.agent_loop:
        preview = AgentLoopPreview(width, height, args.agent_loop)
        render, cycle_seconds = preview.draw, lambda: preview.cycle_seconds
    elif settings is None:
        showcase = Showcase(width, height)
        render, cycle_seconds = showcase.draw, lambda: showcase.cycle_seconds
    else:
        start = None  # the local time of the first frame
        rotation = build_rotation(
            settings | {"fps": args.fps},  # sim runs at its own rate
            width,
            height,
            providers,
            # A PNG export runs ahead of the clock, so its time is the frame's.
            lambda elapsed: (
                now() if start is None else start + timedelta(seconds=elapsed)
            ),
        )
        render = rotation.render
        animating = lambda: rotation.animating
        cycle_seconds = lambda: rotation.cycle_seconds(args.fps)
    try:
        if rotation is not None and args.out is not None:
            if rotation.providers:
                for wait in PRIME_SECONDS:
                    rotation.poll(0.0)
                    sleep(wait)
            if args.seconds is None:
                # The cycle is sized from these readings, so render them too.
                rotation.freeze()
            start = now()
        if args.out is None:
            return show_window(
                render, args.scale, args.fps, args.seconds, clock, animating
            )
        seconds = args.seconds or cycle_seconds()
        return write_pngs(render, args.out, args.scale, args.fps, seconds)
    finally:
        if (
            rotation is not None
            and providers is None
            and (printer := rotation.providers.get("bambu")) is not None
        ):
            printer.close()


def main(
    argv: list[str] | None = None,
    *,
    clock=time.monotonic,
    sleep=time.sleep,
    list_ports=serial_list_ports.comports,
    open_port=open_serial,
    providers: dict | None = None,
    now=datetime.now,
    open_terminal=Terminal,
    highscore: Path = DEFAULT_HIGHSCORE,
) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if getattr(args, "pattern", None) == "text" and not args.text:
        parser.error("send-test text needs a message")
    config_path = args.config if args.config is not None else default_config()
    try:
        serial_port, width, height = load_config(config_path)
        settings = None
        if (
            args.command in ("run", "snake", "busy")
            or (
                args.command == "sim"
                and not (args.showcase or args.sky or args.printer or args.agent_loop)
            )
            or getattr(args, "pattern", None) in celebrations.KINDS
        ):
            settings = load_settings(config_path)
    except ValueError as error:
        print(f"matrixd: {error}", file=sys.stderr)
        return 2
    if args.command == "list-ports":
        return list_ports_command(serial_port, list_ports)
    if args.command == "busy":
        return busy_command(settings["control_port"])
    if args.command in ("sim", "send-test") and args.fps is None:
        kind = args.celebration if args.command == "sim" else args.pattern
        args.fps = celebrations.FPS if kind in celebrations.KINDS else DEFAULT_FPS
    if args.command in ("sim", "snake"):
        largest = largest_scale(width, height)
        if args.scale > largest:
            parser.error(
                f"--scale {args.scale} makes too large an image; "
                f"the largest scale for this panel is {largest}"
            )

    def connect(brightness: int | None, log=_log) -> Transport:
        return Transport(
            width,
            height,
            serial_port,
            brightness,
            clock=clock,
            list_ports=list_ports,
            open_port=open_port,
            log=log,
        )

    if args.command == "snake":
        return snake_command(
            args,
            width,
            height,
            settings,
            connect,
            clock=clock,
            open_terminal=open_terminal,
            highscore=highscore,
        )
    if args.command == "sim":
        return sim_command(args, width, height, settings, clock, sleep, providers, now)

    if args.command == "run":
        dnd = DoNotDisturb(
            in_use_provider(_log) if providers is None else providers.get("in_use")
        )
        rotation = build_rotation(
            settings, width, height, providers, lambda elapsed: now(), dnd.sign
        )
        lent = ControlServer(settings["control_port"], _log, dnd.toggle_busy)
        try:
            return stream(
                lambda frame, elapsed: pixels(rotation.render(elapsed)),
                connect(settings["brightness"]),
                settings["fps"],
                math.inf,  # until Ctrl+C
                clock,
                sleep,
                lambda: rotation.animating,
                lent,
            )
        finally:
            lent.close()
            if (
                providers is None
                and (printer := rotation.providers.get("bambu")) is not None
            ):
                printer.close()
    eagle = bool(settings) and settings["eagle"]
    if args.seconds is None:
        if args.pattern == "demo":
            args.seconds = Demo.CYCLE_SECONDS
        elif args.pattern == "showcase":
            args.seconds = Showcase(width, height).cycle_seconds
        elif args.pattern in celebrations.KINDS:
            args.seconds = Celebration(args.pattern, width, height, eagle=eagle).seconds
        else:
            args.seconds = DEFAULT_SECONDS
    color = preview_color(settings) if settings else TEXT_COLOUR
    render = frame_source(
        args.pattern, width, height, args.seed, args.text, color, eagle
    )
    link = connect(args.brightness)
    return stream(render, link, args.fps, args.seconds, clock, sleep)


if __name__ == "__main__":
    sys.exit(main())
