"""When the templar grades are made, with a clock that the test sets."""

import logging
import sqlite3
from collections.abc import Iterator
from contextlib import closing
from datetime import UTC, date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from server_log import caught

from acb.game import TemplarRules, game_week
from acb.services.grade_updates import GradeUpdates, WeeklyTime
from acb.storage import Database, StorageError, TemplarWeeks

MONDAY = date(2026, 11, 16)
WEEK = timedelta(7)
MIDNIGHT = WeeklyTime(0, 0, 0)


def at(day: date, hour: int = 0, minute: int = 0, second: int = 0) -> datetime:
    return datetime(day.year, day.month, day.day, hour, minute, second, tzinfo=UTC)


class CountingWeeks(TemplarWeeks):
    """Counts the questions, and fails if told to."""

    questions = 0
    failure: Exception | None = None

    def last_turned(self) -> date | None:
        self.questions += 1
        if self.failure:
            raise self.failure
        return super().last_turned()


class World:
    """A server that runs in the week of MONDAY, whose database has taken the one before as
    turned."""

    def __init__(self, database: Database) -> None:
        self.database = database
        self.weeks = CountingWeeks(database._connection, TemplarRules())
        self.now = at(MONDAY, 12)
        self.passed = 1000.0  # the seconds that `tick` is told
        self.weeks.begin(MONDAY - WEEK)
        self.updates = self.server()

    def server(self, time: WeeklyTime = MIDNIGHT) -> GradeUpdates:
        return GradeUpdates(self.weeks, time, lambda: self.now)

    def tick(self, now: datetime | None = None, *, after: float = 0.1) -> date | None:
        """One pass, and the last week that is turned then."""
        self.now = now or self.now
        self.passed += after
        self.updates.tick(self.passed)
        return TemplarWeeks.last_turned(self.weeks)

    def play(self, name: str, monday: date, score: int) -> int:
        """A result that comes on the Tuesday of that week."""
        principal = self.database.players.principal_for(name)
        values = {(4, 1): game_week(monday), (4, 2): score, (2, 2): 1, (2, 3): 1}
        with self.database.transaction():
            recorded = self.weeks.record(principal, values, at(monday + timedelta(1)))
            self.database.statistics.record(principal, recorded.values)
        return principal

    def score(self, principal: int) -> int:
        return self.database.statistics.of(principal).get((3, 6), 0)


@pytest.fixture(autouse=True)
def _every_event(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG, "acb")


@pytest.fixture
def world() -> Iterator[World]:
    with closing(Database(None)) as database:
        yield World(database)


def updated(caplog: pytest.LogCaptureFixture) -> list[object]:
    return [event.fields["monday"] for event in caught(caplog, "grades.updated")]


# The weekly time


@pytest.mark.parametrize(
    ("text", "time"),
    [
        ("monday 00:00", WeeklyTime(0, 0, 0)),
        ("Wednesday 12:30", WeeklyTime(2, 12, 30)),
        ("SUNDAY 23:59", WeeklyTime(6, 23, 59)),
    ],
)
def test_a_weekly_time_is_read(text: str, time: WeeklyTime) -> None:
    assert WeeklyTime.parse(text) == time
    assert str(time) == text.lower()


@pytest.mark.parametrize(
    "text",
    [
        *("", "monday", "00:00", "mon 00:00", "montag 00:00", "monday 24:00", "monday 12:60"),
        *("monday 1:00", "monday 00:00:00", "monday  00:00", "monday 00:00\n", "monday ١٢:00"),
        "monday 00:00 UTC",
    ],
)
def test_another_weekly_time_is_refused_with_the_right_form(text: str) -> None:
    with pytest.raises(ValueError, match='"monday 00:00"'):
        WeeklyTime.parse(text)


@pytest.mark.parametrize(
    ("now", "latest"),
    [
        (at(date(2026, 11, 18), 12, 30), at(date(2026, 11, 18), 12, 30)),
        (at(date(2026, 11, 18), 12, 29, 59), at(date(2026, 11, 11), 12, 30)),
        (at(date(2026, 11, 18), 12, 30, 1), at(date(2026, 11, 18), 12, 30)),
        (at(date(2026, 11, 22), 23, 59), at(date(2026, 11, 18), 12, 30)),
        (at(date(2026, 11, 23)), at(date(2026, 11, 18), 12, 30)),
        # 14:15 by a clock that is two hours ahead is 12:15 in UTC.
        (
            datetime(2026, 11, 18, 14, 15, tzinfo=timezone(timedelta(hours=2))),
            at(date(2026, 11, 11), 12, 30),
        ),
    ],
)
def test_the_last_time_that_came(now: datetime, latest: datetime) -> None:
    assert WeeklyTime(2, 12, 30).latest(now) == latest


