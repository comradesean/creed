"""The players and the number, the principal, that each is known by."""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager

from acb.storage.statistics import Statistics

#: Quazal keeps the low numbers, and the pseudo-user of telemetry is 105.
FIRST_PRINCIPAL = 65536


@contextmanager
def transaction(connection: sqlite3.Connection) -> Iterator[None]:
    """All that is written inside is kept, or none of it."""
    connection.execute("BEGIN IMMEDIATE")
    try:
        yield
        connection.execute("COMMIT")
    finally:
        # Still open if the body or the commit failed.
        if connection.in_transaction:
            connection.execute("ROLLBACK")


class Players:
    def __init__(self, connection: sqlite3.Connection, statistics: Statistics) -> None:
        self._connection = connection
        self._statistics = statistics

    def principal_for(self, name: str, *, starting_xp: int = 0) -> int:
        """The player's number. A name seen for the first time gets the next one.

        Only then is `starting_xp` recorded.
        """
        with transaction(self._connection):
            found = self._connection.execute(
                "SELECT principal FROM players WHERE name = ?", (name,)
            ).fetchone()
            if found is not None:
                return int(found[0])
            (principal,) = self._connection.execute(
                "INSERT INTO players (name) VALUES (?) RETURNING principal", (name,)
            ).fetchall()[0]
            if starting_xp:
                self._statistics.start(principal, starting_xp)
            return int(principal)

    def principal_of(self, name: str) -> int | None:
        """The number of a player who has one. Unlike `principal_for` it makes nobody up."""
        found = self._connection.execute(
            "SELECT principal FROM players WHERE name = ?", (name,)
        ).fetchone()
        return None if found is None else int(found[0])

    def name_of(self, principal: int) -> str | None:
        found = self._connection.execute(
            "SELECT name FROM players WHERE principal = ?", (principal,)
        ).fetchone()
        return None if found is None else str(found[0])
