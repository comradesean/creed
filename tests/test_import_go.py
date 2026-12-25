"""The import of the Go server's database. The old files are made here, from the schema in the Go
code, and everybody in them is invented."""

import asyncio
import hashlib
import re
import shutil
import sqlite3
import sys
from collections.abc import Callable, Mapping, Sequence
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from acb import import_go as importer
from acb.__main__ import main
from acb.app import App
from acb.builds import v1_00
from acb.config import load_config
from acb.import_go import ImportFailed, ImportReport, import_go
from acb.log import LEVELS, Levels, LogSettings, stop_logging
from acb.messages.player_stats import (
    LeaderboardBoard,
    ReadLeaderboardByRange,
    ReadLeaderboardByRangeReply,
    ReadPlayerStats,
    ReadPlayerStatsReply,
    StatQuery,
)
from acb.messages.privileges import GetPrivileges, GetPrivilegesReply
from acb.messages.ubi_account import GetAccount, GetAccountReply
from acb.messages.uplay_win import GetRewards, GetRewardsReply
from acb.sim import scenario
from acb.sim.link import LossyLink
from acb.storage import Database

type Row = Mapping[str, Any]

STORE = Path(__file__).parents[1] / "internal" / "store" / "store.go"
CREATED = re.compile(r"CREATE TABLE IF NOT EXISTS (\w+)")
HASH = "$argon2id$v=19$invented"
CARRIED = "carried over from the console this account signed in from"
T = 1_800_000_000

PLAYER1, PLAYER2, PLAYER3, PLAYER4 = 65536, 65537, 65538, 65540
PSN1, PSN2 = 987654321, 0xFEDC_BA98_7654_3210


def account(number: int, username: str, email: str, **more: object) -> Row:
    return {
        "id": number,
        "username": username,
        "username_fold": username.lower().strip(),
        "email": email,
        "email_fold": email.lower().strip(),
        "password": HASH,
        "created": T + number,
        "updated": T + 50,
    } | more


def player(principal: int, name: str, psn: int | None, **more: object) -> Row:
    seen = {"first_seen": T, "last_seen": T + 100}
    return {"principal": principal, "online_id": name, "np_account": psn} | seen | more


def experience(principal: int, value: int, updated: int = T + 60) -> Row:
    return {"principal": principal, "stat": 1, "part": 1, "value": value, "updated": updated}


VIRGIN = {
    "host": 1,
    "has_quit": 0,
    "unique_player_max": 6,
    "game_mode": 4,
    "platform": 2,
    "score": 3100,
    "kill_number": 7,
    "updated": T + 9,
}
SINGLE = {"value_text": "", "type_value": 1, "write_policy": 2, "updated": T + 8}

#: Rows for every table of the old schema.
ROWS: dict[str, list[Row]] = {
    "accounts": [
        player(PLAYER1, "testplayer1", PSN1),
        player(PLAYER2, "testplayer2", PSN2 - (1 << 64)),
        player(PLAYER3, "testplayer3", None),
        player(PLAYER4, "testplayer4", 0),
    ],
    "allocator": [{"id": 0, "next": 65545}],
    "statistics": [
        experience(PLAYER1, 5000),
        {"principal": PLAYER1, "stat": 7, "part": 2, "value": 0xFFFF_FFFF, "updated": T + 60},
        experience(PLAYER2, 9000),
        experience(PLAYER3, 1000, T),
    ],
    "progression": [{"principal": PLAYER1, "xp": 4000, "updated": T}],
    "server_keys": [{"name": 1, "key": b"an invented key"}],
    "uplay_wallet": [
        {"principal": PLAYER1, "tokens": 30, "updated": T},
        {"principal": PLAYER4, "tokens": 0, "updated": T},
    ],
    "uplay_rewards": [
        {
            "principal": PLAYER1,
            "code": "ACBREWARD02",
            "platform_code": "PS3",
            "purchased_at": T + 3,
        }
    ],
    "uplay_actions": [{"principal": PLAYER1, "code": "ACBACTION01", "completed_at": T + 4}],
    "privileges": [
        {"principal": PLAYER1, "id": 1000, "granted_at": T + 5},
        {"principal": PLAYER1, "id": 4711, "granted_at": T + 6},
    ],
    "ubi_accounts": [
        account(
            1,
            "TestPlayer1",
            "Player1@example.com",
            date_of_birth=133040373760,
            country_code="US",
            language="en",
            opt_in=1,
            first_name="Invented",
            last_name="Person",
            gender="F",
            timezone="UTC",
            avatar="9",
            quote="an invented line",
        ),
        account(4, "test@player\u200b2 ", "player2@example.com"),
    ],
    "ubi_links": [
        {"principal": PLAYER1, "account": 1, "linked_at": T + 1, "last_signin": T + 2},
        {"principal": PLAYER2, "account": 4, "linked_at": T + 3, "last_signin": T + 4},
    ],
    "ubi_owned_rewards": [
        {"account": 1, "code": "ACBREWARD02", "platform_code": "PS3", "purchased_at": T + 3},
        {"account": 4, "code": "in no catalog", "platform_code": "PC", "purchased_at": T + 7},
    ],
    "ubi_done_actions": [{"account": 1, "code": "ACBACTION01", "completed_at": T + 4}],
    "ubi_ledger": [
        {"id": 2, "account": 1, "at": T, "delta": 30, "kind": "grant", "note": CARRIED},
        {"id": 5, "account": 1, "at": T, "delta": -20, "kind": "reward", "code": "ACBREWARD02"},
        {"id": 6, "account": 4, "at": T, "delta": 10, "kind": "action", "code": "ACBACTION01"},
    ],
    # The first was submitted last.
    "leaderboard_submissions": [
        {"principal": PLAYER1, "mission": 3, "time_ms": 500, "friends": 0, "submitted": T + 30},
        {"principal": PLAYER2, "mission": 3, "time_ms": 500, "friends": 2, "submitted": T + 20},
    ],
    "sp_statistics": [
        {"principal": PLAYER1, "board": 1, "property": -3, "value_int": -5, "value_real": 0.5}
        | SINGLE
    ],
    "virgin_sessions": [
        {"principal": PLAYER1, "session_id": -7, "begin_packed": 5, "end_packed": -1} | VIRGIN
    ],
    "uplay_sessions": [
        {"token_hash": "an invented hash", "principal": PLAYER1, "minted": T, "expires": T}
    ],
    "presence": [{"principal": PLAYER1, "last_seen": T}],
}

