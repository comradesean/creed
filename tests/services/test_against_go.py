"""Our replies next to those that the Go server gave the real game.

For each call the newest captured request with a reply is answered again, as the player who made
it. What the two replies hold may differ only as `DIFFERENCES` says. A failure names fields,
never what is in them: captures hold names, tickets and addresses.

LoginEx, Register and every account call but GetAccount have no captured reply.
"""

import logging
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from acb.builds import v1_00
from acb.capture import Call, Direction
from acb.formats.npticket import NpTicket, TicketChecker, Trust
from acb.formats.settings_archive import build_settings_archive
from acb.game import Matchmaking
from acb.messages.authentication import Login, LoginReply, RequestTicket, RequestTicketReply
from acb.messages.contacts import RetrieveGameSessionFromContact
from acb.messages.game_info import GetFileListOnGameStorage, GetFileListOnGameStorageReply
from acb.messages.localization import SetLocaleCode
from acb.messages.news import (
    GetChannelsByTypes,
    GetNewsHeaders,
    GetNewsHeadersReply,
    GetNewsMessages,
    GetNewsMessagesReply,
    GetNumberOfNews,
    NewsMessage,
)
from acb.messages.persistent_store import GetItem, GetItemReply
from acb.messages.player_stats import ReadPlayerStats, ReadPlayerStatsReply
from acb.messages.privileges import GetPrivileges, GetPrivilegesReply
from acb.messages.secure import RegisterEx, RegisterExReply
from acb.messages.sony_np import LookupSceNpIds, LookupSceNpIdsReply
from acb.messages.tracking_ext import GetTagConfiguration
from acb.messages.ubi_account import GetAccount, GetAccountReply
from acb.messages.ubi_news import GetNewsChannel
from acb.messages.uplay_win import GetRewards
from acb.rmc import Reply, ReplyEnvelope, Request, RequestEnvelope, decode_envelope
from acb.services import Caller, Dispatcher, SecureServer, Session, game_services
from acb.storage import Database
from acb.wire import Record, Url

ARCHIVE = v1_00.BUILD.settings_archive
SETTINGS = Path(__file__).parents[2] / "runtime" / "assets" / "gamesettings"

_TICKET = "random, and sealed with a random key"
_PRUNED = "the settings tree was pruned after the last capture (42967ed); before, it is identical"
_DATED = "a day before the request"
_SWAPPED = "the Go server had this and the other of the two swapped until 94c82fc"
_ACCOUNT = "that player had registered an account; accounts come in step 4"
_GRANTED = "that player had been granted some; nobody is yet"

#: The fields that may differ, by the reply they are in, and why.
DIFFERENCES: dict[type[Reply], dict[str, str]] = {
    LoginReply: {
        "principal": "each database counts its own players",
        "ticket": _TICKET,
        "connection_url.address": "where the server runs",
    },
    RequestTicketReply: {"ticket": _TICKET},
    RegisterExReply: {"connection_id": "random"},
    GetFileListOnGameStorageReply: {"files[].size": _PRUNED},
    GetItemReply: {"contents": _PRUNED},
    GetNewsHeadersReply: {
        "headers[].parent_id": _SWAPPED,
        "headers[].sender_principal": _SWAPPED,
        "headers[].published": _DATED,
    },
    GetNewsMessagesReply: {
        "messages[].parent_id": _SWAPPED,
        "messages[].sender_principal": _SWAPPED,
        "messages[].published": _DATED,
    },
    ReadPlayerStatsReply: {
        "containers[].statistics[].parts[].value.int32": "what that player had recorded",
        "containers[].statistics[].updated": "the time of the request",
    },
    GetPrivilegesReply: {
        "privileges.length": _GRANTED,
        "privileges[].key": _GRANTED,
        "privileges[].id": _GRANTED,
        "privileges[].description": _GRANTED,
    },
    LookupSceNpIdsReply: {
        # The replies since 2026-08-12 are empty. Four of 2026-08-11 hold one entry, in what looks
        # like an older encoding: see KNOWN_BAD_REPLIES in tests/messages/test_replay.py.
        "npids": "the Go server knew no names on the secure port until 15771df",
    },
    GetAccountReply: {
        "account.status.basic_status": _ACCOUNT,
        "account.email": _ACCOUNT,
        "account.country_code": _ACCOUNT,
        "account.opt_in": _ACCOUNT,
        "account.third_party_opt_in": _ACCOUNT,
    },
}


def _any(request: Any) -> bool:
    return True


CASES: list[tuple[str, type[Request], Callable[[Any], bool]]] = [
    ("Login of a player", Login, lambda request: request.username != "Tracking"),
    ("Login of Tracking", Login, lambda request: request.username == "Tracking"),
    ("GetNewsMessages of an item", GetNewsMessages, lambda request: request.ids),
    *(
        (kind.__name__, kind, _any)
        for kind in (
            RequestTicket,
            RegisterEx,
            GetFileListOnGameStorage,
            GetItem,
            SetLocaleCode,
            GetNewsChannel,
            GetChannelsByTypes,
            GetNumberOfNews,
            GetNewsHeaders,
            GetNewsMessages,
            ReadPlayerStats,
            GetPrivileges,
            GetRewards,
            RetrieveGameSessionFromContact,
            LookupSceNpIds,
            GetTagConfiguration,
            GetAccount,
        )
    ),
]


