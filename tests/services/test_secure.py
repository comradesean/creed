"""The registration under each `ticket_trust`, and what a connection may do before it. Every
ticket is made here, but for one test over the captures, which shows nothing of what it reads."""

import logging
import sqlite3
import time
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from consoles import NEWS
from psn_tickets import (
    OTHER_TITLE,
    PSN_ISSUER,
    TITLE,
    body_fields,
    body_section,
    der,
    footer_section,
    psn_key,
    psn_ticket,
    rpcn_key,
    rpcn_ticket,
    ticket_of,
    tlv,
    wrap,
    write_keys,
)
from server_log import caught

from acb.builds import v1_00
from acb.capture import Datagram, Direction, Replay
from acb.config import Config
from acb.formats.catalog import Catalog
from acb.formats.news_file import NewsFile
from acb.formats.npticket import NpTicket, TicketChecker, Trust
from acb.game import Matchmaking, OverlayTokens
from acb.log import Who
from acb.messages import Url
from acb.messages.authentication import Login, LoginReply, RequestTicket, RequestTicketReply
from acb.messages.common import StatValue, VariantType
from acb.messages.player_stats import (
    ReadPlayerStats,
    SendPlayerStats,
    StatQuery,
    SubmittedPart,
    SubmittedStatistic,
)
from acb.messages.privileges import GetPrivileges, GetPrivilegesReply
from acb.messages.secure import Register, RegisterEx, RegisterExReply, RequestConnectionData
from acb.messages.ubi_account import (
    CreateAccount,
    CreateAccountReply,
    GetAccount,
    GetAccountReply,
    LinkAccount,
    UbiAccount,
)
from acb.messages.uplay_win import (
    GetRewards,
    GetRewardsReply,
    GetUserToken,
    GetUserTokenReply,
)
from acb.rmc import (
    ErrorEnvelope,
    Protocol,
    Reply,
    ReplyEnvelope,
    Request,
    RequestEnvelope,
    ServerRequest,
    decode_envelope,
)
from acb.services import Caller, Dispatcher, SecureServer, Session, StorageFailures, game_services
from acb.services.project_legacy import ProjectLegacy
from acb.storage import Database, MatchReport, NewAccount, Players, SinglePlayerValue, StorageError
from acb.wire import AnyValue

TRACKED_KEY = Path(__file__).parents[2] / "runtime" / "assets" / "ticket_public.pem"
DENIED = 0x80010009
RPCN = rpcn_key()
SONY = psn_key()
NAME = "testplayer1"
EMAIL = "player1@example.com"
STATS = ReadPlayerStats(queries=[StatQuery(statistic=1, parts=[1])])


class Client:
    """One connection."""

    def __init__(self, server: "Server", name: str = "", address: str = "192.0.2.7") -> None:
        self._server = server
        self.caller = Caller((address, 3074), Session(v1_00.BUILD))
        if name:
            self.sign_in(name)

    def sign_in(self, name: str) -> None:
        self.ask(Login(username=name), LoginReply)

    def raw(self, protocol: int, method: int, body: bytes) -> ReplyEnvelope | ErrorEnvelope:
        call = RequestEnvelope(protocol, 3, method, body)
        answer = self._server.dispatcher.answer(call.encode(), self.caller)
        assert answer is not None
        envelope = decode_envelope(answer)
        assert isinstance(envelope, ReplyEnvelope | ErrorEnvelope)
        return envelope

    def envelope(self, request: Request) -> ReplyEnvelope | ErrorEnvelope:
        return self.raw(request.protocol, request.method, request.encode())

    def ask[R: Reply](self, request: Request, reply: type[R]) -> R:
        envelope = self.envelope(request)
        assert isinstance(envelope, ReplyEnvelope)
        return reply.decode(envelope.body)

    def is_refused(self, request: Request) -> bool:
        envelope = self.envelope(request)
        if isinstance(envelope, ReplyEnvelope):
            return False
        assert envelope.code == DENIED
        return True

    def is_refused_raw(self, protocol: int, method: int) -> bool:
        envelope = self.raw(protocol, method, b"")
        return isinstance(envelope, ErrorEnvelope) and envelope.code == DENIED

    def registers(self, ticket: bytes | None) -> bool:
        """Whether a registration with this ticket succeeds."""
        login = AnyValue("", b"") if ticket is None else AnyValue("SonyNPTicket", ticket)
        return not self.is_refused(RegisterEx(urls=[Url("prudp", {})], login_data=login))