#: Tables that the Go server once made, as its history has them.
RETIRED = """
CREATE TABLE ubi_profile (
    account INTEGER NOT NULL REFERENCES ubi_accounts(id) ON DELETE CASCADE,
    field   TEXT    NOT NULL,
    value   TEXT    NOT NULL,
    updated INTEGER NOT NULL,
    PRIMARY KEY (account, field)
) WITHOUT ROWID;
CREATE TABLE console_players (
    address   TEXT    PRIMARY KEY,
    principal INTEGER NOT NULL REFERENCES accounts(principal) ON DELETE CASCADE,
    seen      INTEGER NOT NULL
) WITHOUT ROWID;
CREATE TABLE leaderboard_submissions (
    id          INTEGER PRIMARY KEY,
    principal   INTEGER NOT NULL REFERENCES accounts(principal) ON DELETE CASCADE,
    mission     INTEGER NOT NULL,
    time_ms     INTEGER NOT NULL,
    friends     INTEGER NOT NULL,
    np_account  INTEGER NOT NULL DEFAULT 0,
    ubi_account INTEGER NOT NULL DEFAULT 0,
    submitted   INTEGER NOT NULL
);
"""
PROFILE = "first_name", "last_name", "gender", "timezone", "avatar", "quote"


def go_schema() -> tuple[list[str], list[str]]:
    """The statements of the newest schema, and those that add the later columns."""
    text = re.sub(r"^\s*//.*$", "", STORE.read_text(encoding="utf-8"), flags=re.MULTILINE)
    tables = text.split("var schema = []string{", 1)[1].split("\n}", 1)[0]
    later = text.split("var columns = []addedColumn{", 1)[1].split("\n}", 1)[0]
    added = re.findall(r'\{"(\w+)", "(\w+)", `([^`]*)`\}', later)
    assert [column for _, column, _ in added] == list(PROFILE)
    return (
        re.findall(r"`([^`]*)`", tables),
        [f"ALTER TABLE {table} ADD COLUMN {column} {rest}" for table, column, rest in added],
    )


def insert(old: sqlite3.Connection, table: str, rows: Sequence[Row]) -> None:
    for row in rows:
        marks = ", ".join("?" * len(row))
        old.execute(f"INSERT INTO {table} ({', '.join(row)}) VALUES ({marks})", [*row.values()])


class Old:
    """An old file, which a server left with its -wal and -shm."""

    def __init__(self, folder: Path) -> None:
        self.file = folder / "old" / "acbserver.sqlite"
        self.target = folder / "data" / "acb.sqlite"
        self._work = folder / "work" / "acbserver.sqlite"

    def write(self, rows: Mapping[str, Sequence[Row]] = ROWS, *more: str) -> None:
        """Also runs `more`, SQL that the foreign keys do not hold back."""
        statements, later = go_schema()
        self.write_schema([*statements, *later], rows, *more)

    def write_schema(
        self, schema: Sequence[str], rows: Mapping[str, Sequence[Row]], *more: str
    ) -> None:
        for file in self.file, self._work:
            shutil.rmtree(file.parent, ignore_errors=True)
            file.parent.mkdir()
        with closing(sqlite3.connect(self._work, autocommit=True)) as old:
            old.execute("PRAGMA journal_mode = WAL")
            for statement in schema:
                old.execute(statement)
            for table, some in rows.items():
                insert(old, table, some)
            for statement in more:
                old.execute(statement)
            # While it is open the newest rows are in the -wal.
            for file in self._work.parent.iterdir():
                shutil.copyfile(file, self.file.parent / file.name)
        assert len(self.hashes()) == 3

    def hashes(self) -> dict[str, str]:
        return {
            file.name: hashlib.sha256(file.read_bytes()).hexdigest()
            for file in self.file.parent.iterdir()
        }

    def run(self) -> ImportReport:
        return import_go(self.file, self.target)

    def failure(self) -> str:
        """The one line of an import that fails. It leaves nothing, and the old files as they
        were."""
        before = self.hashes()
        with pytest.raises(ImportFailed) as caught:
            self.run()
        assert self.hashes() == before
        self.assert_nothing_is_there()
        line = str(caught.value)
        assert "\n" not in line
        for private in "example.com", str(PSN1), str(PSN2), "argon2id":
            assert private not in line
        return line

    def assert_nothing_is_there(self) -> None:
        assert not self.target.parent.exists() or list(self.target.parent.iterdir()) == []

    def new(self, sql: str) -> list[tuple[Any, ...]]:
        with closing(sqlite3.connect(self.target)) as raw:
            return raw.execute(sql).fetchall()

    def look[T](self, read: Callable[[Database], T]) -> T:
        with closing(Database(self.target, create=False)) as database:
            return read(database)


