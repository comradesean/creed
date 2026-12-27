"""The multiplayer leaderboards, whose screens crash or hang on a reply of another shape.

Why each shape is needed is in docs/leaderboards.md.
"""

import logging
from datetime import UTC, datetime, timedelta

import pytest
from consoles import Lobby
from server_log import caught

from acb.messages.common import StatValue, VariantType
from acb.messages.player_stats import (
    LeaderboardBoard,
    ReadLeaderboardByNames,
    ReadLeaderboardByNamesReply,
    ReadLeaderboardByRange,
    ReadLeaderboardByRangeReply,
    ReadLeaderboardForPlayer,
    ReadLeaderboardForPlayerReply,
    StatContainer,
)
from acb.rmc import Request
from acb.services.stat_parts import stat_part

DENIED = 0x80010009

COLUMNS = {
    2: [2, 1, 3],
    3: [3, 1, 4],
    12: [12, 1, 15],
    4: [4, 5, 13],
    25: [25, 24, 28],
    13: [13, 16, 22],
    17: [17, 18, 19],
    1: [1, 6, 2, 7],
    9: [9],
}

type Answer = tuple[list[StatContainer], int]


def record(lobby: Lobby, name: str, parts: dict[int, int], statistic: int = 11) -> None:
    principal = lobby.database.players.principal_for(name)
    values = {(statistic, part): value for part, value in parts.items()}
    lobby.database.statistics.record(principal, values)


def fill(lobby: Lobby, count: int) -> None:
    """testplayer1 leads, and each next one is a rank lower."""
    for number in range(1, count + 1):
        record(lobby, f"testplayer{number}", {2: 1000 - number})


def board(part: int = 2, statistic: int = 11) -> LeaderboardBoard:
    return LeaderboardBoard(statistic=statistic, part=part)


def by_range(lobby: Lobby, first: int, count: int, part: int = 2, statistic: int = 11) -> Answer:
    request = ReadLeaderboardByRange(board=board(part, statistic), first_rank=first, count=count)
    reply = lobby.host.ask(request, ReadLeaderboardByRangeReply)
    return reply.rows, reply.board_total


def for_player(lobby: Lobby, name: str, count: int, part: int = 2, statistic: int = 11) -> Answer:
    asked = board(part, statistic)
    request = ReadLeaderboardForPlayer(board=asked, player_name=name, count=count)
    reply = lobby.host.ask(request, ReadLeaderboardForPlayerReply)
    return reply.rows, reply.board_total


def by_names(lobby: Lobby, *names: str, part: int = 2, statistic: int = 11) -> Answer:
    request = ReadLeaderboardByNames(queries=[board(part, statistic)], names=list(names))
    reply = lobby.host.ask(request, ReadLeaderboardByNamesReply)
    return reply.rows, reply.board_total


def names(rows: list[StatContainer]) -> list[str]:
    return [row.player_name for row in rows]


def ranks(rows: list[StatContainer]) -> list[int]:
    return [row.statistics[0].rank for row in rows]


def values(row: StatContainer) -> dict[int, int]:
    return {part.part: part.value.int32 for part in row.statistics[0].parts}


# Every row


@pytest.mark.parametrize("ranked", [2, 3, 12, 4, 25, 13, 17, 1, 9])
def test_every_row_has_every_column(lobby: Lobby, ranked: int) -> None:
    record(lobby, "testplayer1", {19: 7})
    rows, _ = by_range(lobby, 1, 20, ranked)
    rows += for_player(lobby, "testplayer1", 1, ranked)[0]
    rows += for_player(lobby, "testplayer1", 30, ranked)[0]
    rows += for_player(lobby, "testplayer9", 30, ranked)[0]
    assert len(rows) == 1 + 1 + 10 + 10
    for row in rows:
        [entry] = row.statistics
        assert entry.statistic == 11
        assert [part.part for part in entry.parts] == COLUMNS[ranked]


