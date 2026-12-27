"""Every call on the way to the menu, with the values of the reply. The names, addresses and
tickets are invented."""

import logging
import sqlite3
import struct
import time
from collections.abc import Iterator
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from consoles import NEWS
from server_log import caught

from acb.builds import v1_00
from acb.formats.catalog import Catalog
from acb.formats.news_file import NewsFile
from acb.formats.npticket import NpTicket, Signature, Trust
from acb.game import Matchmaking, OverlayTokens
from acb.log import as_json
from acb.messages import Moment, Url
from acb.messages.authentication import (
    Login,
    LoginEx,
    LoginExReply,
    LoginReply,
    RequestTicket,
    RequestTicketReply,
)
from acb.messages.common import Gathering, ResultRange, StatValue
from acb.messages.contacts import (
    RetrieveGameSessionFromContact,
    RetrieveGameSessionFromContactReply,
)
from acb.messages.game_info import (
    GameFile,
    GetFileListOnGameStorage,
    GetFileListOnGameStorageReply,
)
from acb.messages.localization import SetLocaleCode, SetLocaleCodeReply
from acb.messages.news import (
    GetChannelsByTypes,
    GetChannelsByTypesReply,
    GetNewsHeaders,
    GetNewsHeadersReply,
    GetNewsMessages,
    GetNewsMessagesReply,
    GetNumberOfNews,
    GetNumberOfNewsReply,
    NewsHeader,
    NewsMessage,
    NewsRecipient,
)
from acb.messages.persistent_store import GetItem, GetItemReply
from acb.messages.player_stats import (
    ReadPlayerStats,
    ReadPlayerStatsReply,
    SendPlayerStats,
    SendPlayerStatsReply,
    StatPart,
    StatQuery,
    SubmittedPart,
    SubmittedStatistic,
)
from acb.messages.privileges import GetPrivileges, GetPrivilegesReply
from acb.messages.secure import Register, RegisterEx, RegisterExReply, RegisterReply
from acb.messages.sony_np import LookupSceNpIds, LookupSceNpIdsReply
from acb.messages.tracking_ext import GetTagConfiguration, GetTagConfigurationReply
from acb.messages.ubi_account import (
    ValidateUsername,
)
from acb.messages.ubi_news import GetNewsChannel, GetNewsChannelReply, NewsChannel
from acb.messages.uplay_win import GetRewards, GetRewardsReply
from acb.rmc import (
    ErrorEnvelope,
    Protocol,
    Reply,
    ReplyEnvelope,
    Request,
    RequestEnvelope,
    decode_envelope,
)
from acb.services import Caller, Dispatcher, SecureServer, Session, StorageFailures, game_services
from acb.services.project_legacy import ProjectLegacy
from acb.storage import Database, StorageError
from acb.wire import AnyValue

ARCHIVE = v1_00.BUILD.settings_archive
UNKNOWN_ARCHIVE = "gamesettings_C1_D2_S3.cxb"
CONTENTS = b"an invented archive"
SUCCESS = 0x00010001
DENIED = 0x80010009


class Checker:
    """Stands in for the `TicketChecker`."""

    trust = Trust.OFF

    def __init__(self) -> None:
        self.result = Signature.VALID
        self.admitted = True
        self.checked = 0

    def check(self, ticket: NpTicket) -> Signature:
        self.checked += 1
        return self.result

    def admits(self, result: Signature) -> bool:
        assert result is self.result
        return self.admitted


class Menu:
    """The services, and a caller for them."""

    def __init__(self, privacy: str = "", file: Path | None = None) -> None:
        self.database = Database(file)
        self.issued: list[tuple[int, str, int, str]] = []
        self.checker = Checker()
        self.matchmaking = Matchmaking(cross_mode=False)
        failures = StorageFailures()
        self.dispatcher = Dispatcher(
            game_services(
                database=self.database,
                matchmaking=self.matchmaking,
                overlay_tokens=OverlayTokens(),
                secure_server=SecureServer("192.0.2.10", 21031),
                issue_ticket=self.issue,
                checker=self.checker,  # type: ignore[arg-type]
                archives={ARCHIVE: CONTENTS},
                privacy=privacy,
                starting_xp=1000,
                remap_peer_port=False,
                sign_in_screen=True,
                catalog=Catalog(),
                sign_up_units=10,
                granted_privileges=(),
                news=NewsFile(NEWS),
                project_legacy=ProjectLegacy(),
                failures=failures,
            ),
            failures,
        )
        self.caller = Caller(("192.0.2.7", 3074), Session())

    def issue(self, principal: int, name: str, target: int, host: str) -> bytes:
        self.issued.append((principal, name, target, host))
        return b"ticket %d" % len(self.issued)

    def envelope(self, request: Request) -> ReplyEnvelope | ErrorEnvelope:
        call = RequestEnvelope(request.protocol, 3, request.method, request.encode())
        answer = self.dispatcher.answer(call.encode(), self.caller)
        assert answer is not None
        envelope = decode_envelope(answer)
        assert isinstance(envelope, ReplyEnvelope | ErrorEnvelope)
        return envelope

    def ask[R: Reply](self, request: Request, reply: type[R]) -> R:
        envelope = self.envelope(request)
        assert isinstance(envelope, ReplyEnvelope)
        return reply.decode(envelope.body)

    def refusal(self, request: Request) -> int:
        envelope = self.envelope(request)
        assert isinstance(envelope, ErrorEnvelope)
        return envelope.code

    def sign_in(self, name: str = "testplayer1") -> int:
        self.ask(Login(username=name), LoginReply)
        return self.caller.principal


