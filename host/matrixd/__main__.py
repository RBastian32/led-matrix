"""Command-line entry point: python -m matrixd <command>."""

import argparse
import sys


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="matrixd", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="normal mode: drive the panel")
    run.add_argument("--config", help="path to the config TOML")

    sim = sub.add_parser("sim", help="no hardware: render to a window or PNGs")
    sim.add_argument("--scale", type=int, default=12, help="pixel scale")
    sim.add_argument("--out", help="directory for a PNG sequence")

    send_test = sub.add_parser("send-test", help="send a test pattern")
    send_test.add_argument("pattern", help="bars | gradient | grid | text")
    send_test.add_argument("text", nargs="?", help="message for the text pattern")

    sub.add_parser("list-ports", help="list serial ports")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    print(f"matrixd {args.command}: not implemented yet", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
