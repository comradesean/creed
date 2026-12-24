"""The multiplayer statistics of each player: one value for each statistic and part."""

import sqlite3

# Statistic 1 is experience, and its part 1 the figure the levels are counted from.
_EXPERIENCE = (1, 1)


class Statistics:
    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection

    def start(self, principal: int, experience: int) -> None:
        """Records what a new player begins with."""
        self._connection.execute(
            "INSERT INTO statistics (principal, statistic, part, value) VALUES (?, ?, ?, ?)",
            (principal, *_EXPERIENCE, experience),
        )

    def of(self, principal: int) -> dict[tuple[int, int], int]:
        """Everything recorded for the player, by statistic and part."""
        rows = self._connection.execute(
            "SELECT statistic, part, value FROM statistics WHERE principal = ?", (principal,)
        )
        return {(statistic, part): value for statistic, part, value in rows}
