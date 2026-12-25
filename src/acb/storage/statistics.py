"""What each player has earned: the multiplayer statistics, one value for each statistic and part,
and the report of the single-player game."""

import math
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from acb.storage.connection import Connection

# Statistic 1 is experience, and its part 1 the figure the levels are counted from.
_EXPERIENCE = (1, 1)
_MOST_EXPERIENCE = 0xFFFF_FFFF  # what the 32 bits of a value hold

# The game has no lifetime total of its experience, so of statistic 1 it sends what one match
# earned. Everything else it sends is a total: it adds the match to what the server told it.
_RECORD = f"""INSERT INTO statistics (principal, statistic, part, value, updated)
    VALUES (?, ?, ?, ?, ?)
    ON CONFLICT (principal, statistic, part) DO UPDATE SET
        value = CASE statistic
            WHEN {_EXPERIENCE[0]} THEN min(value + excluded.value, {_MOST_EXPERIENCE})
            ELSE excluded.value
        END,
        updated = excluded.updated"""


@dataclass(frozen=True)
class SinglePlayerValue:
    """One property, as it came: which of the three values counts is not known."""

    property_id: int
    value_int: int
    value_text: str
    value_real: float
    type_value: int
    write_policy: int


class Statistics:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    def start(self, principal: int, experience: int, now: int) -> None:
        """Records what a new player begins with, who is first seen `now`."""
        self._connection.execute(
            "INSERT INTO statistics (principal, statistic, part, value, updated)"
            " VALUES (?, ?, ?, ?, ?)",
            (principal, *_EXPERIENCE, experience, now),
        )

    def record(self, principal: int, values: Mapping[tuple[int, int], int]) -> None:
        """Keeps what a match earned, all of it or nothing.

        `values` has them by statistic and part. Those of statistic 1 are added to what is
        recorded, up to 0xFFFFFFFF. The others take its place. What is not in it stays.
        """
        now = int(time.time())
        with self._connection.transaction():
            for (statistic, part), value in values.items():
                self._connection.execute(_RECORD, (principal, statistic, part, value, now))

    def record_single_player(
        self, principal: int, board: int, values: Sequence[SinglePlayerValue]
    ) -> None:
        """Keeps a report of the single-player game, all of it or nothing.

        The game sends totals, so each value takes the place of the earlier one, whatever its
        `write_policy` is. Properties that are not in it stay.
        """
        now = int(time.time())
        with self._connection.transaction():
            for value in values:
                # SQLite takes a NaN for NULL, which the column refuses.
                real = 0.0 if math.isnan(value.value_real) else value.value_real
                self._connection.execute(
                    "INSERT OR REPLACE INTO single_player_statistics (principal, board, property,"
                    " value_int, value_text, value_real, type_value, write_policy, updated)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        principal,
                        board,
                        value.property_id,
                        value.value_int,
                        value.value_text,
                        real,
                        value.type_value,
                        value.write_policy,
                        now,
                    ),
                )

    def value_of(self, principal: int, statistic: int, part: int) -> int:
        """What is recorded, or 0. It costs the same however much the player has stored."""
        row = self._connection.execute(
            "SELECT value FROM statistics WHERE principal = ? AND statistic = ? AND part = ?",
            (principal, statistic, part),
        ).fetchone()
        return 0 if row is None else int(row[0])

    def of(self, principal: int) -> dict[tuple[int, int], int]:
        """Everything recorded for the player, by statistic and part. Not for answering a call: a
        client can store any number of statistics, and all of them would be read."""
        rows = self._connection.execute(
            "SELECT statistic, part, value FROM statistics WHERE principal = ?", (principal,)
        )
        return {(statistic, part): value for statistic, part, value in rows}
