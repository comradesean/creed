"""Command line: python -m acb."""

import argparse
import asyncio
import io
import os
import sys
from collections import Counter, defaultdict
from collections.abc import Sequence
from ipaddress import AddressValueError, IPv4Address
from pathlib import Path
from typing import TextIO

from acb import docs, evidence
from acb.app import StartError, psn_keys_folder, serve
from acb.builds import v1_00
from acb.capture import Call, Cause, Direction, Replay, read_capture
from acb.check import ERROR, check
from acb.config import ConfigError, load_config
from acb.formats.npticket import RPCN, BadTicket, NpTicket, psn_key_file
from acb.formats.psn_key import NoKey, different, find_key, store_key
from acb.log import AREAS, LEVELS, Filter, NothingToShow, OutputClosed, show
from acb.messages.secure import RegisterEx
from acb.rmc import ErrorEnvelope, Protocol, ReplyEnvelope, RequestEnvelope
from acb.sim import ScenarioFailed, ServerAddress, simulate
from acb.wire import DecodeError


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
        sys.exit(f"{docs.REFERENCE} is out of date: run python -m acb docs")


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


def _logs(settings: Path | None, run: str, wanted: Filter, follow: bool) -> None:
    def tell(text: str) -> None:
        if sys.stderr is None:  # it was closed at the start, and `print` would take the other
            return
        try:
            print(text, file=sys.stderr, flush=True)
        except OSError:
            _discard(sys.stderr)  # nobody reads it, but the events are on the other

    try:
        show(load_config(settings).runs, run, wanted, sys.stdout, tell, follow=follow)
    except OutputClosed:
        _discard(sys.stdout)
    except (ConfigError, NothingToShow, OSError) as error:
        tell(f"error: {error}")
        sys.exit(1)


def _discard(output: TextIO) -> None:
    """Leads an output that nobody reads to nowhere. Python writes the rest of it at its exit,
    and would fail then."""
    nowhere = os.open(os.devnull, os.O_WRONLY)
    os.dup2(nowhere, output.fileno())
    os.close(nowhere)


def _registered_tickets(recordings: Sequence[Path]) -> list[NpTicket]:
    """The tickets of Sony in the recordings. It prints how many registrations there were, and
    why the others do not count. Nothing that a registration says is shown."""
    tickets = []
    found: Counter[str] = Counter()
    opened = unread = 0
    for path in recordings:
        try:
            capture = read_capture(path)
        except OSError as error:
            print(f"{path}: {error.strerror}", file=sys.stderr)
            continue
        opened += 1
        if capture.problem:
            print(capture.problem, file=sys.stderr)
        replay = Replay(capture.records)
        for call in replay:
            request = call.envelope
            if (
                call.direction != Direction.INBOUND
                or not isinstance(request, RequestEnvelope)
                or (request.protocol, request.method) != (RegisterEx.protocol, RegisterEx.method)
            ):
                continue
            try:
                login = RegisterEx.decode(request.body).login_data
                if login.class_name != "SonyNPTicket":
                    found["without a PSN ticket"] += 1
                    continue
                ticket = NpTicket.from_login_data(login.contents)
            except (DecodeError, BadTicket):
                found["that cannot be read"] += 1
                continue
            if ticket.issuer == RPCN:
                found["with a ticket of RPCN, skipped: its key is known"] += 1
            elif not ticket.issuer:
                found["with a ticket that nobody signed"] += 1
            else:
                found["with a ticket of another issuer"] += 1
                tickets.append(ticket)
        unread += sum(problem.cause != Cause.BAD_CHECKSUM for problem in replay.problems)
    print(f"{_count(opened, 'recording')} with {_count(found.total(), 'registration')}")
    for what, times in found.items():
        print(f"  {times} {what}")
    if unread:
        print(f"  {_count(unread, 'other piece')} of traffic could not be read")
    return tickets


def _count(number: int, what: str) -> str:
    return f"{number} {what}" if number == 1 else f"{number} {what}s"


