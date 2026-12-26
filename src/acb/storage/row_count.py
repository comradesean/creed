"""Counts the rows of a table again and again without looking at all of them."""

from acb.storage.connection import Connection


class RowCount:
    """How many rows a table has whose numbers only grow and which nothing deletes from.

    Only the first call looks at all, which takes a moment with a million of them. The next ones
    look only at the new ones, also those of another program. Not to be called in a transaction,
    as it could count what is then not kept.
    """

    def __init__(self, connection: Connection, table: str, number: str) -> None:
        """`number` is the column with the AUTOINCREMENT. Both names go into the statement."""
        self._connection = connection
        # Two questions, as SQLite can answer each from an index.
        self._first = f"SELECT (SELECT count(*) FROM {table}), (SELECT max({number}) FROM {table})"
        self._next = f"SELECT count(*), max({number}) FROM {table} WHERE {number} > ?"
        self._count = 0
        self._highest: int | None = None

    def read(self) -> int:
        if self._highest is None:
            row = self._connection.execute(self._first).fetchone()
        else:
            row = self._connection.execute(self._next, (self._highest,)).fetchone()
        count, highest = row
        self._count += int(count)
        if highest is not None:
            self._highest = int(highest)
        return self._count
