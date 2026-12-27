"""The weeks of version 1.05: what each player did in one, and the templar grades at its end.

A week is named by its Monday, in UTC. The scores and counts of one are kept apart from the
statistics that the game reads, as the first results of a new week can come before the old one is
turned, and the last ones of the old week after that.
"""

import time
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from enum import Enum, auto
from typing import Protocol

from acb.storage.connection import Connection
from acb.storage.statistics import (
    ALL_MODES,
    CO_OP,
    FREE_FOR_ALL,
    HIGHEST_VALUE,
    REPLACE,
    TEAM,
    WEEK_COUNTS,
    WEEKS,
    is_added,
)

# The number of the week and then the best three matches of free for all, co-op and team.
_BEST_MATCHES = 4
_WEEK_NUMBER = (_BEST_MATCHES, 1)

# The parts of statistic 4 that make the score of each group's week.
_GROUPS = {FREE_FOR_ALL: (2, 3, 4), CO_OP: (5, 6, 7), TEAM: (8, 9, 10)}
#: The statistic of the week by that of the grade.
GRADES = {3: FREE_FOR_ALL, 13: CO_OP, 23: TEAM, 33: ALL_MODES}
_OF_A_WEEK = {_BEST_MATCHES, *WEEKS}

_WEEK_SCORE = 1  # parts of a week's statistic
_SESSIONS, _IMPROVED = WEEK_COUNTS
_SCORE = 6  # the part of a grade's statistic
_NO_GRADE = dict.fromkeys(range(1, 9), 0)

_NEGATIVE = 0x8000_0000  # the top bit of a value
_WEEK = timedelta(days=7)

_COUNTS = f"statistic IN ({', '.join(map(str, WEEKS))}) AND part IN ({_SESSIONS}, {_IMPROVED})"

_RECORD = f"""INSERT INTO templar_weeks (principal, monday, statistic, score, sessions, improved)
    VALUES (?, ?, ?, ?, ?, ?)
    ON CONFLICT (principal, monday, statistic) DO UPDATE SET
        score = excluded.score,
        sessions = min(sessions + excluded.sessions, {HIGHEST_VALUE}),
        improved = min(improved + excluded.improved, {HIGHEST_VALUE})"""


class GradeRules(Protocol):
    """The rules of the game, which the storage does not know: `acb.game.TemplarRules`."""

    def week_number(self, day: date) -> int:
        """The number that the game gives the week of this day."""

    def turn(
        self,
        scores: Mapping[int, Mapping[int, int]],
        week: Mapping[int, Mapping[int, tuple[int, int, int]]],
    ) -> Mapping[int, Mapping[int, Mapping[int, int]]]:
        """The new parts by grade statistic and principal, of those who have a grade.

        `scores` are the old ones by grade statistic and principal. `week` has the score, the
        sessions and those that improved it, by week statistic and principal.
        """


class WeekOf(Enum):
    """What the week of a result is."""

    NONE = auto()  # it says nothing of one, as those of version 1.0
    OPEN = auto()  # not turned yet, so the result counts for it
    TURNED = auto()  # too late to count
    UNKNOWN = auto()  # neither this week nor the last one


@dataclass(frozen=True)
class RecordedWeek:
    week: WeekOf
    number: int | None  # that the game gives the week
    #: What of the result belongs in the statistics that the game reads.
    values: Mapping[tuple[int, int], int]


