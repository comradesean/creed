"""Command line: python -m acb."""

import argparse
import sys
from pathlib import Path

from acb.capture import Call, Direction, Replay, read_capture
from acb.rmc import ErrorEnvelope, Protocol, ReplyEnvelope, RequestEnvelope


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


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m acb")
    commands = parser.add_subparsers(dest="command", required=True)
    decode = commands.add_parser("decode", help="list the calls in a capture")
    decode.add_argument("file", type=Path)
    decode.add_argument("--protocol", type=_number, help="only this protocol number")
    decode.add_argument("--method", type=_number, help="only this method number")
    arguments = parser.parse_args(argv)
    _decode(arguments.file, arguments.protocol, arguments.method)


if __name__ == "__main__":
    main()
