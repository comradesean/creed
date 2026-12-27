"""Who is on a leaderboard, in which order, and with which values."""

import time
from collections.abc import Iterator

import pytest

from acb.storage import ChallengeRank, Database, Standing, StorageError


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


# The templar grades


GRADE_BOARDS = [3, 13, 23, 33]


@pytest.mark.parametrize("statistic", GRADE_BOARDS)
def test_the_lowest_position_leads_a_grade_board(database: Database, statistic: int) -> None:
    for number, position in enumerate([4, 1, 2, 10, 2], 1):
        record(database, number, {1: position, 2: 3}, statistic)
    assert ranked(database, 1, statistic) == [
        ("testplayer2", 1, 1),
        ("testplayer3", 2, 2),
        ("testplayer5", 3, 2),
        ("testplayer1", 4, 4),
        ("testplayer4", 5, 10),
    ]


def test_a_standing_with_a_grade_has_the_columns_of_the_board(database: Database) -> None:
    parts = {1: 1, 2: 2, 3: 3, 4: 4, 5: 5, 6: 600, 7: 7, 8: 8}
    principal = record(database, 1, parts, statistic=3)
    assert database.leaderboards.board(3, 1) == [
        Standing(principal, "testplayer1", 1, {1: 1, 6: 600, 2: 2, 7: 7})
    ]


@pytest.mark.parametrize("statistic", GRADE_BOARDS)
def test_who_has_no_grade_is_not_on_a_grade_board(database: Database, statistic: int) -> None:
    record(database, 1, dict.fromkeys(range(1, 9), 0), statistic)  # had one before
    record(database, 2, {1: 1, 6: 900}, statistic)
    record(database, 3, {1: 1, 2: 1}, statistic + 1)
    assert database.leaderboards.board(statistic, 1) == []
    record(database, 4, {1: 7, 2: 10}, statistic)
    assert ranked(database, 1, statistic) == [("testplayer4", 1, 7)]


@pytest.mark.parametrize(("statistic", "part"), [(3, 6), (33, 2), (11, 1), (1, 1), (2, 1)])
def test_only_the_positions_of_grades_are_ranked_upwards(
    database: Database, statistic: int, part: int
) -> None:
    record(database, 1, {part: 5}, statistic)
    record(database, 2, {part: 9, 1: 9}, statistic)
    record(database, 3, {8: 1}, statistic)
    assert ranked(database, part, statistic) == [
        ("testplayer2", 1, 9),
        ("testplayer1", 2, 5),
        ("testplayer3", 3, 0),
    ]


# The single-player challenges


def submit(database: Database, number: int, score: int, mission: int = 7) -> int:
    principal = database.players.principal_for(f"testplayer{number}")
    database.leaderboards.submit(principal, mission, score, friends=0)
    return principal


def challenge(database: Database, mission: int = 7) -> list[tuple[str, int, int]]:
    board = database.leaderboards.challenge(mission)
    return [(each.name, each.rank, each.score) for each in board]


def test_a_timed_challenge_has_each_player_once_with_the_lowest_value(database: Database) -> None:
    slow = submit(database, 1, 9000)
    submit(database, 1, 5000)
    submit(database, 1, 7000)
    fast = submit(database, 2, 3000)
    assert database.leaderboards.challenge(7) == [
        ChallengeRank(fast, "testplayer2", 1, 3000),
        ChallengeRank(slow, "testplayer1", 2, 5000),
    ]


def test_boards_from_100_up_are_ranked_by_points(database: Database) -> None:
    for mission in 99, 100:
        for number, score in (1, 50), (2, 90), (1, 70), (2, 30), (3, 60), (1, 40):
            submit(database, number, score, mission)
    assert challenge(database, 99) == [
        ("testplayer2", 1, 30),
        ("testplayer1", 2, 40),
        ("testplayer3", 3, 60),
    ]
    assert challenge(database, 100) == [
        ("testplayer2", 1, 90),
        ("testplayer1", 2, 70),
        ("testplayer3", 3, 60),
    ]


@pytest.mark.parametrize("mission", [7, 103])
def test_of_equal_values_the_first_is_ahead(database: Database, mission: int) -> None:
    for name in "testplayer1", "testplayer2", "testplayer3":
        database.players.principal_for(name)
    for number in 3, 1, 2:
        submit(database, number, 4000, mission)
    # To set it again changes nothing.
    submit(database, 3, 4000, mission)
    assert challenge(database, mission) == [
        ("testplayer3", 1, 4000),
        ("testplayer1", 2, 4000),
        ("testplayer2", 3, 4000),
    ]


@pytest.mark.parametrize(("mission", "worse"), [(7, 9000), (103, 1000)])
def test_a_better_score_set_later_does_not_win_a_tie(
    database: Database, mission: int, worse: int
) -> None:
    """The Go server compared when each player first submitted any value."""
    submit(database, 1, worse, mission)
    submit(database, 2, 4000, mission)
    submit(database, 1, 4000, mission)
    assert challenge(database, mission) == [("testplayer2", 1, 4000), ("testplayer1", 2, 4000)]


