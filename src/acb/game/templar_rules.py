"""The rules of a whole turn of the templar grades, in plain numbers for whoever stores them."""

from collections import Counter
from collections.abc import Mapping
from datetime import date

from acb.game.game_week import game_week
from acb.game.templar_grades import ModeGroup, TemplarGrades, WeekResult


class TemplarRules:
    """What `acb.storage.TemplarWeeks` needs to know of the game."""

    def __init__(self) -> None:
        self._grades = TemplarGrades()

    def week_number(self, day: date) -> int:
        return game_week(day)

    def turn(
        self,
        scores: Mapping[int, Mapping[int, int]],
        week: Mapping[int, Mapping[int, tuple[int, int, int]]],
    ) -> dict[int, dict[int, dict[int, int]]]:
        """The parts of each grade's statistic, by statistic and principal. Who has no grade is
        missing.

        `scores` are the old ones by grade statistic and principal; that of all modes is not used.
        `week` has the score, the sessions and the improved ones, by week statistic and principal.
        """
        results = {
            group: {
                principal: WeekResult(*result)
                for principal, result in week.get(group.week_statistic, {}).items()
            }
            for group in ModeGroup
        }
        made = {}
        totals: Counter[int] = Counter()
        for group in ModeGroup.FREE_FOR_ALL, ModeGroup.CO_OP, ModeGroup.TEAM:
            made[group] = self._grades.turn(scores.get(group.grade_statistic, {}), results[group])
            for principal, grade in made[group].items():
                totals[principal] += grade.score
        made[ModeGroup.ALL] = self._grades.rank(totals, results[ModeGroup.ALL])
        return {
            group.grade_statistic: {principal: grade.parts() for principal, grade in grades.items()}
            for group, grades in made.items()
        }