@pytest.fixture
def old(tmp_path: Path) -> Old:
    return Old(tmp_path)


def without(*tables: str) -> dict[str, list[Row]]:
    return {table: rows for table, rows in ROWS.items() if table not in tables}


def test_the_invented_file_has_every_table_of_the_go_schema() -> None:
    statements, _ = go_schema()
    tables = [found[1] for each in statements if (found := CREATED.search(each))]
    assert len(tables) == 19
    assert sorted(tables) == sorted(ROWS)


def test_every_row_arrives(old: Old) -> None:
    old.write()
    old.run()
    assert old.new("SELECT * FROM players") == [
        (PLAYER1, "testplayer1", "RPCN", str(PSN1), T, T + 100),
        (PLAYER2, "testplayer2", "RPCN", str(PSN2), T, T + 100),
        (PLAYER3, "testplayer3", None, None, T, T + 100),
        (PLAYER4, "testplayer4", None, None, T, T + 100),
    ]
    assert old.new("SELECT principal, statistic, part, value FROM statistics") == [
        (PLAYER1, 1, 1, 5000),
        (PLAYER1, 7, 2, 0xFFFF_FFFF),
        (PLAYER2, 1, 1, 9000),
        (PLAYER3, 1, 1, 1000),
    ]
    assert old.new("SELECT updated FROM statistics WHERE principal = 65536") == [(T + 60,)] * 2
    assert old.new("SELECT * FROM privileges") == [
        (PLAYER1, 1000, T + 5),
        (PLAYER1, 4711, T + 6),
    ]
    assert old.new("SELECT * FROM single_player_statistics") == [
        (PLAYER1, 1, -3, -5, "", 0.5, 1, 2, T + 8)
    ]
    profile = "Invented", "Person", "F", "UTC", "9", "an invented line"
    mail = "Player1@example.com", "player1@example.com"
    assert old.new("SELECT * FROM accounts") == [
        (1, "TestPlayer1", "testplayer1", *mail, None, 2, 133040373760, "US", "en", 1, 0)
        + (*profile, T + 1, T + 50),
        (4, "test@player\u200b2 ", "test@player\u200b2", *["player2@example.com"] * 2, None, 2)
        + (0, "", "", 0, 0, *[""] * 6, T + 4, T + 50),
    ]
    assert old.new("SELECT * FROM account_links") == [
        (PLAYER1, 1, T + 1, T + 2),
        (PLAYER2, 4, T + 3, T + 4),
    ]
    assert old.new("SELECT * FROM ledger") == [
        (2, 1, T, 30, "grant", "", CARRIED),
        (5, 1, T, -20, "reward", "ACBREWARD02", ""),
        (6, 4, T, 10, "action", "ACBACTION01", ""),
    ]
    assert old.new("SELECT * FROM owned_rewards") == [
        (1, "ACBREWARD02", "PS3", T + 3),
        (4, "in no catalog", "PC", T + 7),
    ]
    assert old.new("SELECT * FROM done_actions") == [(1, "ACBACTION01", T + 4)]
    assert old.new("SELECT * FROM match_reports") == [
        (PLAYER1, -7, 5, -1, 1, 0, 6, 4, 2, 3100, 7, T + 9)
    ]


def test_challenge_scores_keep_the_order_in_which_they_were_submitted(old: Old) -> None:
    old.write()
    old.run()
    ranks = old.look(lambda each: each.leaderboards.challenge(3))
    assert [(each.principal, each.score) for each in ranks] == [(PLAYER2, 500), (PLAYER1, 500)]
    assert old.new("SELECT friends, submitted FROM challenge_scores ORDER BY entry") == [
        (2, T + 20),
        (0, T + 30),
    ]


def test_the_report(old: Old) -> None:
    old.write()
    report = old.run()
    assert report.counts == {
        "accounts": (4, 4),
        "statistics": (4, 4),
        "sp_statistics": (1, 1),
        "privileges": (2, 2),
        "ubi_accounts": (2, 2),
        "ubi_links": (2, 2),
        "ubi_ledger": (3, 3),
        "ubi_owned_rewards": (2, 2),
        "ubi_done_actions": (1, 1),
        "leaderboard_submissions": (2, 2),
        "virgin_sessions": (1, 1),
    }
    assert report.left_out == {"presence": 1, "server_keys": 1, "uplay_sessions": 1}
    assert report.already_there == {
        "progression": 1,
        "uplay_actions": 1,
        "uplay_rewards": 1,
        "uplay_wallet": 2,
    }
    told = {*report.counts, *report.left_out, *report.already_there, "allocator"}
    assert told == {*ROWS}
    assert report.unknown_privileges == 1
    assert "example.com" not in repr(report) and "TestPlayer1" not in repr(report)


def test_the_source_is_unchanged(old: Old) -> None:
    old.write()
    before = old.hashes()
    old.run()
    assert old.hashes() == before


def test_the_result_is_one_file_that_the_server_can_open(old: Old) -> None:
    old.write()
    old.run()
    assert list(old.target.parent.iterdir()) == [old.target]
    old.look(lambda each: each.players.count())
    Database(old.target).close()
    assert list(old.target.parent.iterdir()) == [old.target]


