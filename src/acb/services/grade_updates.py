"""When the templar grades of version 1.05 are made: once a week, at a time that the owner sets."""

import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Self

from acb.game import ModeGroup
from acb.log import EventLog
from acb.storage import StorageError, TemplarWeeks

_log = EventLog("statistics")

_DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_FORM = re.compile(r"([a-z]+) ([01][0-9]|2[0-3]):([0-5][0-9])")
_WEEK = timedelta(days=7)
_WAIT = 600.0  # seconds from a failure to the next attempt


@dataclass(frozen=True)
class WeeklyTime:
    """A time that comes once a week, in UTC. Monday is weekday 0."""

    weekday: int
    hour: int
    minute: int

    @classmethod
    def parse(cls, text: str) -> Self:
        """Reads one such as "monday 00:00", in capitals or not. Raises `ValueError`."""
        found = _FORM.fullmatch(text.lower())
        if not found or found[1] not in _DAYS:
            raise ValueError(
                "must be a day of the week in English and a time from 00:00 to 23:59, "
                f'such as "monday 00:00", not "{text}"'
            )
        return cls(_DAYS.index(found[1]), int(found[2]), int(found[3]))

    def __str__(self) -> str:
        return f"{_DAYS[self.weekday]} {self.hour:02}:{self.minute:02}"

    def latest(self, now: datetime) -> datetime:
        """The last moment, at or before `now`, at which this time came."""
        now = now.astimezone(UTC)
        today = now.replace(hour=self.hour, minute=self.minute, second=0, microsecond=0)
        moment = today - timedelta((now.weekday() - self.weekday) % 7)
        return moment if moment <= now else moment - _WEEK


def _monday_of(moment: datetime) -> date:
    day = moment.astimezone(UTC).date()
    return day - timedelta(day.weekday())


class GradeUpdates:
    """Turns each week that is over when the set time comes. For the thread of the database.

    That is the week before the one that contains the set time: with Monday at 00:00 the one that
    has just ended. That the owner can choose the time is our own rule. The game itself begins a
    new week on Monday at 00:00.
    """

    def __init__(self, weeks: TemplarWeeks, at: WeeklyTime, clock: Callable[[], datetime]) -> None:
        self._weeks = weeks
        self._at = at
        self._clock = clock
        # From when until when nothing is due. A clock that is set back leaves it too.
        self._quiet: tuple[datetime, datetime] | None = None
        self._again: float | None = None  # when to try once more after a failure

    def catch_up(self) -> None:
        """Turns all weeks that are due, for a server that starts. Raises `StorageError`.

        A database without any turn begins with the last finished week taken as turned.
        """
        while not self._is_quiet():
            self._advance()

    def tick(self, now: float) -> None:
        """To be called again and again, with the seconds of a clock that nobody sets.

        It turns one week at most, so that the game does not wait for several at once.
        """
        if self._is_quiet() or (self._again is not None and now < self._again):
            return
        try:
            self._advance()
        except Exception as error:  # noqa: BLE001 - or it would come again at each call
            self._again = now + _WAIT
            _log.error(
                "grades.update_failed",
                "the templar grades could not be made ({reason}); the next try is in 10 minutes",
                error=error,
                # The message of another error could hold anything.
                reason=str(error) if isinstance(error, StorageError) else type(error).__name__,
            )
        else:
            self._again = None

    def _is_quiet(self) -> bool:
        return self._quiet is not None and self._quiet[0] <= self._clock() < self._quiet[1]

    def _advance(self) -> None:
        """Turns the oldest week that is due, or finds that none is."""
        now = self._clock()
        moment = self._at.latest(now)
        finished = _monday_of(moment) - _WEEK
        last = self._weeks.last_turned()
        if last is None:
            self._weeks.begin(finished)
        elif last < finished:
            self._turn(last + _WEEK)
            if last + _WEEK < finished:
                return
        elif last >= _monday_of(now):  # not `finished`: another weekly time can come later
            _log.warning(
                "grades.clock_was_ahead",
                "the templar grades after the week of {monday} are made already, and that week is "
                "not over by this PC's clock: the clock is behind now, or was ahead before. No "
                "grades are made until the date has passed that week. If the clock was ahead, only "
                "a backup from before that brings the right grades back",
                monday=last.isoformat(),
            )
        self._quiet = moment, moment + _WEEK

    def _turn(self, monday: date) -> None:
        begun = time.perf_counter()
        graded = self._weeks.turn(monday)
        if graded is None:  # another program was faster
            return
        _log.info(
            "grades.updated",
            "the templar grades after the week of {monday} are made, in {milliseconds} ms: "
            "players with a grade: free for all {free_for_all}, co-op {co_op}, team {team}, "
            "all modes {all_modes}",
            monday=monday.isoformat(),
            free_for_all=graded[ModeGroup.FREE_FOR_ALL.grade_statistic],
            co_op=graded[ModeGroup.CO_OP.grade_statistic],
            team=graded[ModeGroup.TEAM.grade_statistic],
            all_modes=graded[ModeGroup.ALL.grade_statistic],
            milliseconds=round((time.perf_counter() - begun) * 1000),
        )
