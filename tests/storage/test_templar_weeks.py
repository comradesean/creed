"""The weeks of version 1.05 and the turn from one to the next, with the rules of the game."""

import sqlite3
from collections.abc import Iterator, Mapping
from contextlib import closing
from datetime import UTC, date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from acb.game import ModeGroup, TemplarRules, game_week
from acb.storage import Database, StorageError, WeekOf
from acb.storage.database import _MIGRATIONS
from acb.storage.templar_weeks import GRADES

BEFORE, FIRST, SECOND, THIRD = (date(2026, 11, 9) + timedelta(7 * n) for n in range(4))
NOTHING = dict.fromkeys(range(1, 9), 0)


class World:
    """A database whose weeks begin with FIRST, and invented players."""

    def __init__(self) -> None:
        self.database = Database(None)
        self.weeks = self.database.templar_weeks(TemplarRules())
        self.weeks.begin(BEFORE)
        self.one, self.two, self.three = (
            self.database.players.principal_for(f"testplayer{number}") for number in (1, 2, 3)
        )
        self._best: dict[tuple[int, date], dict[int, int]] = {}

    def play(
        self,
        principal: int,
        monday: date,
        *best: int,
        group: int = 2,
        improved: int = 1,
        now: datetime | None = None,
    ) -> WeekOf:
        """Stores a result of that week as the service does. It comes in the same week, if `now`
        does not say otherwise. `best` are the best matches of the group so far. As the game does,
        it leaves statistic 4 out if the match did not improve them."""
        first = {2: 2, 12: 5, 22: 8}[group]
        known = self._best.setdefault((principal, monday), dict.fromkeys(range(2, 11), 0))
        known |= dict(enumerate(best, first))
        values = {(1, 1): 100, (4, 1): game_week(monday)}
        values |= {(4, part): score for part, score in known.items()}
        for statistic, score in (group, sum(best)), (32, sum(known.values())):
            values |= {(statistic, 1): score, (statistic, 2): 1, (statistic, 3): improved}
        if not improved:
            values = {key: value for key, value in values.items() if key[0] != 4}
        return self.store(principal, values, now or noon(monday + timedelta(2)))

    def store(self, principal: int, values: Mapping[tuple[int, int], int], now: datetime) -> WeekOf:
        with self.database.transaction():
            recorded = self.weeks.record(principal, values, now)
            self.database.statistics.record(principal, recorded.values)
        return recorded.week

    def parts(self, principal: int, statistic: int) -> dict[int, int]:
        of = self.database.statistics.of(principal)
        return {part: value for (each, part), value in of.items() if each == statistic}

    def scores(self, statistic: int = 3) -> list[int]:
        return [
            self.parts(principal, statistic).get(6, 0)
            for principal in (self.one, self.two, self.three)
        ]


def noon(day: date) -> datetime:
    return datetime(day.year, day.month, day.day, 12, tzinfo=UTC)


@pytest.fixture
def world() -> Iterator[World]:
    world = World()
    yield world
    world.database.close()


def test_the_statistics_are_those_of_the_game() -> None:
    assert {each.grade_statistic: each.week_statistic for each in ModeGroup} == GRADES


# A turn


def test_a_turn_writes_what_the_player_and_the_boards_read(world: World) -> None:
    world.play(world.one, FIRST, 300)
    world.play(world.one, FIRST, 300, 200, improved=1)
    world.play(world.one, FIRST, 300, 200, improved=0)
    world.play(world.two, FIRST, 70, 60, 50)
    world.play(world.two, FIRST, 10, group=12)
    assert world.weeks.last_turned() == BEFORE
    assert world.weeks.turn(FIRST) == {3: 2, 13: 1, 23: 0, 33: 2}
    assert world.weeks.last_turned() == FIRST
    one, two = {1: 1, 2: 1, 3: 1, 4: 1, 5: 2}, {1: 2, 2: 8, 3: 1, 4: 1, 5: 2}
    assert world.parts(world.one, 3) == one | {6: 500, 7: 3, 8: 2}
    assert world.parts(world.one, 33) == one | {6: 500, 7: 3, 8: 2}
    assert world.parts(world.two, 3) == two | {6: 180, 7: 1, 8: 1}
    assert world.parts(world.two, 13) == {1: 1, 2: 1, 3: 1, 4: 1, 5: 1, 6: 10, 7: 1, 8: 1}
    assert world.parts(world.two, 33) == two | {6: 190, 7: 2, 8: 2}
    assert world.parts(world.three, 33) == {}
    board = world.database.leaderboards.board(3, 1)
    assert {each.name: dict(each.values) for each in board} == {
        "testplayer1": {1: 1, 6: 500, 2: 1, 7: 3},
        "testplayer2": {1: 2, 6: 180, 2: 8, 7: 1},
    }


