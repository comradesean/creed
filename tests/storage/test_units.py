"""Uplay units, actions, rewards, and the privileges of a player."""

import time
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import pytest

from acb.storage import (
    Database,
    LedgerEntry,
    NewAccount,
    OwnedReward,
    Purchase,
    StorageError,
    Units,
)


@pytest.fixture(autouse=True)
def _cheap_passwords(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("acb.storage.passwords._LOG_N", 4)


@pytest.fixture
def database() -> Iterator[Database]:
    database = Database(None)
    yield database
    database.close()


@pytest.fixture
def units(database: Database) -> Units:
    return database.units


def new_account(database: Database, number: int) -> int:
    name = f"testplayer{number}"
    player = database.players.principal_for(name)
    new = NewAccount(username=name, email=f"player{number}@example.com", password="invented1")
    return database.accounts.create(new, player).account


@pytest.fixture
def account(database: Database) -> int:
    return new_account(database, 1)


@pytest.fixture
def second(database: Database) -> int:
    return new_account(database, 2)


def ledger(database: Database) -> list[tuple[object, ...]]:
    return database._connection.execute(
        "SELECT account, delta, kind, code, note FROM ledger ORDER BY entry"
    ).fetchall()


def fail_ledger(database: Database) -> None:
    database._connection.execute(
        "CREATE TRIGGER no_ledger BEFORE INSERT ON ledger"
        " BEGIN SELECT RAISE(ABORT, 'disk I/O error'); END"
    )


def test_the_balance_is_the_sum_of_the_ledger(
    database: Database, units: Units, account: int, second: int
) -> None:
    assert units.balance(account) == 0
    units.credit(account, 10, "registration bonus")
    units.complete(account, "1", 20)
    units.buy(account, "ACBREWARD01", "PS3", 25)
    units.credit(second, 7, "")
    assert units.balance(account) == 5
    assert units.balance(second) == 7
    assert ledger(database) == [
        (account, 10, "grant", "", "registration bonus"),
        (account, 20, "action", "1", ""),
        (account, -25, "reward", "ACBREWARD01", ""),
        (second, 7, "grant", "", ""),
    ]


def test_the_entries_are_the_newest_first(
    monkeypatch: pytest.MonkeyPatch, units: Units, account: int, second: int
) -> None:
    now = 0

    def at(seconds: int) -> None:
        nonlocal now
        now = seconds

    monkeypatch.setattr("acb.storage.units.time", SimpleNamespace(time=lambda: now))
    at(200)
    units.credit(account, 10, "a gift")
    units.complete(account, "1", 20)
    at(100)  # such as one that was imported later
    units.buy(account, "ACBREWARD01", "PS3", 25)
    units.credit(second, 7, "")
    entries = [
        LedgerEntry(2, 200, 20, "action", "1", ""),
        LedgerEntry(1, 200, 10, "grant", "", "a gift"),
        LedgerEntry(3, 100, -25, "reward", "ACBREWARD01", ""),
    ]
    assert units.entries(account) == entries
    assert units.entries(account, 1, 1) == entries[1:2]
    assert units.entries(account, 0) == units.entries(account, start=3) == []
    assert "a gift" not in repr(entries)


def test_a_balance_below_zero_is_shown_as_zero(units: Units, account: int) -> None:
    units.credit(account, -5, "taken back")
    assert units.balance(account) == 0
    units.credit(account, 6, "")
    assert units.balance(account) == 1


def test_an_action_is_paid_once(
    database: Database, units: Units, account: int, second: int
) -> None:
    assert units.complete(account, "1", 10) is True
    assert units.complete(account, "1", 10) is False
    assert units.balance(account) == 10
    assert units.completed(account) == {"1"}
    assert units.completed(second) == set()
    assert units.complete(second, "1", 10) is True
    assert len(ledger(database)) == 2


def test_an_award_of_nothing_writes_no_entry(
    database: Database, units: Units, account: int
) -> None:
    assert units.complete(account, "1", 0) is True
    assert units.complete(account, "1", 0) is False
    assert units.completed(account) == {"1"}
    assert ledger(database) == []


def test_a_reward_is_bought_once(database: Database, units: Units, account: int) -> None:
    units.credit(account, 50, "")
    assert units.buy(account, "ACBREWARD02", "PS3", 20) is Purchase.BOUGHT
    assert units.buy(account, "ACBREWARD02", "PS3", 20) is Purchase.OWNED
    assert units.balance(account) == 30
    assert units.owned(account) == [OwnedReward("ACBREWARD02", "PS3")]


def test_a_reward_is_owned_under_every_platform(
    database: Database, units: Units, account: int, second: int
) -> None:
    units.give(account, "ACBREWARD02", "PC")
    for buyer in account, second:
        units.credit(buyer, 50, "")
    assert units.buy(account, "ACBREWARD02", "PS3", 20) is Purchase.OWNED
    assert units.balance(account) == 50
    assert units.owned(account) == [OwnedReward("ACBREWARD02", "PC")]
    assert units.buy(second, "ACBREWARD02", "PS3", 20) is Purchase.BOUGHT


def test_too_few_units_buy_nothing(database: Database, units: Units, account: int) -> None:
    units.credit(account, 19, "")
    assert units.buy(account, "ACBREWARD02", "PS3", 20) is Purchase.TOO_FEW
    assert units.owned(account) == []
    assert units.balance(account) == 19
    units.credit(account, 1, "")
    assert units.buy(account, "ACBREWARD02", "PS3", 20) is Purchase.BOUGHT
    assert units.balance(account) == 0


def test_a_free_reward_needs_no_units(database: Database, units: Units, account: int) -> None:
    assert units.buy(account, "ACBREWARD07", "PS3", 0) is Purchase.BOUGHT
    assert ledger(database) == []


def test_a_reward_can_be_given(database: Database, units: Units, account: int, second: int) -> None:
    assert units.give(account, "ACBREWARD03", "PS3") is True
    assert units.give(account, "ACBREWARD03", "PS3") is False
    assert units.give(account, "ACBREWARD02", "PS3") is True
    assert units.owned(account) == [
        OwnedReward("ACBREWARD02", "PS3"),
        OwnedReward("ACBREWARD03", "PS3"),
    ]
    assert units.owned(second) == []
    assert units.buy(account, "ACBREWARD03", "PS3", 20) is Purchase.OWNED
    assert ledger(database) == []


def test_a_price_change_does_not_change_the_past(
    database: Database, units: Units, account: int
) -> None:
    units.complete(account, "1", 30)
    units.buy(account, "ACBREWARD02", "PS3", 20)
    before = ledger(database)
    assert units.complete(account, "1", 500) is False
    assert units.buy(account, "ACBREWARD02", "PS3", 1) is Purchase.OWNED
    assert ledger(database) == before
    assert units.balance(account) == 10


def test_without_its_entry_nothing_is_earned_or_bought(
    database: Database, units: Units, account: int
) -> None:
    units.credit(account, 50, "")
    fail_ledger(database)
    with pytest.raises(StorageError):
        units.complete(account, "1", 10)
    with pytest.raises(StorageError):
        units.buy(account, "ACBREWARD02", "PS3", 20)
    assert units.completed(account) == set()
    assert units.owned(account) == []


def test_an_account_that_is_not_there_gets_nothing(database: Database, units: Units) -> None:
    for write in (
        lambda: units.credit(9, 1, ""),
        lambda: units.complete(9, "1", 0),
        lambda: units.give(9, "ACBREWARD02", "PS3"),
    ):
        with pytest.raises(StorageError):
            write()
    assert ledger(database) == []


def test_the_times_are_kept(
    database: Database, units: Units, account: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(time, "time", lambda: 1000.5)
    units.complete(account, "1", 10)
    units.buy(account, "ACBREWARD01", "PS3", 10)
    for query in (
        "SELECT DISTINCT at FROM ledger",
        "SELECT completed FROM done_actions",
        "SELECT purchased FROM owned_rewards",
    ):
        assert database._connection.execute(query).fetchall() == [(1000,)]


def test_all_of_it_survives_a_restart(tmp_path: Path) -> None:
    path = tmp_path / "acb.sqlite"
    with closing(Database(path)) as database:
        account = new_account(database, 1)
        database.units.complete(account, "1", 30)
        database.units.buy(account, "ACBREWARD02", "PS3", 20)
        database.players.grant(65536, 1004)
    with closing(Database(path)) as database:
        assert database.units.balance(account) == 10
        assert database.units.completed(account) == {"1"}
        assert database.units.owned(account) == [OwnedReward("ACBREWARD02", "PS3")]
        assert database.players.privileges(65536) == [1004]


# Privileges


def test_privileges_come_by_number(database: Database) -> None:
    players = database.players
    first, second = (players.principal_for(f"testplayer{number}") for number in (1, 2))
    assert players.privileges(first) == []
    assert players.grant(first, 1004) is True
    assert players.grant(first, 1) is True
    assert players.grant(first, 1004) is False
    assert players.privileges(first) == [1, 1004]
    assert players.privileges(second) == []


def test_nobody_gets_no_privilege(database: Database) -> None:
    with pytest.raises(StorageError):
        database.players.grant(105, 1)
    assert database.players.privileges(105) == []
