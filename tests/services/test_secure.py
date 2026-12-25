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
    PSN_ISSUER,
    body_section,
    footer_section,
    psn_key,
    psn_ticket,
    rpcn_key,
    rpcn_ticket,
    ticket_of,
    wrap,
    write_keys,
)
from server_log import caught

from acb.builds import v1_00
from acb.capture import Datagram, Direction, Replay
from acb.formats.catalog import Catalog
from acb.formats.news_file import NewsFile
from acb.formats.npticket import NpTicket, TicketChecker, Trust
from acb.game import Matchmaking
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
from acb.messages.uplay_win import GetRewards, GetRewardsReply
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
from acb.services import Caller, Dispatcher, SecureServer, Session, game_services
from acb.services.project_legacy import ProjectLegacy
from acb.storage import Database, Players, StorageError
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

    def __init__(self, server: "Server", name: str = "") -> None:
        self._server = server
        self.caller = Caller(("192.0.2.7", 3074), Session(v1_00.BUILD))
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
        checker = TicketChecker(trust, key, write_keys(folder / "keys", PSN_ISSUER.hex(), SONY))
        self.database = Database(file)
        self.matchmaking = Matchmaking(cross_mode=False)
        self.dispatcher = Dispatcher(
            game_services(
                database=self.database,
                matchmaking=self.matchmaking,
                secure_server=SecureServer("192.0.2.10", 21031),
                issue_ticket=lambda principal, name, target: b"a ticket",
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
            ),
            vouched_only=trust is Trust.ENFORCE,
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
    server: Server, caplog: pytest.LogCaptureFixture
) -> None:
    """A ticket that is valid for the name proves the name, so the second is let in, unbound."""
    assert Client(server, NAME).registers(rpcn_ticket(RPCN))
    second = Client(server, "testplayer2")
    assert second.registers(rpcn_ticket(RPCN, "testplayer2"))
    assert second.caller.vouched
    assert server.database.players.psn_account(second.caller.principal) is None
    [event] = caught(caplog, "player.psn_account_not_bound")
    assert event.who == second.caller.who
    assert server.bound == ("RPCN", "1234")


@with_log
def test_the_account_0_is_nobodys(server: Server, caplog: pytest.LogCaptureFixture) -> None:
    assert Client(server, NAME).registers(rpcn_ticket(RPCN, account=0))
    assert server.bound is None
    assert caught(caplog, "player.psn_account_not_bound")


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


def test_too_many_urls_bind_and_vouch_for_nobody(server: Server) -> None:
    client = Client(server, NAME)
    login = AnyValue("SonyNPTicket", rpcn_ticket(RPCN))
    assert client.is_refused(RegisterEx(urls=[Url("prudp", {})] * 65, login_data=login))
    assert not client.caller.vouched
    assert server.bound is None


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
    legacy = {(c.protocol, c.method) for c in v1_00.BUILD.calls if c.protocol == 0x79}
    assert len(legacy) == 9
    assert answered == legacy | {(0x78, GetRewards.method), (0x23, GetPrivileges.method)}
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