def test_a_player_without_a_match_sinks_by_a_quarter(world: World) -> None:
    world.play(world.one, FIRST, 402)
    world.play(world.two, FIRST, 350)
    world.weeks.turn(FIRST)
    world.play(world.two, SECOND, 50)
    world.weeks.turn(SECOND)
    assert world.scores() == [301, 312, 0]  # the quarter of 402 is 100.5, and rounded up
    assert world.scores(33) == [301, 312, 0]
    assert world.parts(world.one, 3) == {1: 2, 2: 8, 3: 1, 4: 1, 5: 2, 6: 301, 7: 0, 8: 0}


def test_who_falls_out_of_a_pyramid_gets_zeros(world: World) -> None:
    """Of a score of 1 the quarter is 0, so by the rules nobody falls to 0. Another rule could."""

    class Forgetful(TemplarRules):
        def turn(
            self,
            scores: Mapping[int, Mapping[int, int]],
            week: Mapping[int, Mapping[int, tuple[int, int, int]]],
        ) -> dict[int, dict[int, dict[int, int]]]:
            return super().turn({}, week)

    world.play(world.one, FIRST, 400)
    world.play(world.two, FIRST, 300)
    world.weeks.turn(FIRST)
    world.play(world.two, SECOND, 50)
    assert world.database.templar_weeks(Forgetful()).turn(SECOND) == {3: 1, 13: 0, 23: 0, 33: 1}
    assert world.parts(world.one, 3) == world.parts(world.one, 33) == NOTHING
    assert world.scores() == [0, 50, 0]


def test_who_plays_only_version_1_0_is_in_no_pyramid(world: World) -> None:
    values = {(1, 1): 100, (10, 2): 500, (11, 2): 700}
    assert world.store(world.one, values, noon(FIRST)) is WeekOf.NONE
    assert world.weeks.turn(FIRST) == {3: 0, 13: 0, 23: 0, 33: 0}
    assert world.database.statistics.of(world.one) == values
    assert world.database.leaderboards.board(33, 1) == []


def test_a_week_is_turned_once(world: World) -> None:
    world.play(world.one, FIRST, 400)
    assert world.weeks.turn(FIRST) is not None
    before = world.database.statistics.of(world.one)
    assert world.weeks.turn(FIRST) is None
    assert world.weeks.turn(BEFORE) is None
    assert world.database.statistics.of(world.one) == before
    assert world.weeks.last_turned() == FIRST


def test_missed_weeks_are_turned_one_by_one(world: World) -> None:
    world.play(world.one, FIRST, 400)
    world.play(world.two, THIRD, 90)
    for later in SECOND, THIRD:
        with pytest.raises(ValueError, match=f"{FIRST} has to be turned"):
            world.weeks.turn(later)
    assert world.scores() == [0, 0, 0]
    assert [world.weeks.turn(monday) for monday in (FIRST, SECOND, THIRD)] == [
        {3: 1, 13: 0, 23: 0, 33: 1},
        {3: 1, 13: 0, 23: 0, 33: 1},
        {3: 2, 13: 0, 23: 0, 33: 2},
    ]
    assert world.scores() == [225, 90, 0]


def test_a_day_that_is_no_monday_is_refused(world: World) -> None:
    for call in world.weeks.turn, world.weeks.begin:
        with pytest.raises(ValueError, match="no Monday"):
            call(FIRST + timedelta(1))


