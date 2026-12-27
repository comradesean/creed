"""Command line: python -m acb."""

import argparse
import asyncio
import io
import os
import sys
from collections.abc import Sequence
from ipaddress import AddressValueError, IPv4Address
from pathlib import Path
from typing import TextIO

from acb import docs, evidence
from acb.admin import (
    CommandFailed,
    grant_privileges,
    grant_rewards,
    grant_units,
    list_accounts,
    list_privileges,
    list_rewards,
    release,
    set_password,
)
from acb.app import serve
from acb.builds import v1_00
from acb.capture import Call, Direction, Replay, read_capture
from acb.check import ERROR, check
from acb.config import ConfigError, load_config
from acb.import_go import ImportFailed, import_database
from acb.key_finder import KEY_NUMBER, find_psn_key
from acb.log import AREAS, LEVELS, Filter, NothingToShow, OutputClosed, show
from acb.log.reading import put
from acb.messages.uplay_win import GetUserToken
from acb.overlay import PackageError, extract_package, list_package, verify_package
from acb.overlay.build import BuildError, build
from acb.own_command import own_command
from acb.rmc import ErrorEnvelope, Protocol, ReplyEnvelope, RequestEnvelope
from acb.sim import ScenarioFailed, ServerAddress, simulate
from acb.startup import StartError, content_folder
from acb.status import NoNumbers, follow, look, running


def _number(text: str) -> int:
    return int(text, 0)


def _text(text: str) -> str:
    if not text:
        raise argparse.ArgumentTypeError("it is empty")
    return text


def _share(text: str) -> float:
    share = float(text)
    if not 0 <= share < 1:
        raise argparse.ArgumentTypeError(f"{text} is not from 0 to below 1")
    return share


def _server(text: str) -> ServerAddress:
    try:
        return ServerAddress(str(IPv4Address(text)))
    except AddressValueError:
        raise argparse.ArgumentTypeError(f"{text} is not an IPv4 address") from None


def _line(call: Call, method: int | None) -> str:
    envelope = call.envelope
    name = str(envelope.protocol)
    if envelope.protocol in Protocol:
        name = Protocol(envelope.protocol).name
    arrow = "->" if call.direction == Direction.INBOUND else "<-"
    match envelope:
        case RequestEnvelope():
            kind, rest = "request", envelope.body.hex()
        case ReplyEnvelope():
            kind, rest = "reply", envelope.body.hex()
            if (envelope.protocol, envelope.method) == (GetUserToken.protocol, GetUserToken.method):
                # Whoever has the token of an open overlay is its player.
                rest = f"<{len(envelope.body)} bytes with a token>"
        case ErrorEnvelope():
            kind, rest = "error", f"code={envelope.code:#010x}"
    shown = "?" if method is None else str(method)
    return f"{arrow} {call.peer} {kind} {name} method={shown} call={envelope.call_id} {rest}"


def _decode(path: Path, protocol: int | None, method: int | None) -> None:
    print("warning: captures are private; do not share this output", file=sys.stderr)
    capture = read_capture(path)
    if capture.problem:
        print(capture.problem, file=sys.stderr)
    replay = Replay(capture.records)
    for call in replay:
        envelope = call.envelope
        # An error carries no method of its own; its request does.
        if isinstance(envelope, ErrorEnvelope):
            number = call.request.method if call.request else None
        else:
            number = envelope.method
        if protocol in (None, envelope.protocol) and method in (None, number):
            print(_line(call, number))
    for problem in replay.problems:
        expected = f" of {problem.expected}" if problem.expected else ""
        where = f"{problem.direction.name.lower()} {problem.peer}"
        what = f"{problem.cause}, {problem.size}{expected} bytes"
        print(f"problem: {where}: {what}", file=sys.stderr)


