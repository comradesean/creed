"""The commands for who works on the protocol: what a capture holds, and the reference."""

import argparse
import sys
from pathlib import Path

from acb import docs, evidence
from acb.builds import v1_00
from acb.capture import Call, Direction, Replay, read_capture
from acb.commands.base import Command, Commands
from acb.messages.uplay_win import GetUserToken
from acb.own_command import own_command
from acb.rmc import ErrorEnvelope, Protocol, ReplyEnvelope, RequestEnvelope


class Decode(Command):
    name = "decode"

    def add_to(self, commands: Commands, settings: argparse.ArgumentParser) -> None:
        decode = commands.add_parser(
            self.name,
            help="list the calls in a capture, with their private contents",
            description="List the calls in a capture. The bodies are shown in full, as hex, so "
            "this prints private contents: names, tickets and passwords. Do not share it.",
        )
        decode.add_argument("file", type=Path)
        decode.add_argument("--protocol", type=_number, help="only this protocol number")
        decode.add_argument("--method", type=_number, help="only this method number")

    def run(self, arguments: argparse.Namespace) -> None:
        protocol, method = arguments.protocol, arguments.method
        print("warning: captures are private; do not share this output", file=sys.stderr)
        capture = read_capture(arguments.file)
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


class Docs(Command):
    name = "docs"

    def add_to(self, commands: Commands, settings: argparse.ArgumentParser) -> None:
        reference = commands.add_parser(
            self.name, help="write the protocol reference from the classes"
        )
        reference.add_argument("--check", action="store_true", help="exit 1 if it is out of date")

    def run(self, arguments: argparse.Namespace) -> None:
        try:
            text = docs.render_reference(v1_00.BUILD, evidence.V1_00)
        except docs.NoRepository as error:
            sys.exit(f"error: {error}")
        if not arguments.check:
            docs.REFERENCE.parent.mkdir(parents=True, exist_ok=True)
            docs.REFERENCE.write_text(text, encoding="utf-8", newline="\n")
        # Read with universal newlines: a checkout may have changed the line endings.
        elif not docs.REFERENCE.is_file() or docs.REFERENCE.read_text(encoding="utf-8") != text:
            sys.exit(f"{docs.REFERENCE} is out of date: run {own_command('docs')}")


def _number(text: str) -> int:
    return int(text, 0)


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