# While the server runs


def test_the_week_is_turned_at_the_set_time_and_not_before(
    world: World, caplog: pytest.LogCaptureFixture
) -> None:
    one = world.play("testplayer1", MONDAY, 700)
    end = at(MONDAY + WEEK)
    assert world.tick() == MONDAY - WEEK
    assert world.tick(end - timedelta(microseconds=1)) == MONDAY - WEEK
    assert not caught(caplog)
    assert world.tick(end) == MONDAY
    assert world.score(one) == 700
    [event] = caught(caplog, "grades.updated")
    fields = dict(event.fields)
    assert isinstance(fields.pop("milliseconds"), int)
    assert fields == {
        "monday": "2026-11-16",
        "free_for_all": 1,
        "co_op": 0,
        "team": 0,
        "all_modes": 1,
    }


def test_a_late_time_turns_the_finished_week_and_leaves_the_new_one(world: World) -> None:
    world.updates = world.server(WeeklyTime.parse("Wednesday 12:30"))
    one = world.play("testplayer1", MONDAY, 700)
    world.play("testplayer1", MONDAY + WEEK, 90)
    wednesday = MONDAY + WEEK + timedelta(2)
    assert world.tick(at(wednesday, 12, 29)) == MONDAY - WEEK
    assert world.score(one) == 0
    assert world.tick(at(wednesday, 12, 30)) == MONDAY
    assert world.score(one) == 700
    assert world.tick(at(wednesday + WEEK, 12, 30)) == MONDAY + WEEK
    assert world.score(one) == 615  # 700 less a quarter, and 90


def test_sunday_evening_comes_nearly_a_week_after_the_end(world: World) -> None:
    world.updates = world.server(WeeklyTime.parse("sunday 23:00"))
    sunday = MONDAY + timedelta(6)
    # The week of MONDAY is not over yet, and the one before is turned already.
    assert world.tick(at(sunday, 23)) == MONDAY - WEEK
    assert world.tick(at(sunday + WEEK, 22, 59)) == MONDAY - WEEK
    assert world.tick(at(sunday + WEEK, 23)) == MONDAY


def test_the_database_is_asked_only_when_the_time_comes(world: World) -> None:
    world.updates.catch_up()
    asked = world.weeks.questions
    for hours in range(12, 7 * 24):
        world.tick(at(MONDAY) + timedelta(hours=hours))
    assert world.weeks.questions == asked
    world.tick(at(MONDAY + WEEK))
    assert world.weeks.questions > asked


def test_each_pass_turns_one_week(world: World) -> None:
    """So that the game is served between two of them, after a sleep of the PC."""
    later = at(MONDAY + 3 * WEEK, 5)
    assert [world.tick(later) for _ in range(4)] == [
        MONDAY,
        MONDAY + WEEK,
        MONDAY + 2 * WEEK,
        MONDAY + 2 * WEEK,
    ]


def test_a_clock_that_goes_back_turns_nothing_twice_and_misses_nothing(
    world: World, caplog: pytest.LogCaptureFixture
) -> None:
    assert world.tick(at(MONDAY + WEEK)) == MONDAY
    for back in at(MONDAY + WEEK) - timedelta(seconds=1), at(MONDAY - 5 * WEEK):
        assert world.tick(back) == MONDAY
    assert world.tick(at(MONDAY + WEEK)) == MONDAY
    assert world.tick(at(MONDAY + 2 * WEEK)) == MONDAY + WEEK
    assert updated(caplog) == ["2026-11-16", "2026-11-23"]
    assert not caught(caplog, "grades.update_failed")


def test_a_failure_is_logged_once_and_tried_again_after_ten_minutes(
    world: World, caplog: pytest.LogCaptureFixture
) -> None:
    world.weeks.failure = StorageError("database is locked")
    due = at(MONDAY + WEEK)
    for after in 0.1, 0.1, 599.8:
        assert world.tick(due, after=after) == MONDAY - WEEK
    [event] = caught(caplog, "grades.update_failed")
    assert event.fields == {"reason": "database is locked"}
    world.tick(due, after=0.2)
    assert len(caught(caplog, "grades.update_failed")) == 2
    world.weeks.failure = None
    assert world.tick(due, after=599) == MONDAY - WEEK
    assert world.tick(due, after=1.1) == MONDAY
    # The failure is over: the next one is told and waited for anew.
    world.weeks.failure = StorageError("disk is full")
    world.tick(at(MONDAY + 2 * WEEK))
    assert len(caught(caplog, "grades.update_failed")) == 3


