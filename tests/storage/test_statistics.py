"""What each player has earned: which values are added, and which take the place of others."""

import math
import sqlite3
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path

import pytest

from acb.storage import Database, SinglePlayerValue, StorageError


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


def test_a_match_adds_to_the_starting_experience(database: Database) -> None:
    player = database.players.principal_for("testplayer2", starting_xp=1000)
    database.statistics.record(player, {(1, 1): 250})
    assert database.statistics.of(player) == {(1, 1): 1250}


def test_experience_stops_at_its_highest_value(database: Database, player: int) -> None:
    database.statistics.record(player, {(1, 1): 0xFFFF_FFF0})
    for _ in range(2):
        database.statistics.record(player, {(1, 1): 100})
        assert database.statistics.of(player) == {(1, 1): 0xFFFF_FFFF}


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
