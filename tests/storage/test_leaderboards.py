"""Who is on a leaderboard, in which order, and with which values."""

from collections.abc import Iterator

import pytest

from acb.storage import Database, Standing, StorageError


@pytest.fixture
def database() -> Iterator[Database]:
    database = Database(None)
    yield database
    database.close()


def record(database: Database, number: int, parts: dict[int, int], statistic: int = 11) -> int:
    """Stores these parts for a player, and returns their principal."""
    principal = database.players.principal_for(f"testplayer{number}")
    values = {(statistic, part): value for part, value in parts.items()}
    database.statistics.record(principal, values)
    return principal


def ranked(database: Database, part: int, statistic: int = 11) -> list[tuple[str, int, int]]:
    board = database.leaderboards.board(statistic, part)
    return [(each.name, each.rank, each.values[part]) for each in board]


def test_the_order_is_by_value_then_by_principal(database: Database) -> None:
    for number, score in enumerate([30, 0xFFFF_FFFF, 10, 30, 0x8000_0000, 30], 1):
        record(database, number, {2: score})
    assert ranked(database, 2) == [
        ("testplayer2", 1, 0xFFFF_FFFF),
        ("testplayer5", 2, 0x8000_0000),
        ("testplayer1", 3, 30),
        ("testplayer4", 4, 30),
        ("testplayer6", 5, 30),
        ("testplayer3", 6, 10),
    ]


def test_a_standing_has_the_columns_of_the_board(database: Database) -> None:
    principal = record(database, 1, {2: 1200, 5: 4, 13: 8})
    assert database.leaderboards.board(11, 2) == [
        Standing(principal, "testplayer1", 1, {2: 1200, 1: 0, 3: 30000})
    ]


def test_a_derived_part_is_calculated_not_read(database: Database) -> None:
    record(database, 1, {3: 1, 2: 1, 5: 3})
    record(database, 2, {3: 9999, 2: 1, 5: 4})
    assert ranked(database, 3) == [("testplayer1", 1, 33), ("testplayer2", 2, 25)]
    # As a column of another board too.
    assert [each.values[3] for each in database.leaderboards.board(11, 2)] == [33, 25]


@pytest.mark.parametrize(
    ("part", "of", "by"),
    [
        (3, 2, 5),
        (10, 9, 5),
        (12, 13, 14),
        (16, 13, 5),
        (18, 17, 5),
        (25, 23, 24),
        (28, 26, 27),
    ],
)
def test_the_ratios_are_in_hundredths(database: Database, part: int, of: int, by: int) -> None:
    record(database, 1, {of: 2, by: 3})
    record(database, 2, {of: 1, by: 200})  # exactly half is rounded up
    record(database, 3, {of: 5})
    record(database, 4, {of: 5, by: 0})
    record(database, 5, {of: 0xFFFF_FFFF, by: 1})
    assert ranked(database, part) == [
        ("testplayer5", 1, 0xFFFF_FFFF),
        ("testplayer1", 2, 67),
        ("testplayer2", 3, 1),
        ("testplayer3", 4, 0),
        ("testplayer4", 5, 0),
    ]


def test_the_score_of_a_kill_is_a_plain_average(database: Database) -> None:
    record(database, 1, {11: 5, 13: 2})
    record(database, 2, {11: 4, 13: 3})
    record(database, 3, {11: 4})
    assert [value for _, _, value in ranked(database, 22)] == [3, 1, 0]


def test_a_player_without_the_ranked_part_is_on_the_board(database: Database) -> None:
    record(database, 1, {19: 4})
    record(database, 2, {2: 1})
    record(database, 3, {2: 5}, statistic=10)
    database.players.principal_for("testplayer4")
    assert ranked(database, 2) == [("testplayer2", 1, 1), ("testplayer1", 2, 0)]


def test_nobody_is_on_an_empty_board(database: Database) -> None:
    database.players.principal_for("testplayer1")
    assert database.leaderboards.board(11, 2) == []


def test_a_board_of_a_closed_database_is_an_error(database: Database) -> None:
    database.close()
    with pytest.raises(StorageError):
        database.leaderboards.board(11, 2)
