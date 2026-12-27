"""What each player has earned: which values are added, and which take the place of others."""

import math
import sqlite3
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path

import pytest

from acb.storage import Database, SinglePlayerValue, StorageError
from acb.storage.statistics import MOST_STATISTICS


@pytest.fixture
def file(tmp_path: Path) -> Path:
    return tmp_path / "acb.sqlite"


@pytest.fixture
def database(file: Path) -> Iterator[Database]:
    database = Database(file)
    yield database
    database.close()


@pytest.fixture
def player(database: Database) -> int:
    return database.players.principal_for("testplayer1")


def test_experience_is_added_and_the_rest_replaced(database: Database, player: int) -> None:
    other = database.players.principal_for("testplayer2", starting_xp=5)
    database.statistics.record(player, {(1, 1): 1000, (2, 1): 7, (2, 2): 9})
    database.statistics.record(player, {(1, 1): 250, (2, 1): 8})
    assert database.statistics.of(player) == {(1, 1): 1250, (2, 1): 8, (2, 2): 9}
    assert database.statistics.of(other) == {(1, 1): 5}


def test_every_part_of_statistic_1_is_added(database: Database, player: int) -> None:
    for _ in range(2):
        database.statistics.record(player, {(1, 1): 3, (1, 2): 4, (11, 1): 5})
    assert database.statistics.of(player) == {(1, 1): 6, (1, 2): 8, (11, 1): 5}


@pytest.mark.parametrize("statistic", [2, 12, 22, 32])
def test_the_matches_of_a_week_are_added_and_its_score_replaced(
    database: Database, player: int, statistic: int
) -> None:
    for score, improved in (500, 1), (700, 1), (700, 0):
        match = {1: score, 2: 1, 3: improved, 4: score}
        database.statistics.record(player, {(statistic, n): v for n, v in match.items()})
    assert database.statistics.of(player) == {
        (statistic, 1): 700,
        (statistic, 2): 3,
        (statistic, 3): 2,
        (statistic, 4): 700,
    }


@pytest.mark.parametrize("statistic", [3, 4, 10, 11, 13, 23, 33])
def test_the_same_parts_of_other_statistics_are_replaced(
    database: Database, player: int, statistic: int
) -> None:
    for value in 5, 6:
        database.statistics.record(player, {(statistic, 2): value, (statistic, 3): value})
    assert database.statistics.of(player) == {(statistic, 2): 6, (statistic, 3): 6}


def test_a_match_adds_to_the_starting_experience(database: Database) -> None:
    player = database.players.principal_for("testplayer2", starting_xp=1000)
    database.statistics.record(player, {(1, 1): 250})
    assert database.statistics.of(player) == {(1, 1): 1250}


@pytest.mark.parametrize("key", [(1, 1), (2, 2), (32, 3)])
def test_a_sum_stops_at_its_highest_value(
    database: Database, player: int, key: tuple[int, int]
) -> None:
    database.statistics.record(player, {key: 0xFFFF_FFF0})
    for _ in range(2):
        database.statistics.record(player, {key: 100})
        assert database.statistics.of(player) == {key: 0xFFFF_FFFF}


def test_a_result_is_kept_whole_or_not_at_all(database: Database, player: int) -> None:
    database.statistics.record(player, {(1, 1): 1000, (2, 1): 7})
    with pytest.raises(OverflowError):
        database.statistics.record(player, {(1, 1): 250, (2, 1): 1 << 64})
    assert database.statistics.of(player) == {(1, 1): 1000, (2, 1): 7}


def test_nothing_is_kept_for_a_number_that_no_player_has(database: Database) -> None:
    with pytest.raises(StorageError):
        database.statistics.record(105, {(1, 1): 250})
    with pytest.raises(StorageError):
        database.statistics.record_single_player(105, 1, [value(1)])


def test_one_value_is_read_by_player_statistic_and_part(database: Database, player: int) -> None:
    other = database.players.principal_for("testplayer2")
    database.statistics.record(player, {(1, 1): 1000, (2, 1): 7, (2, 2): 0xFFFF_FFFF})
    database.statistics.record(other, {(2, 1): 8, (3, 1): 9})
    value_of = database.statistics.value_of
    assert [value_of(player, 1, 1), value_of(player, 2, 1), value_of(player, 2, 2)] == [
        1000,
        7,
        0xFFFF_FFFF,
    ]
    assert value_of(other, 2, 1) == 8
    # What is not recorded: a part, a statistic, a player.
    assert value_of(player, 2, 3) == value_of(player, 3, 1) == value_of(105, 1, 1) == 0


def value(
    property_id: int, value_int: int = 0, value_text: str = "", value_real: float = 0.0
) -> SinglePlayerValue:
    return SinglePlayerValue(property_id, value_int, value_text, value_real, 1, 2)


def rows(file: Path) -> list[tuple[object, ...]]:
    with closing(sqlite3.connect(file)) as raw:
        return raw.execute(
            "SELECT principal, board, property, value_int, value_text, value_real, type_value,"
            " write_policy FROM single_player_statistics ORDER BY principal, board, property"
        ).fetchall()


