"""Our replies next to those that the Go server gave the real game.

For each call the newest captured request with a reply is answered again, as the player who made
it. What the two replies hold may differ only as `DIFFERENCES` says. A failure names fields,
never what is in them: captures hold names, tickets and addresses.

LoginEx, Register and every account call but GetAccount have no captured reply.
"""

import logging
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

import pytest
from go_server import caller_of, differing_paths, dispatcher, is_call

from acb.builds import v1_00
from acb.capture import Call, Direction
from acb.log import Event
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
from acb.messages.player_stats import ReadPlayerStats, ReadPlayerStatsReply, SendPlayerStats
from acb.messages.privileges import GetPrivileges, GetPrivilegesReply
from acb.messages.secure import RegisterEx, RegisterExReply
from acb.messages.sony_np import LookupSceNpIds, LookupSceNpIdsReply
from acb.messages.tracking_ext import GetTagConfiguration
from acb.messages.ubi_account import GetAccount, GetAccountReply
from acb.messages.ubi_news import GetNewsChannel
from acb.messages.uplay_win import GetRewards
from acb.rmc import Reply, ReplyEnvelope, Request, decode_envelope
from acb.services import Caller
from acb.storage import Database
from acb.wire import Url

_TICKET = "random, and sealed with a random key"
_PRUNED = "the settings tree was pruned after the last capture (42967ed); before, it is identical"
_DATED = "a day before the request"
_SWAPPED = "the Go server had this and the other of the two swapped until 94c82fc"
_ACCOUNT = "that player had registered an account, and nobody has in the empty database here"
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
        "exists": _ACCOUNT,
        "account.username": _ACCOUNT,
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
            SendPlayerStats,
            GetPrivileges,
            GetRewards,
            RetrieveGameSessionFromContact,
            LookupSceNpIds,
            GetTagConfiguration,
            GetAccount,
        )
    ),
]


class _Names(logging.Handler):
    """Keeps the names of the events, and nothing that is in them."""

    def __init__(self) -> None:
        super().__init__()
        self.names: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        assert isinstance(record.msg, Event)
        self.names.append(record.msg.name)


@contextmanager
def _only_names_logged() -> Iterator[list[str]]:
    """The names of what is logged. pytest gets none of it: it shows what a failing test logged,
    and that has names and addresses. Not a fixture, as pytest listens to every logger that does
    not propagate when the test begins."""
    log, handler = logging.getLogger("acb"), _Names()
    log.propagate = False
    log.addHandler(handler)
    try:
        yield handler.names
    finally:
        log.removeHandler(handler)
        log.propagate = True


def _newest(
    captured_files: list[Any], kind: type[Request], wanted: Callable[[Any], bool]
) -> tuple[Call, list[Call]]:
    """The newest reply to such a request, and all calls of its capture and peer."""
    for replayed in reversed(captured_files):  # they are named by date
        for call in reversed(replayed.calls):
            if (
                call.direction == Direction.OUTBOUND
                and isinstance(call.envelope, ReplyEnvelope)
                and is_call(call.request, kind)
                and wanted(kind.decode(call.request.body))
            ):
                return call, [other for other in replayed.calls if other.peer == call.peer]
    pytest.fail(f"no captured reply to {kind.__name__}")


def _who(call: Call, others: list[Call]) -> Caller:
    caller = caller_of(others)
    if call.request is not None and is_call(call.request, RequestTicket):
        caller.principal = RequestTicket.decode(call.request.body).source_principal
    return caller


@pytest.mark.parametrize(
    ("kind", "wanted"), [case[1:] for case in CASES], ids=[c[0] for c in CASES]
)
def test_a_reply_is_the_go_servers(
    captured_files: list[Any],
    kind: type[Request],
    wanted: Callable[[Any], bool],
) -> None:
    call, others = _newest(captured_files, kind, wanted)
    assert call.request is not None
    assert isinstance(call.envelope, ReplyEnvelope)
    with _only_names_logged() as events:
        answer = dispatcher(Database(None)).answer(call.request.encode(), _who(call, others))
    assert answer is not None
    assert "call.unhandled" not in events  # a crash gives some calls an empty list
    ours = decode_envelope(answer)
    assert isinstance(ours, ReplyEnvelope)
    assert ours.call_id == call.request.call_id
    reply = v1_00.BUILD.calls.reply_to(kind)
    differing = differing_paths(reply.decode(ours.body), reply.decode(call.envelope.body))
    unexplained = [path for path in differing if path not in DIFFERENCES.get(reply, {})]
    assert not unexplained


def test_a_difference_is_found_and_named_without_its_value() -> None:
    first = LoginReply(principal=1, connection_url=Url("prudps", {"address": "192.0.2.1"}))
    second = LoginReply(principal=1, connection_url=Url("prudps", {"port": "1"}))
    assert differing_paths(first, first) == []
    assert differing_paths(first, second) == [
        "connection_url.address",
        "connection_url.keys",
        "connection_url.port",
    ]
    assert (
        differing_paths(
            GetNewsMessagesReply(),
            GetNewsMessagesReply.decode(b"\1\0\0\0" + NewsMessage().encode()),
        )[-1]
        == "messages[].text"
    )