def test_rows_name_the_principal(lobby: Lobby) -> None:
    """Version 1.0 draws a line of dashes after a row without one."""
    fill(lobby, 3)
    known = {
        name: lobby.database.players.principal_of(name)
        for name in ("testplayer1", "testplayer2", "testplayer3")
    }
    rows = by_range(lobby, 1, 20)[0] + for_player(lobby, "testplayer1", 30)[0]
    rows += for_player(lobby, "testplayer1", 1)[0] + by_names(lobby, "testplayer1")[0]
    assert len(rows) == 3 + 10 + 1 + 1
    assert all(row.principal == known.get(row.player_name, 0) for row in rows)
    assert all(known.values())


def test_the_player_has_a_principal_also_on_an_empty_board(lobby: Lobby) -> None:
    rows, _ = for_player(lobby, "testplayer1", 30)
    assert [row.principal for row in rows] == [lobby.host.principal, *[0] * 9]


def test_a_name_that_is_not_the_callers_gets_no_principal(lobby: Lobby) -> None:
    rows, _ = for_player(lobby, "testplayer9", 30)
    assert {row.principal for row in rows} == {0}


def test_what_else_is_in_a_row(lobby: Lobby) -> None:
    record(lobby, "testplayer1", {2: 0xFFFF_FFFE, 5: 0})
    before = datetime.now(UTC).replace(microsecond=0)
    [row] = by_range(lobby, 1, 20)[0]
    after = datetime.now(UTC)
    [entry] = row.statistics
    assert entry.ratio == 0
    updated = entry.updated.to_datetime()
    assert updated is not None
    assert before <= updated + timedelta(days=1) <= after
    first = entry.parts[0]
    assert first.value == StatValue(int32=-2, type_tag=VariantType.INT32)
    assert first.value2 == first.value3 == StatValue(int32=0, type_tag=VariantType.INT32)


@pytest.mark.parametrize(("statistic", "policy"), [(1, 0), (3, 2), (11, 2)])
def test_the_policy_is_that_of_the_statistic(lobby: Lobby, statistic: int, policy: int) -> None:
    record(lobby, "testplayer1", {1: 5, 2: 1}, statistic)
    [row] = by_range(lobby, 1, 20, 1, statistic)[0]
    assert {part.write_policy for part in row.statistics[0].parts} == {policy}


@pytest.mark.parametrize("statistic", [2, 12, 22, 32])
def test_the_policy_of_a_week_is_that_of_the_part(statistic: int) -> None:
    policies = [stat_part(statistic, part, 5).write_policy for part in (1, 2, 3, 4, 0x102)]
    assert policies == [2, 0, 0, 2, 0]


def test_a_column_is_calculated_from_the_counters(lobby: Lobby) -> None:
    record(lobby, "testplayer1", {2: 1200, 5: 4, 3: 1})
    [row] = by_range(lobby, 1, 20)[0]
    assert values(row) == {2: 1200, 1: 0, 3: 30000}


def test_a_part_above_127_keeps_its_bits(lobby: Lobby) -> None:
    record(lobby, "testplayer1", {200: 5})
    [row] = by_range(lobby, 1, 20, 200)[0]
    assert values(row) == {200 - 256: 5}


# By range


def test_a_range_begins_at_rank_1(lobby: Lobby) -> None:
    for number, score in enumerate([30, 90, 10, 50, 20], 1):
        record(lobby, f"testplayer{number}", {2: score})
    rows, total = by_range(lobby, 1, 20)
    assert names(rows) == [f"testplayer{number}" for number in (2, 4, 1, 5, 3)]
    assert (ranks(rows), total) == ([1, 2, 3, 4, 5], 5)
    assert by_range(lobby, 0, 20) == (rows, total)


@pytest.mark.parametrize(
    ("first", "count", "expected"),
    [
        (4, 20, [4, 5]),
        (2, 3, [2, 3, 4]),
        (5, 1, [5]),
        (6, 20, []),
        (0xFFFF_FFFF, 256, []),
        (1, 0, []),
    ],
)
def test_a_range_ends_with_the_board(
    lobby: Lobby, first: int, count: int, expected: list[int]
) -> None:
    fill(lobby, 5)
    rows, total = by_range(lobby, first, count)
    assert (ranks(rows), total) == (expected, 5)
    assert names(rows) == [f"testplayer{rank}" for rank in expected]