def test_single_player_values_take_the_place_of_earlier_ones(
    database: Database, player: int, file: Path
) -> None:
    record = database.statistics.record_single_player
    record(player, 1, [value(1, 5, "a", 0.5), value(-2, -6)])
    record(player, 2, [value(1, 7)])
    record(player, 1, [value(1, 4), SinglePlayerValue(3, 0, "", 2.5, 3, 0)])
    assert rows(file) == [
        (player, 1, -2, -6, "", 0.0, 1, 2),
        (player, 1, 1, 4, "", 0.0, 1, 2),
        (player, 1, 3, 0, "", 2.5, 3, 0),
        (player, 2, 1, 7, "", 0.0, 1, 2),
    ]


def test_a_value_that_is_no_number_is_kept_as_0(
    database: Database, player: int, file: Path
) -> None:
    """SQLite takes a NaN for NULL, which would lose the whole report."""
    database.statistics.record_single_player(
        player, 1, [value(1, 5, value_real=math.nan), value(2, value_real=math.inf)]
    )
    assert [(row[3], row[5]) for row in rows(file)] == [(5, 0.0), (0, math.inf)]


def test_a_single_player_report_is_kept_whole_or_not_at_all(
    database: Database, player: int, file: Path
) -> None:
    with pytest.raises(OverflowError):
        database.statistics.record_single_player(player, 1, [value(1), value(2, 1 << 64)])
    assert rows(file) == []


# The limit


def many(first: int, count: int) -> dict[tuple[int, int], int]:
    return {(1000 + n // 256, n % 256): n for n in range(first, first + count)}


def test_too_many_statistics_keep_the_known_ones(database: Database, player: int) -> None:
    other = database.players.principal_for("testplayer2")
    statistics = database.statistics
    assert MOST_STATISTICS == 5000
    assert statistics.record(player, {(1, 1): 1000} | many(0, 4997)) == set()
    assert statistics.count(player) == 4998
    # The first two of the new ones still fit. The known ones count, wherever they are.
    report = {(2, 1): 1, (1, 1): 250, (2, 2): 2, (2, 3): 3, (1000, 7): 70, (2, 4): 4}
    assert statistics.record(player, report) == {(2, 3), (2, 4)}
    kept = statistics.of(player)
    assert len(kept) == statistics.count(player) == 5000
    assert (kept[1, 1], kept[1000, 7], kept[2, 1], kept[2, 2]) == (1250, 70, 1, 2)
    assert statistics.record(player, {(2, 5): 5, (1, 1): 1}) == {(2, 5)}
    assert statistics.of(player) == kept | {(1, 1): 1251}
    # Neither another player nor the other table is touched.
    assert statistics.record(other, {(2, 5): 5}) == set()
    assert statistics.record_single_player(player, 1, [value(1)]) == 0


def test_too_many_single_player_values_keep_the_known_ones(
    database: Database, player: int, file: Path
) -> None:
    statistics = database.statistics
    for board in range(1, 21):
        size = 250 if board < 20 else 248
        assert statistics.record_single_player(player, board, [value(n) for n in range(size)]) == 0
    assert statistics.count_single_player(player) == 4998
    report = [value(500, 1), value(3, 33), value(501, 2), value(502, 3), value(4, 44)]
    assert statistics.record_single_player(player, 1, report) == 1
    assert statistics.count_single_player(player) == len(rows(file)) == 5000
    kept = {(board, number): found for _, board, number, found, *_ in rows(file)}
    assert (kept[1, 3], kept[1, 4], kept[1, 500], kept[1, 501]) == (33, 44, 1, 2)
    assert (1, 502) not in kept
    # On another board it is another value.
    assert statistics.record_single_player(player, 99, [value(3)]) == 1
    assert statistics.record(player, {(2, 1): 1}) == set()


def test_who_has_more_than_the_limit_loses_nothing(database: Database, player: int) -> None:
    """From before there was one."""
    database._connection.execute(
        "WITH RECURSIVE n (n) AS (SELECT 0 UNION ALL SELECT n + 1 FROM n WHERE n < 5999)"
        " INSERT INTO statistics SELECT ?, 1000 + n / 256, n % 256, n, 0 FROM n",
        (player,),
    )
    assert database.statistics.record(player, {(1000, 0): 5, (2, 1): 7}) == {(2, 1)}
    assert database.statistics.of(player) == many(0, 6000) | {(1000, 0): 5}


def test_the_primary_key_finds_what_a_player_has(database: Database) -> None:
    for table in "statistics", "single_player_statistics":
        [(*_, plan)] = database._connection.execute(
            f"EXPLAIN QUERY PLAN SELECT count(*) FROM {table} WHERE principal = 1"
        ).fetchall()
        assert plan == f"SEARCH {table} USING PRIMARY KEY (principal=?)"