def test_the_weeks_have_one_beginning() -> None:
    with closing(Database(None)) as database:
        weeks = database.templar_weeks(TemplarRules())
        assert weeks.last_turned() is None
        with pytest.raises(ValueError, match="no week"):
            weeks.turn(FIRST)
        weeks.begin(FIRST)
        assert weeks.last_turned() == FIRST
        assert weeks.turn(FIRST) is None
        with pytest.raises(ValueError, match="already"):
            weeks.begin(SECOND)
        assert weeks.last_turned() == FIRST


def test_the_beginning_can_move_until_grades_are_made(world: World) -> None:
    assert world.weeks.last_turned() == BEFORE
    assert world.weeks.begin_again(FIRST)
    assert world.weeks.last_turned() == FIRST
    assert world.weeks.begin_again(BEFORE)
    world.play(world.one, FIRST, 400)
    assert world.weeks.turn(FIRST) == {3: 1, 13: 0, 23: 0, 33: 1}
    assert not world.weeks.begin_again(BEFORE)
    assert world.weeks.last_turned() == FIRST
    with pytest.raises(ValueError, match="no Monday"):
        world.weeks.begin_again(FIRST + timedelta(1))


@pytest.mark.parametrize("statement", ["UPDATE OF value ON statistics", "INSERT ON templar_turns"])
def test_an_error_half_way_leaves_the_old_grades(world: World, statement: str) -> None:
    """The first fails when a second player has got a new grade, the other at the end."""
    world.play(world.one, FIRST, 400)
    world.play(world.two, FIRST, 300)
    world.weeks.turn(FIRST)
    world.play(world.two, SECOND, 500)

    def everything() -> list[object]:
        return [
            world.database._connection.execute(f"SELECT * FROM {table}").fetchall()
            for table in ("statistics", "templar_weeks", "templar_turns")
        ]

    before = everything()
    when = "" if "turns" in statement else f"WHEN new.principal = {world.two}"
    world.database._connection.execute(
        f"CREATE TRIGGER broken BEFORE {statement} {when}"
        " BEGIN SELECT raise(ABORT, 'invented'); END"
    )
    with pytest.raises(StorageError, match="invented"):
        world.weeks.turn(SECOND)
    assert everything() == before
    world.database._connection.execute("DROP TRIGGER broken")
    assert world.weeks.turn(SECOND) is not None
    assert world.scores() == [300, 725, 0]


def test_only_weeks_before_the_last_turn_are_removed(world: World) -> None:
    for monday in FIRST, SECOND, THIRD:
        world.play(world.one, monday, 10)
    world.weeks.turn(FIRST)
    world.weeks.turn(SECOND)
    kept = world.database._connection.execute("SELECT DISTINCT monday FROM templar_weeks")
    assert kept.fetchall() == [(SECOND.isoformat(),), (THIRD.isoformat(),)]


# The week of a result


def test_a_result_that_comes_after_midnight_counts_for_its_own_week(world: World) -> None:
    world.play(world.one, FIRST, 400)
    late = datetime.combine(SECOND, datetime.min.time(), UTC)
    assert world.play(world.one, FIRST, 400, 100, now=late) is WeekOf.OPEN
    world.weeks.turn(FIRST)
    assert world.scores() == [500, 0, 0]


def test_the_day_is_that_of_utc(world: World) -> None:
    east = timezone(timedelta(hours=9))
    now = datetime(THIRD.year, THIRD.month, THIRD.day, 8, tzinfo=east)  # still SECOND in UTC
    assert world.play(world.one, FIRST, 400, now=now) is WeekOf.OPEN


@pytest.mark.parametrize("days", [-1, 14])
def test_a_result_of_no_near_week_is_stored_but_counts_for_none(world: World, days: int) -> None:
    now = noon(FIRST + timedelta(days))
    assert world.play(world.one, FIRST, 400, now=now) is WeekOf.UNKNOWN
    assert world.parts(world.one, 2) == {1: 400, 2: 1, 3: 1}
    assert world.parts(world.one, 4)[2] == 400
    assert world.weeks.turn(FIRST) == {3: 0, 13: 0, 23: 0, 33: 0}