def _find_key(folder: Path, issuer: str, tickets: Sequence[NpTicket]) -> bool:
    """Writes the key of one issuer, and says so. False if it was there already."""
    registrations = _count(len(tickets), "registration")
    try:
        file = psn_key_file(folder, issuer)
    except ValueError:
        # Its name is not shown: it is not the number of a key.
        raise NoKey(f"the issuer of {registrations} cannot have a key here") from None
    count = len(different(tickets))
    print(f"issuer {issuer}: {registrations}, {_count(count, 'different ticket')}")
    if count < 2:
        raise NoKey(
            "two different tickets are needed: start the game once more with traffic_log = true, "
            "and give both recordings"
        )
    key = find_key(tickets)
    if key is None:
        raise NoKey("these tickets are not signed as expected, so no key was found")
    try:
        new = store_key(file, key)
    except OSError as error:
        raise NoKey(f"{file} was not written: {error.strerror}") from None
    print(f"the key is now in {file}" if new else f"the key is already there: {file}")
    return new


def _psn_key(settings: Path | None, recordings: Sequence[Path]) -> None:
    try:
        folder = psn_keys_folder(load_config(settings))
    except ConfigError as error:
        sys.exit(f"error: {error}")
    assert folder is not None  # settings from a file, and the defaults, always have one
    by_issuer: defaultdict[str, list[NpTicket]] = defaultdict(list)
    for ticket in _registered_tickets(recordings):
        by_issuer[ticket.issuer].append(ticket)
    failed = not by_issuer
    if failed:
        print(
            f"{ERROR}no ticket of Sony's PSN was found. It takes a real PS3 that is signed in to "
            "PSN, and two starts of the game with traffic_log = true"
        )
    wrote = False
    for issuer, tickets in by_issuer.items():
        try:
            wrote |= _find_key(folder, issuer, tickets)
        except NoKey as error:
            print(f"{ERROR}{error}")
            failed = True
    if wrote:
        print(
            "The server will believe whoever made these tickets. Keep a key only if nobody but "
            "your own console played in the recordings.\n"
            "Next: restart the server. python -m acb check says whether it can start."
        )
    if failed:
        sys.exit(1)


def _simulate(server: ServerAddress | None, loss: float, seed: int, players: int) -> None:
    try:
        asyncio.run(simulate(server, loss, seed, print, players=players))
    except (ScenarioFailed, StartError) as error:
        sys.exit(f"error: simulated player: {error}")


def main(argv: list[str] | None = None) -> None:
    if isinstance(sys.stdout, io.TextIOWrapper):
        # A path may have characters that the console cannot show.
        sys.stdout.reconfigure(errors="backslashreplace")
    parser = argparse.ArgumentParser(prog="python -m acb")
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
        help="take a simulated player to the multiplayer menu, or two through a match; exit 1 if "
        "that fails",
        description="Take a simulated player from the first request to the multiplayer menu, or "
        "two through a match, on a network that loses, swaps and doubles datagrams. This does not "
        "show that the game itself works.",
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
        "if a key is missing afterwards. This prints no name and no ticket.",
    )
    finder.add_argument(
        "recordings",
        type=Path,
        nargs="+",
        metavar="RECORDING",
        help="a traffic.acbcap, which a run of the server has with traffic_log = true",
    )
    reference = commands.add_parser("docs", help="write the protocol reference from the classes")
    reference.add_argument("--check", action="store_true", help="exit 1 if it is out of date")
    arguments = parser.parse_args(argv)
    match arguments.command:
        case "serve":
            _serve(arguments.config)
        case "check":
            _check(arguments.config)
        case "simulate":
            _simulate(arguments.server, arguments.loss, arguments.seed, arguments.players)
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
        case "psn-key":
            _psn_key(arguments.config, arguments.recordings)
        case "docs":
            _docs(arguments.check)
        case _:
            _decode(arguments.file, arguments.protocol, arguments.method)


if __name__ == "__main__":
    main()
