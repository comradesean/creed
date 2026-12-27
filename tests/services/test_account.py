"""Ubisoft accounts, as the console asks for them. Everything is invented."""

import hashlib
import logging
import time
from collections.abc import Callable, Iterator

import pytest
from consoles import Console, Lobby
from server_log import caught

from acb.formats.catalog import Catalog
from acb.log import as_json
from acb.messages import Moment
from acb.messages.ubi_account import (
    CreateAccount,
    CreateAccountReply,
    GetAccount,
    GetAccountReply,
    GetCountryList,
    GetCountryListReply,
    GetTOS,
    GetTOSReply,
    LinkAccount,
    LinkAccountReply,
    UbiAccount,
    UbiAccountStatus,
    ValidateEmail,
    ValidateEmailReply,
    ValidatePassword,
    ValidatePasswordReply,
    ValidateUsername,
    ValidateUsernameReply,
)
from acb.messages.uplay_win import GetUserToken, GetUserTokenReply
from acb.rmc import (
    ErrorEnvelope,
    Protocol,
    Reply,
    ReplyEnvelope,
    Request,
    RequestEnvelope,
    decode_envelope,
)
from acb.services import Caller, Dispatcher, Session
from acb.services.account import AccountService, NewAccounts, privacy_statement
from acb.storage import NewAccount, StorageError
from acb.web import OnLoop, OverlayApi, OverlayEvents, WebRequest

NOT_FOUND = 0x80090004
DENIED = 0x80010009
PASSWORD = "invented1"
EMAIL = "player1@example.com"
NO_UTF8 = "\xe9lodie"  # Latin-1
BORN = Moment(2001 << 26 | 9 << 22 | 27 << 17)


def wire(text: str) -> str:
    """As a `String` reads the bytes that the console sends."""
    return text.encode().decode("latin-1")


def form(username: str = "testplayer1", email: str = EMAIL, password: str = PASSWORD) -> UbiAccount:
    return UbiAccount(username=wire(username), email=wire(email), password=wire(password))


class Clock:
    now = 100.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock(lobby: Lobby) -> Clock:
    clock = Clock()
    serve(lobby, clock=clock)
    return clock


def serve(
    lobby: Lobby, *, screen: bool = True, privacy: str = "", clock: Clock | None = None
) -> None:
    """Has the lobby served by an `AccountService` with these settings."""
    lobby.dispatcher = Dispatcher(
        [account_service(lobby, screen=screen, privacy=privacy, clock=clock)], lobby.failures
    )


def account_service(
    lobby: Lobby, *, screen: bool = True, privacy: str = "", clock: Clock | None = None
) -> AccountService:
    return AccountService(
        lobby.database,
        privacy,
        NewAccounts(),
        lobby.failures,
        sign_in_screen=screen,
        sign_up_units=10,
        granted_privileges=(),
        clock=clock or time.monotonic,
    )


def create(console: Console, account: UbiAccount | None = None) -> list[int]:
    """The codes of the problems. A refusal must have an empty account."""
    reply = console.ask(CreateAccount(account=account or form()), CreateAccountReply)
    assert all(problem.description for problem in reply.problems)
    assert (reply.account == UbiAccount()) == bool(reply.problems)
    return [problem.code for problem in reply.problems]


def sign_in(console: Console, login: str, password: str = PASSWORD) -> bool:
    request = LinkAccount(login=wire(login), password=wire(password))
    if isinstance(console.envelope(request), ReplyEnvelope):
        return True
    assert console.refusal(request) == NOT_FOUND
    return False


def refused_once(console: Console) -> None:
    request = LinkAccount(login="testplayer1", password="invented2")
    assert console.refusal(request) == NOT_FOUND


def account_of(console: Console) -> GetAccountReply:
    return console.ask(GetAccount(), GetAccountReply)


def account_id(console: Console) -> str:
    pid = console.principal
    return f"{pid:08x}-0000-4000-8000-{pid:012x}"


def fail_links(lobby: Lobby) -> None:
    lobby.database._connection.execute(
        "CREATE TRIGGER no_links BEFORE INSERT ON account_links"
        " BEGIN SELECT RAISE(ABORT, 'disk I/O error'); END"
    )


# GetAccount


def test_a_player_without_an_account_is_told_so(lobby: Lobby) -> None:
    nobody = UbiAccount(account_id="00010000-0000-4000-8000-000000010000")
    assert account_of(lobby.host) == GetAccountReply(account=nobody, exists=False)


