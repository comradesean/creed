"""What the comparisons with the Go server's captured replies share.

Captures hold names, tickets and addresses, so what differs is told by its path only.
"""

from collections.abc import Iterator
from pathlib import Path
from typing import Any

from acb.builds import v1_00
from acb.capture import Call
from acb.formats.catalog import Catalog
from acb.formats.news_file import NewsFile
from acb.formats.npticket import NpTicket, TicketChecker, Trust
from acb.formats.settings_archive import build_settings_archive
from acb.game import Matchmaking, OverlayTokens
from acb.messages.game_session import RegisterUrls
from acb.messages.secure import RegisterEx
from acb.messages.ubi_account import GetAccount, GetAccountReply
from acb.rmc import ReplyEnvelope, Request, RequestEnvelope
from acb.services import Caller, Dispatcher, SecureServer, Session, StorageFailures, game_services
from acb.services.project_legacy import ProjectLegacy
from acb.storage import Database
from acb.wire import Record, Url

_ARCHIVE = v1_00.BUILD.settings_archive
_ASSETS = Path(__file__).parents[2] / "runtime" / "assets"


def is_call(envelope: object, kind: type[Request]) -> bool:
    return isinstance(envelope, RequestEnvelope | ReplyEnvelope) and (
        (envelope.protocol, envelope.method) == (kind.protocol, kind.method)
    )


def caller_of(calls: list[Call]) -> Caller:
    """The caller as the server knew them, from all calls of one peer: the principal is in the
    account or in the addresses that a host publishes, and the name in the ticket."""
    host, port = calls[0].peer.rsplit(":", 1)
    caller = Caller((host, int(port)), Session(), 65536, "testplayer1")
    for call in calls:
        envelope = call.envelope
        if isinstance(envelope, ReplyEnvelope) and is_call(envelope, GetAccount):
            account = GetAccountReply.decode(envelope.body).account
            caller.principal = int(account.account_id[:8], 16)
        if isinstance(envelope, RequestEnvelope) and is_call(envelope, RegisterUrls):
            caller.principal = RegisterUrls.decode(envelope.body).urls[0].pid
        if isinstance(envelope, RequestEnvelope) and is_call(envelope, RegisterEx):
            login = RegisterEx.decode(envelope.body).login_data
            caller.name = NpTicket.from_login_data(login.contents).online_id
    return caller


def _values(value: Any, path: str = "") -> Iterator[tuple[str, Any]]:
    """Each value of a decoded message with its path, and the length of each list."""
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


def _by_path(message: Record) -> dict[str, list[Any]]:
    found: dict[str, list[Any]] = {}
    for path, value in _values(message):
        found.setdefault(path, []).append(value)
    return found


def differing_paths(ours: Record, theirs: Record) -> list[str]:
    """The paths of the values that differ."""
    a, b = _by_path(ours), _by_path(theirs)
    return sorted(path for path in a.keys() | b.keys() if a.get(path) != b.get(path))


def dispatcher(database: Database, *, remap_peer_port: bool = False) -> Dispatcher:
    failures = StorageFailures()
    return Dispatcher(
        game_services(
            database=database,
            matchmaking=Matchmaking(cross_mode=False),
            overlay_tokens=OverlayTokens(),
            secure_server=SecureServer("192.0.2.10", 21031),
            issue_ticket=lambda principal, name, target, host: b"a ticket",
            checker=TicketChecker(Trust.OFF, Path(), None, ()),
            archives={
                _ARCHIVE: build_settings_archive(_ASSETS / "gamesettings" / Path(_ARCHIVE).stem)
            },
            privacy="",
            starting_xp=1000,
            remap_peer_port=remap_peer_port,
            sign_in_screen=True,
            catalog=Catalog(),
            sign_up_units=10,
            granted_privileges=(),
            # The file that the Go server read when the newest replies were captured.
            news=NewsFile(_ASSETS / "news.json"),
            project_legacy=ProjectLegacy(),
            failures=failures,
        ),
        failures,
    )