def test_no_number_is_used_twice(old: Old) -> None:
    """Not one of a player or an account that the old server had deleted either."""
    old.write(ROWS, "UPDATE sqlite_sequence SET seq = 9 WHERE name = 'ubi_accounts'")
    assert old.run().next_principal == 65545
    with closing(Database(old.target)) as database:
        assert database.players.principal_for("testplayer5") == 65545
    assert old.new("SELECT seq FROM sqlite_sequence WHERE name = 'accounts'") == [(9,)]


def test_an_allocator_that_is_behind_gives_no_number_twice(old: Old) -> None:
    old.write(without("allocator") | {"allocator": [{"id": 0, "next": 65536}]})
    assert old.run().next_principal == PLAYER4 + 1


def test_a_file_without_players(old: Old) -> None:
    old.write({"allocator": [{"id": 0, "next": 65536}]})
    report = old.run()
    assert report.counts["accounts"] == (0, 0)
    with closing(Database(old.target)) as database:
        assert database.players.principal_for("testplayer1") == 65536


def test_an_older_file(old: Old) -> None:
    """Without the later columns and tables, and with what a later server no longer made."""
    late = "leaderboard_submissions", "sp_statistics", "virgin_sessions", "presence"
    schema = [
        each for each in go_schema()[0] if not any(name in each.partition("(")[0] for name in late)
    ]
    schema += [each for each in RETIRED.split(";") if each.strip()]
    rows: dict[str, Sequence[Row]] = {**without(*late)}
    rows["ubi_accounts"] = [
        {key: value for key, value in row.items() if key not in PROFILE}
        for row in ROWS["ubi_accounts"]
    ]
    rows["leaderboard_submissions"] = [
        {**row, "np_account": PSN1, "ubi_account": 1} for row in ROWS["leaderboard_submissions"]
    ]
    values = {"quote": "a line", "FirstName": "Invented", "dateofbirth": "01-02-1980", "avatar": ""}
    rows["ubi_profile"] = [
        {"account": 1, "field": field, "value": value, "updated": T}
        for field, value in values.items()
    ]
    rows["console_players"] = [{"address": "192.0.2.7", "principal": PLAYER1, "seen": T}]
    old.write_schema(schema, rows)
    report = old.run()
    assert report.counts["ubi_accounts"] == (2, 2)
    assert report.counts["leaderboard_submissions"] == (2, 2)
    assert report.counts["virgin_sessions"] == (0, 0)
    assert report.left_out["console_players"] == 1
    assert report.profile == (2, 2)
    assert old.new(f"SELECT {', '.join(PROFILE)} FROM accounts") == [
        ("Invented", "", "", "", "", "a line"),
        ("",) * 6,
    ]


def test_an_old_profile_does_not_replace_a_newer_one(old: Old) -> None:
    make = next(each for each in RETIRED.split(";") if "ubi_profile" in each)
    old.write(ROWS, make, "INSERT INTO ubi_profile VALUES (1, 'quote', 'an older line', 1)")
    assert old.run().profile == (0, 1)
    assert old.new("SELECT quote FROM accounts") == [("an invented line",), ("",)]


def test_only_the_profile_entries_that_are_taken_have_to_be_readable(old: Old) -> None:
    make = next(each for each in RETIRED.split(";") if "ubi_profile" in each)
    unreadable = "CAST(x'ff' AS TEXT)"
    old.write(
        ROWS,
        make,
        f"INSERT INTO ubi_profile VALUES (4, 'shoesize', {unreadable}, 1)",
        f"INSERT INTO ubi_profile VALUES (4, {unreadable}, 'x', 1)",
        "INSERT INTO ubi_profile VALUES (4, x'00', 'x', 'never')",
        f"INSERT INTO ubi_profile VALUES (1, 'quote', {unreadable}, 1)",
        "INSERT INTO ubi_profile VALUES (4, 'quote', 'a line', 'never')",
    )
    assert old.run().profile == (1, 4)
    assert old.new("SELECT quote FROM accounts") == [("an invented line",), ("a line",)]


@pytest.mark.parametrize("value", ["CAST(x'736563726574ff' AS TEXT)", "x'736563726574'"])
def test_an_unreadable_profile_entry_that_would_be_taken(old: Old, value: str) -> None:
    make = next(each for each in RETIRED.split(";") if "ubi_profile" in each)
    old.write(ROWS, make, f"INSERT INTO ubi_profile VALUES (4, 'Quote', {value}, 1)")
    line = old.failure()
    assert 'ubi_profile (account 4, field "Quote"): value is not a text in UTF-8' in line
    assert "secret" not in line


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        ("UPDATE accounts SET online_id = '' WHERE principal = 65537", "(principal 65537): online"),
        ("UPDATE ubi_accounts SET username = '' WHERE id = 4", "ubi_accounts (id 4): username"),
    ],
)
def test_nobody_has_an_empty_name(old: Old, change: str, expected: str) -> None:
    old.write(ROWS, change)
    line = old.failure()
    assert expected in line and "not empty" in line


def test_an_empty_address_is_one_that_the_old_server_could_keep(old: Old) -> None:
    old.write(ROWS, "UPDATE ubi_accounts SET email = '' WHERE id = 4")
    old.run()
    assert old.new("SELECT email FROM accounts WHERE account = 4") == [("",)]


