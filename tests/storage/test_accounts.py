"""The Ubisoft accounts and who is signed in to them."""

import time
from collections.abc import Iterator
from dataclasses import replace

import pytest
from ubi_accounts import make_account, sign_in

from acb.storage import (
    Account,
    Database,
    EmailTaken,
    NameTaken,
    NewAccount,
    StorageError,
    hash_password,
    password_problems,
    spelling_key,
)

PASSWORD = "invented1"
NEW = NewAccount(
    username="testplayer1",
    email="player1@example.com",
    date_of_birth=2001 << 26 | 9 << 22 | 27 << 17,
    country_code="us",
    language="en",
    opt_in=True,
)
OTHER = NewAccount(username="testplayer2", email="player2@example.com")
OTHER_PASSWORD = "invented2"


@pytest.fixture(autouse=True)
def _cheap_passwords(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("acb.storage.passwords._LOG_N", 4)


@pytest.fixture
def database() -> Iterator[Database]:
    database = Database(None)
    yield database
    database.close()


@pytest.fixture
def player(database: Database) -> int:
    return database.players.principal_for("testplayer1")


@pytest.fixture
def second(database: Database) -> int:
    return database.players.principal_for("testplayer2")


def lock(database: Database, account: Account) -> None:
    database._connection.execute(
        "UPDATE accounts SET password = NULL WHERE account = ?", (account.account,)
    )


def test_a_new_account(
    database: Database, player: int, second: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(time, "time", lambda: 1000.5)
    made = make_account(database.accounts, NEW, player, PASSWORD)
    expected = Account(
        account=1,
        username="testplayer1",
        email="player1@example.com",
        status=2,
        date_of_birth=NEW.date_of_birth,
        country_code="us",
        language="en",
        opt_in=True,
        third_party_opt_in=False,
        first_name="",
        last_name="",
        gender="M",
        timezone="",
        avatar="9",
        quote="",
        created=1000,
        updated=1000,
        locked=False,
    )
    assert made == expected
    assert database.accounts.of_player(player) == expected
    assert database.accounts.of_player(second) is None
    assert database.accounts.all() == [expected]
    assert made.opt_in is True


def test_without_a_birth_date_it_is_1_january_1980(database: Database, player: int) -> None:
    made = make_account(database.accounts, OTHER, player, OTHER_PASSWORD)
    assert made.date_of_birth == 1980 << 26 | 1 << 22 | 1 << 17


def test_the_password_is_stored_as_a_hash_only(database: Database, player: int) -> None:
    make_account(database.accounts, NEW, player, PASSWORD)
    [row] = database._connection.execute("SELECT * FROM accounts").fetchall()
    assert not any(PASSWORD in str(value) for value in row)


def test_what_is_taken_is_told(database: Database, player: int, second: int) -> None:
    accounts = database.accounts
    first = make_account(accounts, NEW, player, PASSWORD)
    with pytest.raises(NameTaken):
        make_account(accounts, NEW, second, PASSWORD)
    with pytest.raises(NameTaken):
        make_account(accounts, replace(OTHER, username=" TESTPLAYER1"), second, OTHER_PASSWORD)
    with pytest.raises(EmailTaken):
        make_account(accounts, replace(OTHER, email="Player1@Example.COM "), second, OTHER_PASSWORD)
    assert accounts.all() == [first]
    assert accounts.of_player(second) is None
    assert accounts.username_taken("TestPlayer1 ")
    assert accounts.email_taken(" PLAYER1@example.com")
    assert not accounts.username_taken("player1@example.com")
    assert not accounts.email_taken("testplayer1")


@pytest.mark.parametrize(
    "spelling",
    ["Élodie", "éLODIE", "E\u0301lodie", " élodie\t", "\uff25\u0301lodie"],
    ids=["same", "capitals", "two characters", "spaces", "wide"],
)
def test_another_spelling_is_the_same_name(
    database: Database, player: int, second: int, spelling: str
) -> None:
    accounts = database.accounts
    made = make_account(accounts, replace(NEW, username="Élodie "), player, PASSWORD)
    assert accounts.by_username(spelling) == made
    assert sign_in(accounts, spelling, PASSWORD, second) == made
    with pytest.raises(NameTaken):
        make_account(accounts, replace(OTHER, username=spelling), second, OTHER_PASSWORD)


def test_the_key_of_a_key_is_the_key() -> None:
    characters = (chr(n) for n in range(0x110000) if not 0xD800 <= n < 0xE000)
    unstable = [hex(ord(c)) for c in characters if spelling_key(spelling_key(c)) != spelling_key(c)]
    assert unstable == []


@pytest.mark.parametrize("letter", "ΐΰᾶῆῖῒῦῶ")
def test_a_greek_letter_and_its_capital_form_are_the_same(letter: str) -> None:
    capital = letter.upper()
    assert capital != letter
    assert spelling_key(capital) == spelling_key(letter) == spelling_key(letter.casefold())


def test_signing_in_by_email_or_name(database: Database, player: int, second: int) -> None:
    accounts = database.accounts
    made = make_account(accounts, NEW, player, PASSWORD)
    for login in "PLAYER1@example.com ", " TestPlayer1":
        assert sign_in(accounts, login, PASSWORD, second) == made
        assert accounts.of_player(second) == accounts.of_player(player) == made
        database._connection.execute("DELETE FROM account_links WHERE principal = ?", (second,))


def test_a_password_from_before_the_limit_still_signs_in(database: Database, player: int) -> None:
    """New ones have at most 16 characters."""
    long = "invented-secret-of-old-1"
    assert password_problems(long, NEW.username)
    made = make_account(database.accounts, NEW, player, long)
    assert sign_in(database.accounts, NEW.username, long, player) == made
    assert sign_in(database.accounts, NEW.username, long[:16], player) is None


@pytest.mark.parametrize(
    ("login", "password"),
    [
        ("testplayer1", "invented2"),
        ("testplayer1", "invented1 "),
        ("testplayer1", ""),
        ("testplayer3", PASSWORD),
        ("", PASSWORD),
    ],
)
def test_a_failed_sign_in_links_nobody(
    database: Database, player: int, second: int, login: str, password: str
) -> None:
    make_account(database.accounts, NEW, player, PASSWORD)
    assert sign_in(database.accounts, login, password, second) is None
    assert database.accounts.of_player(second) is None


def test_an_email_goes_before_an_equal_name(database: Database, player: int, second: int) -> None:
    """The form lets no `@` into a new name, but an older account may have one."""
    accounts = database.accounts
    by_name = make_account(accounts, replace(NEW, username="a@example.com"), player, PASSWORD)
    by_email = make_account(accounts, replace(OTHER, email="a@example.com"), second, OTHER_PASSWORD)
    assert sign_in(accounts, "a@example.com", OTHER_PASSWORD, second) == by_email
    assert sign_in(accounts, "a@example.com", PASSWORD, second) is None
    assert sign_in(accounts, "player1@example.com", PASSWORD, second) == by_name


def test_a_player_is_signed_in_to_one_account(
    database: Database, player: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    accounts = database.accounts

    def link() -> list[tuple[int, ...]]:
        return database._connection.execute("SELECT * FROM account_links").fetchall()

    now = 1000
    monkeypatch.setattr(time, "time", lambda: now)
    make_account(accounts, NEW, player, PASSWORD)
    now = 2000
    second = make_account(accounts, OTHER, player, OTHER_PASSWORD)
    assert accounts.of_player(player) == second
    assert link() == [(player, 2, 2000, 2000)]
    now = 3000
    sign_in(accounts, "testplayer2", OTHER_PASSWORD, player)
    assert link() == [(player, 2, 2000, 3000)]
    now = 4000
    sign_in(accounts, "testplayer1", PASSWORD, player)
    assert link() == [(player, 1, 4000, 4000)]


def test_a_locked_account(database: Database, player: int, second: int) -> None:
    accounts = database.accounts
    made = make_account(accounts, NEW, player, PASSWORD)
    lock(database, made)
    assert accounts.of_player(player) == replace(made, locked=True)
    for password in PASSWORD, "":
        assert sign_in(accounts, "testplayer1", password, second) is None
    with pytest.raises(NameTaken):
        make_account(accounts, replace(OTHER, username="testplayer1"), second, OTHER_PASSWORD)
    with pytest.raises(EmailTaken):
        make_account(accounts, replace(OTHER, email=NEW.email), second, OTHER_PASSWORD)
    accounts.set_password(made.account, "invented3")
    assert sign_in(accounts, "testplayer1", "invented3", second) is not None


@pytest.mark.parametrize("record", ["scrypt$another", None], ids=["changed", "locked"])
def test_a_password_that_was_replaced_while_it_was_checked(
    database: Database, player: int, second: int, record: str | None
) -> None:
    """The check takes most of a second, and the owner may set another meanwhile."""
    accounts = database.accounts
    made = make_account(accounts, NEW, player, PASSWORD)
    other = make_account(accounts, OTHER, second, OTHER_PASSWORD)
    found = accounts.record_for("testplayer1")
    assert found is not None
    database._connection.execute("UPDATE accounts SET password = ? WHERE account = 1", (record,))
    assert accounts.link(*found, second) is None
    assert accounts.of_player(second) == other
    database._connection.execute("UPDATE accounts SET password = ? WHERE account = 1", found[1:])
    assert accounts.link(*found, second) == made


def test_the_record_of_a_login(database: Database, player: int) -> None:
    accounts = database.accounts
    made = accounts.create(NEW, player, "a record")
    for login in "TestPlayer1 ", " PLAYER1@example.com":
        assert accounts.record_for(login) == (made.account, "a record")
    assert accounts.record_for("testplayer2") is None
    lock(database, made)
    assert accounts.record_for("testplayer1") is None


def test_a_new_password_can_sign_everybody_out(
    database: Database, player: int, second: int
) -> None:
    accounts = database.accounts
    made = make_account(accounts, NEW, second, PASSWORD)
    sign_in(accounts, "testplayer1", PASSWORD, player)
    both = [(player, "testplayer1"), (second, "testplayer2")]
    assert accounts.signed_in(made.account) == both
    assert accounts.set_password(made.account, "invented3") == both
    assert accounts.of_player(player) is not None
    assert accounts.set_password(made.account, "invented4", sign_out=True) == both
    assert accounts.signed_in(made.account) == []
    assert accounts.set_password(made.account, "invented5", sign_out=True) == []


def test_a_new_password_takes_the_place_of_the_old(database: Database, player: int) -> None:
    accounts = database.accounts
    first, second = (
        make_account(accounts, NEW, player, PASSWORD),
        make_account(accounts, OTHER, player, OTHER_PASSWORD),
    )
    accounts.set_password(first.account, "invented3")
    assert sign_in(accounts, "testplayer1", PASSWORD, player) is None
    assert sign_in(accounts, "testplayer1", "invented3", player) is not None
    assert sign_in(accounts, "testplayer2", OTHER_PASSWORD, player) == second
    with pytest.raises(ValueError, match="must not be empty"):
        accounts.set_password(first.account, "")


def test_an_account_for_nobody_is_not_made(database: Database) -> None:
    """The link refers to a player, so the account goes with it."""
    with pytest.raises(StorageError):
        make_account(database.accounts, NEW, 65536, PASSWORD)
    assert database.accounts.all() == []


def test_the_reprs_hold_nothing_personal(database: Database, player: int) -> None:
    shown = repr(NEW) + repr(make_account(database.accounts, NEW, player, PASSWORD))
    hidden = (PASSWORD, "testplayer1", "player1", "us", str(NEW.date_of_birth))
    assert not any(f"'{each}" in shown or f"={each}" in shown for each in hidden)


def test_an_account_by_number_and_by_email(database: Database, player: int) -> None:
    made = make_account(database.accounts, OTHER, player, OTHER_PASSWORD)
    assert database.accounts.by_number(made.account) == made
    assert database.accounts.by_number(made.account + 1) is None
    assert database.accounts.by_email(f" {made.email.upper()}") == made
    assert database.accounts.by_email(made.username) is None


def test_an_edit_changes_what_it_names(
    database: Database, player: int, second: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    accounts = database.accounts
    monkeypatch.setattr(time, "time", lambda: 1000.5)
    made, other = (
        make_account(accounts, NEW, player, PASSWORD),
        make_account(accounts, OTHER, second, OTHER_PASSWORD),
    )
    monkeypatch.setattr(time, "time", lambda: 2000.5)
    changes: dict[str, str | int | bool] = {
        "email": "Player3@Example.com",
        "first_name": "Zoé",
        "last_name": "O'Test",
        "gender": "F",
        "date_of_birth": 1990 << 26 | 2 << 22 | 3 << 17,
        "avatar": "12",
        "quote": "Nothing",
        "opt_in": False,
        "third_party_opt_in": True,
    }
    accounts.edit(made.account, changes)
    assert accounts.by_number(made.account) == replace(made, updated=2000, **changes)  # type: ignore[arg-type]
    assert accounts.by_email("player3@example.com") is not None
    assert accounts.by_email(NEW.email) is None
    assert sign_in(accounts, "testplayer1", PASSWORD, player) is not None
    assert accounts.by_number(other.account) == other


def test_an_edit_can_replace_the_password(database: Database, player: int) -> None:
    accounts = database.accounts
    made = make_account(accounts, NEW, player, PASSWORD)
    accounts.edit(made.account, {}, hash_password("invented3"))
    assert sign_in(accounts, "testplayer1", PASSWORD, player) is None
    assert sign_in(accounts, "testplayer1", "invented3", player) is not None


def test_an_edit_with_a_taken_email_changes_nothing(
    database: Database, player: int, second: int
) -> None:
    accounts = database.accounts
    made = make_account(accounts, NEW, player, PASSWORD)
    make_account(accounts, OTHER, second, OTHER_PASSWORD)
    with pytest.raises(EmailTaken):
        accounts.edit(made.account, {"quote": "x", "email": " PLAYER2@example.com"}, "record")
    assert accounts.by_number(made.account) == made
    assert sign_in(accounts, "testplayer1", PASSWORD, player) is not None
    accounts.edit(made.account, {"email": "PLAYER1@example.com"})  # its own
    assert accounts.all()[0].email == "PLAYER1@example.com"


def test_an_edit_without_changes_leaves_the_account(
    database: Database, player: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    made = make_account(database.accounts, NEW, player, PASSWORD)
    monkeypatch.setattr(time, "time", lambda: made.updated + 5.0)
    database.accounts.edit(made.account, {})
    assert database.accounts.by_number(made.account) == made


@pytest.mark.parametrize("name", ["username", "password", "status", "updated", "quote = '', x"])
def test_an_edit_of_anything_else_is_a_mistake(database: Database, player: int, name: str) -> None:
    made = make_account(database.accounts, NEW, player, PASSWORD)
    with pytest.raises(ValueError, match="cannot be edited"):
        database.accounts.edit(made.account, {name: "x"})
    assert database.accounts.by_number(made.account) == made