@pytest.mark.parametrize("newest", [SECOND, THIRD])
def test_a_result_of_no_near_week_does_not_spoil_a_near_one(world: World, newest: date) -> None:
    """The game would build its next best three on what it reads."""
    world.play(world.one, newest, 50)
    before = world.database.statistics.of(world.one)
    now = noon(THIRD)
    assert world.play(world.one, BEFORE, 900, now=now) is WeekOf.UNKNOWN
    assert world.database.statistics.of(world.one) == before | {(1, 1): 200}


def test_a_result_of_no_near_week_is_stored_over_an_old_one(world: World) -> None:
    world.play(world.one, FIRST, 50)
    world.play(world.one, BEFORE, 900, now=noon(THIRD))
    assert world.parts(world.one, 2) == {1: 900, 2: 2, 3: 2}
    assert world.parts(world.one, 4)[2] == 900


@pytest.mark.parametrize("after", [150, 60])
def test_a_number_that_changes_within_the_week_is_that_week(after: int) -> None:
    """2032 begins on a Thursday, and with it the game's week 2, after three days of week 1."""
    monday = date(2031, 12, 29)
    assert [game_week(monday + timedelta(day)) for day in (0, 3)] == [1, 2]
    with closing(Database(None)) as database:
        weeks = database.templar_weeks(TemplarRules())
        weeks.begin(monday - timedelta(7))
        player = database.players.principal_for("testplayer1")
        for number, score in (1, 100), (2, after):
            values = {(4, 1): number, (4, 2): score, (32, 2): 1}
            recorded = weeks.record(player, values, noon(monday + timedelta(4)))
            assert (recorded.week, recorded.values) == (WeekOf.OPEN, values)
            database.statistics.record(player, recorded.values)
        weeks.turn(monday)
        assert database.statistics.value_of(player, 33, 6) == max(100, after)
        assert database.statistics.value_of(player, 33, 7) == 2


def test_the_score_of_a_week_never_goes_down(world: World) -> None:
    world.play(world.one, FIRST, 500, 400)
    world.play(world.one, FIRST, 30, group=12)
    lower = {(1, 1): 100, (4, 1): game_week(FIRST), (4, 2): 500, (4, 3): 0, (4, 5): 70}
    lower |= {(2, 1): 500, (2, 2): 1, (12, 1): 70, (32, 1): 570, (32, 2): 1}
    assert world.store(world.one, lower, noon(FIRST)) is WeekOf.OPEN
    # What the game reads has the higher of each group too, or it would go on from the lower.
    best = world.parts(world.one, 4)
    assert (best[2], best[3], best[5]) == (500, 400, 70)
    assert [world.parts(world.one, each)[1] for each in (2, 12, 32)] == [900, 70, 970]
    assert world.parts(world.one, 32)[2] == 3
    rows = world.database._connection.execute(
        "SELECT statistic, score FROM templar_weeks ORDER BY statistic"
    )
    assert rows.fetchall() == [(2, 900), (12, 70), (22, 0), (32, 970)]
    world.weeks.turn(FIRST)
    assert (world.scores()[0], world.scores(13)[0], world.scores(33)[0]) == (900, 70, 970)


def test_a_late_match_without_improvement_leaves_the_scores(world: World) -> None:
    world.play(world.one, FIRST, 500, 400)
    late = {(2, 1): 500, (2, 2): 1, (2, 3): 0, (32, 1): 500, (32, 2): 1, (32, 3): 0}
    assert world.store(world.one, late, noon(FIRST)) is WeekOf.OPEN
    for statistic in 2, 32:
        assert world.parts(world.one, statistic) == {1: 900, 2: 2, 3: 1}


def test_the_kept_scores_stop_at_the_highest_value(world: World) -> None:
    """Nine matches of the highest that is not negative are more than a value holds."""
    for group in 2, 12, 22:
        world.play(world.one, FIRST, *[0x7FFF_FFFF] * 3, group=group)
    lower = {(4, 1): game_week(FIRST), (4, 2): 5, (2, 1): 5, (32, 1): 5}
    assert world.store(world.one, lower, noon(FIRST)) is WeekOf.OPEN
    assert world.parts(world.one, 4)[2] == 0x7FFF_FFFF
    assert [world.parts(world.one, each)[1] for each in (2, 32)] == [0xFFFF_FFFF] * 2