def test_without_the_sign_in_screen_everybody_has_an_account(lobby: Lobby) -> None:
    serve(lobby, screen=False)
    made_up = UbiAccount(account_id=account_id(lobby.host), username="testplayer1")
    assert account_of(lobby.host) == GetAccountReply(account=made_up, exists=True)
    assert create(lobby.host, form("testplayer4")) == []
    assert account_of(lobby.host).account.username == "testplayer4"


def test_if_the_database_fails_everybody_has_an_account(
    lobby: Lobby, caplog: pytest.LogCaptureFixture
) -> None:
    lobby.database.close()
    made_up = UbiAccount(account_id=account_id(lobby.host), username="testplayer1")
    assert account_of(lobby.host) == GetAccountReply(account=made_up, exists=True)
    [failed] = caught(caplog, "server.storage_failed")
    assert failed.fields["call"] == "GetAccount"


def test_who_is_no_player_has_no_account_and_can_make_none(lobby: Lobby) -> None:
    create(lobby.guest)
    for principal, name in (0, ""), (105, "Tracking"):
        lobby.host.principal = lobby.host.caller.principal = principal
        lobby.host.caller.name = name
        nobody = UbiAccount(account_id=account_id(lobby.host))
        assert account_of(lobby.host) == GetAccountReply(account=nobody, exists=False)
        assert create(lobby.host, form("testplayer4", "player4@example.com")) == [1]
        assert not sign_in(lobby.host, "testplayer1")
    assert len(lobby.database.accounts.all()) == 1


# CreateAccount


def test_get_account_right_after_registering_says_it_exists(lobby: Lobby) -> None:
    sent = UbiAccount(
        username=" testplayer1 ",
        email="player1@example.com ",
        password=PASSWORD,
        date_of_birth=BORN,
        country_code="us ",
        preferred_language=" en",
        opt_in=True,
    )
    reply = lobby.host.ask(CreateAccount(account=sent), CreateAccountReply)
    account = UbiAccount(
        account_id=account_id(lobby.host),
        username="testplayer1",
        status=UbiAccountStatus(basic_status=2),
        email=EMAIL,
        date_of_birth=BORN,
        country_code="us",
        preferred_language="en",
        opt_in=True,
    )
    assert reply == CreateAccountReply(account=account, problems=[])
    assert account_of(lobby.host) == GetAccountReply(account=account, exists=True)
    [stored] = lobby.database.accounts.all()
    assert (stored.avatar, stored.gender) == ("9", "M")


@pytest.mark.parametrize("packed", [0, 1, 0xFFFF_FFFF_FFFF_FFFF])
def test_a_birth_date_that_is_none_becomes_1_january_1980(lobby: Lobby, packed: int) -> None:
    sent = form()
    sent.date_of_birth = Moment(packed)
    assert create(lobby.host, sent) == []
    born = account_of(lobby.host).account.date_of_birth.to_datetime()
    assert (born.year, born.month, born.day) == (1980, 1, 1)


@pytest.mark.parametrize(
    ("account", "codes"),
    [
        (form(username="abc"), []),
        (form(username="a" * 15), []),
        (form(username="ab"), [0]),
        (form(username=" ab "), [0]),
        (form(username="a" * 16), [0]),
        (form(username="éé"), []),  # four bytes
        (form(username="é" * 8), [0]),  # sixteen
        (form(email="a@bc."), []),
        (form(email="a@b."), [3]),
        (form(email="@abc.de"), [3]),
        (form(email="abcdefg.de"), [3]),
        (form(email="ab.c@de"), [3]),
        (form(email="abcd.e@fg"), [3]),
        (form(email="abcdef@gh"), [3]),
        (form(username="testplayer1\u200b"), [0]),
        (form(username="testplayer1\0x"), [0]),
        (form(username="\0\0\0"), [0]),
        (form(username="test\nplayer"), [0]),
        (form(username="test player"), []),
        (form(email="player1\u200b@example.com"), [3]),
        (form(email="player1@example.com\0"), [3]),
        (form(username="a@bc.de"), [0]),
        (form(username="a\uff20bc.de"), [0]),  # the wide one is compared as the usual one
        (form(password=""), [2]),
        (form(password="invented"), [2]),
        (form(password="12345678"), [2]),
        (form(password="invented\u0661"), [2]),  # a digit, but not one of the form
        (form(password=" 1"), []),
        (form(password="invented-sécret1"), []),  # sixteen characters
        (form(password="invented-secret12"), [2]),
        (form(email="a" * 243 + "@example.com"), [3]),
        (form(password="my-TestPlayer1-w"), [7]),
        (form(username="Élodie", password="1e\u0301LODIE"), [7]),
        (form(username="ab", email="a", password="ab"), [0, 3, 2, 7]),
    ],
)
def test_the_rules_of_the_form(lobby: Lobby, account: UbiAccount, codes: list[int]) -> None:
    assert create(lobby.host, account) == codes
    assert len(lobby.database.accounts.all()) == (0 if codes else 1)


