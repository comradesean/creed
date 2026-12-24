"""The SQLite database and its schema."""

import sqlite3
from pathlib import Path

from acb.storage.players import FIRST_PRINCIPAL, Players, transaction
from acb.storage.statistics import Statistics

# The statements that lead from one `user_version` to the next. A release is never
# changed: a new one is added.
_MIGRATIONS: tuple[tuple[str, ...], ...] = (
    (
        # AUTOINCREMENT: friends and sessions refer to a number, so none is used twice.
        """CREATE TABLE players (
            principal INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE
        )""",
        f"INSERT INTO sqlite_sequence (name, seq) VALUES ('players', {FIRST_PRINCIPAL - 1})",
        """CREATE TABLE statistics (
            principal INTEGER NOT NULL REFERENCES players(principal) ON DELETE CASCADE,
            statistic INTEGER NOT NULL,
            part INTEGER NOT NULL,
            value INTEGER NOT NULL,
            PRIMARY KEY (principal, statistic, part)
        ) WITHOUT ROWID""",
    ),
)


class StorageError(Exception):
    """The database cannot be used; the message says why."""


class Database:
    """The open database. Only the thread that opened it may use it."""

    def __init__(self, path: Path | None) -> None:
        """Opens the file, or makes it with its folders. `None` keeps everything in memory."""
        name = ":memory:" if path is None else str(path)
        try:
            if path is not None:
                path.parent.mkdir(parents=True, exist_ok=True)
            # A second is all the event loop can stand still for another program's lock.
            self._connection = sqlite3.connect(name, timeout=1, autocommit=True)
            try:
                self._prepare(name)
            except BaseException:
                self._connection.close()
                raise
        except (OSError, sqlite3.Error) as error:
            raise StorageError(f"{name} cannot be used: {error}") from None
        self.statistics = Statistics(self._connection)
        self.players = Players(self._connection, self.statistics)

    def _prepare(self, name: str) -> None:
        # Read first: a newer file must not be changed at all.
        (version,) = self._connection.execute("PRAGMA user_version").fetchone()
        if version > len(_MIGRATIONS):
            raise StorageError(
                f"{name} was made by a newer server (schema {version}, this one knows"
                f" {len(_MIGRATIONS)})"
            )
        self._connection.execute("PRAGMA foreign_keys = ON")
        self._connection.execute("PRAGMA journal_mode = WAL")  # in memory it stays as it is
        with transaction(self._connection):
            for statements in _MIGRATIONS[version:]:
                for statement in statements:
                    self._connection.execute(statement)
            self._connection.execute(f"PRAGMA user_version = {len(_MIGRATIONS)}")

    def close(self) -> None:
        self._connection.close()