@pytest.mark.parametrize(
    "first",
    [
        {(2, 1): 0, (2, 2): 1, (32, 1): 0, (32, 2): 1},
        {(4, 1): game_week(FIRST), (2, 1): 0, (2, 2): 1, (32, 1): 0, (32, 2): 1},
    ],
    ids=["without statistic 4", "with 0 points"],
)
def test_the_same_week_of_an_earlier_year_is_not_kept(
    world: World, first: Mapping[tuple[int, int], int]
) -> None:
    """The game stores the number of the week and no year."""
    old = {(4, 1): game_week(FIRST), (4, 2): 9000, (2, 1): 9000, (32, 1): 9000}
    world.database.statistics.record(world.one, old)
    world.store(world.one, first, noon(FIRST))
    new = {(4, 1): game_week(FIRST), (4, 2): 100, (2, 1): 100, (32, 1): 100}
    assert world.store(world.one, new, noon(FIRST)) is WeekOf.OPEN
    assert world.parts(world.one, 4)[2] == 100
    assert [world.parts(world.one, each)[1] for each in (2, 32)] == [100, 100]
    world.weeks.turn(FIRST)
    assert world.scores() == world.scores(33) == [100, 0, 0]


def test_a_negative_match_counts_as_0(world: World) -> None:
    world.play(world.one, FIRST, 0xFFFF_FFFF, 7, 0x7FFF_FFFF)
    world.weeks.turn(FIRST)
    assert world.scores() == [0x8000_0006, 0, 0]


# One week in the statistics


def test_the_first_result_of_a_new_week_begins_the_counts(world: World) -> None:
    world.play(world.one, FIRST, 400)
    world.play(world.one, FIRST, 30, group=12)
    world.play(world.two, FIRST, 400)
    world.play(world.one, SECOND, 50)
    assert world.parts(world.one, 2) == {1: 50, 2: 1, 3: 1}
    # Also those of a group without a match in the new week.
    assert world.parts(world.one, 12) == {1: 30, 2: 0, 3: 0}
    assert world.parts(world.one, 32) == {1: 50, 2: 1, 3: 1}
    assert world.parts(world.two, 2) == {1: 400, 2: 1, 3: 1}
    world.play(world.one, SECOND, 50, 60)
    assert world.parts(world.one, 2) == {1: 110, 2: 2, 3: 2}


def test_a_turn_ends_the_counts_of_who_has_not_played_since(world: World) -> None:
    world.play(world.one, FIRST, 400)
    world.play(world.two, FIRST, 300)
    world.play(world.two, SECOND, 50)
    world.weeks.turn(FIRST)
    assert world.parts(world.one, 2) == {1: 400, 2: 0, 3: 0}
    assert world.parts(world.one, 32) == {1: 400, 2: 0, 3: 0}
    assert world.parts(world.two, 2) == {1: 50, 2: 1, 3: 1}
    assert [world.parts(each, 3)[7] for each in (world.one, world.two)] == [1, 1]
    assert world.database.statistics.value_of(world.one, 1, 1) == 100


def test_the_old_week_does_not_spoil_the_new_one(world: World) -> None:
    world.play(world.one, SECOND, 50)
    new = world.database.statistics.of(world.one)
    now = noon(SECOND + timedelta(2))
    assert world.play(world.one, FIRST, 400, now=now) is WeekOf.OPEN
    assert world.database.statistics.of(world.one) == new | {(1, 1): 200}
    world.weeks.turn(FIRST)
    assert world.scores() == [400, 0, 0]
    assert world.play(world.one, FIRST, 999, now=now) is WeekOf.TURNED
    stored = world.database.statistics.of(world.one)
    assert {key: stored[key] for key in new} == new | {(1, 1): 300}
    world.weeks.turn(SECOND)
    assert world.scores() == [350, 0, 0]


