"""Every captured call that has a class is read and written back byte for byte.

A failure names the call and the sizes, never what was in it: captures hold names and tickets.
"""

import warnings
from collections import Counter
from collections.abc import Iterable
from typing import Any

import pytest

from acb.builds import v1_00
from acb.capture import Call, Direction
from acb.rmc import (
    CallSet,
    ErrorEnvelope,
    Protocol,
    Reply,
    ReplyEnvelope,
    Request,
    RequestEnvelope,
    ServerRequest,
)
from acb.wire import U32, DecodeError, EncodeError, Record, String

#: Calls that must have a class and be in the captures.
EXPECTED_CALLS: set[tuple[Protocol, int]] = set()

#: (capture file name, protocol, method) -> why our own server's reply there is wrong.
#: A request, and anything else the game sent, is never excused.
KNOWN_BAD_REPLIES: dict[tuple[str, Protocol, int], str] = {}

Captures = Iterable[tuple[str, list[Call]]]  # by file name


def _replay(record: type[Record], body: bytes) -> str | None:
    """What goes wrong when `body` is read as `record` and written again."""
    try:
        encoded = record.decode(body).encode()
    except DecodeError as error:
        return f"{len(body)} bytes: {error}"
    except EncodeError as error:  # its reason quotes the value
        return f"{len(body)} bytes: cannot be written back at {'.'.join(error.path)}"
    except Exception as error:  # noqa: BLE001 - its text may quote the body
        return f"{len(body)} bytes: {type(error).__name__}"
    if encoded != body:
        return f"{len(body)} bytes: written back differently, as {len(encoded)} bytes"
    return None


def _check_requests(
    calls: CallSet, captures: Captures
) -> tuple[list[str], Counter[tuple[int, int]]]:
    """The failures, and how often each call without a class was seen."""
    failures: list[str] = []
    unknown: Counter[tuple[int, int]] = Counter()
    for capture, captured in captures:
        for call in captured:
            envelope = call.envelope
            if not isinstance(envelope, RequestEnvelope):
                continue
            request = calls.find(envelope.protocol, envelope.method)
            if request is None:
                unknown[envelope.protocol, envelope.method] += 1
                continue
            where = f"{capture} {request.__name__} (method {envelope.method})"
            if issubclass(request, ServerRequest) != (call.direction == Direction.OUTBOUND):
                failures.append(f"{where}: sent by the other side")
            if problem := _replay(request, envelope.body):
                failures.append(f"{where}: {problem}")
    return failures, unknown


def _check_replies(
    calls: CallSet, captures: Captures, excused: dict[tuple[str, Protocol, int], str]
) -> list[str]:
    failures: list[str] = []
    for capture, captured in captures:
        for call in captured:
            envelope = call.envelope
            if not isinstance(envelope, ReplyEnvelope):
                continue
            request = calls.find(envelope.protocol, envelope.method)
            if request is None:
                continue
            key = (capture, request.protocol, request.method)
            if call.direction == Direction.OUTBOUND and key in excused:
                continue
            reply = calls.reply_to(request)
            if problem := _replay(reply, envelope.body):
                where = f"{capture} {reply.__name__} (method {envelope.method})"
                failures.append(f"{where}: {problem}")
    return failures


def _number(protocol: int, method: int) -> str:
    name = Protocol(protocol).name if protocol in set(Protocol) else f"{protocol:#04x}"
    return f"{name}/{method}"


@pytest.fixture(scope="module")
def captures(captured_files: list[Any]) -> list[tuple[str, list[Call]]]:
    return [(replayed.path.name, replayed.calls) for replayed in captured_files]


def test_expected_calls_have_a_class() -> None:
    missing = [
        _number(*call) for call in sorted(EXPECTED_CALLS) if not v1_00.BUILD.calls.find(*call)
    ]
    assert not missing


def test_expected_calls_were_captured(captured_calls: list[Call]) -> None:
    seen = {
        (call.envelope.protocol, call.envelope.method)
        for call in captured_calls
        if not isinstance(call.envelope, ErrorEnvelope)
    }
    missing = [_number(*call) for call in sorted(EXPECTED_CALLS - seen)]
    assert not missing


def test_captured_requests_replay(captures: list[tuple[str, list[Call]]]) -> None:
    """Every request with a class decodes fully and encodes to the same bytes."""
    failures, unknown = _check_requests(v1_00.BUILD.calls, captures)
    assert not failures, "\n".join(failures)
    if unknown:  # not yet a failure; a warning shows in the summary of a passing run
        pairs = ", ".join(f"{_number(*call)} x{count}" for call, count in sorted(unknown.items()))
        warnings.warn(
            f"{unknown.total()} captured calls have no class, "
            f"in {len(unknown)} (protocol, method) pairs: {pairs}",
            stacklevel=1,
        )


def test_captured_replies_decode(captures: list[tuple[str, list[Call]]]) -> None:
    """Every reply with a class decodes fully and encodes to the same bytes,
    except those in KNOWN_BAD_REPLIES."""
    failures = _check_replies(v1_00.BUILD.calls, captures, KNOWN_BAD_REPLIES)
    assert not failures, "\n".join(failures)


# The checks themselves, on made-up traffic: the build starts out with no classes.


class _Rename(Request, protocol=Protocol.SECURE, method=1):
    name = String(evidence="test")


class _RenameReply(Reply, to=_Rename):
    result = U32(evidence="test")


class _Push(ServerRequest, protocol=Protocol.SECURE, method=2):
    pass


_MADE_UP = CallSet(_Rename, _Push)


def _request(body: bytes, method: int = 1, direction: Direction = Direction.INBOUND) -> Call:
    envelope = RequestEnvelope(Protocol.SECURE, 1, method, body)
    return Call(direction, "peer", envelope, None)


def _reply(body: bytes, direction: Direction = Direction.OUTBOUND) -> Call:
    return Call(direction, "peer", ReplyEnvelope(Protocol.SECURE, 1, 1, body), None)


def test_a_good_request_passes_and_an_unknown_one_is_counted() -> None:
    good = _request(b"\x02\0a\0")
    other = _request(b"", method=9)
    assert _check_requests(_MADE_UP, [("a", [good, other, other])]) == (
        [],
        Counter({(0x0B, 9): 2}),
    )


def test_a_bad_request_is_reported_without_its_contents() -> None:
    bad = _request(b"\x0c\0testplayer1\0\xff")
    wrong_way = _request(b"", method=2)
    failures, _ = _check_requests(_MADE_UP, [("a", [bad, wrong_way])])
    assert failures == [
        "a _Rename (method 1): 15 bytes: _Rename: 1 bytes left over",
        "a _Push (method 2): sent by the other side",
    ]


def test_only_a_reply_of_our_server_can_be_excused() -> None:
    excused = {("a", Protocol.SECURE, 1): "test"}
    theirs = _reply(b"", direction=Direction.INBOUND)
    assert _check_replies(_MADE_UP, [("a", [_reply(b"")])], excused) == []
    assert len(_check_replies(_MADE_UP, [("a", [theirs])], excused)) == 1
    assert len(_check_replies(_MADE_UP, [("b", [_reply(b"")])], excused)) == 1
    assert _check_replies(_MADE_UP, [("b", [_reply(b"\0\0\0\0")])], excused) == []