def _docs(check: bool) -> None:
    try:
        text = docs.render_reference(v1_00.BUILD, evidence.V1_00)
    except docs.NoRepository as error:
        sys.exit(f"error: {error}")
    if not check:
        docs.REFERENCE.parent.mkdir(parents=True, exist_ok=True)
        docs.REFERENCE.write_text(text, encoding="utf-8", newline="\n")
    # Read with universal newlines: a checkout may have changed the line endings.
    elif not docs.REFERENCE.is_file() or docs.REFERENCE.read_text(encoding="utf-8") != text:
        sys.exit(f"{docs.REFERENCE} is out of date: run {own_command('docs')}")


def _serve(settings: Path | None) -> None:
    try:
        asyncio.run(serve(load_config(settings)))
    except (ConfigError, StartError) as error:
        sys.exit(f"error: {error}")


def _check(settings: Path | None) -> None:
    try:
        lines = check(load_config(settings))
    except ConfigError as error:
        sys.exit(f"error: {error}")
    for line in lines:
        print(line)
    if any(line.startswith(ERROR) for line in lines):
        sys.exit(1)
    print("the server can start")


def _logs(settings: Path | None, run: str, wanted: Filter, go_on: bool) -> None:
    try:
        runs = load_config(settings).runs
        first = "" if run else running(runs)
        show(runs, run, wanted, _output(), _tell, follow=go_on, running=first)
    except OutputClosed:
        _discard(sys.stdout)
    except (ConfigError, NothingToShow, OSError) as error:
        _tell(f"error: {error}")
        sys.exit(1)


def _status(arguments: argparse.Namespace) -> None:
    """Exits with 0 if the server runs, and else with 1."""
    running = False
    try:
        runs = load_config(arguments.config).runs
        if arguments.follow:
            running = follow(runs, _output(), settings=arguments.config)
        else:
            found = look(runs, settings=arguments.config)
            running = found.is_running
            if arguments.json:
                put(_output(), found.json)
            else:
                put(_output(), f"{found.sentence}\n" if arguments.check else found.text())
    except OutputClosed:
        _discard(sys.stdout)
    except (ConfigError, NoNumbers, OSError) as error:
        _tell(f"error: {error}")
        running = False
    sys.exit(0 if running else 1)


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


def _psn_key(settings: Path | None, issuer: str | None, recordings: Sequence[Path]) -> None:
    try:
        config = load_config(settings)
    except ConfigError as error:
        sys.exit(f"error: {error}")
    if not find_psn_key(config, recordings, issuer, print):
        sys.exit(1)


def _key_number(text: str) -> str:
    if not KEY_NUMBER.fullmatch(text.lower()):
        raise argparse.ArgumentTypeError(f"{text} is not 8 hex digits")
    return text.lower()


def _accounts(arguments: argparse.Namespace) -> None:
    config = load_config(arguments.config)
    match arguments.accounts_command:
        case "list":
            list_accounts(config, print)
        case "set-password":
            set_password(config, arguments.account, print, sign_out=arguments.sign_out)
        case _:
            release(config, arguments.player, print)


def _grant(arguments: argparse.Namespace) -> None:
    config = load_config(arguments.config)
    match arguments.grant_command:
        case "privilege" if arguments.list:
            list_privileges(print)
        case "privilege":
            grant_privileges(config, arguments.player, arguments.what, print)
        case "units":
            grant_units(config, arguments.player, arguments.amount, print)
        case _ if arguments.list:
            list_rewards(config, print)
        case _:
            grant_rewards(config, arguments.player, arguments.what, print)


def _overlay(arguments: argparse.Namespace) -> None:
    try:
        match arguments.overlay_command:
            case "list":
                list_package(arguments.file, print)
            case "extract":
                extract_package(arguments.file, arguments.folder, print)
            case "verify":
                verify_package(arguments.file, print)
            case _:
                config = load_config(arguments.config)
                target = content_folder(config)
                assert target  # a settings file always names a folder
                source = arguments.source or config.assets / "uplay"
                build(source, target, replace=arguments.replace, tell=print)
    except (ConfigError, PackageError, BuildError, OSError) as error:
        sys.exit(f"error: {error}")


