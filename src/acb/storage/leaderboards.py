"""The multiplayer leaderboards. None is stored: each is ranked when asked for."""

from collections.abc import Mapping
from dataclasses import dataclass

from acb.storage.connection import Connection

# The three columns that the game's screen shows of a board, by the part it is ranked by: mapper
# 0x246ab8 of mp 01.05. The four boards ranked by part 1 show 6, 2 and 7 instead (0x436358).
_COLUMNS = {
    2: (2, 1, 3),
    3: (3, 1, 4),
    12: (12, 1, 15),
    4: (4, 5, 13),
    25: (25, 24, 28),
    13: (13, 16, 22),
    17: (17, 18, 19),
    1: (1, 6, 2, 7),
}

# The parts that the game calculates from two others (0x238608): each is a ratio in hundredths, but
# part 22 a plain average. Calculated here too, the order cannot contradict what the screen shows.
_CALCULATED = {
    3: (2, 5),
    10: (9, 5),
    12: (13, 14),
    16: (13, 5),
    18: (17, 5),
    22: (11, 13),
    25: (23, 24),
    28: (26, 27),
}
_AVERAGE = 22
_HIGHEST = 0xFFFF_FFFF  # what the 32 bits of a value hold


@dataclass(frozen=True)
class Standing:
    """A player on a board."""

    principal: int
    name: str
    rank: int  # from 1
    values: Mapping[int, int]  # by part, for each of the board's `board_columns`


def board_columns(part: int) -> tuple[int, ...]:
    """The parts that each row of the board ranked by `part` needs, that one first."""
    return _COLUMNS.get(part, (part,))


class Leaderboards:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    def board(self, statistic: int, part: int) -> list[Standing]:
        """Everybody with any part of the statistic, best first, and of equals the older player."""
        shown = board_columns(part)
        # Looking up a few parts of each player is several times faster than reading them all, and
        # materialized, none is looked up twice.
        stored = sorted({each for column in shown for each in _CALCULATED.get(column, (column,))})
        found = self._connection.execute(
            "WITH stored AS MATERIALIZED ("
            f"SELECT principal, name, {', '.join(map(_stored, stored))}"
            " FROM players WHERE EXISTS (SELECT 1 FROM statistics"
            " WHERE principal = players.principal AND statistic = ?1))"
            f" SELECT principal, name, {', '.join(map(_value, shown))} FROM stored"
            " ORDER BY 3 DESC, principal",
            (statistic,),
        )
        return [
            Standing(principal, name, rank, dict(zip(shown, values, strict=True)))
            for rank, (principal, name, *values) in enumerate(found, 1)
        ]


def _stored(part: int) -> str:
    """The SQL for a part of statistic ?1 as it is stored, 0 if there is none."""
    return (
        "ifnull((SELECT value FROM statistics WHERE principal = players.principal"
        f" AND statistic = ?1 AND part = {part:d}), 0) AS part_{part:d}"
    )


def _value(part: int) -> str:
    """The SQL for a part as the game shows it, from those that are stored."""
    if part not in _CALCULATED:
        return f"part_{part:d}"
    dividend, divisor = (f"part_{each}" for each in _CALCULATED[part])
    times = 1 if part == _AVERAGE else 100
    # Rounded to the nearest. SQLite divides by 0 to NULL.
    quotient = f"({2 * times} * {dividend} + {divisor}) / (2 * {divisor})"
    return f"min(ifnull({quotient}, 0), {_HIGHEST})"
