"""The commands that show what the server wrote about itself: its log and its live numbers."""

import argparse
import os
import sys
from typing import TextIO

from acb.commands.base import Command, Commands
from acb.config import ConfigError, load_config
from acb.log import AREAS, LEVELS, Filter, NothingToShow, OutputClosed, show
from acb.log.reading import put
from acb.status import NoNumbers, follow, look, running


class Logs(Command):
    name = "logs"

    def add_to(self, commands: Commands, settings: argparse.ArgumentParser) -> None:
        logs = commands.add_parser(
            self.name,
            parents=[settings],
            help="show the log of a run, or only what you look for in it",
            description="Show the event log of the newest run, as the console of the server shows "
            "it. With several options, only what fits all of them. The log is private: it holds "
            "online IDs and addresses.",
        )
        logs.add_argument(
            "--run", type=_text, metavar="NAME", help="another run, by its folder's name"
        )
        logs.add_argument(
            "--player",
            type=_text,
            metavar="NAME",
            help="only this player: a name, in capitals or not, or a principal",
        )
        logs.add_argument("--connection", type=int, metavar="N", help="only this connection")
        logs.add_argument("--session", type=int, metavar="N", help="only this session")
        logs.add_argument(
            "--area", action="append", choices=AREAS, help="only this area; may be given again"
        )
        logs.add_argument(
            "--event",
            action="append",
            type=_text,
            metavar="NAME",
            help="only this event, such as session.left, or all of session; may be given again",
        )
        logs.add_argument(
            "--level",
            type=str.upper,
            choices=[name for name in LEVELS if name != "OFF"],
            default="DEBUG",
            help="only events of this level and above",
        )
        logs.add_argument(
            "--follow",
            action="store_true",
            help="go on with new events until Ctrl-C, and with a newer run unless --run is given",
        )

    def run(self, arguments: argparse.Namespace) -> None:
        wanted = Filter(
            player=arguments.player or "",
            connection=arguments.connection,
            session=arguments.session,
            areas=tuple(arguments.area or ()),
            events=tuple(arguments.event or ()),
            level=LEVELS[arguments.level],
        )
        name = arguments.run or ""
        try:
            runs = load_config(arguments.config).runs
            first = "" if name else running(runs)
            show(runs, name, wanted, _output(), _tell, follow=arguments.follow, running=first)
        except OutputClosed:
            _discard(sys.stdout)
        except (ConfigError, NothingToShow, OSError) as error:
            _tell(f"error: {error}")
            sys.exit(1)


class Status(Command):
    """Exits with 0 if the server runs, and else with 1."""

    name = "status"

    def add_to(self, commands: Commands, settings: argparse.ArgumentParser) -> None:
        status = commands.add_parser(
            self.name,
            parents=[settings],
            help="say whether the server runs, who is on and what went wrong; exit 1 if it does "
            "not",
            description="Say whether the server runs, how many are on, how fast it answers and "
            "what went wrong, from the numbers that it writes every 5 seconds. They name nobody. "
            "Exit 0 if the server runs, and 1 if not. docs/logging.md tells what each number "
            "means.",
        )
        form = status.add_mutually_exclusive_group()
        form.add_argument(
            "--follow", action="store_true", help="show it anew every 5 seconds, until Ctrl-C"
        )
        form.add_argument(
            "--json", action="store_true", help="print the file with the numbers, for a program"
        )
        form.add_argument(
            "--check", action="store_true", help="only say on one line whether the server runs"
        )

    def run(self, arguments: argparse.Namespace) -> None:
        is_running = False
        try:
            runs = load_config(arguments.config).runs
            if arguments.follow:
                is_running = follow(runs, _output(), settings=arguments.config)
            else:
                found = look(runs, settings=arguments.config)
                is_running = found.is_running
                if arguments.json:
                    put(_output(), found.json)
                else:
                    put(_output(), f"{found.sentence}\n" if arguments.check else found.text())
        except OutputClosed:
            _discard(sys.stdout)
        except (ConfigError, NoNumbers, OSError) as error:
            _tell(f"error: {error}")
            is_running = False
        sys.exit(0 if is_running else 1)


def _text(text: str) -> str:
    if not text:
        raise argparse.ArgumentTypeError("it is empty")
    return text


def _output() -> TextIO:
    if sys.stdout is None:  # it was closed at the start
        raise OutputClosed
    return sys.stdout


def _tell(text: str) -> None:
    """Says what does not belong to the output itself."""
    if sys.stderr is None:  # it was closed at the start, and `print` would take the other
        return
    try:
        print(text, file=sys.stderr, flush=True)
    except OSError:
        _discard(sys.stderr)  # nobody reads it, but the rest is on the other


def _discard(output: TextIO | None) -> None:
    """Leads an output that nobody reads to nowhere. Python writes the rest of it at its exit,
    and would fail then."""
    if output is None:
        return
    nowhere = os.open(os.devnull, os.O_WRONLY)
    os.dup2(nowhere, output.fileno())
    os.close(nowhere)