def _import_go(settings: Path | None, source: Path) -> None:
    try:
        import_database(load_config(settings), source, print)
    except (ConfigError, ImportFailed) as error:
        sys.exit(f"error: {error}")


def _simulate(arguments: argparse.Namespace) -> None:
    server, loss, seed = arguments.server, arguments.loss, arguments.seed
    players, overlay = arguments.players, arguments.overlay
    try:
        asyncio.run(simulate(server, loss, seed, print, players=players, overlay=overlay))
    except (ScenarioFailed, StartError) as error:
        sys.exit(f"error: simulated player: {error}")


type _Commands = argparse._SubParsersAction[argparse.ArgumentParser]

_PLAYER_HELP = "the player's name, or the number that accounts list shows"


def _add_accounts(commands: _Commands, settings: argparse.ArgumentParser) -> None:
    accounts = commands.add_parser(
        "accounts",
        help="list the players and their accounts, set a password, release a PSN account",
        description="Look after the players and their Ubisoft accounts, also while the server "
        "runs. docs/players-and-accounts.md is the guide.",
    ).add_subparsers(dest="accounts_command", required=True)
    accounts.add_parser(
        "list",
        parents=[settings],
        help="show each player with its number, its PSN binding and its Ubisoft account",
    )
    password = accounts.add_parser(
        "set-password",
        parents=[settings],
        help="ask for a new password of at most 16 characters for a Ubisoft account, which also "
        "unlocks it",
    )
    password.add_argument(
        "account", metavar="NAME", help="the account's username, e-mail address or number"
    )
    password.add_argument(
        "--sign-out",
        action="store_true",
        help="also sign out every player who is signed in to the account",
    )
    password.set_defaults(parser=password)
    releasing = accounts.add_parser(
        "release",
        parents=[settings],
        help="end a player's binding to a PSN account, so that the next valid ticket makes a "
        "new one",
    )
    releasing.add_argument("player", metavar="PLAYER", help=_PLAYER_HELP)


def _add_grant(commands: _Commands, settings: argparse.ArgumentParser) -> None:
    grant = commands.add_parser(
        "grant",
        help="give a player extras, Uplay units or Uplay rewards",
        description="Give a player something that was not earned, also while the server runs. "
        "docs/players-and-accounts.md is the guide.",
    ).add_subparsers(dest="grant_command", required=True)
    for name, thing, what in (
        ("privilege", "ID", "extras, such as maps and characters, by number"),
        ("reward", "CODE", "Uplay rewards without charge, by code"),
    ):
        some = grant.add_parser(name, parents=[settings], help=f"give {what}")
        some.add_argument(
            "--list", action="store_true", help="show what there is, and give nothing"
        )
        some.add_argument("player", metavar="PLAYER", nargs="?", help=_PLAYER_HELP)
        some.add_argument("what", metavar=thing, nargs="*", help="one or more of those in --list")
        some.set_defaults(parser=some)
    units = grant.add_parser(
        "units", parents=[settings], help="add Uplay units to the player's Ubisoft account"
    )
    units.add_argument("player", metavar="PLAYER", help=_PLAYER_HELP)
    units.add_argument("amount", metavar="AMOUNT", help="how many; below 0 takes units away")


