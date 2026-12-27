"""The multiplayer leaderboards, and those of the single-player challenges. None is stored: each is
ranked when asked for."""

import time
from collections.abc import Mapping
from dataclasses import dataclass

from acb.storage.connection import Connection
from acb.storage.templar_weeks import GRADES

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

# Parts of a templar grade. The first is a place in the pyramid, so there the lowest is the best.
_POSITION, _GRADE = 1, 2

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

# The challenges from here up are ranked by points, where higher is better. Those below are ranked
# by a time, where lower is better (EBOOT 1.0, 0x2761a0 and 0x1302fa4).
_FIRST_BY_POINTS = 100

# Of one player and challenge. The boards read only the best, so more would change none, and the
# others only show how the player got there. The game sends its saved best again and again.
_MOST_SCORES = 100

# Named, as SQLite would look for the best in the other index, through the scores of everybody.
_OF_PLAYER = "challenge_scores INDEXED BY challenge_scores_player"


#: Different challenges that a player can have scores of. The logged calls have 23, from 7 to 107,
#: and a client could send ever new numbers.
MOST_CHALLENGES = 1_000

# From one mission to the next, so that it takes a step for each and not for each score.
_COUNT_CHALLENGES = f"""WITH RECURSIVE missions (mission) AS (
        SELECT min(mission) FROM {_OF_PLAYER} WHERE principal = ?1
        UNION ALL
        SELECT (SELECT min(mission) FROM {_OF_PLAYER}
            WHERE principal = ?1 AND mission > missions.mission)
        FROM missions WHERE mission IS NOT NULL
    )
    SELECT count(mission) FROM missions"""


@dataclass(frozen=True)
class Standing:
    """A player on a board."""

    principal: int
    name: str
    rank: int  # from 1
    values: Mapping[int, int]  # by part, for each of the board's `board_columns`


@dataclass(frozen=True)
class ChallengeRank:
    """A player on the board of a challenge."""

    principal: int
    name: str
    rank: int  # from 1
    score: int  # points or a time: `_FIRST_BY_POINTS`


def board_columns(part: int) -> tuple[int, ...]:
    """The parts that each row of the board ranked by `part` needs, that one first."""
    return _COLUMNS.get(part, (part,))


class Leaderboards:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    def board(self, statistic: int, part: int) -> list[Standing]:
        """Everybody with any part of the statistic, best first, and of equals the older player.

        By the position of a templar grade, the lowest first and only those who have a grade. That
        the others are left out is our own rule, and so is that equals get ranks of their own: what
        the original did is not known."""
        shown = board_columns(part)
        # Looking up a few parts of each player is several times faster than reading them all, and
        # materialized, none is looked up twice.
        stored = sorted({each for column in shown for each in _CALCULATED.get(column, (column,))})
        if statistic in GRADES and part == _POSITION:
            graded, order = f" WHERE part_{_GRADE} > 0", "ASC"
        else:
            graded, order = "", "DESC"
        found = self._connection.execute(
            "WITH stored AS MATERIALIZED ("
            f"SELECT principal, name, {', '.join(map(_stored, stored))}"
            " FROM players WHERE EXISTS (SELECT 1 FROM statistics"
            " WHERE principal = players.principal AND statistic = ?1))"
            f" SELECT principal, name, {', '.join(map(_value, shown))} FROM stored{graded}"
            f" ORDER BY 3 {order}, principal",
            (statistic,),
        )
        return [
            Standing(principal, name, rank, dict(zip(shown, values, strict=True)))
            for rank, (principal, name, *values) in enumerate(found, 1)
        ]

    def submit(self, principal: int, mission: int, score: int, friends: int) -> bool:
        """Keeps a score of a challenge, also a worse one. `friends` is how many the client
        named. Of more than `_MOST_SCORES` the oldest goes that is not the player's best.

        Whether it is kept: not for a new challenge if the player has `MOST_CHALLENGES`."""
        with self._connection.transaction():
            if not self._has_place(principal, mission):
                return False
            self._connection.execute(
                "INSERT INTO challenge_scores (principal, mission, score, friends, submitted)"
                " VALUES (?, ?, ?, ?, ?)",
                (principal, mission, score, friends, int(time.time())),
            )
            self._connection.execute(
                "DELETE FROM challenge_scores WHERE entry IN ("
                f"SELECT entry FROM {_OF_PLAYER} WHERE principal = ?1 AND mission = ?2"
                f" AND entry <> (SELECT entry FROM {_OF_PLAYER}"
                " WHERE principal = ?1 AND mission = ?2"
                f" ORDER BY {_best_first(mission)} LIMIT 1)"
                " ORDER BY entry DESC LIMIT -1 OFFSET ?3)",
                (principal, mission, _MOST_SCORES - 1),
            )
        return True

    def _has_place(self, principal: int, mission: int) -> bool:
        known = self._connection.execute(
            f"SELECT 1 FROM {_OF_PLAYER} WHERE principal = ? AND mission = ? LIMIT 1",
            (principal, mission),
        ).fetchone()
        if known is not None:
            return True
        [(number,)] = self._connection.execute(_COUNT_CHALLENGES, (principal,)).fetchall()
        return int(number) < MOST_CHALLENGES

    def challenge(self, mission: int) -> list[ChallengeRank]:
        """Everybody with a score, by their best. Of equals, who set it first is ahead."""
        found = self._connection.execute(_challenge(mission), (mission,))
        return [
            ChallengeRank(principal, name, rank, score)
            for rank, (principal, name, score) in enumerate(found, 1)
        ]


def _best_first(mission: int) -> str:
    """The SQL for the order of scores: the best and, of equal ones, the first. `entry` grows with
    each submission, whatever the clock does."""
    return "score DESC, entry" if mission >= _FIRST_BY_POINTS else "score, entry"


def _challenge(mission: int) -> str:
    """The SQL for the best of each player."""
    best_first = _best_first(mission)
    return f"""WITH scores AS (
            SELECT principal, score, entry,
                row_number() OVER (PARTITION BY principal ORDER BY {best_first}) AS place
            FROM challenge_scores WHERE mission = ?
        )
        SELECT principal, name, score FROM scores JOIN players USING (principal)
        WHERE place = 1 ORDER BY {best_first}"""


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