# For a player


@pytest.mark.parametrize("count", [0, 1])
def test_the_row_of_one_player(lobby: Lobby, count: int) -> None:
    fill(lobby, 3)
    rows, total = for_player(lobby, "testplayer2", count)
    assert (names(rows), ranks(rows), total) == (["testplayer2"], [2], 3)
    assert values(rows[0])[2] == 998
    assert for_player(lobby, "testplayer9", count) == ([], 3)


def test_me_covers_the_page_of_the_player(lobby: Lobby) -> None:
    fill(lobby, 2)
    rows, total = for_player(lobby, "testplayer1", 30)
    assert (ranks(rows), total) == (list(range(1, 11)), 10)
    assert names(rows) == ["testplayer1", "testplayer2", *[""] * 8]
    assert all(set(values(row).values()) == {0} for row in rows[2:])


def test_me_for_somebody_who_is_not_on_the_board(lobby: Lobby) -> None:
    fill(lobby, 3)
    rows, total = for_player(lobby, "testplayer9", 30)
    assert (ranks(rows), total) == (list(range(1, 11)), 10)
    assert names(rows) == ["testplayer1", "testplayer2", "testplayer3", "testplayer9", *[""] * 6]
    assert set(values(rows[3]).values()) == {0}


def test_me_on_an_empty_board(lobby: Lobby) -> None:
    rows, total = for_player(lobby, "testplayer1", 30)
    assert (ranks(rows), total) == (list(range(1, 11)), 10)
    assert names(rows) == ["testplayer1", *[""] * 9]


@pytest.mark.parametrize(
    ("players", "player", "count", "first", "last", "total"),
    [
        (45, 27, 30, 17, 45, 45),
        (45, 5, 30, 1, 30, 45),
        (60, 27, 30, 17, 46, 60),
        (12, 12, 30, 2, 20, 20),
        (10, 10, 30, 1, 10, 10),
        (10, 11, 30, 1, 20, 20),  # not on the board: the first of a new page
        (12, 12, 25, 2, 15, 15),  # a page of 5
        (45, 27, 21, 17, 37, 45),  # a page of 1
        (12, 12, 20, 2, 20, 20),  # a page of 10, as the count tells none
        (45, 27, 2, 17, 30, 45),
        (3, 1, 256, 1, 236, 236),
        (45, 20, 40, 1, 40, 45),  # a page of 20, which begins more than 10 ranks above
        (45, 32, 32, 22, 45, 45),  # a page of 12, which begins less than 10 ranks above
    ],
)
def test_the_window_of_me(
    lobby: Lobby, players: int, player: int, count: int, first: int, last: int, total: int
) -> None:
    fill(lobby, players)
    rows, claimed = for_player(lobby, f"testplayer{player}", count)
    assert (ranks(rows), claimed) == (list(range(first, last + 1)), total)
    known = max(players, player)
    assert names(rows) == [
        f"testplayer{rank}" if rank <= known else "" for rank in range(first, last + 1)
    ]