def _add_overlay(commands: _Commands, settings: argparse.ArgumentParser) -> None:
    overlay = commands.add_parser(
        "overlay",
        help="make the files that the Uplay overlay downloads, or look into its package",
        description="Make the files that the Uplay overlay downloads, or look into its package, "
        "Main.pkz.cpf, or another archive of its kind. An archive that is read is never changed.",
    ).add_subparsers(dest="overlay_command", required=True)
    for name, what in (
        ("list", "show the size and name of each file in the archive"),
        ("extract", "write the files of the archive into a new or empty folder"),
        ("verify", "say whether the archive is sound; exit 1 if it is not"),
    ):
        command = overlay.add_parser(name, help=what)
        command.add_argument("file", type=Path, metavar="FILE", help="the archive")
        if name == "extract":
            command.add_argument("folder", type=Path, metavar="FOLDER", help="where to write")
    building = overlay.add_parser(
        "build",
        parents=[settings],
        help="make the files that the overlay downloads, from Ubisoft's original files",
        description="Make the files that the overlay downloads, in the folder content of "
        "server.data, from Ubisoft's original files. Those are never changed. "
        "docs/uplay-package.md tells which they are.",
    )
    building.add_argument(
        "--source",
        type=Path,
        metavar="FOLDER",
        help="where the original files are (default: uplay in server.assets)",
    )
    building.add_argument(
        "--replace",
        action="store_true",
        help="also write over files in content that differ, which are kept otherwise",
    )


