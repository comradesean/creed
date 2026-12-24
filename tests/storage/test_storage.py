"""The database: players, their numbers and their starting statistics."""

import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest

from acb.storage import Database, StorageError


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


def test_a_file_keeps_its_players_and_says_its_version(tmp_path: Path) -> None:
    path = tmp_path / "acb.sqlite"
    database = Database(path)
    database.players.principal_for("testplayer1", starting_xp=1000)
    database.close()

    with sqlite3.connect(path) as raw:
        assert raw.execute("PRAGMA user_version").fetchone() == (1,)
        tables = raw.execute("SELECT name FROM sqlite_schema WHERE type = 'table'").fetchall()
        assert {name for (name,) in tables} - {"sqlite_sequence"} == {"players", "statistics"}
    raw.close()

    database = Database(path)
    assert database.players.principal_for("testplayer1", starting_xp=1000) == 65536
    assert database.players.principal_for("testplayer2") == 65537
    assert database.statistics.of(65536) == {(1, 1): 1000}
    database.close()


def test_a_file_of_a_newer_server_is_refused_and_left_alone(tmp_path: Path) -> None:
    path = tmp_path / "acb.sqlite"
    raw = sqlite3.connect(path)
    raw.execute("PRAGMA user_version = 2")
    raw.close()
    before = path.read_bytes()
    with pytest.raises(StorageError, match="newer"):
        Database(path)
    assert path.read_bytes() == before


def test_a_file_that_is_no_database_is_named(tmp_path: Path) -> None:
    path = tmp_path / "acb.sqlite"
    path.write_bytes(b"not a database, " * 100)
    with pytest.raises(StorageError, match="acb.sqlite"):
        Database(path)