def test_an_unexpected_error_is_not_tried_again_at_each_pass(
    world: World, caplog: pytest.LogCaptureFixture
) -> None:
    world.weeks.failure = ZeroDivisionError("invented-secret")
    for _ in range(3):
        world.tick(at(MONDAY + WEEK))
    [event] = caught(caplog, "grades.update_failed")
    assert event.fields == {"reason": "ZeroDivisionError"}


# The start


def test_a_clock_that_was_ahead_is_told_at_the_start_and_once_a_week(
    world: World, caplog: pytest.LogCaptureFixture
) -> None:
    world.tick(at(MONDAY + 3 * WEEK))
    world.tick()
    world.tick()
    assert not caught(caplog, "grades.clock_was_ahead")
    world.now = at(MONDAY + WEEK, 12)  # and MONDAY + 2 * WEEK is turned
    world.updates = world.server()
    world.updates.catch_up()
    [event] = caught(caplog, "grades.clock_was_ahead")
    assert event.fields == {"monday": "2026-11-30"}
    assert caplog.records[-1].levelno == logging.WARNING
    for hours in range(12, 8 * 24):
        world.tick(at(MONDAY + WEEK) + timedelta(hours=hours))
    # The second is of the week that is turned already.
    assert len(caught(caplog, "grades.clock_was_ahead")) == 2
    world.tick(at(MONDAY + 3 * WEEK))
    assert len(caught(caplog, "grades.clock_was_ahead")) == 2


def test_another_weekly_time_is_no_clock_that_was_ahead(
    world: World, caplog: pytest.LogCaptureFixture
) -> None:
    """By the later time the last turn was not due yet."""
    assert world.tick(at(MONDAY + WEEK, 1)) == MONDAY
    world.updates = world.server(WeeklyTime.parse("sunday 23:59"))
    world.updates.catch_up()
    assert world.tick(at(MONDAY + WEEK, 2)) == MONDAY
    assert not caught(caplog, "grades.clock_was_ahead")


def test_three_weeks_off_make_three_turns(world: World, caplog: pytest.LogCaptureFixture) -> None:
    one = world.play("testplayer1", MONDAY, 1600)
    world.now = at(MONDAY + 3 * WEEK, 5)
    world.updates.catch_up()
    assert updated(caplog) == ["2026-11-16", "2026-11-23", "2026-11-30"]
    assert world.score(one) == 900  # 1600, and twice less a quarter


def test_a_restart_repeats_no_turn(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    file = tmp_path / "acb.sqlite"
    with closing(Database(file)) as database:
        world = World(database)
        one = world.play("testplayer1", MONDAY, 1000)
        world.tick(at(MONDAY + WEEK))
    with closing(Database(file)) as database:
        weeks = database.templar_weeks(TemplarRules())
        updates = GradeUpdates(weeks, MIDNIGHT, lambda: at(MONDAY + WEEK, 1))
        updates.catch_up()
        updates.tick(1.0)
        assert database.statistics.of(one)[3, 6] == 1000
    assert updated(caplog) == ["2026-11-16"]


@pytest.mark.parametrize(
    ("time", "marked"),
    [("monday 00:00", MONDAY - WEEK), ("sunday 23:00", MONDAY - 2 * WEEK)],
)
def test_a_new_database_catches_nothing_up(
    time: str, marked: date, caplog: pytest.LogCaptureFixture
) -> None:
    with closing(Database(None)) as database:
        weeks = database.templar_weeks(TemplarRules())
        updates = GradeUpdates(weeks, WeeklyTime.parse(time), lambda: at(MONDAY, 12))
        updates.catch_up()
        updates.tick(1.0)
        assert weeks.last_turned() == marked
    assert not caught(caplog)


def test_a_failure_at_the_start_is_for_the_caller(
    world: World, caplog: pytest.LogCaptureFixture
) -> None:
    world.database._connection.execute("DROP TABLE templar_turns")
    with pytest.raises(StorageError, match="templar_turns"):
        world.updates.catch_up()
    assert not caught(caplog)


def test_another_program_that_was_faster_is_no_failure(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    file = tmp_path / "acb.sqlite"
    with closing(Database(file)) as database:
        world = World(database)

        class Slow(CountingWeeks):
            def turn(self, monday: date) -> dict[int, int] | None:
                with closing(sqlite3.connect(file)) as other, other:
                    other.execute("INSERT INTO templar_turns VALUES (?, 1)", (monday.isoformat(),))
                return super().turn(monday)

        world.weeks = Slow(database._connection, TemplarRules())
        world.updates = world.server()
        assert world.tick(at(MONDAY + WEEK)) == MONDAY
    assert not caught(caplog)
