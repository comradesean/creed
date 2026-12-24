"""Whole captures, answered by us and by the Go server.

Every call that matters to a session is made again, in the order of the capture and as the player
who made it, so each reply depends on all that came before it. A reply may differ from the Go
server's only as `DIFFERENCES` says. A failure names calls and fields, never what is in them:
captures hold names, tickets and addresses.

These captures do not prove every rule. Without one of these the comparison still passes, so only
the unit tests cover them:

- the check for a full session: no captured session was full;
- `RemoveParticipants`: the removed player leaves by itself, or the session ends, before anybody
  looks;
- `UpdateSession`: nobody is told of the session after its change;
- that `MigrateSession` makes the caller the host.

The end of a connection is no call, so it is not made again. The Go server of these captures did
nothing about it either: b3d2947 came later.
"""

import logging
from collections import defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, replace
from typing import Any

import pytest
from go_server import caller_of, differing_paths, dispatcher

from acb.builds import v1_00
from acb.capture import Call, Direction
from acb.messages.common import SessionKey
from acb.messages.contacts import RetrieveGameSessionFromContactReply
from acb.messages.game_session import CreateSessionReply, SearchSessionsReply
from acb.messages.nat_traversal import InitiateProbe, RequestProbeInitiation
from acb.messages.persistent_store import GetItem, GetItemReply
from acb.messages.secure import RegisterExReply
from acb.rmc import (
    Protocol,
    Reply,
    ReplyEnvelope,
    Request,
    RequestEnvelope,
    ServerRequest,
    decode_envelope,
)
from acb.services import Caller
from acb.storage import Database
from acb.storage.players import FIRST_PRINCIPAL
from acb.wire import Record, Url

#: By name, whether the Go server corrected the port that RPCS3 gets wrong. It did from aaf8a0e on.
CAPTURES = {
    # The only one here in which a search with `MAX_CURRENT_SLOTS` finds a session.
    "20260823-055659-rdv": False,
    "20260823-095535-rdv": True,
    "20260824-042944-rdv": True,
    "20260824-060736-rdv": True,
    "20260824-072418-rdv": True,
}

#: Every call of these is made again. So is `GetItem`, by which the server knows the build.
PROTOCOLS = frozenset(
    {
        Protocol.SECURE,
        Protocol.NAT_TRAVERSAL_RELAY,
        Protocol.GAME_SESSION,
        Protocol.CONTACTS_EXTENSIONS,
    }
)

#: The fields that may differ, by the reply they are in, and why.
DIFFERENCES: dict[type[Reply], dict[str, str]] = {
    RegisterExReply: {"connection_id": "random"},
    GetItemReply: {"contents": "the settings tree was pruned after the last capture (42967ed)"},
}

_NO_SESSION = 0  # an id that we never give


@dataclass(frozen=True)
class _Introduction:
    principal: int  # who is told
    probe: InitiateProbe


def _keys(value: Any) -> Iterator[SessionKey]:
    """The session keys in a message, wherever they are."""
    if isinstance(value, SessionKey):
        yield value
    elif isinstance(value, Record):
        for field in value.fields():
            yield from _keys(getattr(value, field.name))
    elif isinstance(value, list):
        for item in value:
            yield from _keys(item)


def _translate(message: Record, ids: dict[int, int]) -> None:
    """From the session ids of the capture to ours."""
    for key in _keys(message):
        key.session_id = ids.get(key.session_id, _NO_SESSION)


def _database(callers: Iterable[Caller]) -> Database:
    """One in which each caller has its captured number. Contacts are looked up by name there."""
    database = Database(None)
    last = FIRST_PRINCIPAL - 1
    for principal, name in sorted({(caller.principal, caller.name) for caller in callers}):
        while last < principal - 1:
            last = database.players.principal_for(f"nobody {last}")
        last = database.players.principal_for(name)
        if last != principal:
            pytest.fail("two players of the capture share a name or a number")
    return database


def _kind(envelope: RequestEnvelope) -> type[Request]:
    kind = v1_00.BUILD.calls.find(envelope.protocol, envelope.method)
    assert kind is not None
    return kind


def _first_answers(calls: list[Call]) -> dict[int, Any]:
    """By the identity of the request. The Go server often answered a resent request again, and
    the game took the first answer."""
    answers: dict[int, Any] = {}
    for call in calls:
        if call.direction == Direction.OUTBOUND and call.request is not None:
            answers.setdefault(id(call.request), call.envelope)
    return answers


