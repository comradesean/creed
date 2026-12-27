"""The connection to SQLite that all repositories share."""

import os
import sqlite3
from collections.abc import Iterable, Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Self
from urllib.parse import quote

type _Value = str | bytes | int | float | None


class StorageError(Exception):
    """The database cannot be used; the message says why, without any value of a statement."""


def _storage_error(error: sqlite3.Error) -> StorageError:
    # The messages of SQLite name tables and columns. Those of Python's module, which have no
    # code of SQLite, can quote a value.
    from_sqlite = getattr(error, "sqlite_errorname", None) is not None
    return StorageError(str(error) if from_sqlite else type(error).__name__)


def _uri_of_existing(path: Path) -> str:
    """With it SQLite makes no file (sqlite.org/uri.html)."""
    place = path.absolute().as_posix()
    if not place.startswith("/"):  # it has a drive
        place = f"/{place}"
    return f"file://{quote(os.fsencode(place))}?mode=rw"


class _Cursor(sqlite3.Cursor):
    """SQLite looks for the next row only when it is wanted, so that can fail as well."""

    def execute(self, sql: str, parameters: Any = (), /) -> Self:
        try:
            return super().execute(sql, parameters)
        except sqlite3.Error as error:
            raise _storage_error(error) from None

    def executemany(self, sql: str, parameters: Any, /) -> Self:
        try:
            return super().executemany(sql, parameters)
        except sqlite3.Error as error:
            raise _storage_error(error) from None

    def fetchone(self) -> Any:
        try:
            return super().fetchone()
        except sqlite3.Error as error:
            raise _storage_error(error) from None

    def fetchmany(self, size: int | None = 1) -> list[Any]:
        try:
            return super().fetchmany(size)
        except sqlite3.Error as error:
            raise _storage_error(error) from None

    def fetchall(self) -> list[Any]:
        try:
            return super().fetchall()
        except sqlite3.Error as error:
            raise _storage_error(error) from None

    def __next__(self) -> Any:
        try:
            return super().__next__()
        except sqlite3.Error as error:
            raise _storage_error(error) from None


class Connection:
    """Raises `StorageError` for every `sqlite3.Error`. Only the thread that opened it may use it.

    Outside of a `transaction`, each statement is kept at once.
    """

    def __init__(self, name: str, *, create: bool = True, wait: float = 1) -> None:
        """`name` is a path, or ":memory:". Without `create` it is the path of a file, and one that
        is not there is an error. `wait` is how many seconds each statement waits for another
        program's lock: one is all that the server's event loop can stand still for."""
        place = name if create else _uri_of_existing(Path(name))
        try:
            self._sqlite = sqlite3.connect(place, timeout=wait, autocommit=True, uri=not create)
        except sqlite3.Error as error:
            raise _storage_error(error) from None
        self._in_transaction = False

    def execute(self, sql: str, values: Sequence[_Value] = ()) -> sqlite3.Cursor:
        return self._cursor().execute(sql, values)

    def execute_many(self, sql: str, rows: Iterable[Sequence[_Value]]) -> None:
        """The statement for each of the rows. To be called in a `transaction`, or some could be
        kept without the others."""
        self._cursor().executemany(sql, rows)

    def _cursor(self) -> _Cursor:
        # For some errors, such as a full disk, SQLite ends the transaction by itself. Whoever
        # goes on after one would then write for good what belongs to the rest.
        if self._in_transaction and not self._sqlite.in_transaction:
            raise StorageError("the transaction has ended after an error")
        try:
            return self._sqlite.cursor(_Cursor)
        except sqlite3.Error as error:  # it is closed
            raise _storage_error(error) from None

    @contextmanager
    def transaction(self) -> Iterator[None]:
        """All that is written inside is kept, or none of it.

        One inside another is a part of it: only the outermost decides. So whoever catches an
        error of an inner one must not go on in the outer, or what the inner one wrote before the
        error is kept.
        """
        if self._in_transaction:
            yield
            return
        self.execute("BEGIN IMMEDIATE")
        self._in_transaction = True
        try:
            yield
            self.execute("COMMIT")
        finally:
            self._in_transaction = False
            # Still open if the body or the commit failed.
            if self._sqlite.in_transaction:
                self.execute("ROLLBACK")

    def close(self) -> None:
        try:
            self._sqlite.close()
        except sqlite3.Error as error:
            raise _storage_error(error) from None