@pytest.mark.parametrize("name", ["country_code", "preferred_language"])
@pytest.mark.parametrize("text", ["u\0s", "us\u200b"])
def test_a_country_or_language_that_cannot_be_shown_is_not_taken(
    lobby: Lobby, name: str, text: str
) -> None:
    sent = form()
    setattr(sent, name, wire(text))
    assert create(lobby.host, sent) == [1]
    assert lobby.database.accounts.all() == []


@pytest.mark.parametrize("name", ["country_code", "preferred_language"])
def test_a_country_or_language_that_is_too_long_is_not_taken(lobby: Lobby, name: str) -> None:
    """The longest that the programs have are 2 characters and 5, as in "en-US"."""
    sent = form()
    setattr(sent, name, "a" * 17)
    assert create(lobby.host, sent) == [1]
    assert lobby.database.accounts.all() == []
    setattr(sent, name, f" {'a' * 16} ")
    assert create(lobby.host, sent) == []


def test_a_taken_name_goes_before_a_taken_email(lobby: Lobby) -> None:
    assert create(lobby.host) == []
    assert create(lobby.guest, form("TESTPLAYER1")) == [8]
    assert create(lobby.guest, form("testplayer2", "Player1@Example.com")) == [10]
    assert create(lobby.guest, form("testplayer1", password="1")) == [2]
    assert account_of(lobby.guest).exists is False


def test_the_same_person_in_another_spelling(lobby: Lobby) -> None:
    assert create(lobby.host, form("Élodie ")) == []
    assert sign_in(lobby.guest, "éLODIE")
    assert account_of(lobby.guest).account.username == wire("Élodie")
    assert create(lobby.other, form("élodie", "player3@example.com")) == [8]


def test_a_character_that_ends_like_a_space_is_kept(lobby: Lobby) -> None:
    """The last byte of "à" is a space in Latin-1."""
    assert create(lobby.host, form("testà")) == []
    assert account_of(lobby.host).account.username == wire("testà")
    assert sign_in(lobby.guest, "testà")


def test_a_failure_halfway_leaves_no_account(
    lobby: Lobby, caplog: pytest.LogCaptureFixture
) -> None:
    fail_links(lobby)
    assert create(lobby.host) == [1]
    assert lobby.database.accounts.all() == []
    name = lobby.host.ask(ValidateUsername(username="testplayer1"), ValidateUsernameReply)
    assert name.problems == []
    assert len(caught(caplog, "server.storage_failed")) == 1
    assert not caught(caplog, "account.created")
    lobby.database._connection.execute("DROP TRIGGER no_links")
    assert create(lobby.host) == []


# LinkAccount


def test_signing_in(lobby: Lobby) -> None:
    create(lobby.host)
    request = LinkAccount(login=" PLAYER1@example.com ", password=PASSWORD)
    assert lobby.guest.ask(request, LinkAccountReply).encode() == b""
    assert account_of(lobby.guest).exists is True


def test_a_second_console_links_to_the_same_account(lobby: Lobby) -> None:
    create(lobby.host)
    assert sign_in(lobby.guest, "testplayer1")
    host, guest = account_of(lobby.host), account_of(lobby.guest)
    assert guest.account.account_id == account_id(lobby.guest) != host.account.account_id
    guest.account.account_id = host.account.account_id
    assert host == guest


@pytest.mark.parametrize(
    ("login", "password"),
    [
        ("testplayer1", "invented2"),
        ("testplayer1", PASSWORD + " "),
        ("testplayer1", ""),
        ("testplayer3", PASSWORD),
        ("", ""),
    ],
)
def test_a_refused_sign_in(lobby: Lobby, login: str, password: str) -> None:
    create(lobby.host)
    assert not sign_in(lobby.guest, login, password)
    assert account_of(lobby.guest).exists is False


def test_a_locked_account_cannot_be_signed_in_to_or_taken(lobby: Lobby) -> None:
    create(lobby.host)
    lobby.database._connection.execute("UPDATE accounts SET password = NULL")
    for password in PASSWORD, "":
        assert not sign_in(lobby.guest, "testplayer1", password)
    assert create(lobby.guest) == [8]
    assert create(lobby.guest, form("testplayer2")) == [10]