def test_a_result_after_the_turn_changes_no_week_and_no_grade(world: World) -> None:
    world.play(world.one, FIRST, 400)
    world.weeks.turn(FIRST)
    before = world.database.statistics.of(world.one)
    now = noon(SECOND)
    assert world.play(world.one, FIRST, 400, 90, now=now) is WeekOf.TURNED
    changed = {(1, 1): 200, (2, 1): 490, (32, 1): 490, (4, 3): 90}
    assert world.database.statistics.of(world.one) == before | changed
    world.weeks.turn(SECOND)
    assert world.scores() == [300, 0, 0]


def test_a_week_that_cannot_be_stored_takes_the_result_with_it(world: World) -> None:
    before = world.database.statistics.of(world.one)
    world.database._connection.execute("DROP TABLE templar_weeks")
    with pytest.raises(StorageError):
        world.play(world.one, FIRST, 400)
    assert world.database.statistics.of(world.one) == before


# A match that did not improve the best three


def test_a_match_without_improvement_counts_as_a_session(world: World) -> None:
    world.play(world.one, FIRST, 400)
    assert world.play(world.one, FIRST, 400, improved=0) is WeekOf.OPEN
    assert world.parts(world.one, 2) == {1: 400, 2: 2, 3: 1}
    world.weeks.turn(FIRST)
    for statistic in 3, 33:
        parts = world.parts(world.one, statistic)
        assert (parts[6], parts[7], parts[8]) == (400, 2, 1)


def test_a_new_week_can_begin_without_improvement(world: World) -> None:
    world.play(world.one, FIRST, 400)
    world.play(world.one, FIRST, 400, 30)
    assert world.play(world.one, SECOND, improved=0) is WeekOf.OPEN
    assert world.parts(world.one, 2) == {1: 0, 2: 1, 3: 0}
    assert world.parts(world.one, 4)[2] == 400  # still of the old week
    world.weeks.turn(FIRST)
    assert world.scores() == [430, 0, 0]
    assert world.parts(world.one, 2) == {1: 0, 2: 1, 3: 0}
    world.play(world.one, SECOND, 50)
    assert world.parts(world.one, 2) == {1: 50, 2: 2, 3: 1}
    world.weeks.turn(SECOND)
    assert world.scores() == [430 - 108 + 50, 0, 0]
    assert world.parts(world.one, 3)[7] == 2


def test_a_week_without_any_improvement_brings_no_score(world: World) -> None:
    world.play(world.one, FIRST, 400)
    world.weeks.turn(FIRST)
    world.play(world.one, SECOND, improved=0)
    assert world.parts(world.one, 32) == {1: 0, 2: 1, 3: 0}
    world.weeks.turn(SECOND)
    assert world.scores() == world.scores(33) == [300, 0, 0]
    assert [world.parts(world.one, 3)[part] for part in (7, 8)] == [1, 0]


# A database of before


def test_a_database_with_progress_of_1_0_loses_nothing(tmp_path: Path) -> None:
    path = tmp_path / "acb.sqlite"
    with closing(sqlite3.connect(path, autocommit=True)) as raw:
        for statement in (each for release in _MIGRATIONS[:3] for each in release):
            raw.execute(statement)
        raw.execute("INSERT INTO players (name, first_seen) VALUES ('testplayer1', 5)")
        raw.executemany(
            "INSERT INTO statistics VALUES (65536, ?, ?, ?, 7)",
            [(1, 1, 1250), (10, 2, 500), (11, 2, 700)],
        )
        raw.execute("INSERT INTO privileges VALUES (65536, 1000, 7)")
        raw.execute("PRAGMA user_version = 3")
        tables = ["players", "statistics", "privileges"]
        before = [raw.execute(f"SELECT * FROM {table}").fetchall() for table in tables]
    with closing(Database(path)) as database:
        weeks = database.templar_weeks(TemplarRules())
        assert weeks.last_turned() is None
        weeks.begin(BEFORE)
        weeks.turn(FIRST)
    with closing(Database(path)) as database:
        assert database.templar_weeks(TemplarRules()).last_turned() == FIRST
    with closing(sqlite3.connect(path)) as raw:
        assert [raw.execute(f"SELECT * FROM {table}").fetchall() for table in tables] == before