class Server:
    def __init__(
        self, trust: Trust, folder: Path, *, file: Path | None = None, key: Path | None = None
    ) -> None:
        if key is None:
            key = folder / "ticket_public.pem"
            key.write_bytes(RPCN.pem)
        keys = write_keys(folder / "keys", PSN_ISSUER.hex(), SONY)
        checker = TicketChecker(trust, key, keys, Config().titles)
        self.database = Database(file)
        self.matchmaking = Matchmaking(cross_mode=False)
        failures = StorageFailures()
        self.dispatcher = Dispatcher(
            game_services(
                database=self.database,
                matchmaking=self.matchmaking,
                overlay_tokens=OverlayTokens(),
                secure_server=SecureServer("192.0.2.10", 21031),
                issue_ticket=lambda principal, name, target, host: b"a ticket",
                checker=checker,
                archives={},
                privacy="",
                starting_xp=1000,
                remap_peer_port=False,
                sign_in_screen=True,
                catalog=Catalog(),
                sign_up_units=10,
                granted_privileges=(1000,),
                news=NewsFile(NEWS),
                project_legacy=ProjectLegacy(cash=77),
                failures=failures,
            ),
            failures,
            trust=trust,
        )

    @property
    def bound(self) -> tuple[str, str] | None:
        principal = self.database.players.principal_of(NAME)
        assert principal is not None
        return self.database.players.psn_account(principal)


@pytest.fixture
def trust() -> Trust:
    return Trust.ENFORCE


@pytest.fixture
def server(trust: Trust, tmp_path: Path) -> Iterator[Server]:
    server = Server(trust, tmp_path)
    yield server
    server.database.close()


with_log = pytest.mark.parametrize("trust", [Trust.LOG, Trust.ENFORCE])


def unsigned() -> bytes:
    return wrap(ticket_of(body_section(), footer_section(bytes(4), bytes(56))))


#: What is wrong with a ticket: the ticket, and the event that tells it.
WRONG: dict[str, tuple[Callable[[], bytes | None], str]] = {
    "none": (lambda: None, "player.no_psn_ticket"),
    "unreadable": (lambda: b"abc", "player.psn_ticket_unreadable"),
    "unsigned": (unsigned, "player.psn_ticket_checked"),
    "forged": (lambda: rpcn_ticket(rpcn_key()), "player.psn_ticket_checked"),
    "expired": (
        lambda: rpcn_ticket(RPCN, expires=datetime.now(UTC) - timedelta(seconds=2)),
        "player.psn_ticket_expired",
    ),
    "another name": (lambda: rpcn_ticket(RPCN, "testplayer2"), "player.psn_ticket_of_another"),
    "another title": (
        lambda: rpcn_ticket(RPCN, title=OTHER_TITLE),
        "player.psn_ticket_of_another_title",
    ),
    "another account": (lambda: rpcn_ticket(RPCN, account=5), "player.psn_account_differs"),
    "another issuer": (lambda: psn_ticket(SONY), "player.psn_account_differs"),
    "unknown issuer": (
        lambda: psn_ticket(SONY, issuer=b"\x91\x92\x93\x94"),
        "player.psn_ticket_checked",
    ),
}


@pytest.mark.parametrize("ticket", WRONG)
def test_enforce_refuses(tmp_path: Path, caplog: pytest.LogCaptureFixture, ticket: str) -> None:
    make, name = WRONG[ticket]
    for trust in Trust.LOG, Trust.ENFORCE:
        server = Server(trust, tmp_path)
        with closing(server.database):
            client = Client(server, NAME)
            server.database.players.bind(client.caller.principal, "RPCN", "1234")
            caplog.clear()
            assert client.registers(make()) is (trust is Trust.LOG)
            assert not client.caller.vouched
            online = server.matchmaking.players.find(client.caller.principal)
            assert (online is None) is (trust is Trust.ENFORCE)
            [event] = caught(caplog, name)
            [record] = [each for each in caplog.records if each.msg is event]
            assert record.levelno == logging.WARNING
            assert event.who == client.caller.who
            assert server.bound == ("RPCN", "1234")
            logged = caplog.text + "".join(repr(each) for each in caught(caplog))
            assert "testplayer2" not in logged
            assert "1234" not in logged


@with_log
@pytest.mark.parametrize("signer", ["RPCN", "Sony"])
def test_a_valid_ticket_binds_the_player(server: Server, signer: str) -> None:
    ticket = rpcn_ticket(RPCN) if signer == "RPCN" else psn_ticket(SONY, account=2**64 - 1)
    client = Client(server, NAME)
    assert not client.caller.vouched
    assert client.registers(ticket)
    assert client.caller.vouched
    expected = ("RPCN", "1234") if signer == "RPCN" else (PSN_ISSUER.hex(), str(2**64 - 1))
    assert server.bound == expected
    assert client.registers(ticket)  # as the game did once in our captures
    assert Client(server, NAME).registers(ticket)
    assert server.bound == expected


