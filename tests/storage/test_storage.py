"""The database: players, their numbers and their starting statistics."""

import sqlite3
import time
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path

import pytest

from acb.storage import (
    Database,
    MatchReport,
    NewAccount,
    SinglePlayerValue,
    StorageError,
    try_database,
)
from acb.storage.database import _MIGRATIONS

#: Every table but SQLite's own, with its columns; the key is in capitals.
SCHEMA = {
    "players": "PRINCIPAL name psn_issuer psn_account first_seen last_seen",
    "statistics": "PRINCIPAL STATISTIC PART value updated",
    "privileges": "PRINCIPAL PRIVILEGE granted",
    "single_player_statistics": "PRINCIPAL BOARD PROPERTY value_int value_text value_real "
    "type_value write_policy updated",
    "accounts": "ACCOUNT username username_key email email_key password status date_of_birth "
    "country_code language opt_in third_party_opt_in first_name last_name gender timezone avatar "
    "quote created updated",
    "account_links": "PRINCIPAL account linked last_sign_in",
    "ledger": "ENTRY account at delta kind code note",
    "owned_rewards": "ACCOUNT CODE PLATFORM purchased",
    "done_actions": "ACCOUNT CODE completed",
    "challenge_scores": "ENTRY principal mission score friends submitted",
    "match_reports": "PRINCIPAL SESSION BEGIN end host has_quit unique_player_max game_mode "
    "platform score kill_number updated",
    "templar_weeks": "PRINCIPAL MONDAY STATISTIC score sessions improved",
    "templar_turns": "MONDAY turned",
}


@pytest.fixture(params=["memory", "file"])
def path(request: pytest.FixtureRequest, tmp_path: Path) -> Path | None:
    return None if request.param == "memory" else tmp_path / "data" / "acb.sqlite"


@pytest.fixture
def database(path: Path | None) -> Iterator[Database]:
    database = Database(path)
    yield database
    database.close()


def test_the_first_two_names_get_65536_and_65537(database: Database) -> None:
    assert database.players.principal_for("testplayer1") == 65536
    assert database.players.principal_for("testplayer2") == 65537


def test_a_name_keeps_its_number(database: Database) -> None:
    first = database.players.principal_for("testplayer1")
    database.players.principal_for("testplayer2")
    assert database.players.principal_for("testplayer1") == first
    assert database.players.principal_for("testplayer3") == 65538


def test_looking_for_a_name_makes_no_player(database: Database) -> None:
    assert database.players.principal_of("testplayer1") is None
    assert database.players.principal_for("testplayer1") == 65536
    assert database.players.principal_of("testplayer1") == 65536


def test_a_number_gives_back_its_name(database: Database) -> None:
    principal = database.players.principal_for("testplayer1")
    assert database.players.name_of(principal) == "testplayer1"
    assert database.players.name_of(principal + 1) is None


def test_starting_experience_is_given_once(database: Database) -> None:
    principal = database.players.principal_for("testplayer1", starting_xp=1000)
    database.players.principal_for("testplayer1", starting_xp=1000)
    database.players.principal_for("testplayer1", starting_xp=5)
    assert database.statistics.of(principal) == {(1, 1): 1000}


def test_without_starting_experience_nothing_is_recorded(database: Database) -> None:
    principal = database.players.principal_for("testplayer1")
    database.players.principal_for("testplayer1", starting_xp=1000)
    assert database.statistics.of(principal) == {}


def test_a_player_is_made_whole_or_not_at_all(database: Database) -> None:
    with pytest.raises(OverflowError):
        database.players.principal_for("testplayer1", starting_xp=1 << 64)
    assert database.players.name_of(65536) is None
    assert database.players.principal_for("testplayer2", starting_xp=1) == 65536


def test_who_is_a_player_and_how_many_there_are(database: Database) -> None:
    assert (database.players.has(65536), database.players.count()) == (False, 0)
    database.players.principal_for("testplayer1")
    database.players.principal_for("testplayer2")
    assert database.players.has(65536)
    assert not database.players.has(65538)
    assert database.players.count() == 2