class _Comparison:
    """One capture, made again call by call on a server of our own."""

    def __init__(self, calls: list[Call], *, remap_peer_port: bool) -> None:
        self.failures: list[str] = []
        self.sessions = 0  # how many the Go server's replies described
        self._calls = calls
        self._answers = _first_answers(calls)
        self._ids: dict[int, int] = {}  # of our sessions, by the captured ones
        self._pushed: list[_Introduction] = []
        by_peer: dict[str, list[Call]] = defaultdict(list)
        for call in calls:
            by_peer[call.peer].append(call)
        self._callers = {peer: self._caller(own) for peer, own in by_peer.items()}
        self._database = _database(self._callers.values())
        self._server = dispatcher(self._database, remap_peer_port=remap_peer_port)

    def _caller(self, calls: list[Call]) -> Caller:
        caller = caller_of(calls)

        def push(request: ServerRequest) -> bool:
            assert isinstance(request, InitiateProbe)
            self._pushed.append(_Introduction(caller.principal, request))
            return True

        caller.push = push
        return caller

    def run(self) -> None:
        for number, call in enumerate(self._calls):
            envelope = call.envelope
            if call.direction != Direction.INBOUND or not isinstance(envelope, RequestEnvelope):
                continue
            kind = _kind(envelope)
            if kind.protocol not in PROTOCOLS and kind is not GetItem:
                continue
            self._pushed.clear()
            wrong = self._reply(kind, envelope, self._callers[call.peer])
            if kind is RequestProbeInitiation:
                theirs = _introductions(self._calls[number + 1 :], self._callers)
                wrong += _compare_probes(self._pushed, theirs)
            elif self._pushed:
                wrong.append("a probe is sent, which only RequestProbeInitiation may cause")
            self.failures += [f"call {number}, {kind.__name__}: {what}" for what in wrong]
        self._database.close()

    def _reply(self, kind: type[Request], envelope: RequestEnvelope, caller: Caller) -> list[str]:
        """Answer a captured request. What is wrong with the reply."""
        request = kind.decode(envelope.body)
        _translate(request, self._ids)
        answer = self._server.answer(replace(envelope, body=request.encode()).encode(), caller)
        assert answer is not None
        our_answer, their_answer = decode_envelope(answer), self._answers.get(id(envelope))
        if not isinstance(our_answer, ReplyEnvelope) or not isinstance(their_answer, ReplyEnvelope):
            return [f"{type(our_answer).__name__}, not {type(their_answer).__name__}"]
        reply = v1_00.BUILD.calls.reply_to(kind)
        ours, theirs = reply.decode(our_answer.body), reply.decode(their_answer.body)
        if isinstance(ours, CreateSessionReply) and isinstance(theirs, CreateSessionReply):
            self._ids[theirs.key.session_id] = ours.key.session_id
        _translate(theirs, self._ids)
        if isinstance(theirs, SearchSessionsReply | RetrieveGameSessionFromContactReply):
            self.sessions += len(list(_keys(theirs)))
        allowed = DIFFERENCES.get(reply, {})
        return [f"{path} differs" for path in differing_paths(ours, theirs) if path not in allowed]


def _introductions(following: list[Call], callers: dict[str, Caller]) -> list[_Introduction]:
    """What the Go server sent for a request for an introduction, until it got the next one."""
    found: list[_Introduction] = []
    for call in following:
        envelope = call.envelope
        if not isinstance(envelope, RequestEnvelope):
            continue
        kind = _kind(envelope)
        if kind is RequestProbeInitiation:
            break
        if kind is InitiateProbe:
            probe = InitiateProbe.decode(envelope.body)
            found.append(_Introduction(callers[call.peer].principal, probe))
    return found


def _compare_probes(ours: list[_Introduction], theirs: list[_Introduction]) -> list[str]:
    """What is wrong with the probes that we sent.

    The game names each player twice, by a local and a public address. The Go server sent a probe
    for each of the two, both the same. We send one.
    """
    found: list[str] = []
    if len({one.principal for one in ours}) != len(ours):
        found.append("a player gets more than one probe")
    if {one.principal for one in ours} != {one.principal for one in theirs}:
        found.append("the probes go to other players")
    for one in ours:
        paths = {
            path
            for other in theirs
            if other.principal == one.principal
            for path in differing_paths(one.probe, other.probe)
        }
        found += [f"{path} of a probe differs" for path in sorted(paths)]
    return found


@pytest.mark.parametrize(("name", "remap"), CAPTURES.items(), ids=CAPTURES)
def test_a_capture_goes_as_with_the_go_server(
    captured_files: list[Any], caplog: pytest.LogCaptureFixture, name: str, remap: bool
) -> None:
    # pytest shows what a failing test logged, and that has names and addresses.
    caplog.set_level(logging.CRITICAL + 1, "acb")
    found = [each for each in captured_files if each.path.stem == name]
    if not found:
        pytest.skip("this capture is not in the folder")
    [replayed] = found
    # A call that was not rebuilt would be missing from the comparison without a word.
    assert replayed.file.problem is None
    assert replayed.problems == []
    comparison = _Comparison(replayed.calls, remap_peer_port=remap)
    comparison.run()
    assert not comparison.failures, "\n".join(comparison.failures)
    assert comparison.sessions, "nobody saw a session, so little was compared"


def test_a_wrong_probe_is_found_and_named_without_its_address() -> None:
    def introduction(principal: int, port: str) -> _Introduction:
        url = Url("prudp", {"address": "192.0.2.1", "port": port})
        return _Introduction(principal, InitiateProbe(url=url))

    right, port, player = (
        introduction(65536, "3658"),
        introduction(65536, "3659"),
        introduction(65537, "3658"),
    )
    assert _compare_probes([right], [right, right]) == []
    assert _compare_probes([], []) == []
    assert _compare_probes([port], [right, right]) == ["url.port of a probe differs"]
    assert _compare_probes([right, right], [right]) == ["a player gets more than one probe"]
    for ours, theirs in (([], [right]), ([right], []), ([player], [right])):
        assert _compare_probes(ours, theirs) == ["the probes go to other players"]