def test_off_checks_binds_and_refuses_nothing(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    server = Server(Trust.OFF, tmp_path)
    with closing(server.database):
        client = Client(server, NAME)
        assert client.registers(rpcn_ticket(RPCN))
        assert client.registers(rpcn_ticket(rpcn_key()))
        assert client.registers(rpcn_ticket(RPCN, title=OTHER_TITLE))
        assert server.bound is None
        assert not client.is_refused(Register())
        assert not client.is_refused(STATS)
        assert not [each for each in caplog.records if each.levelno >= logging.WARNING]


@with_log
def test_an_unchecked_ticket_binds_nobody(server: Server, tmp_path: Path) -> None:
    for name, (make, _) in WRONG.items():
        if name not in ("another account", "another issuer"):  # they are good while none is bound
            Client(server, NAME).registers(make())
            assert server.bound is None, name


@with_log
def test_who_is_bound_is_not_bound_again(server: Server, trust: Trust) -> None:
    assert Client(server, NAME).registers(rpcn_ticket(RPCN))
    for ticket in rpcn_ticket(RPCN, account=5), psn_ticket(SONY):
        assert Client(server, NAME).registers(ticket) is (trust is Trust.LOG)
        assert server.bound == ("RPCN", "1234")


@with_log
def test_two_players_do_not_share_an_account(
    server: Server, trust: Trust, caplog: pytest.LogCaptureFixture
) -> None:
    """Or the second would play unbound, and lose the name to the next account that has it."""
    owner = Client(server, NAME)
    assert owner.registers(rpcn_ticket(RPCN))
    second = Client(server, "testplayer2")
    for _ in range(2):
        caplog.clear()
        assert second.registers(rpcn_ticket(RPCN, "testplayer2")) is (trust is Trust.LOG)
        assert not second.caller.vouched
        assert server.database.players.psn_account(second.caller.principal) is None
        [event] = caught(caplog, "player.psn_account_not_bound")
        assert event.who == second.caller.who
        assert f"player {owner.caller.principal} has it" in str(event)
        assert "docs/authentication.md" in str(event)
        assert "1234" not in str(event)
    assert server.bound == ("RPCN", "1234")
    # The rightful one comes with an account of its own.
    assert Client(server, "testplayer2").registers(rpcn_ticket(RPCN, "testplayer2", 9))
    assert server.database.players.psn_account(second.caller.principal) == ("RPCN", "9")


@with_log
def test_the_account_0_is_nobodys(
    server: Server, trust: Trust, caplog: pytest.LogCaptureFixture
) -> None:
    client = Client(server, NAME)
    assert client.registers(rpcn_ticket(RPCN, account=0)) is (trust is Trust.LOG)
    assert not client.caller.vouched
    assert server.bound is None
    [event] = caught(caplog, "player.psn_account_not_bound")
    assert "names no account" in str(event)
    # Not even if somebody wrote it into the database.
    server.database.players.bind(client.caller.principal, "RPCN", "0")
    assert client.registers(rpcn_ticket(RPCN, account=0)) is (trust is Trust.LOG)
    assert not client.caller.vouched


@with_log
def test_who_is_no_stored_player_is_not_vouched_for(
    server: Server, trust: Trust, caplog: pytest.LogCaptureFixture
) -> None:
    client = Client(server, "Tracking")
    assert client.caller.principal == 105
    assert client.registers(rpcn_ticket(RPCN, "Tracking")) is (trust is Trust.LOG)
    assert not client.caller.vouched
    [event] = caught(caplog, "player.psn_account_not_bound")
    assert "no player" in str(event)


@with_log
@pytest.mark.parametrize("account", ["1234", "5"])
def test_who_was_bound_meanwhile_counts(
    server: Server, trust: Trust, account: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """By another program, between the read and the write."""
    bind = Players.bind

    def late(self: Players, principal: int, issuer: str, number: str) -> bool:
        assert bind(self, principal, "RPCN", account)
        return bind(self, principal, issuer, number)

    monkeypatch.setattr(Players, "bind", late)
    client = Client(server, NAME)
    same = account == "1234"
    assert client.registers(rpcn_ticket(RPCN)) is (same or trust is Trust.LOG)
    assert client.caller.vouched is same
    assert server.bound == ("RPCN", account)


@with_log
def test_whose_account_was_taken_meanwhile_is_not_vouched_for(
    server: Server, trust: Trust, monkeypatch: pytest.MonkeyPatch
) -> None:
    bind = Players.bind
    other = Client(server, "testplayer2").caller.principal

    def late(self: Players, principal: int, issuer: str, number: str) -> bool:
        assert bind(self, other, issuer, number)
        return bind(self, principal, issuer, number)

    monkeypatch.setattr(Players, "bind", late)
    client = Client(server, NAME)
    assert client.registers(rpcn_ticket(RPCN)) is (trust is Trust.LOG)
    assert not client.caller.vouched
    assert server.bound is None


@with_log
@pytest.mark.parametrize(
    "stored", ["", "statistics", "campaign", "account", "score", "match", "privileges"]
)
@pytest.mark.parametrize("signer", ["RPCN", "Sony"])
def test_the_first_binding_of_a_known_player_is_a_warning(
    server: Server, caplog: pytest.LogCaptureFixture, stored: str, signer: str
) -> None:
    """Whoever comes first with the name gets what is stored under it."""
    caplog.set_level(logging.INFO, "acb")
    client = Client(server, NAME)
    principal, database = client.caller.principal, server.database
    if stored == "statistics":
        database.statistics.record(principal, {(2, 1): 5})
    elif stored == "campaign":
        value = SinglePlayerValue(1, 2, "", 0.0, 0, 0)
        database.statistics.record_single_player(principal, 1, [value])
    elif stored == "account":
        database.accounts.create(NewAccount(NAME, EMAIL), principal, "a record")
    elif stored == "score":
        database.leaderboards.submit(principal, 3, 500, 0)
    elif stored == "match":
        report = MatchReport(1, 5, 0, True, False, 6, 4, 2, 0, 0)
        database.match_reports.record(principal, report)
    elif stored:
        database.players.grant(principal, 1000)
    ticket = rpcn_ticket(RPCN) if signer == "RPCN" else psn_ticket(SONY)
    issuer = "RPCN" if signer == "RPCN" else PSN_ISSUER.hex()
    for _ in range(2):
        assert client.registers(ticket)
        assert client.caller.vouched
    assert server.bound == (issuer, "1234")
    [bound] = caught(caplog, "player.psn_account_bound")
    assert dict(bound.fields) == {"issuer": issuer}
    warnings = caught(caplog, "player.known_player_bound")
    assert len(warnings) == (1 if stored else 0)
    for event in warnings:
        assert event.who == client.caller.who
        assert dict(event.fields) == {"issuer": issuer}
        assert issuer in str(event)
        assert "match reports" in str(event)
        assert "1234" not in str(event)


# The title


@with_log
def test_a_ticket_for_another_title_binds_nobody(
    server: Server, trust: Trust, caplog: pytest.LogCaptureFixture
) -> None:
    client = Client(server, NAME)
    assert client.registers(rpcn_ticket(RPCN, title=OTHER_TITLE)) is (trust is Trust.LOG)
    assert not client.caller.vouched
    assert server.bound is None
    [event] = caught(caplog, "player.psn_ticket_of_another_title")
    assert dict(event.fields) == {"title": OTHER_TITLE, "length": len(OTHER_TITLE)}
    assert OTHER_TITLE in str(event)
    assert "server.titles" in str(event)
    assert client.registers(rpcn_ticket(RPCN, title=TITLE))
    assert client.caller.vouched


@with_log
def test_the_title_is_logged_short_and_escaped(
    server: Server, caplog: pytest.LogCaptureFixture
) -> None:
    fields = body_fields()
    fields[8] = tlv(8, b"a\n\x1b[2J" + b"b" * 5000)
    body = body_section(fields)
    ticket = wrap(ticket_of(body, footer_section(b"RPCN", der(*RPCN.sign(body)))))
    Client(server, NAME).registers(ticket)
    [event] = caught(caplog, "player.psn_ticket_of_another_title")
    assert event.fields["title"] == "a\n\x1b[2J" + "b" * 34
    assert event.fields["length"] == 5006
    assert str(event).isprintable()
    assert len(str(event)) < 400


# What of a refusal is logged


def refusals(caplog: pytest.LogCaptureFixture) -> Counter[str]:
    names = ("player.psn_", "player.no_psn", "player.refusals", "call.")
    return Counter(event.name for event in caught(caplog) if event.name.startswith(names))


def test_the_events_of_refused_registrations_are_limited(
    server: Server, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, "acb")
    client = Client(server, NAME)
    forged = rpcn_ticket(rpcn_key())
    foreign = rpcn_ticket(RPCN, "testplayer2")  # a valid one, which is INFO and then refused
    caplog.clear()
    for _ in range(10):
        assert not client.registers(forged)
        assert not client.registers(foreign)
        assert client.is_refused(Register())
    assert refusals(caplog) == {
        "player.psn_ticket_checked": 4,
        "player.psn_ticket_of_another": 2,
        "player.no_psn_ticket": 1,
        "call.refused": 5,
    }
    # Another address has its own limit, so that a flood hides nobody's reason.
    caplog.clear()
    other = Client(server, "testplayer3", "192.0.2.8")
    assert not other.registers(rpcn_ticket(RPCN, "testplayer4"))
    [event] = caught(caplog, "player.psn_ticket_of_another")
    assert event.who == other.caller.who
    # Who gets in is always logged, also from the address of the flood.
    caplog.clear()
    assert client.registers(rpcn_ticket(RPCN))
    for name in "psn_ticket_checked", "psn_account_bound", "registered":
        assert len(caught(caplog, f"player.{name}")) == 1
    caplog.clear()
    server.dispatcher.tick(time.monotonic() + 59)
    assert not caught(caplog)
    server.dispatcher.tick(time.monotonic() + 61)
    [left_out] = caught(caplog)
    assert (left_out.name, dict(left_out.fields)) == ("player.refusals_left_out", {"count": 25})
    assert left_out.who == Who(address="192.0.2.7")
    caplog.clear()
    assert not client.registers(forged)
    assert refusals(caplog) == {"player.psn_ticket_checked": 1, "call.refused": 1}


def test_a_stop_tells_what_was_left_out(server: Server, caplog: pytest.LogCaptureFixture) -> None:
    clients = [Client(server, NAME, f"192.0.2.{number}") for number in (7, 8, 9)]
    for client, times in zip(clients, (6, 7, 5), strict=True):
        for _ in range(times):
            assert not client.registers(None)
    server.dispatcher.close()
    found = caught(caplog, "player.refusals_left_out")
    assert [(e.who and e.who.address, e.fields["count"]) for e in found] == [
        ("192.0.2.7", 1),
        ("192.0.2.8", 2),
    ]
    server.dispatcher.close()
    assert len(caught(caplog, "player.refusals_left_out")) == 2


@pytest.mark.parametrize("trust", [Trust.LOG])
def test_what_is_not_refused_is_not_limited(
    server: Server, caplog: pytest.LogCaptureFixture
) -> None:
    client = Client(server, NAME)
    for _ in range(8):
        assert client.registers(None)
    assert len(caught(caplog, "player.no_psn_ticket")) == 8


def test_a_registration_without_a_ticket_is_refused(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    for trust in Trust.LOG, Trust.ENFORCE:
        server = Server(trust, tmp_path)
        with closing(server.database):
            caplog.clear()
            client = Client(server, NAME)
            assert client.is_refused(Register()) is (trust is Trust.ENFORCE)
            [event] = caught(caplog, "player.no_psn_ticket")
            assert dict(event.fields) == {"size": 0}


def test_who_did_not_sign_in_cannot_register(server: Server) -> None:
    client = Client(server)
    assert not client.registers(rpcn_ticket(RPCN))
    assert not client.caller.vouched
    telemetry = Client(server, "Tracking")
    assert not telemetry.registers(rpcn_ticket(RPCN))
    assert not telemetry.caller.vouched


@pytest.mark.parametrize("ticket", ["forged", "none", "another account"])
def test_a_refused_registration_ends_an_earlier_vouching(server: Server, ticket: str) -> None:
    client = Client(server, NAME)
    assert client.registers(rpcn_ticket(RPCN))
    assert not client.is_refused(STATS)
    assert not client.registers(WRONG[ticket][0]())
    assert not client.caller.vouched
    assert client.is_refused(STATS)
    assert client.registers(rpcn_ticket(RPCN))
    assert not client.is_refused(STATS)


def test_a_registration_that_cannot_be_read_ends_it_too(server: Server) -> None:
    for request in Register, RegisterEx:
        client = Client(server, NAME)
        assert client.registers(rpcn_ticket(RPCN))
        # Any other call may be cut off.
        assert isinstance(client.raw(STATS.protocol, STATS.method, b"\1"), ErrorEnvelope)
        assert client.caller.vouched
        assert client.is_refused_raw(request.protocol, request.method)
        assert not client.caller.vouched
        assert client.is_refused(STATS)


def test_a_registration_that_fails_ends_it_too(
    server: Server, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = Client(server, NAME)
    assert client.registers(rpcn_ticket(RPCN))
    monkeypatch.setattr(Matchmaking, "arrive", lambda *_: 1 / 0)
    assert not client.registers(rpcn_ticket(RPCN))
    assert not client.caller.vouched


def test_log_tells_that_a_vouching_would_have_ended(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    server = Server(Trust.LOG, tmp_path)
    with closing(server.database):
        client = Client(server, NAME)
        assert client.registers(rpcn_ticket(RPCN))
        assert client.registers(rpcn_ticket(rpcn_key()))
        assert not client.is_refused(STATS)
        assert caught(caplog, "player.not_vouched_for")


def test_who_came_first_under_the_name_can_be_released(server: Server) -> None:
    assert Client(server, NAME).registers(psn_ticket(SONY))
    assert not Client(server, NAME).registers(rpcn_ticket(RPCN))
    assert server.database.players.release(65536) == PSN_ISSUER.hex()
    assert Client(server, NAME).registers(rpcn_ticket(RPCN))
    assert not Client(server, NAME).registers(psn_ticket(SONY))
    assert server.bound == ("RPCN", "1234")


@pytest.mark.parametrize(
    ("urls", "reason"),
    [
        ([Url("prudp", {})] * 65, "65 addresses, at most 64"),
        (
            [Url("prudp", {str(number): "" for number in range(129)})],
            "129 parameters of addresses, at most 128",
        ),
        ([Url("prudp", {"x": "a" * 4096})], "4102 characters of addresses, at most 4096"),
    ],
    ids=["addresses", "parameters", "characters"],
)
def test_too_many_urls_bind_and_vouch_for_nobody(
    server: Server, urls: list[Url], reason: str, caplog: pytest.LogCaptureFixture
) -> None:
    client = Client(server, NAME)
    login = AnyValue("SonyNPTicket", rpcn_ticket(RPCN))
    assert client.is_refused(RegisterEx(urls=urls, login_data=login))
    assert not client.caller.vouched
    assert server.bound is None
    [event] = caught(caplog, "call.refused")
    assert event.fields["reason"] == reason


def test_the_player_who_is_online_stays_so_when_a_forger_registers(server: Server) -> None:
    owner = Client(server, NAME)
    assert owner.registers(rpcn_ticket(RPCN))
    player = owner.caller.player
    assert not Client(server, NAME).registers(rpcn_ticket(rpcn_key()))
    assert player is not None
    assert server.matchmaking.players.find(owner.caller.principal) is player


# The database


def test_a_binding_that_cannot_be_read_is_refused(
    server: Server, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def fail(self: Players, principal: int) -> None:
        raise StorageError("disk I/O error")

    monkeypatch.setattr(Players, "psn_account", fail)
    client = Client(server, NAME)
    assert not client.registers(rpcn_ticket(RPCN))
    assert not client.caller.vouched
    [event] = caught(caplog, "server.storage_failed")
    assert event.fields["call"] == "RegisterEx"


def test_a_known_reason_counts_also_while_nothing_can_be_written(tmp_path: Path) -> None:
    file = tmp_path / "acb.sqlite"
    server = Server(Trust.ENFORCE, tmp_path, file=file)
    with closing(server.database), closing(sqlite3.connect(file, autocommit=True)) as other:
        assert Client(server, NAME).registers(rpcn_ticket(RPCN))
        second = Client(server, "testplayer2")
        other.execute("BEGIN IMMEDIATE")
        assert not second.registers(rpcn_ticket(RPCN, "testplayer2"))
        assert not second.registers(rpcn_ticket(RPCN, "testplayer2", account=0))
        assert not Client(server, "Tracking").registers(rpcn_ticket(RPCN, "Tracking"))
        assert not second.caller.vouched
        other.execute("ROLLBACK")


def test_a_binding_that_cannot_be_written_keeps_nobody_out(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    file = tmp_path / "acb.sqlite"
    server = Server(Trust.ENFORCE, tmp_path, file=file)
    with closing(server.database), closing(sqlite3.connect(file, autocommit=True)) as other:
        client = Client(server, NAME)
        other.execute("BEGIN IMMEDIATE")
        assert client.registers(rpcn_ticket(RPCN))
        assert client.caller.vouched
        [event] = caught(caplog, "server.storage_failed")
        assert event.fields["call"] == "RegisterEx"
        other.execute("ROLLBACK")
        assert server.bound is None
        assert client.registers(rpcn_ticket(RPCN))
        assert server.bound == ("RPCN", "1234")


# Before the registration


def test_who_never_registers_can_do_nothing(
    server: Server, caplog: pytest.LogCaptureFixture
) -> None:
    owner = Client(server, NAME)
    assert owner.registers(rpcn_ticket(RPCN))
    forger = Client(server, NAME)
    assert forger.caller.principal == owner.caller.principal
    before = server.database.statistics.of(owner.caller.principal)
    earned = StatValue(int32=250, type_tag=VariantType.INT32)
    parts = [SubmittedPart(part=1, value=earned, write_policy=0)]
    result = SendPlayerStats(statistics=[SubmittedStatistic(statistic=1, parts=parts)])
    assert forger.is_refused(result)
    assert forger.is_refused(STATS)
    assert server.database.statistics.of(owner.caller.principal) == before
    told = caught(caplog, "player.not_vouched_for")
    assert [dict(event.fields) for event in told] == [
        {
            "call": request.__name__,
            "protocol": request.protocol,
            "method": request.method,
            "size": size,
            "refused": True,
        }
        for request, size in (
            (SendPlayerStats, len(result.encode())),
            (ReadPlayerStats, len(STATS.encode())),
        )
    ]
    # But the sign-in, which leads to the registration.
    ticket = RequestTicket(source_principal=0, target_principal=4096)
    forger.ask(ticket, RequestTicketReply)
    assert not owner.is_refused(result)
    assert not owner.is_refused(STATS)


@pytest.mark.parametrize("trust", [Trust.LOG])
def test_log_tells_of_who_never_registers(server: Server, caplog: pytest.LogCaptureFixture) -> None:
    """Once for each connection, and the call is answered as with `off`."""
    caplog.set_level(logging.DEBUG, "acb")
    client = Client(server, NAME)
    client.ask(RequestTicket(source_principal=0, target_principal=4096), RequestTicketReply)
    assert not caught(caplog, "player.not_vouched_for")
    for _ in range(3):
        assert not client.is_refused(STATS)
        assert not client.is_refused(GetAccount())
    [event] = caught(caplog, "player.not_vouched_for")
    assert event.who == client.caller.who
    assert dict(event.fields) == {
        "call": "ReadPlayerStats",
        "protocol": STATS.protocol,
        "method": STATS.method,
        "size": len(STATS.encode()),
        "refused": False,
    }
    assert len(caught(caplog, "call.answered")) >= 6
    assert client.is_refused_raw(0x7E, 1)
    assert len(caught(caplog, "call.unknown")) == 1
    proven = Client(server, NAME)
    assert proven.registers(rpcn_ticket(RPCN))
    assert not proven.is_refused(STATS)
    assert len(caught(caplog, "player.not_vouched_for")) == 1
    for _ in range(12):
        assert not Client(server, NAME).is_refused(STATS)
    assert len(caught(caplog, "player.not_vouched_for")) == 10
    server.dispatcher.close()
    [left_out] = caught(caplog, "player.not_vouched_for_left_out")
    assert dict(left_out.fields) == {"count": 3}


@pytest.mark.parametrize("trust", [Trust.OFF])
def test_off_does_not_tell_of_them(server: Server, caplog: pytest.LogCaptureFixture) -> None:
    assert not Client(server, NAME).is_refused(STATS)
    assert not caught(caplog, "player.not_vouched_for")


def test_the_email_of_an_account_needs_a_verified_ticket(server: Server) -> None:
    owner = Client(server, NAME)
    assert owner.registers(rpcn_ticket(RPCN))
    form = UbiAccount(username=NAME, password="invented1", email=EMAIL)
    assert not owner.ask(CreateAccount(account=form), CreateAccountReply).problems
    assert owner.ask(GetAccount(), GetAccountReply).account.email == EMAIL
    forger = Client(server, NAME)
    for ticket in None, rpcn_ticket(rpcn_key()), rpcn_ticket(RPCN, "testplayer2"):
        forger.registers(ticket)
        envelope = forger.envelope(GetAccount())
        assert isinstance(envelope, ErrorEnvelope)
        assert envelope.code == DENIED


def test_a_refused_call_is_not_read_and_costs_no_hash(
    server: Server, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def never(*args: object, **kwargs: object) -> None:
        raise AssertionError("it was read, or hashed")

    form = UbiAccount(username=NAME, password="invented1", email=EMAIL)
    calls = [CreateAccount(account=form), LinkAccount(login=NAME, password="invented1")]
    bodies = [(call.protocol, call.method, call.encode()) for call in calls]
    client = Client(server, NAME)
    for kind in CreateAccount, LinkAccount:
        monkeypatch.setattr(kind, "decode_partial", never)
    monkeypatch.setattr("acb.storage.passwords.hashlib.scrypt", never)
    for protocol, method, body in bodies:
        envelope = client.raw(protocol, method, body)
        assert isinstance(envelope, ErrorEnvelope)
        assert envelope.code == DENIED
    assert not caught(caplog, "call.unhandled")


def test_every_call_waits_but_those_the_game_cannot_wait_for(server: Server) -> None:
    """Whatever the body is: it is not read."""
    owner = Client(server, NAME)
    assert owner.registers(rpcn_ticket(RPCN))
    server.database.players.grant(owner.caller.principal, 1000)
    client = Client(server, NAME)
    answered = set()
    for call in v1_00.BUILD.calls:
        if call.protocol in (Protocol.AUTHENTICATION, Protocol.SECURE):
            continue
        if issubclass(call, ServerRequest):
            assert client.is_refused_raw(call.protocol, call.method)
            continue
        envelope = client.raw(call.protocol, call.method, b"")
        if isinstance(envelope, ReplyEnvelope):
            answered.add((call.protocol, call.method))
            if call is GetRewards:
                assert envelope.body == GetRewardsReply().encode()
            if call is GetPrivileges:
                assert envelope.body == GetPrivilegesReply().encode()
            if call is GetUserToken:
                assert envelope.body == GetUserTokenReply().encode()
    legacy = {(c.protocol, c.method) for c in v1_00.BUILD.calls if c.protocol == 0x79}
    assert len(legacy) == 9
    others = GetRewards, GetUserToken, GetPrivileges
    assert answered == legacy | {(call.protocol, call.method) for call in others}
    assert client.is_refused_raw(0x7E, 1)  # one that no version has
    assert len(owner.ask(GetPrivileges(), GetPrivilegesReply).privileges) == 1


def test_only_registrations_pass_on_the_secure_protocol(server: Server) -> None:
    client = Client(server, NAME)
    assert client.is_refused(RequestConnectionData(connection_id=1, principal=65536))
    assert not client.caller.vouched


def test_a_connection_that_signs_in_again_must_prove_that_too(server: Server) -> None:
    owner = Client(server, "testplayer2")
    client = Client(server, NAME)
    assert client.registers(rpcn_ticket(RPCN))
    assert not client.is_refused(STATS)
    client.sign_in("testplayer2")
    assert client.caller.principal == owner.caller.principal
    assert not client.caller.vouched
    assert client.is_refused(STATS)
    assert client.is_refused(GetAccount())
    client.sign_in(NAME)
    assert not client.is_refused(STATS)


def test_one_address_does_not_vouch_for_another_connection_of_it(server: Server) -> None:
    client, other = Client(server, NAME), Client(server, NAME)
    other.caller.session = client.caller.session
    assert client.registers(rpcn_ticket(RPCN))
    assert other.is_refused(STATS)


def test_the_warnings_about_calls_are_limited(
    server: Server, caplog: pytest.LogCaptureFixture
) -> None:
    client = Client(server, NAME)
    for _ in range(25):
        assert client.is_refused(STATS)
        assert client.is_refused_raw(0x7E, 1)
    assert len(caught(caplog, "player.not_vouched_for")) == 10
    assert not caught(caplog, "player.not_vouched_for_left_out")
    assert not caught(caplog, "call.refused")
    server.dispatcher.tick(time.monotonic() + 10)
    [left_out] = caught(caplog, "player.not_vouched_for_left_out")
    assert dict(left_out.fields) == {"count": 40}
    client.is_refused(STATS)
    assert len(caught(caplog, "player.not_vouched_for")) == 11
    server.dispatcher.close()
    assert len(caught(caplog, "player.not_vouched_for_left_out")) == 1


# The captures


class Timed(list[Datagram]):
    """Records that keep the time of the one that was read last."""

    now = 0.0

    def __iter__(self) -> Iterator[Datagram]:
        for record in super().__iter__():
            self.now = record.time_ns / 1e9
            yield record


def test_every_captured_registration_passes_enforce(
    captured_files: list[Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """At the time of its recording, by whoever signed in under that name in a recording."""
    names = set()
    registrations = []
    for replayed in captured_files:
        records = Timed(replayed.file.records)
        for call in Replay(records):
            envelope = call.envelope
            if call.direction is not Direction.INBOUND or not isinstance(envelope, RequestEnvelope):
                continue
            kind = envelope.protocol, envelope.method
            if kind == (Login.protocol, Login.method):
                names.add(Login.decode(envelope.body).username)
            elif envelope.protocol == Protocol.SECURE:
                assert envelope.method == RegisterEx.method
                registrations.append((records.now, envelope.body))
    server = Server(Trust.ENFORCE, tmp_path, key=TRACKED_KEY)
    results: Counter[bool] = Counter()
    with closing(server.database):
        for now, body in registrations:
            monkeypatch.setattr(time, "time", lambda now=now: now)
            name = NpTicket.from_login_data(RegisterEx.decode(body).login_data.contents).online_id
            passes = name in names and name != "Tracking"
            if passes:
                client = Client(server, name)
                envelope = client.raw(RegisterEx.protocol, RegisterEx.method, body)
                passes = isinstance(envelope, ReplyEnvelope) and client.caller.vouched
                if passes:
                    RegisterExReply.decode(envelope.body)
            results[passes] += 1
    # Only counts: a failure must not show a name.
    assert registrations
    assert results == {True: len(registrations)}


def test_a_refused_registration_does_not_tell_whose_addresses_it_had(
    server: Server, caplog: pytest.LogCaptureFixture
) -> None:
    """Nothing of it is used, and its events have a limit of their own."""
    client = Client(server, NAME)
    assert client.is_refused(RegisterEx(urls=[Url("prudp", {"PID": "5"})]))
    assert not caught(caplog, "addresses.of_another")