@pytest.fixture
def menu() -> Iterator[Menu]:
    menu = Menu()
    yield menu
    menu.database.close()


def test_every_account_call_has_a_handler(menu: Menu) -> None:
    calls = [c for c in v1_00.BUILD.calls if c.protocol == Protocol.UBI_ACCOUNT_MANAGEMENT]
    assert len(calls) == 8
    assert all(menu.dispatcher.handles(call) for call in calls)


# Authentication


@pytest.mark.parametrize(
    ("request_", "reply"),
    [
        (Login(username="testplayer1"), LoginReply),
        (
            LoginEx(username="testplayer1", custom_data=AnyValue("Anything", b"")),
            LoginExReply,
        ),
    ],
    ids=["Login", "LoginEx"],
)
def test_login(menu: Menu, request_: Request, reply: type[LoginReply]) -> None:
    answer = menu.ask(request_, reply)
    assert answer == reply(
        result=SUCCESS,
        principal=65536,
        ticket=b"ticket 1",
        connection_url=Url.parse(
            "prudps:/address=192.0.2.10;port=21031;CID=1;PID=4096;sid=1;stream=3;type=2"
        ),
        special_protocols=[],
        special_protocol_url="",
        return_message="",
    )
    assert str(answer.connection_url) == (
        "prudps:/address=192.0.2.10;port=21031;CID=1;PID=4096;sid=1;stream=3;type=2"
    )
    assert menu.issued == [(65536, "testplayer1", 4096, "192.0.2.7")]
    assert (menu.caller.principal, menu.caller.name) == (65536, "testplayer1")
    assert menu.database.statistics.of(65536) == {(1, 1): 1000}


def test_the_telemetry_user_is_no_player(menu: Menu) -> None:
    assert menu.ask(Login(username="Tracking"), LoginReply).principal == 105
    assert menu.issued == [(105, "Tracking", 4096, "192.0.2.7")]
    assert (menu.caller.principal, menu.caller.name) == (105, "Tracking")
    assert menu.database.players.principal_of("Tracking") is None


@pytest.mark.parametrize("name", ["", "testplayer1234567", "test\nplayer", "test\0", "\x9b1m"])
def test_a_name_no_player_can_have_is_refused(
    menu: Menu, caplog: pytest.LogCaptureFixture, name: str
) -> None:
    for request in Login(username=name), LoginEx(username=name):
        assert menu.refusal(request) == 0x80030064
    assert menu.database.players.principal_of(name) is None
    assert menu.database.players.name_of(65536) is None
    assert not menu.issued
    assert (menu.caller.principal, menu.caller.name) == (0, "")
    assert not name or name not in caplog.text
    refused = caught(caplog, "player.name_refused")
    assert [dict(event.fields) for event in refused] == [{"length": len(name)}] * 2
    assert not name or repr(name)[1:-1] not in "".join(repr(event) for event in refused)


def test_a_login_is_logged(menu: Menu, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG, "acb")
    principal = menu.sign_in()
    [event] = caught(caplog, "player.signed_in")
    assert event.who == menu.caller.who
    assert event.who.player == "testplayer1"
    assert dict(event.fields) == {"signed_in_as": principal}
    assert "ticket 1" not in caplog.text


@pytest.fixture
def now(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[float]]:
    """The time that the services see, in seconds, for a test to change."""
    clock = [1000.0]
    monkeypatch.setattr(time, "monotonic", lambda: clock[0])
    yield clock


def names(menu: Menu) -> int:
    return menu.database.players.count()


def test_new_players_are_limited_known_ones_are_not(
    menu: Menu, caplog: pytest.LogCaptureFixture, now: list[float]
) -> None:
    for number in range(20):
        # Each from another port: one router may stand before all of them.
        menu.caller = Caller(("192.0.2.7", 3074 + number), Session())
        menu.sign_in(f"player{number:02}")
    assert not caught(caplog, "player.too_many_new")
    menu.caller = Caller(("192.0.2.7", 4000), Session())
    for request in Login(username="player20"), LoginEx(username="player21"):
        assert menu.refusal(request) == 0x80030064
    assert (names(menu), len(menu.issued), menu.caller.principal) == (20, 20, 0)
    # Told once, and without the name.
    [event] = caught(caplog, "player.too_many_new")
    assert (event.who, dict(event.fields)) == (menu.caller.who, {})
    assert "player20" not in caplog.text
    assert menu.sign_in("player03") == 65536 + 3
    assert menu.sign_in("Tracking") == 105
    # Another address has a limit of its own.
    menu.caller = Caller(("192.0.2.8", 3074), Session())
    assert menu.sign_in("player20") == 65536 + 20