@pytest.mark.parametrize("born", [1, 1 << 40, (1 << 63) - 1])
def test_any_date_of_birth_that_the_old_server_could_keep(old: Old, born: int) -> None:
    old.write(ROWS, f"UPDATE ubi_accounts SET date_of_birth = {born} WHERE id = 1")
    old.run()
    found = old.look(lambda each: each.accounts.by_number(1))
    assert found is not None and found.date_of_birth == born


# What stops it


def test_one_psn_account_of_two_players(old: Old) -> None:
    rows = [*ROWS["accounts"], player(65541, "testplayer5", PSN1)]
    old.write(ROWS | {"accounts": rows})
    line = old.failure()
    assert '65536 "testplayer1"' in line and '65541 "testplayer5"' in line


def test_two_usernames_with_one_key(old: Old) -> None:
    other = account(7, "\uff34estplayer1", "player7@example.com")
    old.write(ROWS | {"ubi_accounts": [*ROWS["ubi_accounts"], other]})
    line = old.failure()
    assert '1 "TestPlayer1"' in line and '7 "\uff34estplayer1"' in line
    assert "username" in line


def test_two_addresses_with_one_key(old: Old) -> None:
    other = account(7, "testplayer7", "\uff30layer1@example.com")
    old.write(ROWS | {"ubi_accounts": [*ROWS["ubi_accounts"], other]})
    line = old.failure()
    assert '1 "TestPlayer1"' in line and '7 "testplayer7"' in line
    assert "e-mail" in line


def test_an_unknown_table(old: Old) -> None:
    make = "CREATE TABLE friends (a)"
    old.write(ROWS, make, "INSERT INTO friends VALUES (1)")
    assert '"friends"' in old.failure()
    old.write(ROWS, make)
    old.run()


def test_an_unknown_column(old: Old) -> None:
    old.write(ROWS, "ALTER TABLE statistics ADD COLUMN best INTEGER")
    line = old.failure()
    assert "statistics" in line and '"best"' in line


def test_a_missing_column(old: Old) -> None:
    old.write(ROWS, "ALTER TABLE statistics DROP COLUMN updated")
    line = old.failure()
    assert "statistics" in line and "updated" in line


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        (
            "UPDATE statistics SET value = 'secret' WHERE stat = 7",
            "statistics (principal 65536, stat 7, part 2): value",
        ),
        (
            "UPDATE statistics SET value = 4294967296 WHERE stat = 7",
            "statistics (principal 65536, stat 7, part 2): value",
        ),
        ("UPDATE statistics SET value = -1 WHERE stat = 7", "part 2): value"),
        ("UPDATE statistics SET value = 1.5 WHERE stat = 7", "part 2): value"),
        ("UPDATE ubi_accounts SET email = x'00' WHERE id = 4", "ubi_accounts (id 4): email"),
        (
            "UPDATE ubi_accounts SET email = CAST(x'736563726574ff' AS TEXT) WHERE id = 4",
            "ubi_accounts (id 4): email",
        ),
        ("UPDATE ubi_accounts SET opt_in = 2 WHERE id = 4", "ubi_accounts (id 4): opt_in"),
        ("UPDATE accounts SET np_account = 'secret'", "accounts (principal 65536): np_account"),
        ("UPDATE ubi_ledger SET kind = 'gift' WHERE id = 5", "ubi_ledger (id 5): kind"),
        ("UPDATE sp_statistics SET value_real = 'secret'", "property -3): value_real"),
        ("UPDATE uplay_wallet SET tokens = 'secret'", "uplay_wallet (principal 65536): tokens"),
        ("UPDATE allocator SET next = 'secret'", "allocator (id 0): next"),
        (
            "UPDATE ubi_owned_rewards SET code = 'a\x1b[31m', purchased_at = 'secret'"
            + " WHERE account = 4",
            r'ubi_owned_rewards (account 4, code "a\u{1b}[31m", platform_code "PC"): purchased_at',
        ),
    ],
)
def test_a_value_of_an_unexpected_type(old: Old, change: str, expected: str) -> None:
    old.write(ROWS, change)
    line = old.failure()
    assert expected in line
    assert "secret" not in line


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        ("UPDATE statistics SET principal = 7 WHERE stat = 7", "statistics (principal 7, stat 7"),
        ("UPDATE ubi_links SET account = 7 WHERE account = 4", "ubi_links (principal 65537)"),
        ("UPDATE ubi_ledger SET account = 7 WHERE id = 6", "ubi_ledger (id 6)"),
    ],
)
def test_a_row_of_nobody(old: Old, change: str, expected: str) -> None:
    old.write(ROWS, change)
    line = old.failure()
    assert expected in line and " 7" in line


def test_a_file_without_an_allocator(old: Old) -> None:
    old.write(without("allocator"))
    assert "allocator" in old.failure()


@pytest.mark.parametrize(
    ("table", "changes"),
    [
        ("uplay_rewards", ["DELETE FROM ubi_owned_rewards"]),
        ("uplay_rewards", ["UPDATE ubi_owned_rewards SET platform_code = 'PC'"]),
        ("uplay_actions", ["DELETE FROM ubi_done_actions"]),
        ("uplay_wallet", ["DELETE FROM ubi_ledger"]),
        ("uplay_wallet", ["UPDATE ubi_ledger SET delta = 29 WHERE id = 2"]),
        ("uplay_wallet", ["UPDATE ubi_ledger SET note = '' WHERE id = 2"]),
        ("progression", ["UPDATE statistics SET value = 3999 WHERE stat = 1"]),
        ("progression", ["DELETE FROM statistics WHERE stat = 1"]),
        # The player is signed in to nothing, so the old server cannot have moved it.
        (
            "uplay_wallet",
            [
                "DELETE FROM uplay_rewards",
                "DELETE FROM uplay_actions",
                "DELETE FROM ubi_links WHERE principal = 65536",
            ],
        ),
    ],
)
def test_what_the_old_server_has_not_moved_yet(old: Old, table: str, changes: list[str]) -> None:
    old.write(ROWS, *changes)
    line = old.failure()
    assert table in line and "65536" in line
    assert "docs/players-and-accounts.md" in line


