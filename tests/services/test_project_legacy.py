"""Protocol 0x79: everybody gets the settings, and no call is ever refused."""

import logging
from typing import Any

import pytest
from consoles import Lobby
from server_log import caught

from acb.builds import v1_00
from acb.config import MOST_RECRUITS
from acb.messages.game_profile import (
    CALLS,
    ACPLAssassin,
    AssassinType,
    ContractType,
    GetACPLAssassins,
    GetACPLAssassinsReply,
    GetACPLCash,
    GetACPLCashReply,
    GetACPLCollections,
    GetACPLCollectionsReply,
    GetACPLContracts,
    GetACPLContractsReply,
    GetACPLLandmarks,
    GetACPLLandmarksReply,
    RegisterSaveGame,
    RegisterSaveGameReply,
    UpdateAssassins,
    UpdateAssassinsReply,
    UpdateContracts,
    UpdateContractsReply,
    UpdateSaveGame,
    UpdateSaveGameReply,
)
from acb.prudp import FRAGMENT_SIZE
from acb.rmc import Reply, ReplyEnvelope, Request, RequestEnvelope, decode_envelope
from acb.services.project_legacy import ProjectLegacy

SETTINGS = ProjectLegacy(
    save_id=2**64 - 1,
    cash=0xFFFF_FFFF,
    collections=1,
    landmarks=0x1FFF,
    contracts=0x01FF_FFFF,
    assassins={3: 1200, 0xFFFF_FFFF: 40},
)
UPDATES = [
    (
        UpdateAssassins(sgid=1, assassins=[AssassinType(id=3, level=5, xp=1200)]),
        UpdateAssassinsReply(),
    ),
    (
        UpdateContracts(
            sgid=1, contracts=ContractType(contract_unlock=0xFFFF_FFFF, contract_success=1)
        ),
        UpdateContractsReply(),
    ),
    (UpdateSaveGame(sgid=1, last_save_time=1_786_571_273), UpdateSaveGameReply()),
]
EVERY = [
    (
        RegisterSaveGame(display_index=-1, label="invented", last_save_time=1),
        RegisterSaveGameReply(sgid=2**64 - 1),
    ),
    (
        GetACPLAssassins(sgid=1),
        GetACPLAssassinsReply(
            assassins=[ACPLAssassin(id=3, xp=1200), ACPLAssassin(id=0xFFFF_FFFF, xp=40)]
        ),
    ),
    (GetACPLCash(), GetACPLCashReply(cash=0xFFFF_FFFF)),
    (GetACPLCollections(), GetACPLCollectionsReply(collections=1)),
    (GetACPLContracts(sgid=1), GetACPLContractsReply(contracts=0x01FF_FFFF)),
    (GetACPLLandmarks(), GetACPLLandmarksReply(landmarks=0x1FFF)),
    *UPDATES,
]


def name(value: Any) -> str:
    return type(value).__name__


@pytest.fixture(autouse=True)
def _settings(lobby: Lobby, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, "acb")
    lobby.serve(project_legacy=SETTINGS)


def answered(lobby: Lobby, kind: type[Request], body: bytes) -> bytes:
    """The body of the reply to a call with this body, whatever it is."""
    call = RequestEnvelope(kind.protocol, 3, kind.method, body)
    answer = lobby.dispatcher.answer(call.encode(), lobby.host.caller)
    assert answer is not None
    envelope = decode_envelope(answer)
    assert isinstance(envelope, ReplyEnvelope)
    return envelope.body


def test_the_cases_are_all_calls_of_the_protocol() -> None:
    assert {type(request) for request, _ in EVERY} == set(CALLS)
    assert {call for call in v1_00.BUILD.calls if call.protocol == 0x79} == set(CALLS)


@pytest.mark.parametrize(("request_", "reply"), EVERY, ids=name)
def test_every_player_gets_the_settings(lobby: Lobby, request_: Request, reply: Reply) -> None:
    for console in lobby.host, lobby.guest:
        assert console.ask(request_, type(reply)) == reply


@pytest.mark.parametrize("change", ["nothing", "cut off", "too long", "odd"])
@pytest.mark.parametrize(("request_", "reply"), EVERY, ids=name)
def test_no_body_is_refused(lobby: Lobby, request_: Request, reply: Reply, change: str) -> None:
    body = request_.encode()
    changed = {
        "nothing": b"",
        "cut off": body[:-1],
        "too long": body + b"\0",
        "odd": b"\xff" * 13,
    }
    assert answered(lobby, type(request_), changed[change]) == reply.encode()


@pytest.mark.parametrize(("request_", "reply"), EVERY, ids=name)
def test_no_call_is_refused_if_the_server_fails(
    lobby: Lobby,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
    request_: Request,
    reply: Reply,
) -> None:
    def broken(*_: object) -> None:
        raise RuntimeError("invented")

    monkeypatch.setitem(lobby.dispatcher._handlers, type(request_), broken)
    assert answered(lobby, type(request_), request_.encode()) == reply.encode()
    assert len(caught(caplog, "call.unhandled")) == 1


def test_the_usual_settings_link_and_grant_nothing(lobby: Lobby) -> None:
    lobby.serve()
    assert lobby.host.ask(EVERY[0][0], RegisterSaveGameReply).sgid == 1
    assert lobby.host.ask(GetACPLAssassins(sgid=1), GetACPLAssassinsReply).assassins == []
    for request in GetACPLCash(), GetACPLCollections(), GetACPLLandmarks(), GetACPLContracts():
        assert answered(lobby, type(request), request.encode()) == bytes(4)


def test_the_longest_list_of_recruits_fits_in_one_packet(lobby: Lobby) -> None:
    def size(recruits: int) -> int:
        settings = ProjectLegacy(assassins=dict.fromkeys(range(recruits), 1))
        lobby.serve(project_legacy=settings)
        call = RequestEnvelope(0x79, 3, 2, GetACPLAssassins(sgid=1).encode())
        answer = lobby.dispatcher.answer(call.encode(), lobby.host.caller)
        assert answer is not None
        return len(answer)

    assert size(MOST_RECRUITS) <= FRAGMENT_SIZE < size(MOST_RECRUITS + 1)


def test_the_updates_are_logged_and_dropped(lobby: Lobby, caplog: pytest.LogCaptureFixture) -> None:
    for request, reply in UPDATES:
        assert lobby.host.ask(request, type(reply)) == reply
    found = {event.name: dict(event.fields) for event in caught(caplog) if event.name[:4] != "call"}
    assert found == {
        "player.recruits_reported": {"count": 1, "recruits": ("3 (level 5, 1200 xp)",)},
        "player.contracts_reported": {"unlocked": 0xFFFF_FFFF, "succeeded": 1},
        "player.save_reported": {"save_time": 1_786_571_273},
    }
    [event] = caught(caplog, "player.recruits_reported")
    assert event.who == lobby.host.caller.who
    # What was reported changes no answer.
    assert lobby.host.ask(*_reading(GetACPLAssassins(sgid=1))) == EVERY[1][1]


def _reading(request: Request) -> tuple[Request, type[Reply]]:
    return request, v1_00.BUILD.calls.reply_to(type(request))


def test_a_long_report_does_not_fill_the_log(
    lobby: Lobby, caplog: pytest.LogCaptureFixture
) -> None:
    request = UpdateAssassins(assassins=[AssassinType(id=number) for number in range(1000)])
    lobby.host.ask(request, UpdateAssassinsReply)
    [event] = caught(caplog, "player.recruits_reported")
    assert event.fields["count"] == 1000
    recruits = event.fields["recruits"]
    assert isinstance(recruits, tuple)
    assert len(recruits) == 50