def test_an_hour_later_new_players_are_let_in_again(
    menu: Menu, caplog: pytest.LogCaptureFixture, now: list[float]
) -> None:
    for number in range(20):
        menu.sign_in(f"player{number:02}")
    now[0] += 3599
    assert menu.refusal(Login(username="player20")) == 0x80030064
    now[0] += 1
    menu.sign_in("player20")
    assert names(menu) == 21


def test_a_flood_from_many_addresses_leaves_room_for_newcomers_but_has_an_end(
    menu: Menu, caplog: pytest.LogCaptureFixture, now: list[float]
) -> None:
    """The limit by address knows 1,000 of them, and all others would share 20 new players."""
    limit = 999 + 20 + 1000
    for number in range(limit + 50):
        address = f"198.18.{number // 256}.{number % 256}"
        menu.caller = Caller((address, 3074), Session())
        request = Login(username=f"player{number:05}")
        assert isinstance(menu.envelope(request), ReplyEnvelope) == (number < limit)
    assert names(menu) == limit
    assert len(caught(caplog, "player.too_many_new")) == 50
    # Who was there before has not lost anything.
    menu.caller = Caller(("198.18.0.0", 3074), Session())
    menu.sign_in("another")


def test_an_address_that_used_its_own_new_players_gets_none_of_the_others(
    menu: Menu, now: list[float]
) -> None:
    for number in range(950):
        menu.caller = Caller((f"198.18.{number // 250}.{number % 250}", 3074), Session())
        menu.sign_in(f"player{number:05}")
    for number in range(19):
        menu.sign_in(f"other{number:02}")
    assert menu.refusal(Login(username="other19")) == 0x80030064