@pytest.mark.parametrize("count", [2, 3, 10, 12])
@pytest.mark.parametrize("linked", [True, False])
@pytest.mark.parametrize("table", ["uplay_rewards", "uplay_actions"])
def test_a_stop_names_all_that_was_not_moved(
    old: Old, table: str, linked: bool, count: int
) -> None:
    """Whoever deletes something from a copy has to know of all of it."""
    codes = [f"INVENTED{number:02}" for number in range(count)]
    who = PLAYER2 if linked else PLAYER3
    row = {**ROWS[table][0], "principal": who}
    other = {**row, "principal": PLAYER4, "code": "OF ANOTHER"}
    old.write(ROWS | {table: [*ROWS[table], *({**row, "code": each} for each in codes), other]})
    line = old.failure()
    assert f"{table} (principal {who})" in line
    assert [each for each in codes if f'code "{each}"' in line] == codes[:10]
    assert ("the first 10 of 12" in line) is (count == 12)
    assert line.count('platform_code "PS3"') == (min(count, 10) if table == "uplay_rewards" else 0)
    assert "ACB" not in line and "OF ANOTHER" not in line


def test_one_code_for_two_platforms_is_named_twice(old: Old) -> None:
    more = [{**ROWS["uplay_rewards"][0], "platform_code": each} for each in ("PC", "X360")]
    old.write(ROWS | {"uplay_rewards": [*ROWS["uplay_rewards"], *more]})
    line = old.failure()
    assert 'platform_code "PC"' in line and 'platform_code "X360"' in line
    assert "PS3" not in line


def two_wallets(amount: int) -> dict[str, Sequence[Row]]:
    """Of two players who are signed in to one account. The old server moved the first."""
    links = [
        {"principal": each, "account": 1, "linked_at": T, "last_signin": T}
        for each in (PLAYER1, PLAYER2)
    ]
    wallets = [
        {"principal": PLAYER1, "tokens": 30, "updated": T},
        {"principal": PLAYER2, "tokens": amount, "updated": T},
    ]
    return ROWS | {"ubi_links": links, "uplay_wallet": wallets}


@pytest.mark.parametrize("amount", [30, 7])
def test_one_entry_stands_for_one_wallet(old: Old, amount: int) -> None:
    old.write(two_wallets(amount))
    line = old.failure()
    assert "uplay_wallet (principal 65537)" in line
    assert f"{amount} units" in line
    assert "docs/players-and-accounts.md" in line


def test_two_wallets_that_were_both_moved(old: Old) -> None:
    entry = {"id": 9, "account": 1, "at": T, "delta": 30, "kind": "grant", "note": CARRIED}
    old.write(two_wallets(30) | {"ubi_ledger": [*ROWS["ubi_ledger"], entry]})
    assert old.run().already_there["uplay_wallet"] == 2
    old.target.unlink()
    old.write(two_wallets(0))
    old.run()


def test_what_two_players_of_one_account_both_had_is_one_thing(old: Old) -> None:
    """The account has a reward or it does not, and an action is paid for once."""
    more: dict[str, Sequence[Row]] = {
        name: [*ROWS[name], {**ROWS[name][0], "principal": PLAYER2}]
        for name in ("uplay_rewards", "uplay_actions")
    }
    old.write(two_wallets(0) | more)
    assert old.run().counts["ubi_owned_rewards"] == (2, 2)


def test_a_target_that_is_there(old: Old) -> None:
    old.write()
    old.target.parent.mkdir()
    old.target.write_bytes(b"precious")
    with pytest.raises(ImportFailed, match="already"):
        old.run()
    assert old.target.read_bytes() == b"precious"
    assert list(old.target.parent.iterdir()) == [old.target]


@pytest.mark.parametrize("ending", ["-wal", "-shm", "-journal"])
def test_files_beside_the_target(old: Old, ending: str) -> None:
    old.write()
    old.target.parent.mkdir()
    beside = Path(f"{old.target}{ending}")
    beside.touch()
    with pytest.raises(ImportFailed, match=ending):
        old.run()
    assert list(old.target.parent.iterdir()) == [beside]


def test_a_target_that_comes_meanwhile(old: Old, monkeypatch: pytest.MonkeyPatch) -> None:
    old.write()

    class Slow(Database):
        def __init__(self, path: Path) -> None:
            super().__init__(path)
            old.target.write_bytes(b"precious")

    monkeypatch.setattr(importer, "Database", Slow)
    with pytest.raises(ImportFailed, match="already"):
        old.run()
    assert old.target.read_bytes() == b"precious"
    assert list(old.target.parent.iterdir()) == [old.target]


@pytest.mark.parametrize("ending", ["", "-wal"])
def test_an_old_server_that_still_writes(
    old: Old, monkeypatch: pytest.MonkeyPatch, ending: str
) -> None:
    old.write()
    copy = shutil.copyfile

    def copy_and_change(source: Path, target: Path) -> None:
        copy(source, target)
        if source == old.file:
            with Path(f"{old.file}{ending}").open("ab") as file:
                file.write(b"\0" * 32)

    monkeypatch.setattr("acb.import_go.shutil.copyfile", copy_and_change)
    with pytest.raises(ImportFailed, match="[Ss]top the old server"):
        old.run()
    old.assert_nothing_is_there()