def test_a_page_of_up_to_11_rows_begins_within_10_ranks(lobby: Lobby) -> None:
    """So the window begins 10 ranks above the player, as it did on the console."""
    fill(lobby, 60)
    for count in range(2, 32):
        page = count - 20 if count > 20 else 10
        for rank in range(1, 61):
            start = max(rank - 10, 1)
            end = max(min(start + count - 1, 60), (rank - 1) // page * page + page)
            rows, total = for_player(lobby, f"testplayer{rank}", count)
            assert (ranks(rows), total) == (list(range(start, end + 1)), max(60, end))


# By names


def test_friends_are_ranked_among_themselves(lobby: Lobby) -> None:
    for number, score in enumerate([99, 50, 70], 1):
        record(lobby, f"testplayer{number}", {2: score})
    asked = ("testplayer2", "testplayer3", "testplayer9", "testplayer2")
    rows, total = by_names(lobby, *asked)
    assert (names(rows), ranks(rows), total) == (["testplayer3", "testplayer2"], [1, 2], 10)


@pytest.mark.parametrize(("friends", "claimed"), [(0, 0), (1, 10), (10, 10), (11, 20), (15, 20)])
def test_friends_total_is_a_multiple_of_ten(lobby: Lobby, friends: int, claimed: int) -> None:
    fill(lobby, 16)
    rows, total = by_names(lobby, *(f"testplayer{number}" for number in range(1, friends + 1)))
    assert (ranks(rows), total) == (list(range(1, friends + 1)), claimed)


def test_only_the_first_query_is_answered(lobby: Lobby, caplog: pytest.LogCaptureFixture) -> None:
    record(lobby, "testplayer1", {2: 5})
    request = ReadLeaderboardByNames(queries=[board(2), board(4)], names=["testplayer1"])
    reply = lobby.host.ask(request, ReadLeaderboardByNamesReply)
    [row] = reply.rows
    assert values(row) == {2: 5, 1: 0, 3: 0}
    [event] = caught(caplog, "statistics.more_boards")
    assert dict(event.fields) == {"count": 2}


def test_no_query_gets_no_row(lobby: Lobby) -> None:
    fill(lobby, 1)
    request = ReadLeaderboardByNames(queries=[], names=["testplayer1"])
    assert lobby.host.ask(request, ReadLeaderboardByNamesReply) == ReadLeaderboardByNamesReply()


# The templar grades


def grade(lobby: Lobby, number: int, position: int) -> None:
    parts = {1: position, 2: 1 + position, 6: 1000 - position, 7: 5}
    record(lobby, f"testplayer{number}", parts, statistic=3)


def grade_three(lobby: Lobby) -> None:
    """testplayer3 leads, the other two share position 2, and testplayer4 lost the grade."""
    for number, position in (1, 2), (2, 2), (3, 1):
        grade(lobby, number, position)
    record(lobby, "testplayer4", dict.fromkeys(range(1, 9), 0), statistic=3)


def test_a_range_of_a_grade_board(lobby: Lobby) -> None:
    grade_three(lobby)
    rows, total = by_range(lobby, 1, 20, 1, 3)
    assert names(rows) == ["testplayer3", "testplayer1", "testplayer2"]
    # The rank is that of the row, also where two have the same position.
    assert (ranks(rows), total) == ([1, 2, 3], 3)
    assert [values(row) for row in rows] == [
        {1: 1, 6: 999, 2: 2, 7: 5},
        {1: 2, 6: 998, 2: 3, 7: 5},
        {1: 2, 6: 998, 2: 3, 7: 5},
    ]


def test_friends_on_a_grade_board(lobby: Lobby) -> None:
    grade_three(lobby)
    asked = ("testplayer2", "testplayer3", "testplayer4", "testplayer9")
    rows, total = by_names(lobby, *asked, part=1, statistic=3)
    assert (names(rows), ranks(rows), total) == (["testplayer3", "testplayer2"], [1, 2], 10)
    assert values(rows[1])[1] == 2
    assert by_names(lobby, "testplayer4", part=1, statistic=3) == ([], 0)


def test_me_with_a_grade(lobby: Lobby) -> None:
    grade_three(lobby)
    [own], total = for_player(lobby, "testplayer2", 1, 1, 3)
    assert (own.player_name, ranks([own]), total) == ("testplayer2", [3], 3)
    rows, total = for_player(lobby, "testplayer2", 30, 1, 3)
    assert names(rows) == ["testplayer3", "testplayer1", "testplayer2", *[""] * 7]
    assert (ranks(rows), total) == (list(range(1, 11)), 10)
    assert [values(row) for row in rows[3:]] == [{1: 0, 6: 0, 2: 0, 7: 0}] * 7


@pytest.mark.parametrize("player", ["testplayer4", "testplayer9"])
def test_me_without_a_grade(lobby: Lobby, player: str) -> None:
    grade_three(lobby)
    assert for_player(lobby, player, 1, 1, 3) == ([], 3)
    rows, total = for_player(lobby, player, 30, 1, 3)
    assert names(rows) == ["testplayer3", "testplayer1", "testplayer2", player, *[""] * 6]
    assert (ranks(rows), total) == (list(range(1, 11)), 10)
    assert values(rows[3]) == {1: 0, 6: 0, 2: 0, 7: 0}


def test_a_grade_board_without_a_grade_is_empty(lobby: Lobby) -> None:
    record(lobby, "testplayer1", dict.fromkeys(range(1, 9), 0), statistic=3)
    assert by_range(lobby, 1, 20, 1, 3) == ([], 0)
    assert for_player(lobby, "testplayer1", 1, 1, 3) == ([], 0)
    assert by_names(lobby, "testplayer1", part=1, statistic=3) == ([], 0)
    rows, total = for_player(lobby, "testplayer1", 30, 1, 3)
    assert (names(rows), total) == (["testplayer1", *[""] * 9], 10)
    assert ranks(rows) == list(range(1, 11))


# An error makes the game say that the server is not available


def test_an_empty_board_is_no_error(lobby: Lobby) -> None:
    assert by_range(lobby, 1, 20) == ([], 0)
    assert for_player(lobby, "testplayer1", 1) == ([], 0)
    assert by_names(lobby, "testplayer1") == ([], 0)


def test_failing_storage_gives_an_empty_list(
    lobby: Lobby, caplog: pytest.LogCaptureFixture
) -> None:
    fill(lobby, 3)
    lobby.database.close()
    assert by_range(lobby, 1, 20) == ([], 0)
    assert for_player(lobby, "testplayer1", 1) == ([], 0)
    assert by_names(lobby, "testplayer1") == ([], 0)
    failed = caught(caplog, "server.storage_failed")
    assert [event.fields["call"] for event in failed] == [
        "ReadLeaderboardByRange",
        "ReadLeaderboardForPlayer",
        "ReadLeaderboardByNames",
    ]
    assert {r.levelno for r in caplog.records} == {logging.ERROR}


def test_me_with_failing_storage_gets_the_page_of_an_empty_board(
    lobby: Lobby, caplog: pytest.LogCaptureFixture
) -> None:
    """An empty list could leave the screen waiting for ever."""

    def shape(answer: Answer) -> list[object]:
        rows, total = answer
        return [total, names(rows), ranks(rows), [values(row) for row in rows]]

    empty = shape(for_player(lobby, "testplayer1", 30))
    fill(lobby, 3)
    lobby.database.close()
    assert not caplog.records
    failed = shape(for_player(lobby, "testplayer1", 30))
    assert failed == empty
    zeros = {2: 0, 1: 0, 3: 0}
    assert failed == [10, ["testplayer1", *[""] * 9], list(range(1, 11)), [zeros] * 10]
    [event] = caught(caplog, "server.storage_failed")
    assert event.who == lobby.host.caller.who
    assert event.fields["call"] == "ReadLeaderboardForPlayer"


@pytest.mark.parametrize(
    "request_",
    [
        ReadLeaderboardByRange(board=board(256), first_rank=1, count=20),
        ReadLeaderboardByRange(board=board(), first_rank=1, count=257),
        ReadLeaderboardForPlayer(board=board(256), player_name="testplayer1", count=1),
        ReadLeaderboardForPlayer(board=board(), player_name="testplayer1", count=257),
        ReadLeaderboardByNames(queries=[board(256)], names=["testplayer1"]),
        ReadLeaderboardByNames(queries=[board(), board(256)], names=["testplayer1"]),
        ReadLeaderboardByNames(queries=[board()] * 257, names=["testplayer1"]),
        ReadLeaderboardByNames(queries=[board()], names=["testplayer1"] * 257),
    ],
)
def test_what_the_game_never_asks_is_refused(lobby: Lobby, request_: Request) -> None:
    assert lobby.host.refusal(request_) == DENIED


def test_the_most_that_is_answered(lobby: Lobby) -> None:
    fill(lobby, 1)
    assert by_range(lobby, 1, 256, 255)[1] == 1
    request = ReadLeaderboardByNames(queries=[board()] * 256, names=["testplayer1"] * 256)
    assert len(lobby.host.ask(request, ReadLeaderboardByNamesReply).rows) == 1
