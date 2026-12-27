"""What each player has earned: the multiplayer statistics, one value for each statistic and part,
and the report of the single-player game."""

import math
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass

from acb.storage.connection import Connection

#: What a player can have in each of the two tables. Our captures have at most 51 different parts
#: after matches and 72 properties in single player, and a client could send ever new ones.
MOST_STATISTICS = 5_000

# Statistic 1 is experience, and its part 1 the figure the levels are counted from.
_EXPERIENCE = (1, 1)
#: What the 32 bits of a value hold.
HIGHEST_VALUE = 0xFFFF_FFFF

# Version 1.05 has a score of the week for each of three groups of modes, and for all of them. Of
# each it counts the matches in part 2, and in part 3 those that made the score better.
WEEKS = FREE_FOR_ALL, CO_OP, TEAM, ALL_MODES = (2, 12, 22, 32)
WEEK_COUNTS = (2, 3)

_RECORD = """INSERT INTO statistics (principal, statistic, part, value, updated)
    VALUES (?, ?, ?, ?, ?)
    ON CONFLICT (principal, statistic, part) DO UPDATE SET
        value = {}, updated = excluded.updated"""
#: For a principal, a statistic, a part, a value and the time.
REPLACE = _RECORD.format("excluded.value")
_ADD = _RECORD.format(f"min(value + excluded.value, {HIGHEST_VALUE})")


def is_added(statistic: int, part: int) -> bool:
    """Whether the game sends what one match earned, so that it is added to what is recorded.

    So it is with experience, of which the game has no lifetime total, and with the matches of a
    week. Everything else it sends is a total: it adds the match to what the server told it.
    """
    return statistic == _EXPERIENCE[0] or (statistic in WEEKS and part in WEEK_COUNTS)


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

    def record(self, principal: int, values: Mapping[tuple[int, int], int]) -> set[tuple[int, int]]:
        """Keeps what a match earned, all of it or nothing.

        `values` has them by statistic and part. Those that `is_added` names are added to what is
        recorded, up to 0xFFFFFFFF. The others take its place. What is not in it stays.

        Returns those that are not kept, as the player has `MOST_STATISTICS`: the last of the new
        ones. What the player has already is always kept.

        What a result says of a week goes through `TemplarWeeks.record` first.
        """
        now = int(time.time())
        with self._connection.transaction():
            known = {key for key in values if self._has_statistic(principal, *key)}
            left_out = _left_out(values, known, lambda: self.count(principal))
            for (statistic, part), value in values.items():
                if (statistic, part) not in left_out:
                    self._connection.execute(
                        _ADD if is_added(statistic, part) else REPLACE,
                        (principal, statistic, part, value, now),
                    )
        return left_out

    def record_single_player(
        self, principal: int, board: int, values: Sequence[SinglePlayerValue]
    ) -> int:
        """Keeps a report of the single-player game, all of it or nothing.

        The game sends totals, so each value takes the place of the earlier one, whatever its
        `write_policy` is. Properties that are not in it stay.

        Returns how many are not kept, by the same rule as in `record`.
        """
        now = int(time.time())
        properties = [value.property_id for value in values]
        with self._connection.transaction():
            known = {each for each in properties if self._has_property(principal, board, each)}
            left_out = _left_out(properties, known, lambda: self.count_single_player(principal))
            for value in values:
                if value.property_id in left_out:
                    continue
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
        return len(left_out)

    def count(self, principal: int) -> int:
        """How many different parts of multiplayer statistics are recorded for the player."""
        [(number,)] = self._connection.execute(
            "SELECT count(*) FROM statistics WHERE principal = ?", (principal,)
        ).fetchall()
        return int(number)

    def count_single_player(self, principal: int) -> int:
        """How many different properties of the single-player game, of all boards."""
        [(number,)] = self._connection.execute(
            "SELECT count(*) FROM single_player_statistics WHERE principal = ?", (principal,)
        ).fetchall()
        return int(number)

    def _has_statistic(self, principal: int, statistic: int, part: int) -> bool:
        row = self._connection.execute(
            "SELECT 1 FROM statistics WHERE principal = ? AND statistic = ? AND part = ?",
            (principal, statistic, part),
        ).fetchone()
        return row is not None

    def _has_property(self, principal: int, board: int, number: int) -> bool:
        row = self._connection.execute(
            "SELECT 1 FROM single_player_statistics"
            " WHERE principal = ? AND board = ? AND property = ?",
            (principal, board, number),
        ).fetchone()
        return row is not None

    def value_of(self, principal: int, statistic: int, part: int) -> int:
        """What is recorded, or 0. It costs the same however much the player has stored."""
        row = self._connection.execute(
            "SELECT value FROM statistics WHERE principal = ? AND statistic = ? AND part = ?",
            (principal, statistic, part),
        ).fetchone()
        return 0 if row is None else int(row[0])

    def of(self, principal: int) -> dict[tuple[int, int], int]:
        """Everything recorded for the player, by statistic and part. Not for answering a call: a
        client can store thousands of statistics, and all of them would be read."""
        rows = self._connection.execute(
            "SELECT statistic, part, value FROM statistics WHERE principal = ?", (principal,)
        )
        return {(statistic, part): value for statistic, part, value in rows}


def _left_out[T](keys: Iterable[T], known: set[T], count: Callable[[], int]) -> set[T]:
    """The new keys for which a player has no place. `count` tells how many places are taken. It
    is asked only if there is a new key, as it goes through all that the player has."""
    new = [key for key in dict.fromkeys(keys) if key not in known]
    return set(new[max(MOST_STATISTICS - count(), 0) :]) if new else set()