class TemplarWeeks:
    def __init__(self, connection: Connection, rules: GradeRules) -> None:
        self._connection = connection
        self._rules = rules

    def record(
        self, principal: int, values: Mapping[tuple[int, int], int], now: datetime
    ) -> RecordedWeek:
        """Keeps what a result says of its week. To be called in the transaction that then stores
        the returned values with `Statistics.record`.

        The statistics hold one week of each player, the newest. The first result of a newer one
        sets their counts to 0, so that they begin with it. Of a result of an older week they get
        nothing that belongs to a week, and if that week is turned, no counts in any case. Nor do
        they of an unknown week, if they hold this one or the last.

        Within a week no score goes down. A result can come late, or from a console that knew less,
        and the number of a week can change within it, at which the game begins again from 0.

        After a match that is none of the best three, version 1.05 sends the counts without
        statistic 4, so without the number of the week (the branch at 0x273510 in the writer
        0x2733bc of its multiplayer program). Such a result counts for the week that contains `now`
        and leaves its score. The game writes none in the first hour of a week, so only one that
        was long on its way could be taken for the wrong week.
        """
        number = values.get(_WEEK_NUMBER)
        if number is not None:
            monday = self._monday(number, now)
        elif any(statistic in _OF_A_WEEK for statistic, _ in values):
            number = self._rules.week_number(now.astimezone(UTC).date())
            monday = _monday_of(now)
        else:
            return RecordedWeek(WeekOf.NONE, None, values)
        with self._connection.transaction():
            newest = self._newest(principal)
            # An unknown week is taken as older than the last one.
            week = monday or _monday_of(now) - 2 * _WEEK
            if newest is not None and newest > week:
                kept = {key: each for key, each in values.items() if key[0] not in _OF_A_WEEK}
            elif newest is not None and newest == monday:
                kept = self._with_higher_scores(principal, number, newest, values)
            else:
                kept = dict(values)
            if monday is None:
                return RecordedWeek(WeekOf.UNKNOWN, number, kept)
            last = self.last_turned()
            if last is not None and monday <= last:
                kept = {key: each for key, each in kept.items() if not _is_count(*key)}
                return RecordedWeek(WeekOf.TURNED, number, kept)
            if newest is None or newest < monday:
                self._connection.execute(
                    f"UPDATE statistics SET value = 0 WHERE principal = ? AND {_COUNTS}",
                    (principal,),
                )
            scores = self._higher_scores(principal, monday, values)
            for statistic in WEEKS:
                sessions = values.get((statistic, _SESSIONS), 0)
                improved = values.get((statistic, _IMPROVED), 0)
                self._connection.execute(
                    _RECORD,
                    (
                        principal,
                        monday.isoformat(),
                        statistic,
                        scores[statistic],
                        sessions,
                        improved,
                    ),
                )
        return RecordedWeek(WeekOf.OPEN, number, kept)

    def last_turned(self) -> date | None:
        """The Monday of the last week that was turned, or `None` before `begin`."""
        [(monday,)] = self._connection.execute("SELECT max(monday) FROM templar_turns").fetchall()
        return None if monday is None else date.fromisoformat(monday)

    def begin(self, monday: date) -> None:
        """Takes the week as turned without making grades, in a database that has no turn yet."""
        _check_monday(monday)
        with self._connection.transaction():
            if self.last_turned() is not None:
                raise ValueError("there is a turn already")
            self._mark(monday, int(time.time()))

    def begin_again(self, monday: date) -> bool:
        """Takes this week as the turned one in the place of the one that `begin` was given, which
        only a test needs. Returns whether it did: not if there is no beginning yet, or if grades
        were made since."""
        _check_monday(monday)
        with self._connection.transaction():
            # `begin` leaves one row, each turn adds one, and none is ever removed.
            [(turns,)] = self._connection.execute("SELECT count(*) FROM templar_turns").fetchall()
            if turns != 1:
                return False
            self._connection.execute("DELETE FROM templar_turns")
            self._mark(monday, int(time.time()))
        return True

    def turn(self, monday: date) -> dict[int, int] | None:
        """Makes the grades after the week that began on `monday`, all of it or nothing.

        They are parts 1 to 8 of statistics 3, 13, 23 and 33. Who had a grade and has none now gets
        zeros there. The counts of the week begin again at 0, but for those who have played in a
        newer one.

        Returns how many players have a grade, by statistic, or `None` if the week was turned
        before: then nothing is done. Each week has to be turned, in order, after a `begin`.
        """
        _check_monday(monday)
        now = int(time.time())
        with self._connection.transaction():
            last = self.last_turned()
            if last is None:
                raise ValueError("no week is taken as turned yet")
            if monday <= last:
                return None
            if monday != last + _WEEK:
                raise ValueError(f"the week of {last + _WEEK} has to be turned before {monday}")
            scores = self._scores()
            grades = self._rules.turn(scores, self._week(monday))
            rows = []
            for statistic in GRADES:
                new = grades.get(statistic, {})
                gone = dict.fromkeys(scores[statistic].keys() - new.keys(), _NO_GRADE)
                rows += [
                    (principal, statistic, part, value, now)
                    for principal, parts in (*new.items(), *gone.items())
                    for part, value in parts.items()
                ]
            rows.sort()  # as the table is, which makes it faster
            self._connection.execute_many(REPLACE, rows)
            self._connection.execute(
                f"UPDATE statistics SET value = 0 WHERE {_COUNTS} AND value <> 0"
                " AND principal NOT IN (SELECT principal FROM templar_weeks WHERE monday > ?)",
                (monday.isoformat(),),
            )
            self._mark(monday, now)
        return {statistic: len(grades.get(statistic, {})) for statistic in GRADES}

    def _mark(self, monday: date, now: int) -> None:
        self._connection.execute(
            "INSERT INTO templar_turns (monday, turned) VALUES (?, ?)", (monday.isoformat(), now)
        )
        self._connection.execute(
            "DELETE FROM templar_weeks WHERE monday < ?", (monday.isoformat(),)
        )

    def _monday(self, number: int, now: datetime) -> date | None:
        """The week that the game gives this number: this one or the last. The number can change
        within a week, so each of its days is asked."""
        this = _monday_of(now)
        for monday in this, this - _WEEK:
            if any(self._rules.week_number(monday + timedelta(day)) == number for day in range(7)):
                return monday
        return None

    def _newest(self, principal: int) -> date | None:
        [(monday,)] = self._connection.execute(
            "SELECT max(monday) FROM templar_weeks WHERE principal = ?", (principal,)
        ).fetchall()
        return None if monday is None else date.fromisoformat(monday)

    def _with_higher_scores(
        self, principal: int, number: int, monday: date, values: Mapping[tuple[int, int], int]
    ) -> dict[tuple[int, int], int]:
        """The result, with what is stored in the place of each group's best matches that are
        lower. The game builds its next best three on them. If they are of another number, it
        begins again from 0 in any case, and they are replaced.

        So are those that are higher than the score kept for this week. They are of the week with
        the same number in an earlier year, as the game stores no year."""
        kept = dict(values)
        stored = {
            (_BEST_MATCHES, part): value
            for part, value in self._connection.execute(
                "SELECT part, value FROM statistics WHERE principal = ? AND statistic = ?"
                " AND part <= 10",
                (principal, _BEST_MATCHES),
            )
        }
        if stored.get(_WEEK_NUMBER) != number:
            return kept
        kept_scores = self._kept_scores(principal, monday)
        before = {
            group: score if score <= kept_scores.get(group, 0) else 0
            for group, score in _group_scores(stored).items()
        }
        sent = _group_scores(values)
        better: dict[tuple[int, int], int] = {}
        for group, parts in _GROUPS.items():
            if before[group] > sent[group]:
                better |= {
                    (_BEST_MATCHES, part): stored.get((_BEST_MATCHES, part), 0) for part in parts
                }
                better[group, _WEEK_SCORE] = min(before[group], HIGHEST_VALUE)
        if better:
            total = sum(max(before[each], sent[each]) for each in _GROUPS)
            better[ALL_MODES, _WEEK_SCORE] = min(total, HIGHEST_VALUE)
        return kept | {key: value for key, value in better.items() if key in kept}

    def _higher_scores(
        self, principal: int, monday: date, values: Mapping[tuple[int, int], int]
    ) -> dict[int, int]:
        """By week statistic: of each group the higher of what is kept and sent, and their sum."""
        kept = self._kept_scores(principal, monday)
        scores = {
            group: max(score, kept.get(group, 0)) for group, score in _group_scores(values).items()
        }
        return scores | {ALL_MODES: sum(scores.values())}

    def _kept_scores(self, principal: int, monday: date) -> dict[int, int]:
        """The player's scores of this week, by week statistic."""
        return dict(
            self._connection.execute(
                "SELECT statistic, score FROM templar_weeks WHERE principal = ? AND monday = ?",
                (principal, monday.isoformat()),
            )
        )

    def _scores(self) -> dict[int, dict[int, int]]:
        """Those above 0 that the last turn wrote, by grade statistic and principal."""
        found: dict[int, dict[int, int]] = {statistic: {} for statistic in GRADES}
        for statistic, scores in found.items():
            # CROSS: from the players to their scores. The other way it goes through everything.
            scores.update(
                self._connection.execute(
                    "SELECT principal, value FROM players CROSS JOIN statistics USING (principal)"
                    " WHERE statistic = ? AND part = ? AND value > 0",
                    (statistic, _SCORE),
                )
            )
        return found

    def _week(self, monday: date) -> dict[int, dict[int, tuple[int, int, int]]]:
        found: dict[int, dict[int, tuple[int, int, int]]] = {statistic: {} for statistic in WEEKS}
        for statistic, principal, *result in self._connection.execute(
            "SELECT statistic, principal, score, sessions, improved FROM templar_weeks"
            " WHERE monday = ?",
            (monday.isoformat(),),
        ):
            score, sessions, improved = result
            found[statistic][principal] = (score, sessions, improved)
        return found


def _group_scores(values: Mapping[tuple[int, int], int]) -> dict[int, int]:
    """The score of each group: what the game's own page adds up for its forecast."""

    def match(part: int) -> int:
        # No match of the game has a negative score here, as the best three begin at 0. As an
        # unsigned number it would lead every pyramid.
        value = values.get((_BEST_MATCHES, part), 0)
        return value if value < _NEGATIVE else 0

    return {group: sum(map(match, parts)) for group, parts in _GROUPS.items()}


def _monday_of(now: datetime) -> date:
    today = now.astimezone(UTC).date()
    return today - timedelta(today.weekday())


def _is_count(statistic: int, part: int) -> bool:
    return statistic in _OF_A_WEEK and is_added(statistic, part)


def _check_monday(day: date) -> None:
    if day.weekday() != 0:
        raise ValueError(f"{day} is no Monday")