def test_the_order_of_a_tie_does_not_need_the_clock(
    database: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(time, "time", lambda: 2000.0)
    submit(database, 1, 4000)
    monkeypatch.setattr(time, "time", lambda: 1000.0)
    submit(database, 2, 4000)
    assert challenge(database) == [("testplayer1", 1, 4000), ("testplayer2", 2, 4000)]


def test_every_submission_is_kept(database: Database, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(time, "time", lambda: 1234.5)
    principal = database.players.principal_for("testplayer1")
    for score, friends in (5000, 0), (9000, 2), (5000, 0):
        database.leaderboards.submit(principal, 7, score, friends)
    rows = database._connection.execute(
        "SELECT principal, mission, score, friends, submitted FROM challenge_scores ORDER BY entry"
    ).fetchall()
    assert rows == [
        (principal, 7, 5000, 0, 1234),
        (principal, 7, 9000, 2, 1234),
        (principal, 7, 5000, 0, 1234),
    ]


def test_each_mission_has_its_own_challenge(database: Database) -> None:
    submit(database, 1, 1000)
    submit(database, 2, 2000, mission=0xFFFF_FFFF)
    assert challenge(database) == [("testplayer1", 1, 1000)]
    assert challenge(database, 0xFFFF_FFFF) == [("testplayer2", 1, 2000)]
    assert challenge(database, 103) == []


def test_the_values_of_a_challenge_are_unsigned(database: Database) -> None:
    for number, value in enumerate([0xFFFF_FFFF, 0, 0x8000_0000, 1], 1):
        submit(database, number, value)
        submit(database, number, value, mission=103)
    ordered = [0, 1, 0x8000_0000, 0xFFFF_FFFF]
    assert [value for _, _, value in challenge(database)] == ordered
    assert [value for _, _, value in challenge(database, 103)] == ordered[::-1]


def scores(database: Database, principal: int, mission: int) -> list[int]:
    """All that are stored, the oldest first."""
    rows = database._connection.execute(
        "SELECT score FROM challenge_scores WHERE principal = ? AND mission = ? ORDER BY entry",
        (principal, mission),
    )
    return [score for (score,) in rows]


@pytest.mark.parametrize(("mission", "best", "step"), [(99, 10, 1), (100, 9000, -1)])
def test_scores_keep_the_best(database: Database, mission: int, best: int, step: int) -> None:
    other = submit(database, 2, 5000, mission)
    elsewhere = submit(database, 1, 77, mission + 1000)
    sent = [best] + [best + step * number for number in range(1, 150)]
    for score in sent:
        player = submit(database, 1, score, mission)
    assert scores(database, player, mission) == [best, *sent[-99:]]
    assert ("testplayer1", best) in [
        (name, score) for name, _, score in challenge(database, mission)
    ]
    # Those of others, and of other challenges, do not count.
    assert scores(database, other, mission) == [5000]
    assert scores(database, elsewhere, mission + 1000) == [77]


@pytest.mark.parametrize(("mission", "worse"), [(99, 5000), (100, 3000)])
def test_a_limit_on_scores_changes_no_board(database: Database, mission: int, worse: int) -> None:
    """Of equal scores the first counts, so that is the one to keep."""
    submit(database, 1, worse, mission)
    submit(database, 1, 4000, mission)
    submit(database, 2, 4000, mission)
    for _ in range(120):
        submit(database, 1, 4000, mission)
        submit(database, 1, worse, mission)
        assert challenge(database, mission) == [
            ("testplayer1", 1, 4000),
            ("testplayer2", 2, 4000),
        ]
    assert len(scores(database, 65536, mission)) == 100


def test_a_player_has_scores_for_a_limited_number_of_challenges(database: Database) -> None:
    player = database.players.principal_for("testplayer1")
    other = database.players.principal_for("testplayer2")
    leaderboards = database.leaderboards
    missions = [0xFFFF_FFFF - 7 * number for number in range(1000)]
    for mission in missions:
        assert leaderboards.submit(player, mission, 5000, 0)
    assert not leaderboards.submit(player, 7, 5000, 0)
    assert leaderboards.challenge(7) == []
    # A known one goes on, and each player has places of their own.
    assert leaderboards.submit(player, missions[500], 6000, 0)
    assert scores(database, player, missions[500]) == [5000, 6000]
    assert leaderboards.submit(other, 7, 5000, 0)


def test_who_has_more_challenges_than_the_limit_loses_none(database: Database) -> None:
    """From before there was one."""
    player = database.players.principal_for("testplayer1")
    database._connection.execute(
        "WITH RECURSIVE n (n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM n WHERE n < 1500)"
        " INSERT INTO challenge_scores (principal, mission, score, friends, submitted)"
        " SELECT ?, n, 5000, 0, 0 FROM n",
        (player,),
    )
    assert database.leaderboards.submit(player, 1400, 4000, 0)
    assert not database.leaderboards.submit(player, 1501, 4000, 0)
    [(rows,)] = database._connection.execute("SELECT count(*) FROM challenge_scores").fetchall()
    assert rows == 1501


@pytest.mark.parametrize("mission", [99, 100])
def test_a_score_is_stored_without_a_look_at_those_of_others(
    database: Database, mission: int
) -> None:
    def work() -> int:
        done = 0

        def step() -> int:
            nonlocal done
            done += 1
            return 0

        sqlite = database._connection._sqlite
        sqlite.set_progress_handler(step, 1)
        submit(database, 1, 5000, mission)
        sqlite.set_progress_handler(None, 1)
        return done

    submit(database, 1, 5000, mission)
    before = work()
    for number in range(2, 9):
        for _ in range(50):
            submit(database, number, 4000, mission)
    assert work() <= before + 50


def test_a_challenge_of_a_closed_database_is_an_error(database: Database) -> None:
    principal = submit(database, 1, 1000)
    database.close()
    with pytest.raises(StorageError):
        database.leaderboards.challenge(7)
    with pytest.raises(StorageError):
        database.leaderboards.submit(principal, 7, 1000, 0)