def test_only_a_sign_in_changes_when_a_player_was_last_seen(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def seen() -> list[tuple[int, int]]:
        with closing(sqlite3.connect(tmp_path / "acb.sqlite")) as raw:
            return raw.execute("SELECT first_seen, last_seen FROM players").fetchall()

    with closing(Database(tmp_path / "acb.sqlite")) as database:
        monkeypatch.setattr(time, "time", lambda: 1000.9)
        principal = database.players.principal_for("testplayer1")
        assert seen() == [(1000, 1000)]
        monkeypatch.setattr(time, "time", lambda: 2000.0)
        database.players.principal_of("testplayer1")
        database.players.name_of(principal)
        database.players.has(principal)
        database.players.principal_for("testplayer1")
        assert seen() == [(1000, 1000)]
        database.players.record_sign_in(principal)
        assert seen() == [(1000, 2000)]


def test_a_change_is_on_the_disk_at_once(tmp_path: Path) -> None:
    with closing(Database(tmp_path / "acb.sqlite")) as database:
        assert database._connection.execute("PRAGMA journal_mode").fetchone() == ("wal",)
        assert database._connection.execute("PRAGMA synchronous").fetchone() == (2,)  # FULL
        database.players.principal_for("testplayer1")
        assert (tmp_path / "acb.sqlite-wal").exists()
    # What the guide has the owner look at before a copy is taken for a backup.
    assert [file.name for file in tmp_path.iterdir()] == ["acb.sqlite"]


def test_a_player_and_their_experience_survive_a_new_database_object(tmp_path: Path) -> None:
    path = tmp_path / "acb.sqlite"
    with closing(Database(path)) as database:
        database.players.principal_for("testplayer1", starting_xp=1000)
    with closing(Database(path)) as database:
        assert database.players.principal_for("testplayer1", starting_xp=5) == 65536
        assert database.players.principal_for("testplayer2") == 65537
        assert database.statistics.of(65536) == {(1, 1): 1000}


def schema(raw: sqlite3.Connection) -> dict[str, str]:
    names = raw.execute(
        "SELECT name FROM sqlite_schema WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
    ).fetchall()
    return {
        name: " ".join(
            column.upper() if key else column
            for _, column, _, _, _, key in raw.execute(f"PRAGMA table_info({name})")
        )
        for (name,) in names
    }


#: Those that are not of a key.
INDEXES = ["challenge_scores (mission, score)", "challenge_scores (principal, mission)"]


def indexes(raw: sqlite3.Connection) -> list[str]:
    rows = raw.execute("SELECT sql FROM sqlite_schema WHERE type = 'index' AND sql IS NOT NULL")
    return sorted(sql.split(" ON ")[1] for (sql,) in rows)


def test_nobody_loses_a_row_when_a_limit_is_new(tmp_path: Path) -> None:
    """Of schema 2 there are databases with more than today's limits."""
    path = tmp_path / "acb.sqlite"
    more = "WITH RECURSIVE n (n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM n WHERE n < 6000)"
    with closing(sqlite3.connect(path, autocommit=True)) as raw:
        for statement in (*_MIGRATIONS[0], *_MIGRATIONS[1]):
            raw.execute(statement)
        raw.execute("INSERT INTO players (name) VALUES ('testplayer1')")
        for rows in (
            "statistics SELECT 65536, n, 1, n, 0",
            "single_player_statistics SELECT 65536, n, 1, 0, '', 0, 0, 0, 0",
            "challenge_scores SELECT n, 65536, 7, n, 0, 0",
            "match_reports SELECT 65536, n, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0",
        ):
            table, _, values = rows.partition(" ")
            raw.execute(f"INSERT INTO {table} {more} {values} FROM n")
        raw.execute("PRAGMA user_version = 2")
    Database(path).close()
    with closing(sqlite3.connect(path)) as raw:
        assert (schema(raw), indexes(raw)) == (SCHEMA, INDEXES)
        for table in "statistics", "single_player_statistics", "challenge_scores", "match_reports":
            assert raw.execute(f"SELECT count(*) FROM {table}").fetchone() == (6000,), table


def test_schema_1_becomes_that_of_today_with_its_rows(tmp_path: Path) -> None:
    path = tmp_path / "acb.sqlite"
    with closing(sqlite3.connect(path, autocommit=True)) as raw:
        for statement in _MIGRATIONS[0]:
            raw.execute(statement)
        raw.execute("INSERT INTO players (name) VALUES ('testplayer1'), ('testplayer2')")
        raw.execute("INSERT INTO statistics VALUES (65536, 1, 1, 1250)")
        raw.execute("PRAGMA user_version = 1")
    with closing(Database(path)) as database:
        assert database.players.principal_of("testplayer2") == 65537
        assert database.statistics.of(65536) == {(1, 1): 1250}
        assert database.players.principal_for("testplayer3") == 65538
    with closing(sqlite3.connect(path)) as raw:
        assert raw.execute("PRAGMA user_version").fetchone() == (4,)
        assert schema(raw) == SCHEMA
        assert indexes(raw) == INDEXES


def test_what_belongs_to_a_player_or_an_account_goes_with_it(tmp_path: Path) -> None:
    path = tmp_path / "acb.sqlite"
    with closing(Database(path)) as database:
        database.players.principal_for("testplayer1", starting_xp=1)
    with closing(sqlite3.connect(path, autocommit=True)) as raw:
        for table in SCHEMA.keys() - {"players", "accounts"}:
            parents = {row[2]: row[6] for row in raw.execute(f"PRAGMA foreign_key_list({table})")}
            named = {"principal": "players", "account": "accounts"}
            expected = {named[c.lower()] for c in SCHEMA[table].split() if c.lower() in named}
            assert parents == dict.fromkeys(expected, "CASCADE"), table
        raw.execute("PRAGMA foreign_keys = ON")
        raw.execute("DELETE FROM players")
        assert raw.execute("SELECT count(*) FROM statistics").fetchone() == (0,)


def test_a_transaction_of_the_database_holds_the_repositories(database: Database) -> None:
    with pytest.raises(ZeroDivisionError), database.transaction():
        database.players.principal_for("testplayer1", starting_xp=1000)
        raise ZeroDivisionError
    assert database.players.count() == 0
    with database.transaction():
        database.players.principal_for("testplayer1", starting_xp=1000)
    assert database.statistics.of(65536) == {(1, 1): 1000}


def test_a_locked_file_gives_a_storage_error(tmp_path: Path) -> None:
    path = tmp_path / "acb.sqlite"
    with closing(Database(path)) as database:
        principal = database.players.principal_for("testplayer1", starting_xp=1000)
        with closing(sqlite3.connect(path, autocommit=True)) as other:
            other.execute("BEGIN IMMEDIATE")
            with pytest.raises(StorageError, match="locked"):
                database.players.principal_for("testplayer2")
            with pytest.raises(StorageError, match="locked"):
                database.players.record_sign_in(principal)
            # Reading goes on meanwhile.
            assert database.players.principal_for("testplayer1") == principal
            assert database.statistics.of(principal) == {(1, 1): 1000}
            other.execute("ROLLBACK")
        assert database.players.principal_for("testplayer2") == 65537


def test_a_file_of_a_newer_server_is_refused_and_left_alone(tmp_path: Path) -> None:
    path = tmp_path / "acb.sqlite"
    raw = sqlite3.connect(path)
    raw.execute("PRAGMA user_version = 5")
    raw.close()
    before = path.read_bytes()
    for attempt in (Database, try_database):
        with pytest.raises(StorageError, match=r"acb\.sqlite.*newer.*schema 5, this one knows 4"):
            attempt(path)
    assert path.read_bytes() == before
    assert list(tmp_path.iterdir()) == [path]


def test_a_file_that_is_no_database_is_named(tmp_path: Path) -> None:
    path = tmp_path / "acb.sqlite"
    path.write_bytes(b"not a database, " * 100)
    for attempt in (Database, try_database):
        with pytest.raises(StorageError, match=r"acb\.sqlite.*not a database"):
            attempt(path)


def test_trying_a_file_changes_and_makes_nothing(tmp_path: Path) -> None:
    path = tmp_path / "acb.sqlite"
    try_database(path)
    assert list(tmp_path.iterdir()) == []
    path.touch()
    try_database(path)  # SQLite takes an empty file for a new one
    assert path.read_bytes() == b""
    with closing(Database(path)) as database:
        database.players.principal_for("testplayer1")
        try_database(path)  # also while a server has it open
    before = path.read_bytes()
    try_database(path)
    assert path.read_bytes() == before
    assert list(tmp_path.iterdir()) == [path]


def test_a_folder_in_the_place_of_the_file_is_named(tmp_path: Path) -> None:
    for attempt in (Database, try_database):
        with pytest.raises(StorageError) as caught:
            attempt(tmp_path)
        assert str(tmp_path) in str(caught.value)


# The PSN account of a player


def test_a_player_is_bound_once_and_an_account_to_one_player() -> None:
    with closing(Database(None)) as database:
        players = database.players
        one, two = (players.principal_for(f"testplayer{number}") for number in (1, 2))
        largest = str(2**64 - 1)
        assert players.psn_account(one) is None
        assert players.bind(one, "RPCN", largest)
        assert players.psn_account(one) == ("RPCN", largest)
        assert not players.bind(one, "RPCN", "5")
        assert not players.bind(one, "90a1b2c3", largest)
        assert not players.bind(two, "RPCN", largest)
        assert players.psn_account(one) == ("RPCN", largest)
        assert players.psn_account(two) is None
        # The numbers of another issuer are other accounts.
        assert players.bind(two, "90a1b2c3", largest)
        assert not players.bind(105, "RPCN", "7")
        assert players.psn_account(105) is None


def test_who_has_a_psn_account(path: Path | None) -> None:
    with closing(Database(path)) as database:
        players = database.players
        one = players.principal_for("testplayer1")
        assert players.with_psn_account("RPCN", "5") is None
        assert players.bind(one, "RPCN", "5")
        assert players.with_psn_account("RPCN", "5") == one
        assert players.with_psn_account("90a1b2c3", "5") is None
        assert players.with_psn_account("RPCN", "6") is None


@pytest.mark.parametrize(
    "what", ["experience", "statistic", "campaign", "account", "score", "match", "privilege"]
)
def test_who_has_something_to_lose(
    path: Path | None, what: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = 1_800_000_000
    monkeypatch.setattr(time, "time", lambda: now)
    with closing(Database(path)) as database:
        players = database.players
        one, two, three = (
            players.principal_for(f"testplayer{number}", starting_xp=xp)
            for number, xp in ((1, 1000), (2, 1000), (3, 0))
        )
        now += 1
        # What everybody starts with does not count, nor that the player signed in again.
        players.record_sign_in(one)
        assert not any(map(players.has_something, (one, two, three, 105)))
        if what == "experience":
            database.statistics.record(one, {(1, 1): 250})
        elif what == "statistic":
            database.statistics.record(one, {(7, 2): 0})
        elif what == "campaign":
            value = SinglePlayerValue(1, 2, "", 0.0, 0, 0)
            database.statistics.record_single_player(one, 1, [value])
        elif what == "account":
            new = NewAccount("testplayer1", "player1@example.com")
            database.accounts.create(new, one, "a record")
        elif what == "score":
            database.leaderboards.submit(one, 3, 500, 0)
        elif what == "match":
            report = MatchReport(1, 5, 0, True, False, 6, 4, 2, 0, 0)
            database.match_reports.record(one, report)
        else:
            players.grant(one, 1000)
        assert players.has_something(one)
        assert not players.has_something(two)
        assert not players.has_something(three)


def test_an_account_without_its_issuer_is_a_binding_too(tmp_path: Path) -> None:
    """The server writes both. Whoever writes only one must not leave the player to the first
    who comes."""
    file = tmp_path / "acb.sqlite"
    with closing(Database(file)) as database, closing(sqlite3.connect(file)) as other:
        one = database.players.principal_for("testplayer1")
        with other:
            other.execute("UPDATE players SET psn_account = '5'")
        assert database.players.psn_account(one) == ("", "5")
        assert not database.players.bind(one, "RPCN", "5")


def test_a_released_player_can_be_bound_again() -> None:
    with closing(Database(None)) as database:
        players = database.players
        first, second = (players.principal_for(name) for name in ("testplayer1", "testplayer2"))
        assert players.release(first) is None
        assert players.bind(first, "RPCN", "1234")
        assert players.release(second) is None
        assert players.release(first) == "RPCN"
        assert players.psn_account(first) is None
        assert players.bind(second, "RPCN", "1234")
        assert players.bind(first, "RPCN", "5")


def test_everybody_by_number() -> None:
    with closing(Database(None)) as database:
        assert database.players.all() == []
        for name in "testplayer2", "testplayer1":
            database.players.principal_for(name)
        assert database.players.all() == [(65536, "testplayer2"), (65537, "testplayer1")]


def test_a_file_that_must_be_there(tmp_path: Path) -> None:
    path = tmp_path / "data %41#" / "acb.sqlite"
    with pytest.raises(StorageError, match="does not exist"):
        Database(path, create=False)
    assert not path.parent.exists()
    with closing(Database(path)) as database:
        database.players.principal_for("testplayer1")
    with closing(Database(path, create=False)) as database:
        assert database.players.principal_of("testplayer1") == 65536
        with pytest.raises(StorageError, match="FOREIGN KEY"):
            database.players.grant(7, 1000)


def test_a_file_that_must_be_there_is_not_updated(tmp_path: Path) -> None:
    path = tmp_path / "acb.sqlite"
    path.touch()  # the version of an empty file is 0
    with pytest.raises(StorageError, match="start the server"):
        Database(path, create=False)
    assert path.read_bytes() == b""
    assert list(tmp_path.iterdir()) == [path]