def _is(envelope: object, kind: type[Request]) -> bool:
    return isinstance(envelope, RequestEnvelope | ReplyEnvelope) and (
        (envelope.protocol, envelope.method) == (kind.protocol, kind.method)
    )


def _newest(
    captured_files: list[Any], kind: type[Request], wanted: Callable[[Any], bool]
) -> tuple[Call, list[Call]]:
    """The newest reply to such a request, and all calls of its capture and peer."""
    for replayed in reversed(captured_files):  # they are named by date
        for call in reversed(replayed.calls):
            if (
                call.direction == Direction.OUTBOUND
                and isinstance(call.envelope, ReplyEnvelope)
                and _is(call.request, kind)
                and wanted(kind.decode(call.request.body))
            ):
                return call, [other for other in replayed.calls if other.peer == call.peer]
    pytest.fail(f"no captured reply to {kind.__name__}")


def _who(call: Call, others: list[Call]) -> Caller:
    """The caller as the server knew them: the principal and the name are in other calls."""
    host, port = call.peer.rsplit(":", 1)
    caller = Caller((host, int(port)), Session(), 65536, "testplayer1")
    for other in others:
        if isinstance(other.envelope, ReplyEnvelope) and _is(other.envelope, GetAccount):
            account = GetAccountReply.decode(other.envelope.body).account
            caller.principal = int(account.account_id[:8], 16)
        if isinstance(other.envelope, RequestEnvelope) and _is(other.envelope, RegisterEx):
            login = RegisterEx.decode(other.envelope.body).login_data
            caller.name = NpTicket.from_login_data(login.contents).online_id
    if call.request is not None and _is(call.request, RequestTicket):
        caller.principal = RequestTicket.decode(call.request.body).source_principal
    return caller


def _values(value: Any, path: str = "") -> Iterator[tuple[str, Any]]:
    """Each value of a decoded reply with its path, and the length of each list."""
    if isinstance(value, Record):
        for field in value.fields():
            yield from _values(getattr(value, field.name), f"{path}.{field.name}".lstrip("."))
    elif isinstance(value, list):
        yield f"{path}.length", len(value)
        for item in value:
            yield from _values(item, f"{path}[]")
    elif isinstance(value, Url):
        yield f"{path}.scheme", value.scheme
        yield f"{path}.keys", list(value.params)
        for key, text in value.params.items():
            yield f"{path}.{key}", text
    else:
        yield path, value


def _by_path(reply: Reply) -> dict[str, list[Any]]:
    found: dict[str, list[Any]] = {}
    for path, value in _values(reply):
        found.setdefault(path, []).append(value)
    return found


def _differing(ours: Reply, theirs: Reply) -> list[str]:
    """The paths of the values that differ."""
    a, b = _by_path(ours), _by_path(theirs)
    return sorted(path for path in a.keys() | b.keys() if a.get(path) != b.get(path))


def _dispatcher() -> Dispatcher:
    return Dispatcher(
        game_services(
            database=Database(None),
            matchmaking=Matchmaking(cross_mode=False),
            secure_server=SecureServer("192.0.2.10", 21031),
            issue_ticket=lambda principal, name, target: b"a ticket",
            checker=TicketChecker(Trust.OFF, Path()),
            archives={ARCHIVE: build_settings_archive(SETTINGS / Path(ARCHIVE).stem)},
            privacy="",
            starting_xp=1000,
            remap_peer_port=False,
        )
    )


@pytest.mark.parametrize(
    ("kind", "wanted"), [case[1:] for case in CASES], ids=[c[0] for c in CASES]
)
def test_a_reply_is_the_go_servers(
    captured_files: list[Any],
    caplog: pytest.LogCaptureFixture,
    kind: type[Request],
    wanted: Callable[[Any], bool],
) -> None:
    # pytest shows what a failing test logged, and that has names and addresses.
    caplog.set_level(logging.CRITICAL + 1, "acb")
    call, others = _newest(captured_files, kind, wanted)
    assert call.request is not None
    assert isinstance(call.envelope, ReplyEnvelope)
    answer = _dispatcher().answer(call.request.encode(), _who(call, others))
    assert answer is not None
    ours = decode_envelope(answer)
    assert isinstance(ours, ReplyEnvelope)
    assert ours.call_id == call.request.call_id
    reply = v1_00.BUILD.calls.reply_to(kind)
    differing = _differing(reply.decode(ours.body), reply.decode(call.envelope.body))
    unexplained = [path for path in differing if path not in DIFFERENCES.get(reply, {})]
    assert not unexplained


def test_a_difference_is_found_and_named_without_its_value() -> None:
    first = LoginReply(principal=1, connection_url=Url("prudps", {"address": "192.0.2.1"}))
    second = LoginReply(principal=1, connection_url=Url("prudps", {"port": "1"}))
    assert _differing(first, first) == []
    assert _differing(first, second) == [
        "connection_url.address",
        "connection_url.keys",
        "connection_url.port",
    ]
    assert (
        _differing(
            GetNewsMessagesReply(),
            GetNewsMessagesReply.decode(b"\1\0\0\0" + NewsMessage().encode()),
        )[-1]
        == "messages[].text"
    )
