"""Command line: python -m acb."""

import argparse
import io
import sys
from pathlib import Path

from acb.commands import COMMANDS
from acb.own_command import own_command


def main(argv: list[str] | None = None) -> None:
    if isinstance(sys.stdout, io.TextIOWrapper):
        # A path may have characters that the console cannot show.
        sys.stdout.reconfigure(errors="backslashreplace")
    parser = argparse.ArgumentParser(prog=own_command("").strip())
    commands = parser.add_subparsers(dest="command", required=True)
    settings = argparse.ArgumentParser(add_help=False)
    settings.add_argument(
        "--config", type=Path, help="the settings file (default: acb.toml, if there is one)"
    )
    for command in COMMANDS:
        command.add_to(commands, settings)
    arguments, unknown = parser.parse_known_args(argv)
    [chosen] = [command for command in COMMANDS if command.name == arguments.command]
    chosen.check_usage(parser, arguments, unknown)
    chosen.run(arguments)


if __name__ == "__main__":
    main()
