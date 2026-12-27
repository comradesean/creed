"""The weekly templar grades of version 1.05: the rules, without database or clock.

Each group of game modes has a pyramid of its players, and there is one for all modes. When the week
turns, every score loses a quarter and gains what the week brought, and the players get a grade by
their place. The client shows what the server tells it and calculates no grade itself.

From the game (01.05 multiplayer program, 0x435e10, and its menus):

- The next score, with its rounding, and that the one for all modes is the sum of the three.
- Ten grades, from 1, the Grand Master, to 10, the Disciple. 0 is "No grade yet".
- What parts 1 to 7 of a grade's statistic mean.

Reported by players of the time, and not found in the game: `SHARES`.

Our own rules, as nothing was found in the game or from its time:

- In the pyramid is who has a score above 0 after the turn.
- Players with the same score have the same position, grade and position in the grade.
- The grade goes by the share of players who are ahead. So the best player is always Grand Master,
  also alone, and with few players some grades stay empty.
- Part 8 is the week's sessions that improved the score. No reader of it was found, so this is a
  guess.
"""

from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum
from itertools import accumulate

#: Percent of the players that each grade has, from grade 1 on.
SHARES = (2, 5, 6, 7, 8, 10, 12, 14, 16, 20)

_HIGHEST = 0xFFFF_FFFF  # what the 32 bits of a value hold


class ModeGroup(Enum):
    """The game modes that share a pyramid, with the statistics of the week and of the grade."""

    FREE_FOR_ALL = (2, 3)
    CO_OP = (12, 13)
    TEAM = (22, 23)
    ALL = (32, 33)

    def __init__(self, week_statistic: int, grade_statistic: int) -> None:
        self.week_statistic = week_statistic
        self.grade_statistic = grade_statistic


@dataclass(frozen=True)
class WeekResult:
    """What a player did in one group in the week that ended."""

    score: int  # the best three matches together
    sessions: int
    improved: int  # the sessions that made the score better


_NOT_PLAYED = WeekResult(score=0, sessions=0, improved=0)


@dataclass(frozen=True)
class Grade:
    """A player's place in one pyramid, until the next turn."""

    position: int  # in the whole pyramid, from 1
    grade: int  # 1 is the best, 10 the last
    position_in_grade: int  # from 1
    in_grade: int  # players
    in_pyramid: int  # players
    score: int
    sessions: int  # of the week that ended
    improved: int  # of these, those that made the score better

    def parts(self) -> dict[int, int]:
        """The values of the grade's statistic by part. A leaderboard needs all eight."""
        return {
            1: self.position,
            2: self.grade,
            3: self.position_in_grade,
            4: self.in_grade,
            5: self.in_pyramid,
            6: self.score,
            7: self.sessions,
            8: self.improved,
        }


class TemplarGrades:
    """Makes the grades of one group. Players are named by their principal."""

    def turn(self, scores: Mapping[int, int], week: Mapping[int, WeekResult]) -> dict[int, Grade]:
        """The new grades of free for all, co-op or team, from the old scores and the week.

        Who has no score in either is not in the result. Who stops playing stays in it, in the end
        with 1, as a quarter of 1 is rounded to 0. For all modes, `rank` the sums of the three new
        scores: the quarter is rounded in each group, not in the sum.
        """
        new = {
            principal: self.next_score(
                scores.get(principal, 0), week.get(principal, _NOT_PLAYED).score
            )
            for principal in scores.keys() | week.keys()
        }
        return self.rank(new, week)

    def next_score(self, score: int, week_score: int) -> int:
        """A score after the turn. The game shows the same number before it, as a forecast."""
        quarter = (score + 2) // 4  # rounded half up, like the game's trunc(score * 0.25 + 0.5)
        return min(score - quarter + week_score, _HIGHEST)

    def rank(self, scores: Mapping[int, int], week: Mapping[int, WeekResult]) -> dict[int, Grade]:
        """The grades for scores that are already new. Those of 0 get none.

        The best come first, and equal ones by principal. Of `week` only the sessions are used.
        """
        held = {principal: min(score, _HIGHEST) for principal, score in scores.items() if score > 0}
        order = sorted(held, key=lambda principal: (-held[principal], principal))

        ahead: dict[int, int] = {}  # by score: the players with a higher one
        for index, principal in enumerate(order):
            ahead.setdefault(held[principal], index)
        grades = {score: self._grade(count, len(order)) for score, count in ahead.items()}
        ahead_of_grade: dict[int, int] = {}  # by grade: the players in better ones
        for score, count in ahead.items():
            ahead_of_grade.setdefault(grades[score], count)
        in_grade = Counter(grades[score] for score in held.values())

        made = {}
        for principal in order:
            score = held[principal]
            grade = grades[score]
            result = week.get(principal, _NOT_PLAYED)
            made[principal] = Grade(
                position=1 + ahead[score],
                grade=grade,
                position_in_grade=1 + ahead[score] - ahead_of_grade[grade],
                in_grade=in_grade[grade],
                in_pyramid=len(order),
                score=score,
                sessions=result.sessions,
                improved=result.improved,
            )
        return made

    @staticmethod
    def _grade(ahead: int, players: int) -> int:
        """The first grade whose share, with those of the better ones, is above that of `ahead`."""
        return next(
            grade
            for grade, share in enumerate(accumulate(SHARES), 1)
            if 100 * ahead < share * players
        )