def test_a_file_that_comes_while_it_copies(old: Old, monkeypatch: pytest.MonkeyPatch) -> None:
    old.write()
    copy = shutil.copyfile

    def copy_and_change(source: Path, target: Path) -> None:
        copy(source, target)
        Path(f"{old.file}-journal").touch()

    monkeypatch.setattr("acb.import_go.shutil.copyfile", copy_and_change)
    with pytest.raises(ImportFailed, match="[Ss]top the old server"):
        old.run()


@pytest.mark.parametrize("ending", ["", "-shm"])
def test_an_old_file_that_cannot_be_read(
    old: Old, monkeypatch: pytest.MonkeyPatch, ending: str
) -> None:
    """Windows refuses to read what another program has locked, and names no file."""
    old.write()
    digest = importer._digest

    def fail(file: Path) -> bytes:
        if file == Path(f"{old.file}{ending}"):
            raise PermissionError(13, "Permission denied")
        return digest(file)

    monkeypatch.setattr(importer, "_digest", fail)
    line = old.failure()
    assert "Permission denied" in line
    assert "old server may still run" in line
    assert str(old.file) in line


@pytest.mark.skipif(sys.platform != "win32", reason="elsewhere a lock does not stop a reader")
def test_an_old_server_in_the_middle_of_a_write(old: Old) -> None:
    old.write()
    with closing(sqlite3.connect(old.file, autocommit=True)) as server:
        server.execute("BEGIN IMMEDIATE")
        with pytest.raises(ImportFailed, match="old server may still run"):
            old.run()
        old.assert_nothing_is_there()
        server.execute("ROLLBACK")


def test_files_that_are_no_old_database(old: Old, tmp_path: Path) -> None:
    folder = tmp_path / "old"
    folder.mkdir()
    assert "does not exist" in old.failure()
    old.file.mkdir()
    with pytest.raises(ImportFailed, match="not a file"):
        old.run()
    old.file.rmdir()
    old.file.write_bytes(b"")
    assert "Go server" in old.failure()
    old.file.write_bytes(b"no database, but long enough to be looked at" * 100)
    assert "not a database" in old.failure()
    old.file.unlink()
    Database(old.file).close()
    assert "Go server" in old.failure()


def test_a_damaged_file(old: Old) -> None:
    old.write()
    with closing(sqlite3.connect(old.file)) as raw:
        raw.execute("PRAGMA journal_mode = DELETE")
        [(page,)] = raw.execute("SELECT rootpage FROM sqlite_master WHERE name = 'ubi_ledger'")
        [(size,)] = raw.execute("PRAGMA page_size")
    with old.file.open("r+b") as file:
        file.seek((page - 1) * size)
        file.write(b"\xff" * size)
    assert "damaged" in old.failure()


@pytest.mark.parametrize("error", [KeyboardInterrupt, PermissionError(13, "Permission denied")])
def test_an_interrupted_import_leaves_nothing(
    old: Old, monkeypatch: pytest.MonkeyPatch, error: BaseException | type[BaseException]
) -> None:
    old.write()

    def fail(self: Path, target: Path) -> Path:
        assert self.is_file()
        raise error

    monkeypatch.setattr(Path, "rename", fail)
    kinds = (KeyboardInterrupt, ImportFailed)
    with pytest.raises(kinds):
        old.run()
    old.assert_nothing_is_there()


@pytest.mark.parametrize(
    ("trigger", "expected"),
    [
        ("INSERT ON {} BEGIN SELECT RAISE(ABORT, 'disk full'); END", "disk full"),
        ("INSERT ON {} BEGIN UPDATE {} SET {} = {} + 1; END", "differs"),
        ("INSERT ON {} BEGIN DELETE FROM {}; END", "differs"),
    ],
)
@pytest.mark.parametrize(
    ("table", "column"),
    [("statistics", "value"), ("ledger", "delta"), ("challenge_scores", "score")],
)
def test_what_was_not_written_as_it_was_read(
    old: Old,
    monkeypatch: pytest.MonkeyPatch,
    trigger: str,
    expected: str,
    table: str,
    column: str,
) -> None:
    old.write()

    class Faulty(Database):
        def __init__(self, path: Path) -> None:
            super().__init__(path)
            self.close()
            with closing(sqlite3.connect(path, autocommit=True)) as raw:
                filled = trigger.format(table, table, column, column)
                raw.execute(f"CREATE TRIGGER fault AFTER {filled}")

    monkeypatch.setattr(importer, "Database", Faulty)
    line = old.failure()
    assert expected in line
    assert expected != "differs" or table in line


# Afterwards


@pytest.mark.parametrize("seen", [T, 0])
def test_whoever_comes_first_for_an_old_name_is_warned_about(old: Old, seen: int) -> None:
    """Also if the player only has the experience that the old server started everybody with."""
    accounts = [player(65536, "testplayer1", None, first_seen=seen)]
    old.write(
        {
            "accounts": accounts,
            "allocator": [{"id": 0, "next": 65537}],
            "statistics": [experience(65536, 1000, seen)],
        }
    )
    old.run()
    assert old.look(lambda each: each.players.has_something(65536))
    [(first,)] = old.new("SELECT first_seen FROM players")
    assert first == seen


