"""The connection: every failure of SQLite is a `StorageError`, and none of them breaks it."""

import sqlite3
from collections.abc import Callable, Iterator
from contextlib import closing
from pathlib import Path

import pytest

from acb.storage import StorageError
from acb.storage.connection import Connection

LOWEST = -(1 << 63)  # abs() of it fails, and only when its row is read


@pytest.fixture
def connection() -> Iterator[Connection]:
    with closing(Connection(":memory:")) as connection:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("CREATE TABLE names (name TEXT NOT NULL UNIQUE)")
        connection.execute("CREATE TABLE parents (id INTEGER PRIMARY KEY)")
        connection.execute("CREATE TABLE children (parent INTEGER REFERENCES parents(id))")
        yield connection


def names(connection: Connection) -> list[str]:
    return [name for (name,) in connection.execute("SELECT name FROM names ORDER BY name")]


def add(connection: Connection, name: str) -> None:
    connection.execute("INSERT INTO names VALUES (?)", (name,))


def test_a_storage_error_shows_no_values(connection: Connection) -> None:
    add(connection, "testplayer1")
    with pytest.raises(StorageError) as caught:
        add(connection, "testplayer1")
    assert "testplayer1" not in str(caught.value)
    assert "UNIQUE" in str(caught.value)
    # Python's own message about a text that is no UTF-8 quotes it.
    with pytest.raises(StorageError) as caught:
        connection.execute("SELECT CAST(? AS TEXT)", (b"testplayer1\xff",)).fetchall()
    assert "testplayer1" not in str(caught.value)


@pytest.mark.parametrize(
    "fetch",
    [
        lambda cursor: [cursor.fetchone(), cursor.fetchone()],
        lambda cursor: cursor.fetchmany(5),
        lambda cursor: cursor.fetchall(),
        list,
    ],
    ids=["fetchone", "fetchmany", "fetchall", "iteration"],
)
def test_a_failure_while_rows_are_fetched(
    connection: Connection, fetch: Callable[[sqlite3.Cursor], object]
) -> None:
    query = "SELECT abs(column1) FROM (VALUES (1), (?))"
    cursor = connection.execute(query, (LOWEST,))
    with pytest.raises(StorageError, match="overflow"):
        fetch(cursor)
    assert connection.execute(query, (-2,)).fetchall() == [(1,), (2,)]


def test_a_failing_commit_keeps_nothing_and_the_next_transaction_works(
    connection: Connection,
) -> None:
    with pytest.raises(StorageError, match="FOREIGN KEY"), connection.transaction():
        connection.execute("PRAGMA defer_foreign_keys = ON")
        connection.execute("INSERT INTO children VALUES (7)")  # refused only at the COMMIT
    assert connection.execute("SELECT * FROM children").fetchall() == []
    with connection.transaction():
        add(connection, "testplayer1")
    assert names(connection) == ["testplayer1"]


def test_an_inner_transaction_does_not_commit_the_outer(connection: Connection) -> None:
    with pytest.raises(ZeroDivisionError), connection.transaction():
        with connection.transaction():
            add(connection, "testplayer1")
        raise ZeroDivisionError
    assert names(connection) == []


def test_an_outer_transaction_keeps_what_is_written_around_an_inner(
    connection: Connection,
) -> None:
    with connection.transaction():
        add(connection, "testplayer1")
        with connection.transaction():
            add(connection, "testplayer2")
        add(connection, "testplayer3")
    assert names(connection) == ["testplayer1", "testplayer2", "testplayer3"]


def test_nothing_is_written_after_sqlite_ended_the_transaction(connection: Connection) -> None:
    """It does so by itself for some errors, such as a full disk. What came next would be kept
    without what came before."""
    add(connection, "testplayer1")
    with pytest.raises(StorageError, match="transaction"), connection.transaction():
        add(connection, "testplayer2")
        with pytest.raises(StorageError, match="UNIQUE"):
            connection.execute("INSERT OR ROLLBACK INTO names VALUES ('testplayer1')")
        add(connection, "testplayer3")
    assert names(connection) == ["testplayer1"]
    with connection.transaction():
        add(connection, "testplayer4")
    assert names(connection) == ["testplayer1", "testplayer4"]


def test_a_full_disk_gives_a_storage_error(tmp_path: Path) -> None:
    with closing(Connection(str(tmp_path / "full.sqlite"))) as connection:
        connection.execute("CREATE TABLE names (name TEXT)")
        connection.execute("PRAGMA max_page_count = 5")
        with pytest.raises(StorageError, match="full"), connection.transaction():
            for _ in range(100):
                add(connection, "x" * 1000)
        assert names(connection) == []
        with connection.transaction():
            add(connection, "testplayer1")
        assert names(connection) == ["testplayer1"]


def test_a_closed_connection_gives_a_storage_error() -> None:
    connection = Connection(":memory:")
    cursor = connection.execute("SELECT 1")
    connection.close()
    with pytest.raises(StorageError):
        connection.execute("SELECT 1")
    with pytest.raises(StorageError):
        cursor.fetchall()
    with pytest.raises(StorageError), connection.transaction():
        pass