def _check_usage(
    parser: argparse.ArgumentParser, arguments: argparse.Namespace, unknown: list[str]
) -> None:
    """What argparse does not check itself, or not as it should. Ends the program if it is wrong.
    `unknown` are the arguments that no command takes."""
    if unknown and getattr(arguments, "accounts_command", "") == "set-password":
        # One of them may be a password, which must not be repeated.
        arguments.parser.error(
            "give only the NAME. The password is asked for, it is not an argument"
        )
    if unknown:
        parser.error(f"unrecognized arguments: {' '.join(unknown)}")
    if getattr(arguments, "overlay", False):
        for option, given in (
            ("--server", arguments.server is not None),
            ("--players", arguments.players != 1),
        ):
            if given:
                arguments.parser.error(f"--overlay does not go with {option}")
    if "list" in arguments:
        if arguments.list and arguments.player is not None:
            arguments.parser.error("--list goes alone")
        if not arguments.list and not arguments.what:
            arguments.parser.error("give a PLAYER and what to grant, or --list")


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
    commands.add_parser("serve", parents=[settings], help="run the server, until Ctrl-C")
    commands.add_parser(
        "check",
        parents=[settings],
        help="say what would stop the server from starting; exit 1 if anything would",
    )
    simulated = commands.add_parser(
        "simulate",
        help="take a simulated player to the multiplayer menu, two through a match, or one "
        "through the Uplay overlay; exit 1 if that fails",
        description="Take a simulated player from the first request to the multiplayer menu, two "
        "through a match, or one through the Uplay overlay, on a network that loses, swaps and "
        "doubles datagrams. This does not show that the game itself works.",
    )
    simulated.add_argument(
        "--server",
        type=_server,
        metavar="ADDRESS",
        help="the IPv4 address of a running server with HTTP on port 80 (default: a server of "
        "its own, which is gone afterwards)",
    )
    simulated.add_argument(
        "--loss",
        type=_share,
        default=0.2,
        help="the share of datagrams that is lost each way, from 0 to below 1; half as many are "
        "swapped and a quarter doubled (default: %(default)s)",
    )
    simulated.add_argument(
        "--seed", type=int, default=1, help="another number, other losses (default: %(default)s)"
    )
    simulated.add_argument(
        "--players",
        type=int,
        choices=(1, 2),
        default=1,
        help="1 goes to the menu; 2 share a match, and a third looks at it from outside (default: "
        "%(default)s)",
    )
    simulated.add_argument(
        "--overlay",
        action="store_true",
        help="open a simulated Uplay overlay, buy a reward in it and find it in the game, on a "
        "server of its own with invented files; not with --server or --players 2",
    )
    simulated.set_defaults(parser=simulated)
    logs = commands.add_parser(
        "logs",
        parents=[settings],
        help="show the log of a run, or only what you look for in it",
        description="Show the event log of the newest run, as the console of the server shows it. "
        "With several options, only what fits all of them. The log is private: it holds online IDs "
        "and addresses.",
    )
    logs.add_argument("--run", type=_text, metavar="NAME", help="another run, by its folder's name")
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
    status = commands.add_parser(
        "status",
        parents=[settings],
        help="say whether the server runs, who is on and what went wrong; exit 1 if it does not",
        description="Say whether the server runs, how many are on, how fast it answers and what "
        "went wrong, from the numbers that it writes every 5 seconds. They name nobody. Exit 0 if "
        "the server runs, and 1 if not. docs/logging.md tells what each number means.",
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
    decode = commands.add_parser(
        "decode",
        help="list the calls in a capture, with their private contents",
        description="List the calls in a capture. The bodies are shown in full, as hex, so this "
        "prints private contents: names, tickets and passwords. Do not share it.",
    )
    decode.add_argument("file", type=Path)
    decode.add_argument("--protocol", type=_number, help="only this protocol number")
    decode.add_argument("--method", type=_number, help="only this method number")
    finder = commands.add_parser(
        "psn-key",
        parents=[settings],
        help="find the key that checks the PSN tickets of real PS3s, from two recorded tickets",
        description="Compute the public key that Sony signs this game's tickets with, and write it "
        "to psn_keys in the folder of server.data. It takes the recordings of two starts of the "
        "game on your own PS3, signed in to PSN. The key can check tickets, not make them. Exit 1 "
        "if no key is in place afterwards. This prints no name and no ticket.",
    )
    finder.add_argument(
        "--issuer",
        type=_key_number,
        metavar="NUMBER",
        help="take the tickets of this issuer only, in 8 hex digits, as this command lists them. "
        "Needed when the recordings hold more than one issuer, or more than one account",
    )
    finder.add_argument(
        "recordings",
        type=Path,
        nargs="+",
        metavar="RECORDING",
        help="a traffic.acbcap, which a run of the server has with traffic_log = true",
    )
    _add_accounts(commands, settings)
    _add_grant(commands, settings)
    _add_overlay(commands, settings)
    importing = commands.add_parser(
        "import-go",
        parents=[settings],
        help="make the database from the one of the Go server",
        description="Make acb.sqlite, in the folder of server.data, from the database of the Go "
        "server. Stop that server first. Its database is only copied, and never changed. It stops "
        "if there is an acb.sqlite already. docs/players-and-accounts.md is the guide.",
    )
    importing.add_argument(
        "file", type=Path, metavar="FILE", help="the old database, acbserver.sqlite"
    )
    reference = commands.add_parser("docs", help="write the protocol reference from the classes")
    reference.add_argument("--check", action="store_true", help="exit 1 if it is out of date")
    arguments, unknown = parser.parse_known_args(argv)
    _check_usage(parser, arguments, unknown)
    match arguments.command:
        case "serve":
            _serve(arguments.config)
        case "check":
            _check(arguments.config)
        case "simulate":
            _simulate(arguments)
        case "logs":
            wanted = Filter(
                player=arguments.player or "",
                connection=arguments.connection,
                session=arguments.session,
                areas=tuple(arguments.area or ()),
                events=tuple(arguments.event or ()),
                level=LEVELS[arguments.level],
            )
            _logs(arguments.config, arguments.run or "", wanted, arguments.follow)
        case "status":
            _status(arguments)
        case "psn-key":
            _psn_key(arguments.config, arguments.issuer, arguments.recordings)
        case "accounts" | "grant" as command:
            try:
                (_accounts if command == "accounts" else _grant)(arguments)
            except (ConfigError, StartError, CommandFailed) as error:
                sys.exit(f"error: {error}")
        case "overlay":
            _overlay(arguments)
        case "import-go":
            _import_go(arguments.config, arguments.file)
        case "docs":
            _docs(arguments.check)
        case _:
            _decode(arguments.file, arguments.protocol, arguments.method)


if __name__ == "__main__":
    main()