def test_a_sign_in_with_a_password_that_was_just_replaced(
    lobby: Lobby, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    create(lobby.host)

    def matches(password: str, record: str) -> bool:
        lobby.database._connection.execute("UPDATE accounts SET password = 'another'")
        return True

    monkeypatch.setattr("acb.services.account.password_matches", matches)
    refused_once(lobby.guest)
    assert account_of(lobby.guest).exists is False
    assert caught(caplog, "account.sign_in_refused")
    assert not caught(caplog, "account.signed_in")


def test_a_sign_in_without_the_database_is_the_usual_refusal(
    lobby: Lobby, caplog: pytest.LogCaptureFixture
) -> None:
    create(lobby.host)
    fail_links(lobby)
    request = LinkAccount(login="testplayer1", password=PASSWORD)
    assert lobby.guest.refusal(request) == NOT_FOUND
    assert len(caught(caplog, "server.storage_failed")) == 1
    assert not caught(caplog, "account.sign_in_refused")


# Too many


@pytest.fixture
def hashes(monkeypatch: pytest.MonkeyPatch) -> list[None]:
    """Gets an entry for each hash."""
    from acb.storage import passwords

    made: list[None] = []
    derive = passwords._derive

    def counted(*args: object) -> bytes:
        made.append(None)
        return derive(*args)  # type: ignore[arg-type]

    monkeypatch.setattr(passwords, "_derive", counted)
    return made


def test_after_ten_correct_sign_ins_more_are_refused_without_hashing(
    lobby: Lobby, clock: Clock, hashes: list[None], caplog: pytest.LogCaptureFixture
) -> None:
    create(lobby.host)
    right = LinkAccount(login="testplayer1", password=PASSWORD)
    for _ in range(10):
        lobby.guest.ask(right, LinkAccountReply)
    del hashes[:]
    clock.now += 59
    for _ in range(3):  # these do not count themselves
        assert lobby.guest.refusal(right) == NOT_FOUND
    assert not hashes
    assert len(caught(caplog, "account.too_many_attempts")) == 1
    clock.now += 1
    lobby.guest.ask(right, LinkAccountReply)


@pytest.mark.parametrize("locked", [False, True])
def test_an_unknown_login_is_hashed_too(lobby: Lobby, hashes: list[None], locked: bool) -> None:
    """Otherwise the time of the refusal would tell which names exist. One hash each, also for
    the first."""
    create(lobby.host)
    if locked:
        lobby.database._connection.execute("UPDATE accounts SET password = NULL")
    del hashes[:]
    for number, login in enumerate(["testplayer1" if locked else "testplayer9"] * 2, 1):
        assert lobby.guest.refusal(LinkAccount(login=login, password=PASSWORD)) == NOT_FOUND
        assert len(hashes) == number


def no_memory(*_: object, **__: object) -> bytes:
    """In the place of `hashlib.scrypt`. OpenSSL tells it like this."""
    raise ValueError("[common libcrypto routines] malloc failure")


@pytest.mark.parametrize("login", ["testplayer1", "testplayer9"])
def test_a_sign_in_without_memory_for_the_hash_is_not_told_as_a_wrong_password(
    lobby: Lobby, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, login: str
) -> None:
    create(lobby.host)
    request = LinkAccount(login=login, password=PASSWORD)
    with monkeypatch.context() as patch:
        patch.setattr(hashlib, "scrypt", no_memory)
        assert lobby.guest.refusal(request) == DENIED
    [event] = caught(caplog, "call.unhandled")
    assert PASSWORD not in event.trace
    assert caught(caplog, "account.sign_in_refused") == []
    assert account_of(lobby.guest).exists is False


def test_a_new_account_without_memory_for_its_hash_is_told_as_failed(
    lobby: Lobby, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """An error instead of a reply would stop the game."""
    monkeypatch.setattr(hashlib, "scrypt", no_memory)
    assert create(lobby.host) == [1]
    [event] = caught(caplog, "call.unhandled")
    assert PASSWORD not in event.trace
    assert account_of(lobby.host).exists is False


def test_every_call_but_the_sign_in_has_a_reply_when_its_handler_fails() -> None:
    """The game stops at an error for the others, and takes any for a refused sign-in."""
    calls = set(AccountService.if_unreadable)
    assert set(AccountService.if_handler_fails) == calls - {LinkAccount}


def test_nobody_is_signed_in_by_the_record_of_nobody(
    lobby: Lobby, monkeypatch: pytest.MonkeyPatch
) -> None:
    create(lobby.host)
    monkeypatch.setattr("acb.services.account.password_matches", lambda *_: True)
    request = LinkAccount(login="testplayer9", password=PASSWORD)
    assert lobby.guest.refusal(request) == NOT_FOUND
    assert account_of(lobby.guest).exists is False


def test_a_taken_name_or_address_costs_no_hash(lobby: Lobby, hashes: list[None]) -> None:
    create(lobby.host)
    del hashes[:]
    assert create(lobby.guest) == [8]
    assert create(lobby.guest, form("testplayer2")) == [10]
    assert hashes == []


@pytest.mark.parametrize(
    ("other", "code"),
    [(("TESTPLAYER1", "player3@example.com"), 8), (("testplayer3", EMAIL.upper()), 10)],
)
def test_what_is_taken_during_the_hash_is_told(
    lobby: Lobby, monkeypatch: pytest.MonkeyPatch, other: tuple[str, str], code: int
) -> None:
    def hashing(password: str) -> str:
        new = NewAccount(*other)
        lobby.database.accounts.create(new, lobby.other.principal, "a record")
        return "another record"

    monkeypatch.setattr("acb.services.account.hash_password", hashing)
    assert create(lobby.host) == [code]
    assert len(lobby.database.accounts.all()) == 1
    assert account_of(lobby.host).exists is False


def test_every_new_account_counts_when_its_hash_begins(
    lobby: Lobby, clock: Clock, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Or one address could have any number of hashes waiting."""
    with monkeypatch.context() as patch:
        patch.setattr(hashlib, "scrypt", no_memory)
        for _ in range(10):
            assert create(lobby.host) == [1]
    assert create(lobby.host) == [1]
    assert len(caught(caplog, "call.unhandled")) == 10
    assert len(caught(caplog, "account.too_many_attempts")) == 1
    clock.now += 60
    assert create(lobby.host) == []


def test_every_sign_in_counts_whatever_came_of_it(lobby: Lobby, clock: Clock) -> None:
    create(lobby.host)
    right = LinkAccount(login="testplayer1", password=PASSWORD)
    lobby.guest.ask(right, LinkAccountReply)
    for _ in range(6):
        refused_once(lobby.guest)
    assert lobby.guest.refusal(LinkAccount(login=NO_UTF8)) == NOT_FOUND
    fail_links(lobby)
    for _ in range(2):
        assert lobby.guest.refusal(right) == NOT_FOUND
    lobby.database._connection.execute("DROP TRIGGER no_links")
    assert lobby.guest.refusal(right) == NOT_FOUND
    clock.now += 60
    lobby.guest.ask(right, LinkAccountReply)


def test_after_ten_failed_sign_ins_more_are_refused_without_hashing(
    lobby: Lobby, clock: Clock, hashes: list[None], caplog: pytest.LogCaptureFixture
) -> None:
    create(lobby.host)
    right = LinkAccount(login="testplayer1", password=PASSWORD)
    guest = lobby.guest
    for _ in range(8):
        refused_once(guest)
    guest.ask(right, LinkAccountReply)  # counts as well, and does not reset the count
    clock.now += 59
    refused_once(guest)
    # The same address with another port, as after a new connection.
    guest.caller.address = (guest.caller.address[0], 4000)
    del hashes[:]
    for _ in range(3):
        assert guest.refusal(right) == NOT_FOUND
    assert not hashes
    lobby.other.ask(right, LinkAccountReply)  # another address
    [event] = caught(caplog, "account.too_many_attempts")
    assert dict(event.fields) == {"call": "LinkAccount", "count": 10}
    assert event.who == guest.caller.who
    assert len(caught(caplog, "account.sign_in_refused")) == 9
    clock.now += 1  # nine of the ten are a minute old
    guest.ask(right, LinkAccountReply)


def test_after_ten_new_accounts_more_are_refused_without_hashing(
    lobby: Lobby, clock: Clock, hashes: list[None], caplog: pytest.LogCaptureFixture
) -> None:
    def numbered(number: int) -> UbiAccount:
        return form(f"testname{number}", f"player{number}@example.com")

    for number in range(10):
        if number:
            assert create(lobby.host, numbered(0)) == [8]  # makes none, so does not count
        assert create(lobby.host, numbered(number)) == []
    assert len(hashes) == 10
    assert create(lobby.host, numbered(10)) == [1]
    assert create(lobby.host, numbered(10)) == [1]
    assert len(hashes) == 10
    [event] = caught(caplog, "account.too_many_attempts")
    assert event.fields["call"] == "CreateAccount"
    assert create(lobby.guest, numbered(10)) == []
    # It is a limit of its own.
    lobby.host.ask(LinkAccount(login="testname1", password=PASSWORD), LinkAccountReply)
    clock.now += 60
    assert create(lobby.host, numbered(11)) == []


def test_the_counter_forgets_an_address_after_a_minute(lobby: Lobby) -> None:
    clock = Clock()
    service = account_service(lobby, clock=clock)
    counter = service._sign_ins
    for number in range(100):
        counter.add(f"192.0.2.{number}")
        clock.now += 1
    assert len(counter._recent) <= 60
    clock.now += 60
    assert not counter.too_many("192.0.2.1")
    assert not counter._recent


def test_the_counter_forgets_without_another_attempt(lobby: Lobby) -> None:
    clock = Clock()
    service = account_service(lobby, clock=clock)
    service._sign_ins.add("192.0.2.1")
    service._creations.add("192.0.2.1")
    clock.now += 59
    service.tick(0.0)
    assert (len(service._sign_ins._recent), len(service._creations._recent)) == (1, 1)
    clock.now += 1
    service.tick(0.0)
    assert (len(service._sign_ins._recent), len(service._creations._recent)) == (0, 0)


def test_a_flood_of_addresses_makes_the_counter_forget_the_oldest(lobby: Lobby) -> None:
    counter = account_service(lobby, clock=Clock())._sign_ins
    for address in ["192.0.2.1"] * 10 + ["192.0.2.2"] * 10:
        counter.add(address)
    for number in range(9_999):
        counter.add(f"invented {number}")
    assert len(counter._recent) == 10_000
    assert not counter.too_many("192.0.2.1")
    assert counter.too_many("192.0.2.2")


# The checks of the form


def test_what_is_taken_is_told_before_the_account_is_made(lobby: Lobby) -> None:
    create(lobby.host, form("Élodie"))

    def name(text: str) -> ValidateUsernameReply:
        return lobby.guest.ask(ValidateUsername(username=wire(text)), ValidateUsernameReply)

    def email(text: str) -> list[int]:
        reply = lobby.guest.ask(ValidateEmail(email=wire(text)), ValidateEmailReply)
        return [problem.code for problem in reply.problems]

    taken = name(" éLODIE")
    assert [problem.code for problem in taken.problems] == [8]
    assert taken.suggestions == []
    assert name("testplayer1") == ValidateUsernameReply()
    assert email("PLAYER1@example.com ") == [10]
    assert email("player2@example.com") == []


def test_names_and_addresses_are_free_if_the_database_fails(lobby: Lobby) -> None:
    create(lobby.host)
    lobby.database.close()
    name = ValidateUsername(username="testplayer1")
    assert lobby.host.ask(name, ValidateUsernameReply) == ValidateUsernameReply()
    assert lobby.host.ask(ValidateEmail(email=EMAIL), ValidateEmailReply) == ValidateEmailReply()


@pytest.mark.parametrize(
    ("password", "username", "codes"),
    [
        ("my-TestPlayer1-word", "testplayer1", [7]),
        ("my-ÉLODIE-1", " élodie", [7]),
        ("invented1", "testplayer1", []),
        ("invented1", "", []),
    ],
)
def test_a_password_must_not_hold_the_name(
    lobby: Lobby, password: str, username: str, codes: list[int]
) -> None:
    request = ValidatePassword(password=wire(password), username=wire(username))
    problems = lobby.host.ask(request, ValidatePasswordReply).problems
    assert [problem.code for problem in problems] == codes
    assert all(problem.description for problem in problems)


def test_there_is_no_list_of_countries(lobby: Lobby) -> None:
    assert lobby.host.ask(GetCountryList(unknown_text="en"), GetCountryListReply).countries == []


def test_a_new_password_works_at_the_next_sign_in(lobby: Lobby) -> None:
    """One that the player set in the overlay, whose text comes as UTF-8 in both cases."""

    class Here(OnLoop):
        def __init__(self) -> None:
            pass

        def call[T](self, work: Callable[[], T]) -> T:
            return work()

    create(lobby.host)
    token = lobby.host.ask(GetUserToken(), GetUserTokenReply).token
    api = OverlayApi(
        lobby.database, Catalog(), lobby.tokens, Here(), OverlayEvents(), credential_edits=True
    )
    path = "/UplayServices/UplayFacade/ProfileServicesFacadeRESTXML.svc/REST/XML/UplayUserId/"
    body = (
        "<ArrayOfKeyValuePair><KeyValuePair><Key>Password</Key><Value> été%201 </Value>"
        "</KeyValuePair></ArrayOfKeyValuePair>"
    )
    request = WebRequest("POST", path + "UserInfos", {}, body.encode(), token)
    assert api.answer(request).status == 200
    assert not sign_in(lobby.guest, "testplayer1")
    assert not sign_in(lobby.guest, "testplayer1", "été%201")
    assert sign_in(lobby.guest, "testplayer1", " été%201 ")
    assert account_of(lobby.guest).exists


def test_the_sign_up_form_answers_as_before(lobby: Lobby) -> None:
    """The codes of the game's messages, in their order."""
    assert create(lobby.host, form("a@", "x", "a@")) == [0, 3, 2, 7]
    password = ValidatePassword(password="testplayer1", username="testplayer1")
    assert [each.code for each in lobby.host.ask(password, ValidatePasswordReply).problems] == [7]
    # Only the form as a whole is told about the digits.
    password = ValidatePassword(password="invented", username="testplayer1")
    assert lobby.host.ask(password, ValidatePasswordReply).problems == []
    assert create(lobby.host) == []


# The privacy statement


@pytest.mark.parametrize("privacy", ["", " \r\n", "\0", "\0 "])
def test_the_privacy_statement_is_never_empty(lobby: Lobby, privacy: str) -> None:
    serve(lobby, privacy=privacy)
    text = "This server publishes no privacy statement."
    reply = lobby.host.ask(GetTOS(country_code="US", language="en"), GetTOSReply)
    assert reply == GetTOSReply(locale_code=text, content=text, storing_info_question=text)


def test_the_privacy_statement_is_sent_three_times(lobby: Lobby) -> None:
    serve(lobby, privacy="\nWe keep “nothing”.\n")
    # The bytes of UTF-8, as the Go server sends them; a `String` reads them as Latin-1.
    text = wire("We keep “nothing”.")
    reply = lobby.host.ask(GetTOS(), GetTOSReply)
    assert reply == GetTOSReply(locale_code=text, content=text, storing_info_question=text)


def test_a_privacy_statement_that_does_not_fit_is_found_at_the_start() -> None:
    assert len(privacy_statement("a" * 65534)) == 65534
    with pytest.raises(ValueError, match="65535"):
        privacy_statement("a" * 65535)


# What cannot be read


CALLS: list[tuple[type[Request], type[Reply], list[int] | None]] = [
    (CreateAccount, CreateAccountReply, [1]),
    (ValidateUsername, ValidateUsernameReply, [1]),
    (ValidatePassword, ValidatePasswordReply, [1]),
    (ValidateEmail, ValidateEmailReply, [1]),
    (GetTOS, GetTOSReply, None),
    (GetCountryList, GetCountryListReply, None),
]


@pytest.mark.parametrize(("call", "reply", "codes"), CALLS, ids=lambda value: str(value)[-30:])
def test_a_call_that_is_cut_off_gets_a_reply(
    lobby: Lobby, call: type[Request], reply: type[Reply], codes: list[int] | None
) -> None:
    message = RequestEnvelope(call.protocol, 3, call.method, call().encode()[:-1]).encode()
    answer = lobby.dispatcher.answer(message, lobby.host.caller)
    assert answer is not None
    envelope = decode_envelope(answer)
    assert isinstance(envelope, ReplyEnvelope)
    decoded = reply.decode(envelope.body)
    if codes is not None:
        assert [problem.code for problem in decoded.problems] == codes  # type: ignore[attr-defined]
    if isinstance(decoded, GetTOSReply):
        assert decoded.content and decoded.locale_code and decoded.storing_info_question


@pytest.mark.parametrize("cut", [1, 5, 1000])
def test_a_sign_in_that_is_cut_off_is_refused_as_any_other(
    lobby: Lobby, caplog: pytest.LogCaptureFixture, cut: int
) -> None:
    request = LinkAccount(login="testplayer1", password=PASSWORD)
    body = request.encode()[:-cut]
    message = RequestEnvelope(request.protocol, 3, request.method, body).encode()
    answer = lobby.dispatcher.answer(message, lobby.host.caller)
    assert answer is not None
    assert decode_envelope(answer) == ErrorEnvelope(request.protocol, 3, NOT_FOUND)
    assert [event.name for event in caught(caplog)] == ["call.unreadable"]


def test_every_call_has_an_answer_if_it_cannot_be_read() -> None:
    handled = set(AccountService._handlers)
    assert {call.protocol for call in handled} == {Protocol.UBI_ACCOUNT_MANAGEMENT}
    assert handled == set(AccountService.if_unreadable)


@pytest.mark.parametrize("name", ["username", "email", "password", "country_code"])
def test_an_account_with_text_that_is_no_utf8_is_not_made(
    lobby: Lobby, caplog: pytest.LogCaptureFixture, name: str
) -> None:
    sent = form()
    setattr(sent, name, NO_UTF8)
    assert create(lobby.host, sent) == [1]
    assert lobby.database.accounts.all() == []
    [event] = caught(caplog)
    assert event.name == "call.unreadable"
    assert "reason" not in event.fields


@pytest.mark.parametrize(
    ("request_", "reply"),
    [
        (ValidateUsername(username=NO_UTF8), ValidateUsernameReply),
        (ValidateEmail(email=NO_UTF8), ValidateEmailReply),
        (ValidatePassword(password=NO_UTF8), ValidatePasswordReply),
        (ValidatePassword(username=NO_UTF8), ValidatePasswordReply),
    ],
)
def test_other_text_that_is_no_utf8(
    lobby: Lobby, caplog: pytest.LogCaptureFixture, request_: Request, reply: type[Reply]
) -> None:
    problems = lobby.host.ask(request_, reply).problems  # type: ignore[attr-defined]
    assert [problem.code for problem in problems] == [1]
    assert [event.name for event in caught(caplog)] == ["call.unreadable"]


def test_a_login_that_is_no_utf8_is_refused_as_any_other(lobby: Lobby) -> None:
    for request in LinkAccount(login=NO_UTF8, password="a"), LinkAccount(password=NO_UTF8):
        assert lobby.host.refusal(request) == NOT_FOUND


# The log


def test_the_events(lobby: Lobby, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, "acb")
    caplog.clear()
    create(lobby.host)
    assert sign_in(lobby.guest, "testplayer1")
    refused_once(lobby.other)
    found = [each for each in caplog.records if each.name == "acb.account"]
    events = [event for event in caught(caplog) if event.name.startswith("account.")]
    assert [(e.name, r.levelname, dict(e.fields)) for e, r in zip(events, found, strict=True)] == [
        ("account.created", "INFO", {"account": 1, "units": 10, "privileges": ()}),
        ("account.signed_in", "INFO", {"account": 1}),
        ("account.sign_in_refused", "WARNING", {}),
    ]
    who = [each.caller.who for each in (lobby.host, lobby.guest, lobby.other)]
    assert [event.who for event in events] == who


@pytest.fixture
def everything(caplog: pytest.LogCaptureFixture) -> Iterator[pytest.LogCaptureFixture]:
    caplog.set_level(logging.DEBUG, "acb")
    caplog.clear()
    yield caplog


def test_no_event_shows_a_password_an_email_or_a_login(
    lobby: Lobby,
    clock: Clock,
    everything: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    name, email, password = "secretname", "secretmail@example.com", "secretword1"
    host = lobby.host
    create(host, form(name, email, password))
    create(host, form(name, email, password))
    create(host, form("othername", email, password))
    create(host, form(name, "secretmail", "secretword"))
    records = [
        row[0]
        for row in lobby.database._connection.execute("SELECT password FROM accounts").fetchall()
    ]
    host.ask(GetAccount(), GetAccountReply)
    host.ask(ValidateUsername(username=name), ValidateUsernameReply)
    host.ask(ValidateEmail(email=email), ValidateEmailReply)
    host.ask(ValidatePassword(password=password, username=name), ValidatePasswordReply)
    host.ask(LinkAccount(login=name, password=password), LinkAccountReply)

    def fails(*_: object) -> None:
        raise RuntimeError(f"cannot use {name} {email} {password}")

    def no_database(*_: object) -> None:
        raise StorageError("disk I/O error")

    before = "record_for", "username_taken", "email_taken", "of_player"
    after = "link", "create"
    for broken, methods in (
        (fails, before),
        (fails, after),
        (no_database, before),
        (no_database, after),
    ):
        with monkeypatch.context() as patch:
            for method in methods:
                patch.setattr(lobby.database.accounts, method, broken)
            clock.now += 60
            for request in (
                LinkAccount(login=email, password=password),
                CreateAccount(account=form("secretname2", f"2{email}", password)),
                ValidateUsername(username=name),
                ValidateEmail(email=email),
                GetAccount(),
            ):
                host.envelope(request)
    for _ in range(12):
        host.refusal(LinkAccount(login=email, password="secretword2"))
    names = {event.name for event in caught(everything)}
    assert names >= {
        "account.created",
        "account.signed_in",
        "account.sign_in_refused",
        "account.too_many_attempts",
        "call.unhandled",
        "server.storage_failed",
    }
    shown = "".join(
        as_json(record) + repr(record.msg) + record.getMessage() for record in everything.records
    )
    hidden = (name, "secretmail", "secretword", *records)
    assert not any(each in shown or each.encode().hex() in shown for each in hidden)


def test_the_address_of_a_caller_without_a_player(lobby: Lobby, clock: Clock) -> None:
    """Such callers count by address too."""
    message = LinkAccount(login="testplayer1", password=PASSWORD)
    call = RequestEnvelope(message.protocol, 1, message.method, message.encode()).encode()
    for port in range(11):
        lobby.dispatcher.answer(call, Caller(("192.0.2.77", port), Session()))
    create(lobby.host)
    lobby.guest.caller.address = ("192.0.2.77", 3074)
    assert lobby.guest.refusal(message) == NOT_FOUND
    clock.now += 60
    lobby.guest.ask(message, LinkAccountReply)