KINDS = "statistics", "sp_statistics", "privileges", "leaderboard_submissions", "virgin_sessions"


@pytest.mark.parametrize("table", ["", "ubi_links", *KINDS])
def test_whatever_an_imported_player_has_causes_the_warning(old: Old, table: str) -> None:
    rows: dict[str, Sequence[Row]] = {
        "accounts": [player(PLAYER1, "testplayer1", None)],
        "allocator": ROWS["allocator"],
        "ubi_accounts": ROWS["ubi_accounts"],
    }
    if table:
        rows[table] = [row for row in ROWS[table] if row["principal"] == PLAYER1]
    old.write(rows)
    old.run()
    assert old.look(lambda each: each.players.has_something(PLAYER1)) is bool(table)


@pytest.fixture
def settings(tmp_path: Path) -> Path:
    """With what the server needs. Its database is where `Old` has its target."""
    file = tmp_path / "acb.toml"
    file.write_text("[server]\ndata = 'data'\nassets = 'assets'\nruns = 'runs'\n", encoding="utf-8")
    archive = Path(v1_00.BUILD.settings_archive).stem
    tree = tmp_path / "assets" / "gamesettings" / archive
    tree.mkdir(parents=True)
    (tree / "globalparams.xml").write_text("<invented/>", encoding="utf-8")
    (tmp_path / "assets" / "uplay").mkdir()
    (tmp_path / "assets" / "uplay" / "catalog.json").write_text(
        '{"actions": [], "rewards": [{"code": "ACBREWARD02", "name": "An invented outfit",'
        ' "description": "", "tokenCost": 20, "rewardTypeName": "", "gameCode": ""}]}',
        encoding="utf-8",
    )
    return file


def test_an_imported_player_plays_on(old: Old, settings: Path) -> None:
    old.write()
    main(["import-go", str(old.file), "--config", str(settings)])

    async def test() -> None:
        quiet = LogSettings(console=Levels(LEVELS["OFF"]))
        free = {"login_port": 0, "secure_port": 0, "http_port": 0}
        async with App(replace(load_config(settings), **free, logging=quiet)) as server:
            address = scenario.ServerAddress("127.0.0.1", server.http_port)
            link = LossyLink(0, duplicate=0, reorder=0, seed=1)
            async with scenario.signed_in(address, link, lambda _: None, "testplayer1") as one:
                assert one.principal == PLAYER1
                await one.register()
                account = await one.ask(GetAccount(), GetAccountReply)
                assert account.exists and account.account.username == "TestPlayer1"
                query = [StatQuery(statistic=1, parts=[1]), StatQuery(statistic=7, parts=[2])]
                figures = await one.ask(
                    ReadPlayerStats(queries=query, players=["testplayer1"]), ReadPlayerStatsReply
                )
                [container] = figures.containers
                shown = [each.parts[0].value.int32 & 0xFFFF_FFFF for each in container.statistics]
                assert shown == [5000, 0xFFFF_FFFF]
                board = LeaderboardBoard(statistic=1, part=1)
                ranks = await one.ask(
                    ReadLeaderboardByRange(board=board, first_rank=1, count=10),
                    ReadLeaderboardByRangeReply,
                )
                names = [row.player_name for row in ranks.rows]
                assert names == ["testplayer2", "testplayer1", "testplayer3"]
                extras = await one.ask(GetPrivileges(), GetPrivilegesReply)
                assert [each.id for each in extras.privileges] == [1000, 4711]
                rewards = await one.ask(GetRewards(), GetRewardsReply)
                assert [each.code for each in rewards.rewards] == ["ACBREWARD02"]

    try:
        asyncio.run(asyncio.wait_for(test(), 30))
    finally:
        stop_logging()
    assert old.look(lambda each: each.units.balance(1)) == 10


# The command


def test_what_the_command_says(
    old: Old, settings: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    old.write()
    main(["import-go", str(old.file), "--config", str(settings)])
    shown = capsys.readouterr()
    assert shown.err == ""
    lines = [line.split() for line in shown.out.splitlines()]
    assert ["statistics", "4", "4"] in lines
    assert ["virgin_sessions", "1", "1"] in lines
    assert "uplay_sessions 1" in shown.out
    assert "65545" in shown.out
    assert "set-password" in shown.out
    assert ["1", '"TestPlayer1"', "player", "65536", '"testplayer1"'] in lines
    assert ["4", '"test@player\\u{200b}2', '"', "player", "65537", '"testplayer2"'] in lines
    assert "can play on" in shown.out
    assert "profile" not in shown.out
    for private in "example.com", str(PSN1), str(PSN2), "argon2id", "\u200b":
        assert private not in shown.out


def test_the_command_tells_what_became_of_the_old_profile(
    old: Old, settings: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    make = next(each for each in RETIRED.split(";") if "ubi_profile" in each)
    old.write(ROWS, make, "INSERT INTO ubi_profile VALUES (4, 'quote', 'a secret line', 1)")
    main(["import-go", str(old.file), "--config", str(settings)])
    out = capsys.readouterr().out
    assert "Old profile entries taken over: 1, and not taken over: 0" in out
    assert "secret" not in out


def test_the_command_fails_with_one_line(
    old: Old, settings: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as caught:
        main(["import-go", str(old.file), "--config", str(settings)])
    line = caught.value.code
    assert isinstance(line, str)
    assert line.startswith("error: ") and "\n" not in line
    assert capsys.readouterr().out == ""
