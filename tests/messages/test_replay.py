"""Every captured call that has a class is read and written back byte for byte.

A failure names the call and the sizes, never what was in it: captures hold names and tickets.
"""

from collections import Counter
from collections.abc import Iterable
from typing import Any

import pytest

from acb.builds import v1_00
from acb.capture import Call, Direction
from acb.rmc import (
    CallSet,
    Protocol,
    Reply,
    ReplyEnvelope,
    Request,
    RequestEnvelope,
    ServerRequest,
)
from acb.wire import U32, DecodeError, EncodeError, Record, String

#: Calls that must have a class and be in the captures.
EXPECTED_CALLS: set[tuple[Protocol, int]] = {
    (Protocol.AUTHENTICATION, 1),
    (Protocol.AUTHENTICATION, 3),
    (Protocol.SECURE, 4),
    (Protocol.PERSISTENT_STORE, 4),
    (Protocol.UBI_ACCOUNT_MANAGEMENT, 3),
    (Protocol.PRIVILEGES, 1),
    (Protocol.LOCALIZATION, 2),
    (Protocol.TRACKING_EXT, 1),
    (Protocol.GAME_INFO, 5),
    (Protocol.NAT_TRAVERSAL_RELAY, 1),
    (Protocol.NAT_TRAVERSAL_RELAY, 2),
    *((Protocol.GAME_SESSION, method) for method in (1, 2, 4, 5, 7, 8, 9, 21, 23)),
    (Protocol.CONTACTS_EXTENSIONS, 3),
    (Protocol.SONY_NP, 1),
    *((Protocol.NEWS, method) for method in (2, 8, 9, 10)),
    (Protocol.UBI_NEWS, 1),
    (Protocol.SINGLE_PLAYER_STATS, 1),
    *((Protocol.HERMES_PLAYER_STATS, method) for method in (2, 3, 4, 5)),
    (Protocol.UPLAY_WIN, 5),
}

#: (capture file name, protocol, method) -> why our own server's reply there is wrong.
#: A request, and anything else the game sent, is never excused.
KNOWN_BAD_REPLIES: dict[tuple[str, Protocol, int], str] = {
    # Our server was still guessing the shape of this reply: it sent each principal
    # with a u32 0 where the identity, a QBuffer, belongs.
    (f"{capture}-rdv.acbcap", Protocol.SONY_NP, 1): "a guessed reply shape"
    for capture in ("20260811-202043", "20260811-202544", "20260811-202901", "20260811-203313")
}

Captures = Iterable[tuple[str, list[Call]]]  # by file name


def _replay(record: type[Record], body: bytes) -> str | None:
    """What goes wrong when `body` is read as `record` and written again.

    The decoded record is never given a name, so no assertion or traceback can show it.
    """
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
    used: set[tuple[str, Protocol, int]] = set()
    for capture, captured in captures:
        for call in captured:
            envelope = call.envelope
            if not isinstance(envelope, ReplyEnvelope):
                continue
            request = calls.find(envelope.protocol, envelope.method)
            if request is None:
                continue
            key = (capture, request.protocol, request.method)
            reply = calls.reply_to(request)
            if problem := _replay(reply, envelope.body):
                if call.direction == Direction.OUTBOUND and key in excused:
                    used.add(key)
                    continue
                where = f"{capture} {reply.__name__} (method {envelope.method})"
                failures.append(f"{where}: {problem}")
    for capture, protocol, method in sorted(excused.keys() - used):
        where = f"{capture} {_number(protocol, method)}"
        failures.append(f"{where}: KNOWN_BAD_REPLIES excuses no failing reply")
    return failures


def _number(protocol: int, method: int) -> str:
    name = Protocol(protocol).name if protocol in set(Protocol) else f"{protocol:#04x}"
    return f"{name}/{method}"


def _not_captured(expected: set[tuple[Protocol, int]], captured: list[Call]) -> list[str]:
    """The expected calls of which no request was captured. A reply alone does not show one."""
    seen = {
        (call.envelope.protocol, call.envelope.method)
        for call in captured
        if isinstance(call.envelope, RequestEnvelope)
    }
    return [_number(*call) for call in sorted(expected - seen)]


@pytest.fixture(scope="module")
def captures(captured_files: list[Any]) -> list[tuple[str, list[Call]]]:
    return [(replayed.path.name, replayed.calls) for replayed in captured_files]


def test_expected_calls_have_a_class() -> None:
    missing = [
        _number(*call) for call in sorted(EXPECTED_CALLS) if not v1_00.BUILD.calls.find(*call)
    ]
    assert not missing


def test_expected_calls_were_captured(captured_calls: list[Call]) -> None:
    missing = _not_captured(EXPECTED_CALLS, captured_calls)
    assert not missing


def test_captured_requests_replay(captures: list[tuple[str, list[Call]]]) -> None:
    """Every request with a class decodes fully and encodes to the same bytes."""
    failures, _ = _check_requests(v1_00.BUILD.calls, captures)
    assert not failures, "\n".join(failures)


def test_every_captured_call_has_a_class(captured_calls: list[Call]) -> None:
    without = {
        _number(call.envelope.protocol, call.envelope.method)
        for call in captured_calls
        if isinstance(call.envelope, RequestEnvelope)
        and not v1_00.BUILD.calls.find(call.envelope.protocol, call.envelope.method)
    }
    assert not sorted(without)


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


def test_only_a_request_shows_that_a_call_was_captured() -> None:
    expected = {(Protocol.SECURE, 1), (Protocol.SECURE, 2)}
    captured = [_reply(b""), _request(b"", method=2, direction=Direction.OUTBOUND)]
    assert _not_captured(expected, captured) == ["SECURE/1"]


def test_an_entry_that_excuses_nothing_is_reported() -> None:
    excused = {("a", Protocol.SECURE, 1): "test"}
    stale = "a SECURE/1: KNOWN_BAD_REPLIES excuses no failing reply"
    good = _reply(b"\0\0\0\0")
    assert _check_replies(_MADE_UP, [("a", [good])], excused) == [stale]
    assert _check_replies(_MADE_UP, [], excused) == [stale]
    assert _check_replies(_MADE_UP, [("a", [good, _reply(b"")])], excused) == []


def test_only_a_reply_of_our_server_can_be_excused() -> None:
    excused = {("a", Protocol.SECURE, 1): "test"}
    ours = _reply(b"")
    theirs = _reply(b"", direction=Direction.INBOUND)
    assert _check_replies(_MADE_UP, [("a", [ours])], excused) == []
    assert len(_check_replies(_MADE_UP, [("a", [ours, theirs])], excused)) == 1
    assert len(_check_replies(_MADE_UP, [("a", [ours]), ("b", [ours])], excused)) == 1
    assert len(_check_replies(_MADE_UP, [("b", [ours])], {})) == 1