def test_a_new_player_who_could_not_be_stored_takes_no_place(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    menu = Menu(file=tmp_path / "acb.sqlite")

    def failing(*_: object, **__: object) -> int:
        raise StorageError("disk full")

    with closing(menu.database):
        menu.caller = Caller(("192.0.2.7", 3074), Session())
        with monkeypatch.context() as broken:
            broken.setattr(type(menu.database.players), "principal_for", failing)
            for number in range(30):
                assert menu.refusal(Login(username=f"player{number:02}")) == DENIED
        for number in range(20):
            menu.sign_in(f"player{number:02}")
        assert menu.refusal(Login(username="player20")) == 0x80030064


@pytest.mark.parametrize("kind", [Login, LoginEx])
def test_while_the_database_is_locked_only_known_players_sign_in(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, kind: type[Login] | type[LoginEx]
) -> None:
    file = tmp_path / "acb.sqlite"
    menu = Menu(file=file)
    with closing(menu.database), closing(sqlite3.connect(file, autocommit=True)) as other:
        assert menu.sign_in() == 65536
        menu.caller = Caller(("192.0.2.7", 3074), Session())
        other.execute("BEGIN IMMEDIATE")
        reply = LoginReply if kind is Login else LoginExReply
        assert menu.ask(kind(username="testplayer1"), reply).principal == 65536
        assert (menu.caller.principal, menu.caller.name) == (65536, "testplayer1")
        [failed] = caught(caplog, "server.storage_failed")
        assert dict(failed.fields) == {"call": kind.__name__, "reason": "database is locked"}
        menu.caller = Caller(("192.0.2.8", 3074), Session())
        assert menu.refusal(kind(username="testplayer2")) == DENIED
        assert (menu.caller.principal, menu.caller.name) == (0, "")
        other.execute("ROLLBACK")
        assert menu.sign_in("testplayer2") == 65537


def test_a_sign_in_records_when_it_was(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    file = tmp_path / "acb.sqlite"
    menu = Menu(file=file)
    with closing(menu.database), closing(sqlite3.connect(file)) as other:
        for now in 1000, 2000:
            monkeypatch.setattr(time, "time", lambda now=now: now)
            menu.sign_in()
        assert other.execute("SELECT first_seen, last_seen FROM players").fetchall() == [
            (1000, 2000)
        ]


def test_a_name_of_sixteen_characters_is_accepted(menu: Menu) -> None:
    assert menu.sign_in("testplayer123456") == 65536


def test_a_ticket_for_the_caller(menu: Menu) -> None:
    principal = menu.sign_in()
    for source in principal, 0:
        reply = menu.ask(
            RequestTicket(source_principal=source, target_principal=4096), RequestTicketReply
        )
        assert reply.result == SUCCESS
        assert reply.ticket == b"ticket %d" % len(menu.issued)
        assert menu.issued[-1] == (principal, "testplayer1", 4096, "192.0.2.7")
    assert len(menu.issued) == 3


def test_no_ticket_for_somebody_else_or_before_the_login(
    menu: Menu, caplog: pytest.LogCaptureFixture
) -> None:
    for source in 0, 65536:
        assert menu.refusal(RequestTicket(source_principal=source, target_principal=4096)) == DENIED
    principal = menu.sign_in()
    other = RequestTicket(source_principal=principal + 1, target_principal=4096)
    assert menu.refusal(other) == DENIED
    assert len(menu.issued) == 1  # that of the login
    refused = caught(caplog, "player.ticket_refused")
    assert [event.fields["source"] for event in refused] == [0, 65536, principal + 1]


# Secure

CLIENT_URL = "prudp:/address=192.168.1.100;port=3658;sid=15;odd=1"


def test_register_corrects_the_first_url(menu: Menu) -> None:
    menu.caller.session.build = v1_00.BUILD
    urls = [Url.parse(CLIENT_URL), Url.parse("prudp:/address=192.168.1.101;port=1")]
    reply = menu.ask(Register(urls=urls), RegisterReply)
    assert reply.result == SUCCESS
    assert reply.connection_id != 0
    assert str(reply.public_url) == (
        "prudp:/address=192.0.2.7;port=3074;sid=15;odd=1;stream=3;type=3"
    )
    assert menu.caller.session.build is None
    assert (menu.caller.principal, menu.caller.name) == (0, "")  # it makes nobody up


def test_a_stream_of_the_client_stays(menu: Menu) -> None:
    url = Url.parse("prudps:/stream=5;address=192.168.1.100;type=2")
    reply = menu.ask(Register(urls=[url]), RegisterReply)
    assert str(reply.public_url) == "prudps:/stream=5;address=192.0.2.7;type=3;port=3074"
    empty = Url.parse("prudp:/stream=")
    assert menu.ask(Register(urls=[empty]), RegisterReply).public_url.params["stream"] == "3"


def test_a_client_without_urls_still_gets_one(menu: Menu) -> None:
    reply = menu.ask(Register(), RegisterReply)
    assert str(reply.public_url) == "prudp:/sid=15;address=192.0.2.7;port=3074;stream=3;type=3"


@pytest.mark.parametrize("kind", [Register, RegisterEx])
def test_too_many_urls_are_refused(menu: Menu, kind: type[Register]) -> None:
    menu.sign_in()
    small = Url("prudp", {"sid": "15"})
    menu.ask(Register(urls=[small] * 64), RegisterReply)
    menu.caller.session.build = v1_00.BUILD
    player = menu.caller.player
    assert menu.refusal(kind(urls=[small] * 65)) == DENIED
    # The earlier registration stays as it was.
    assert player is not None and menu.caller.player is player
    assert menu.caller.session.build is v1_00.BUILD


def test_connection_ids_are_random(menu: Menu) -> None:
    ids = {menu.ask(Register(), RegisterReply).connection_id for _ in range(20)}
    assert len(ids) == 20
    assert 0 not in ids


def test_a_registration_makes_the_player_known(
    menu: Menu, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, "acb.player")
    principal = menu.sign_in()
    second = Url.parse("prudp:/address=192.168.1.101;port=1")
    reply = menu.ask(Register(urls=[Url.parse(CLIENT_URL), second]), RegisterReply)
    player = menu.matchmaking.players.find(principal)
    assert player is not None and player is menu.caller.player
    assert (player.principal, player.name) == (principal, "testplayer1")
    assert player.urls == [Url.parse(CLIENT_URL), second]
    assert player.public_url == reply.public_url
    signed_in, online, registered = caught(caplog)
    assert (signed_in.name, online.name) == ("player.signed_in", "player.online")
    assert online.who == registered.who == menu.caller.who
    assert registered.name == "player.registered"
    assert dict(registered.fields) == {"connection_id": reply.connection_id}
    assert "192.168.1" not in caplog.text + repr(online) + repr(registered)


def test_a_registration_without_a_player(menu: Menu, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, "acb.player")
    assert menu.caller.principal == 0
    request = RegisterEx(urls=[Url.parse(CLIENT_URL)], login_data=login_data())
    reply = menu.ask(request, RegisterExReply)
    assert menu.caller.player is None
    assert menu.matchmaking.players.find(0) is None
    assert caught(caplog, "player.registered")
    assert not caught(caplog, "player.online")

    menu.sign_in()
    known = menu.ask(request, RegisterExReply)
    assert (reply.result, reply.public_url) == (known.result, known.public_url)
    assert reply.connection_id != 0


def test_a_connection_has_one_registration(menu: Menu) -> None:
    first = menu.sign_in("testplayer1")
    menu.ask(Register(), RegisterReply)
    menu.ask(Register(), RegisterReply)
    players = menu.matchmaking.players
    second = menu.sign_in("testplayer2")
    menu.ask(Register(), RegisterReply)
    assert players.find(first) is None
    assert menu.caller.player is not None
    assert players.find(second) is menu.caller.player

    menu.caller.principal = 0
    menu.ask(Register(), RegisterReply)
    assert players.find(second) is None
    assert menu.caller.player is None


def entry(kind: int, data: bytes) -> bytes:
    return struct.pack(">HH", kind, len(data)) + data


def login_data(online_id: str = "testplayer1", expires: datetime | None = None) -> AnyValue:
    """A `SonyNPTicket` with an invented ticket, which nobody has signed."""
    milliseconds = 0 if expires is None else int(expires.timestamp() * 1000)
    body = [b"1", b"", b"", struct.pack(">Q", milliseconds), struct.pack(">Q", 1234)]
    body += [online_id.encode(), b"zz", b"un", b"XX0000-TEST00000_00"]
    content = entry(0x3000, b"".join(entry(8, field) for field in body))
    content += entry(0x3002, entry(8, b"RPCN") + entry(8, b"invented"))
    ticket = struct.pack(">II", 0x21010000, len(content)) + content
    wrapped = struct.pack("<IIH", len(ticket) + 6, len(ticket), len(ticket)) + ticket
    return AnyValue("SonyNPTicket", wrapped)


def register(menu: Menu, login: AnyValue) -> None:
    """Registers as testplayer1, which succeeds whatever is wrong with the ticket."""
    menu.caller.principal, menu.caller.name = 65536, "testplayer1"
    request = RegisterEx(urls=[Url.parse(CLIENT_URL)], login_data=login)
    assert menu.ask(request, RegisterExReply).result == SUCCESS
    assert (menu.caller.principal, menu.caller.name) == (65536, "testplayer1")


@pytest.mark.parametrize("result", list(Signature))
@pytest.mark.parametrize("admitted", [True, False])
def test_the_result_of_the_ticket_check_is_logged(
    menu: Menu, caplog: pytest.LogCaptureFixture, result: Signature, admitted: bool
) -> None:
    caplog.set_level(logging.DEBUG, "acb.player")
    menu.checker.result, menu.checker.admitted = result, admitted
    register(menu, login_data())
    assert menu.checker.checked == 1
    [event] = caught(caplog, "player.psn_ticket_checked")
    assert dict(event.fields) == {"signature": str(result), "admitted": admitted}
    assert f"signature: {result}" in str(event)
    [record] = [r for r in caplog.records if r.msg is event]
    suspicious = not admitted or result not in (Signature.VALID, Signature.UNCHECKED)
    assert record.levelno == (logging.WARNING if suspicious else logging.INFO)
    assert not caught(caplog, "player.psn_ticket_expired")
    assert not caught(caplog, "player.psn_ticket_of_another")


def test_an_expired_ticket_is_logged(menu: Menu, caplog: pytest.LogCaptureFixture) -> None:
    register(menu, login_data(expires=datetime.now(UTC) + timedelta(minutes=5)))
    assert not caught(caplog, "player.psn_ticket_expired")
    register(menu, login_data(expires=datetime.now(UTC) - timedelta(minutes=5)))
    assert len(caught(caplog, "player.psn_ticket_expired")) == 1


def test_a_ticket_of_somebody_else_is_logged(menu: Menu, caplog: pytest.LogCaptureFixture) -> None:
    register(menu, login_data("testplayer2"))
    [event] = caught(caplog, "player.psn_ticket_of_another")
    assert event.who is not None and event.who.player == "testplayer1"
    logged = caplog.text + "".join(repr(each) for each in caught(caplog))
    assert "testplayer2" not in logged  # it is in the body of the call


@pytest.mark.parametrize("name", ["", "testplayer1234567", "test\x1bplayer"])
def test_a_ticket_with_an_impossible_name_is_refused(
    menu: Menu, caplog: pytest.LogCaptureFixture, name: str
) -> None:
    register(menu, login_data(name))
    assert menu.checker.checked == 0
    [event] = caught(caplog, "player.psn_ticket_refused")
    assert not event.fields
    assert not name or name not in caplog.text


@pytest.mark.parametrize(
    "login", [AnyValue("", b""), AnyValue("Other", b"abc"), AnyValue("SonyNPTicket", b"abc")]
)
def test_registration_without_a_readable_ticket(
    menu: Menu, caplog: pytest.LogCaptureFixture, login: AnyValue
) -> None:
    register(menu, login)
    assert menu.checker.checked == 0
    known = login.class_name == "SonyNPTicket"
    name = "player.psn_ticket_unreadable" if known else "player.no_psn_ticket"
    [event] = caught(caplog, name)
    assert dict(event.fields) == {"size": len(login.contents)}
    assert f"{len(login.contents)} bytes" in str(event)


# The settings archive


@pytest.mark.parametrize("name", [ARCHIVE, ARCHIVE.lower()])
def test_the_listed_size_is_what_is_served(
    menu: Menu, caplog: pytest.LogCaptureFixture, name: str
) -> None:
    caplog.set_level(logging.DEBUG, "acb")
    listing = menu.ask(
        GetFileListOnGameStorage(max_elements=50, name=name), GetFileListOnGameStorageReply
    )
    assert listing.files == [GameFile(name=name, size=len(CONTENTS))]
    assert menu.caller.session.build is v1_00.BUILD
    menu.caller.session.build = None
    assert not caught(caplog, "settings.downloaded")
    item = menu.ask(GetItem(name=name), GetItemReply)
    assert item == GetItemReply(contents=CONTENTS, success=True)
    [event] = caught(caplog, "settings.downloaded")
    assert dict(event.fields) == {"build": v1_00.BUILD.name}
    assert menu.caller.session.build is v1_00.BUILD


@pytest.mark.parametrize("most", [0, 1])
def test_a_limit_of_0_is_none(menu: Menu, most: int) -> None:
    request = GetFileListOnGameStorage(max_elements=most, name=ARCHIVE)
    assert len(menu.ask(request, GetFileListOnGameStorageReply).files) == 1


def test_an_unknown_settings_archive(menu: Menu, caplog: pytest.LogCaptureFixture) -> None:
    menu.caller.session.build = v1_00.BUILD
    listing = menu.ask(
        GetFileListOnGameStorage(max_elements=50, name=UNKNOWN_ARCHIVE),
        GetFileListOnGameStorageReply,
    )
    assert listing.files == [GameFile(name=UNKNOWN_ARCHIVE, size=0)]
    assert menu.caller.session.build is None
    assert_an_error_names(caplog, UNKNOWN_ARCHIVE)
    caplog.clear()
    assert menu.refusal(GetItem(name=UNKNOWN_ARCHIVE)) == DENIED
    assert_an_error_names(caplog, UNKNOWN_ARCHIVE)


def assert_an_error_names(caplog: pytest.LogCaptureFixture, name: str) -> None:
    [record] = [r for r in caplog.records if r.levelno == logging.ERROR]
    [event] = caught(caplog, "settings.archive_missing")
    assert record.msg is event
    assert event.fields["file"] == name
    assert name in str(event)


@pytest.mark.parametrize("name", ["", "other.cxb", "gamesettings_x.txt", "../secrets"])
def test_any_other_file_is_empty(menu: Menu, caplog: pytest.LogCaptureFixture, name: str) -> None:
    menu.caller.session.build = v1_00.BUILD
    listing = menu.ask(
        GetFileListOnGameStorage(max_elements=50, name=name), GetFileListOnGameStorageReply
    )
    assert listing.files == [GameFile(name=name, size=0)]
    assert menu.ask(GetItem(name=name), GetItemReply) == GetItemReply(contents=b"", success=True)
    unknown = caught(caplog, "settings.file_unknown")
    assert [event.fields["file"] for event in unknown] == [name, name]
    assert menu.caller.session.build is v1_00.BUILD


@pytest.mark.parametrize(
    ("name", "event"),
    [
        ("x" * 65_000, "settings.file_unknown"),
        ("\1" * 65_000, "settings.file_unknown"),
        ("gamesettings_" + "x" * 65_000 + ".cxb", "settings.archive_missing"),
    ],
    ids=["another file", "unprintable", "an archive"],
)
def test_the_log_has_only_the_start_of_a_long_file_name(
    menu: Menu, caplog: pytest.LogCaptureFixture, name: str, event: str
) -> None:
    menu.envelope(GetFileListOnGameStorage(max_elements=50, name=name))
    menu.envelope(GetItem(name=name))
    for found in caught(caplog, event):
        assert dict(found.fields) == {"file": name[:100], "length": len(name)}
    assert len(caught(caplog, event)) == 2
    assert max(len(as_json(record)) for record in caplog.records) < 2_000


def test_no_text_of_a_client_makes_a_long_line(
    menu: Menu, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG, "acb")
    long = "x" * 60_000
    menu.sign_in()
    url = Url("prudp", {name: "9" * 20_000 for name in ("address", "port", "PID")})
    for request in (
        Login(username=long),
        LoginEx(username=long, custom_data=AnyValue("Anything", b"")),
        Register(urls=[url]),
        SetLocaleCode(locale_code=long),
        ValidateUsername(username=long),
        RetrieveGameSessionFromContact(names=[long, long + "y"]),
        GetItem(name=long),
    ):
        menu.envelope(request)
    for protocol in (0x18, 0x7E):  # a call of another version, and one that cannot be read
        call = RequestEnvelope(protocol, 3, 4, long.encode())
        menu.dispatcher.answer(call.encode(), menu.caller)
    assert len(caplog.records) >= 10
    assert max(len(as_json(record)) for record in caplog.records) < 4_000


# News


def test_the_news_channel(menu: Menu) -> None:
    principal = menu.sign_in()
    assert menu.ask(GetNewsChannel(), GetNewsChannelReply).channel == NewsChannel(
        gathering=Gathering(
            id=2,
            owner_principal=principal,
            host_principal=0,
            min_participants=0,
            max_participants=64,
            participation_policy=9,
            unknown_policy_argument=0,
            unknown_flags=1,
            unknown_state=0,
            description="Description",
        ),
        name="Name",
        class_name="UbiNews",
        locale="en-US",
        subscribable=False,
    )


def test_there_is_no_maintenance(menu: Menu) -> None:
    request = GetChannelsByTypes(types=["Maintenance"], range=ResultRange(offset=0, size=1))
    assert menu.ask(request, GetChannelsByTypesReply).channels == []


def headers(menu: Menu, recipient: int, kind: int, offset: int, size: int) -> list[NewsHeader]:
    request = GetNewsHeaders(
        recipient=NewsRecipient(id=recipient, recipient_type=kind),
        range=ResultRange(offset=offset, size=size),
    )
    return menu.ask(request, GetNewsHeadersReply).headers


def test_the_one_news_item(menu: Menu) -> None:
    principal = menu.sign_in()
    recipient = NewsRecipient(id=2, recipient_type=2)
    assert menu.ask(GetNumberOfNews(recipient=recipient), GetNumberOfNewsReply).count == 1
    [header] = headers(menu, 2, 2, 0, 10)
    values = {
        "id": 1,
        "recipient_id": 2,
        "recipient_type": 2,
        "parent_id": 0,
        "sender_principal": principal,
        "life_time": 0,
        "flags": 0,
        "text": "Welcome to Ubisoft news channel",
        "publisher_name": "Ubisoft",
        "link": "This server publishes no news link.",
    }
    assert header == NewsHeader(published=header.published, **values)
    assert_a_day_old(header.published)
    [message] = menu.ask(GetNewsMessages(ids=[7, 1, 1, 0]), GetNewsMessagesReply).messages
    assert message == NewsMessage(
        published=message.published, body="Welcome to Ubisoft news channel", **values
    )
    assert_a_day_old(message.published)


def assert_a_day_old(published: Moment) -> None:
    when = published.to_datetime()
    assert when is not None
    age = datetime.now(UTC) - when
    assert timedelta(days=1) <= age < timedelta(days=1, minutes=1)


@pytest.mark.parametrize(("recipient", "kind"), [(1, 2), (2, 1), (0, 0)])
def test_no_news_for_anybody_else(menu: Menu, recipient: int, kind: int) -> None:
    request = GetNumberOfNews(recipient=NewsRecipient(id=recipient, recipient_type=kind))
    assert menu.ask(request, GetNumberOfNewsReply).count == 0
    assert headers(menu, recipient, kind, 0, 10) == []


def test_the_range_of_the_news(menu: Menu) -> None:
    assert len(headers(menu, 2, 2, 0, 1)) == 1
    assert headers(menu, 2, 2, 0, 0) == []
    assert headers(menu, 2, 2, 1, 10) == []
    assert menu.ask(GetNewsMessages(ids=[2]), GetNewsMessagesReply).messages == []


# Players


def number(value: int) -> StatValue:
    return StatValue(int32=value, int64=0, double_bits=0, string="", type_tag=1)


def test_the_statistics_mirror_the_request(menu: Menu) -> None:
    principal = menu.sign_in()
    queries = [StatQuery(statistic=1, parts=[2, 1]), StatQuery(statistic=11, parts=[5, 1])]
    before = datetime.now(UTC).replace(microsecond=0)
    [player] = menu.ask(
        ReadPlayerStats(queries=queries, players=["testplayer1"]), ReadPlayerStatsReply
    ).containers
    assert (player.principal, player.player_name) == (principal, "testplayer1")
    assert [entry.statistic for entry in player.statistics] == [1, 11]

    def part(which: int, value: int, policy: int) -> StatPart:
        return StatPart(
            part=which,
            value=number(value),
            write_policy=policy,
            value2=number(0),
            value3=number(0),
        )

    assert player.statistics[0].parts == [part(2, 0, 0), part(1, 1000, 0)]
    assert player.statistics[1].parts == [part(5, 0, 2), part(1, 0, 2)]
    for entry_ in player.statistics:
        assert (entry_.rank, entry_.ratio) == (0, 0.0)
        when = entry_.updated.to_datetime()
        assert when is not None
        assert before <= when <= datetime.now(UTC)


def test_statistics_for_nobody_are_the_callers(menu: Menu) -> None:
    principal = menu.sign_in()
    request = ReadPlayerStats(queries=[StatQuery(statistic=1, parts=[1])])
    [player] = menu.ask(request, ReadPlayerStatsReply).containers
    assert (player.principal, player.player_name) == (principal, "testplayer1")
    assert player.statistics[0].parts[0].value == number(1000)


def test_a_caller_without_a_name_is_looked_up(menu: Menu) -> None:
    principal = menu.sign_in()
    menu.caller.name = ""
    request = ReadPlayerStats(queries=[StatQuery(statistic=1, parts=[1])])
    [player] = menu.ask(request, ReadPlayerStatsReply).containers
    assert (player.principal, player.player_name) == (principal, "testplayer1")
    assert player.statistics[0].parts[0].value == number(1000)


def test_statistics_for_a_caller_nobody_knows(menu: Menu) -> None:
    request = ReadPlayerStats(queries=[StatQuery(statistic=1, parts=[1])])
    [player] = menu.ask(request, ReadPlayerStatsReply).containers
    assert (player.principal, player.player_name) == (0, "Player")


def test_statistics_of_others(menu: Menu) -> None:
    other = menu.sign_in("testplayer2")
    menu.sign_in("testplayer1")
    request = ReadPlayerStats(
        queries=[StatQuery(statistic=1, parts=[1])], players=["testplayer2", "testplayer3"]
    )
    known, unknown = menu.ask(request, ReadPlayerStatsReply).containers
    assert (known.principal, known.player_name) == (other, "testplayer2")
    assert known.statistics[0].parts[0].value == number(1000)
    assert (unknown.principal, unknown.player_name) == (0, "testplayer3")
    assert unknown.statistics[0].parts[0].value == number(0)
    assert menu.database.players.principal_of("testplayer3") is None  # asking makes no player


def test_a_part_or_a_value_with_its_top_bit_set(menu: Menu) -> None:
    """Both are signed in the reply, and as many bits as in the request and in the settings."""
    menu.database.players.principal_for("testplayer1", starting_xp=0xFFFF_FFFE)
    menu.sign_in()
    request = ReadPlayerStats(queries=[StatQuery(statistic=1, parts=[1, 200])])
    [player] = menu.ask(request, ReadPlayerStatsReply).containers
    first, second = player.statistics[0].parts
    assert first.value == number(-2)
    assert second.part == 200 - 256


def submission() -> SendPlayerStats:
    """Two statistics with three parts in all."""

    def part(which: int, policy: int = 2) -> SubmittedPart:
        return SubmittedPart(part=which, value=number(4711), write_policy=policy)

    return SendPlayerStats(
        statistics=[
            SubmittedStatistic(statistic=1, parts=[part(1, 0)]),
            SubmittedStatistic(statistic=11, parts=[part(1), part(5)]),
        ]
    )


def test_statistics_after_a_match_are_kept(menu: Menu) -> None:
    principal = menu.sign_in()
    assert menu.ask(submission(), SendPlayerStatsReply) == SendPlayerStatsReply()
    assert menu.database.statistics.of(principal) == {(1, 1): 5711, (11, 1): 4711, (11, 5): 4711}


@pytest.mark.parametrize("cut", [1, 40])
def test_statistics_that_cannot_be_read_are_accepted_too(
    menu: Menu, caplog: pytest.LogCaptureFixture, cut: int
) -> None:
    """An error would make the game treat the end of the match as a failure."""
    menu.sign_in()
    call = RequestEnvelope(
        SendPlayerStats.protocol, 7, SendPlayerStats.method, submission().encode()[:-cut]
    )
    answer = menu.dispatcher.answer(call.encode(), menu.caller)
    assert answer is not None
    assert decode_envelope(answer) == ReplyEnvelope(call.protocol, 7, call.method, b"")
    [record] = [each for each in caplog.records if each.levelno == logging.WARNING]
    assert "sent SendPlayerStats that cannot be read" in record.getMessage()


def test_too_many_statistics_are_refused(menu: Menu) -> None:
    query = StatQuery(statistic=1, parts=[1])
    for request in (
        ReadPlayerStats(queries=[query], players=["a"] * 65),
        ReadPlayerStats(queries=[query] * 257),
        ReadPlayerStats(queries=[StatQuery(statistic=1, parts=[1] * 257)]),
    ):
        assert menu.refusal(request) == DENIED


def test_the_whole_reply_has_a_limit(
    menu: Menu, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    query = StatQuery(statistic=1, parts=[1] * 81)
    most = ReadPlayerStats(queries=[query], players=["testplayer1"] * 8)
    assert len(menu.ask(most, ReadPlayerStatsReply).containers) == 8
    assert not caplog.records

    def looked_up(*_: object) -> None:
        raise AssertionError("looked up")

    monkeypatch.setattr(menu.database.players, "principal_of", looked_up)
    monkeypatch.setattr(menu.database.statistics, "of", looked_up)
    one = StatQuery(statistic=1, parts=[1])
    spread = [StatQuery(statistic=1, parts=[1] * 216)] * 3
    for above, count in (
        (ReadPlayerStats(queries=[query] * 8 + [one]), 649),  # for the caller
        (ReadPlayerStats(queries=[*spread, one], players=["testplayer1"]), 649),
        (ReadPlayerStats(queries=[query, one], players=["testplayer1"] * 8), 656),
    ):
        caplog.clear()
        assert menu.refusal(above) == DENIED
        assert not [r for r in caplog.records if r.levelno > logging.WARNING]
        [event] = caught(caplog, "statistics.too_many")
        assert dict(event.fields) == {"parts": count}


def test_identities(menu: Menu) -> None:
    first = menu.sign_in("testplayer123456")
    second = menu.sign_in("testplayer2")
    reply = menu.ask(LookupSceNpIds(pids=[second, 5, first, 0]), LookupSceNpIdsReply)
    assert reply.npids == {
        second: b"testplayer2" + bytes(25),
        first: b"testplayer123456" + bytes(20),
    }
    assert list(reply.npids) == [second, first]


def test_the_callers_own_identity_needs_no_database(menu: Menu) -> None:
    menu.caller.principal, menu.caller.name = 70000, "testplayer1"
    reply = menu.ask(LookupSceNpIds(pids=[70000]), LookupSceNpIdsReply)
    assert reply.npids == {70000: b"testplayer1".ljust(36, b"\0")}


# The lobby


def test_the_calls_with_nothing_to_tell(menu: Menu, caplog: pytest.LogCaptureFixture) -> None:
    assert menu.ask(SetLocaleCode(locale_code="en-US"), SetLocaleCodeReply).encode() == b""
    assert menu.ask(GetPrivileges(locale_code="en-US"), GetPrivilegesReply).privileges == []
    assert menu.ask(GetRewards(count=10, culture_name="en-US"), GetRewardsReply).rewards == []
    contacts = RetrieveGameSessionFromContact(session_type=1, names=["testplayer2"])
    assert menu.ask(contacts, RetrieveGameSessionFromContactReply).contacts == []
    assert not caught(caplog, "call.unhandled")  # a crash gives some of the same empty lists


def test_telemetry_is_wanted(menu: Menu) -> None:
    assert menu.ask(GetTagConfiguration(pid="65536"), GetTagConfigurationReply).is_vip is True
