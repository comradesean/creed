"""The values that the tests of the Go server expect, asked of this one.

`test_against_go.py` compares with recorded replies. Nobody recorded a board, a new account or a
reward, so for those the Go tests are all there is. What differs on purpose is in
research/notes/2026-12-24-step-4-replies.md.
"""

from collections.abc import Mapping

import pytest
from consoles import Console, Lobby

from acb.formats.catalog import Catalog, CatalogReward
from acb.messages.player_stats import (
    ReadLeaderboardByNames,
    ReadLeaderboardByRange,
    ReadLeaderboardForPlayer,
    SendPlayerStats,
)
from acb.messages.privileges import GetPrivileges
from acb.messages.rome_leaderboard import (
    GetFriendScores,
    GetPlayerRanks,
    GetRanks,
    GetRanksCount,
    GetRanksNearPlayer,
    SubmitStats,
)
from acb.messages.ubi_account import CreateAccount, GetAccount
from acb.messages.uplay_win import GetRewards
from acb.rmc import ReplyEnvelope, Request, RequestEnvelope, decode_envelope

EMPTY = b"\0\0\0\0"


def ask(lobby: Lobby, kind: type[Request], *body: int | str) -> bytes:
    """The body of the reply to a request of these numbers and texts."""
    return ask_raw(lobby.host, lobby, kind, b"".join(map(wire, body)))


def ask_raw(console: Console, lobby: Lobby, kind: type[Request], body: bytes) -> bytes:
    call = RequestEnvelope(kind.protocol, 3, kind.method, body)
    answer = lobby.dispatcher.answer(call.encode(), console.caller)
    assert answer is not None
    envelope = decode_envelope(answer)
    assert isinstance(envelope, ReplyEnvelope)
    return envelope.body


def wire(value: int | str) -> bytes:
    """As the Go tests write it: a text has its length, and a zero at the end that counts."""
    if isinstance(value, int):
        return value.to_bytes(4, "little")
    return (len(value) + 1).to_bytes(2, "little") + value.encode() + b"\0"


class Reader:
    """Reads a reply as the Go tests do, without our message classes."""

    def __init__(self, body: bytes) -> None:
        self.rest = body

    def number(self, size: int = 4) -> int:
        taken, self.rest = self.rest[:size], self.rest[size:]
        assert len(taken) == size
        return int.from_bytes(taken, "little")

    def text(self) -> str:
        size = self.number(2)
        taken, self.rest = self.rest[:size], self.rest[size:]
        assert len(taken) == size
        return taken.decode().removesuffix("\0")

    def variant(self) -> int:
        value = self.number()
        self.number(8)
        self.number(8)
        self.text()
        self.number(1)
        return value


type Row = tuple[str, int, dict[int, int]]


def board(body: bytes) -> tuple[list[Row], int]:
    """The name, the rank and the columns of each row, and the number at the end."""
    reader, rows = Reader(body), []
    for _ in range(reader.number()):
        reader.number()
        name = reader.text()
        assert reader.number() == 1
        reader.number()
        rank = reader.number()
        reader.number()
        columns = {}
        for _ in range(reader.number()):
            part = reader.number(1)
            columns[part] = reader.variant()
            reader.number(1)
            reader.variant()
            reader.variant()
        reader.number(8)
        rows.append((name, rank, columns))
    total = reader.number()
    assert reader.rest == b""
    return rows, total


def places(body: bytes) -> tuple[list[tuple[str, int]], int]:
    rows, total = board(body)
    return [(name, rank) for name, rank, _ in rows], total


def record(lobby: Lobby, name: str, parts: Mapping[int, int], statistic: int = 11) -> None:
    principal = lobby.database.players.principal_for(name)
    values = {(statistic, part): value for part, value in parts.items()}
    lobby.database.statistics.record(principal, values)


def scored(lobby: Lobby, scores: Mapping[str, int]) -> None:
    for name, score in scores.items():
        record(lobby, name, {2: score})


# playerstats_test.go


def test_the_whole_board(lobby: Lobby) -> None:
    scored(lobby, {"third": 30, "first": 90, "fifth": 10, "second": 50, "fourth": 20})
    rows, total = places(ask(lobby, ReadLeaderboardByRange, 11, 2, 1, 20, 0, 0))
    assert rows == [("first", 1), ("second", 2), ("third", 3), ("fourth", 4), ("fifth", 5)]
    assert total == 5


def test_the_last_page_and_the_one_after_it(lobby: Lobby) -> None:
    scored(lobby, {"a": 50, "b": 40, "c": 30, "d": 20, "e": 10})
    last = ask(lobby, ReadLeaderboardByRange, 11, 2, 4, 20, 0, 0)
    assert places(last) == ([("d", 4), ("e", 5)], 5)
    assert places(ask(lobby, ReadLeaderboardByRange, 11, 2, 21, 20, 0, 0)) == ([], 5)


def test_a_board_without_players(lobby: Lobby) -> None:
    empty = EMPTY + EMPTY
    assert ask(lobby, ReadLeaderboardByRange, 11, 2, 1, 20, 0, 0) == empty
    assert ask(lobby, ReadLeaderboardForPlayer, 11, 2, "testplayer1", 1, 0, 0) == empty
    assert ask(lobby, ReadLeaderboardByNames, 1, 11, 2, 1, "testplayer1") == empty


def test_the_row_of_a_player(lobby: Lobby) -> None:
    scored(lobby, {"ahead": 90, "testplayer1": 50, "behind": 10})
    [row], total = board(ask(lobby, ReadLeaderboardForPlayer, 11, 2, "testplayer1", 1, 0, 0))
    assert (row[0], row[1], row[2][2], total) == ("testplayer1", 2, 50, 3)
    stranger = ask(lobby, ReadLeaderboardForPlayer, 11, 2, "stranger", 1, 0, 0)
    assert places(stranger) == ([], 3)


def test_the_me_button_on_a_short_board(lobby: Lobby) -> None:
    scored(lobby, {"testplayer1": 90, "testplayer2": 10})
    rows, total = board(ask(lobby, ReadLeaderboardForPlayer, 11, 2, "testplayer1", 30, 0, 0))
    assert [row[0] for row in rows] == ["testplayer1", "testplayer2", *[""] * 8]
    assert [row[1] for row in rows] == list(range(1, 11))
    assert all(list(row[2]) == [2, 1, 3] for row in rows)
    assert [row[2][2] for row in rows] == [90, 10, *[0] * 8]
    assert total == 10


def test_the_me_button_for_somebody_without_a_score(lobby: Lobby) -> None:
    scored(lobby, {"ahead": 90, "also": 50})
    rows, total = places(ask(lobby, ReadLeaderboardForPlayer, 11, 2, "stranger", 30, 0, 0))
    assert (len(rows), total) == (10, 10)
    assert (rows[2], rows[3], rows[9]) == (("stranger", 3), ("", 4), ("", 10))


@pytest.mark.parametrize(
    ("players", "player", "first", "last", "total"), [(45, 27, 17, 45, 45), (12, 12, 2, 20, 20)]
)
def test_the_me_button_further_down(
    lobby: Lobby, players: int, player: int, first: int, last: int, total: int
) -> None:
    scored(lobby, {f"player{number:02}": 1000 - number for number in range(1, players + 1)})
    body = ask(lobby, ReadLeaderboardForPlayer, 11, 2, f"player{player:02}", 30, 0, 0)
    expected = [
        (f"player{rank:02}" if rank <= players else "", rank) for rank in range(first, last + 1)
    ]
    assert places(body) == (expected, total)


def test_friends(lobby: Lobby) -> None:
    scored(lobby, {"somebody": 99, "testplayer1": 50, "testplayer2": 70})
    names = "testplayer1", "testplayer2", "testplayer3"
    body = ask(lobby, ReadLeaderboardByNames, 1, 11, 2, len(names), *names)
    assert places(body) == ([("testplayer2", 1), ("testplayer1", 2)], 10)


def test_fifteen_friends(lobby: Lobby) -> None:
    names = [f"friend{number:02}" for number in range(1, 16)]
    scored(lobby, {name: 100 - at for at, name in enumerate(names)})
    rows, total = places(ask(lobby, ReadLeaderboardByNames, 1, 11, 2, len(names), *names))
    assert (len(rows), total) == (15, 20)


def test_a_ratio_without_deaths_is_zero(lobby: Lobby) -> None:
    for name, kills, deaths in ("undying", 10, 0), ("sharp", 4, 2), ("even", 3, 4):
        record(lobby, name, {13: kills, 14: deaths})
    rows, total = board(ask(lobby, ReadLeaderboardByRange, 11, 12, 1, 20, 0, 0))
    assert [(name, columns[12]) for name, _, columns in rows] == [
        ("sharp", 200),
        ("even", 75),
        ("undying", 0),
    ]
    assert total == 3


@pytest.mark.parametrize(
    ("statistic", "columns"),
    [
        (11, [2, 1, 3]),
        (11, [3, 1, 4]),
        (11, [12, 1, 15]),
        (11, [4, 5, 13]),
        (11, [25, 24, 28]),
        (11, [13, 16, 22]),
        (11, [17, 18, 19]),
        (3, [1, 6, 2, 7]),
        (11, [9]),
    ],
)
def test_the_columns_of_each_board(lobby: Lobby, statistic: int, columns: list[int]) -> None:
    record(lobby, "testplayer1", {2: 1200, 5: 4, 9: 7}, statistic)
    [row], _ = board(ask(lobby, ReadLeaderboardByRange, statistic, columns[0], 1, 20, 0, 0))
    assert list(row[2]) == columns
    if columns == [2, 1, 3]:
        assert row[2] == {2: 1200, 1: 0, 3: 30000}
    if columns == [9]:
        assert row[2] == {9: 7}


def test_a_submitted_result(lobby: Lobby) -> None:
    def part(number: int, value: int, policy: int) -> bytes:
        leftover = bytes.fromhex("bebafecaefbeadde") + b"\x7e" * 8
        return bytes([number]) + wire(value) + leftover + wire("") + bytes([1, policy])

    ranked = [(1, 3600), (5, 42), (13, 26), (14, 28), (13, 31)]
    body = wire(2) + wire(1) + wire(1) + part(1, 650000, 0) + wire(11) + wire(len(ranked))
    body += b"".join(part(number, value, 2) for number, value in ranked)
    assert ask_raw(lobby.host, lobby, SendPlayerStats, body) == b""
    stored = lobby.database.statistics.of(lobby.host.principal)
    assert stored == {
        (1, 1): 650000,
        (11, 1): 3600,
        (11, 5): 42,
        (11, 13): 31,
        (11, 14): 28,
    }


# ubiaccount_test.go


def account(lobby: Lobby) -> tuple[list[int | str], bool]:
    """The fields of the account, and whether there is one."""
    reader = Reader(ask(lobby, GetAccount))
    fields: list[int | str] = [reader.text(), reader.text(), reader.text(), reader.number()]
    fields += [reader.number(1) for _ in range(3)]
    fields += [reader.text(), reader.number(8), reader.number(), reader.text()]
    fields += [reader.number(1), reader.number(1), reader.text(), reader.text(), reader.text()]
    fields.append(reader.number())
    exists = reader.number(1)
    assert reader.rest == b""
    return fields, bool(exists)


def test_the_account_before_and_after_it_was_made(lobby: Lobby) -> None:
    fields, exists = account(lobby)
    assert not exists
    assert fields[0]
    assert not any(fields[1:])
    # The layout of the body that a console sent, with invented texts.
    form = b"\1\0\0" + wire("testplayer1") + wire("1234567a") + bytes(7)
    form += wire("player1@example.com") + bytes(12) + wire("us") + b"\1\1" + b"\1\0\0" * 3 + EMPTY
    ask_raw(lobby.host, lobby, CreateAccount, form)
    after, exists = account(lobby)
    assert exists
    assert after[0] == fields[0]
    assert (after[1], after[3], after[7], after[10]) == (
        "testplayer1",
        2,
        "player1@example.com",
        "us",
    )
    assert (after[2], after[11], after[12]) == ("", 1, 1)


# uplaywin_test.go and privileges_test.go


def test_the_rewards_and_privileges_of_a_player(lobby: Lobby) -> None:
    lobby.serve(catalog=Catalog((CatalogReward("ACBREWARD02", "", "", 20, "", ""),), ()))
    assert ask(lobby, GetRewards, 0, 100, "", "en-US") == EMPTY
    assert ask(lobby, GetPrivileges, "en-US") == EMPTY
    test_the_account_before_and_after_it_was_made(lobby)
    stored = lobby.database.accounts.of_player(lobby.host.principal)
    assert stored is not None
    lobby.database.units.credit(stored.account, 10, "invented")
    lobby.database.units.buy(stored.account, "ACBREWARD02", "PS3", 20)
    reader = Reader(ask(lobby, GetRewards, 0, 100, "", "en-US"))
    found = [reader.number(), reader.text(), reader.text(), reader.text(), reader.number()]
    found += [reader.text(), reader.text(), reader.number(), reader.text(), reader.number(1)]
    assert found == [1, "ACBREWARD02", "", "", 20, "", "", 1, "PS3", 1]
    assert reader.rest == b""
    for privilege in 1004, 1:
        lobby.database.players.grant(lobby.host.principal, privilege)
    # Go: other descriptions, which nothing shows.
    expected = wire(2) + wire(1) * 2 + wire("PLAY_ONLINE") + wire(1004) * 2 + wire("SKIN01")
    assert ask(lobby, GetPrivileges, "en-US") == expected


# ac2romeleaderboard_test.go


def challenge(lobby: Lobby, scores: Mapping[str, int], mission: int = 7) -> list[int]:
    principals = []
    for name, score in scores.items():
        principals.append(lobby.database.players.principal_for(name))
        lobby.database.leaderboards.submit(principals[-1], mission, score, 0)
    return principals


def entry(principal: int, name: str, score: int, rank: int | None = None) -> bytes:
    return (b"" if rank is None else wire(rank)) + wire(principal) + wire(name) + wire(score)


def test_the_board_of_a_challenge(lobby: Lobby) -> None:
    first, second, third = challenge(lobby, {"first": 1000, "second": 2000, "third": 3000})
    assert ask(lobby, GetRanksCount, 7) == wire(3)
    page = wire(2) + entry(second, "second", 2000, 2) + entry(third, "third", 3000, 3)
    assert ask(lobby, GetRanks, 7, 1, 2) == page
    assert ask(lobby, GetRanks, 7, 99, 10) == EMPTY
    scores = wire(2) + entry(first, "first", 1000) + entry(third, "third", 3000)
    assert ask(lobby, GetFriendScores, 7, 2, third, first) == scores
    one = wire(1) + entry(second, "second", 2000, 2)
    assert ask(lobby, GetPlayerRanks, 7, 1, second) == one
    top = wire(2) + entry(first, "first", 1000, 1) + entry(second, "second", 2000, 2)
    assert ask(lobby, GetRanksNearPlayer, 7, 0xDEAD, 2) == top


def test_the_rows_near_a_player(lobby: Lobby) -> None:
    names = [f"player{number:02}" for number in range(1, 11)]
    principals = challenge(lobby, {name: 100 * at for at, name in enumerate(names, 1)})
    for player, count, first, last in (5, 3, 4, 6), (1, 3, 1, 3), (10, 3, 8, 10), (5, 99, 1, 10):
        ranks = range(first, last + 1)
        rows = b"".join(entry(principals[at - 1], names[at - 1], 100 * at, at) for at in ranks)
        body = ask(lobby, GetRanksNearPlayer, 7, principals[player - 1], count)
        assert body == wire(len(ranks)) + rows


def test_a_submitted_score_is_the_best_of_the_caller(lobby: Lobby) -> None:
    assert ask(lobby, GetRanks, 7, 0, 10) == ask(lobby, GetRanksCount, 7) == EMPTY
    for body in "0700000000000000a00f0000", "0700000000000000071c0000", "6b0000000000000009030000":
        assert ask_raw(lobby.host, lobby, SubmitStats, bytes.fromhex(body)) == b""
    who, name = lobby.host.principal, "testplayer1"
    assert ask(lobby, GetRanks, 7, 0, 10) == wire(1) + entry(who, name, 4000, 1)
    assert ask(lobby, GetRanks, 107, 0, 10) == wire(1) + entry(who, name, 777, 1)


def test_boards_from_100_up_are_the_other_way_round(lobby: Lobby) -> None:
    """Go: the lowest first, as below 100."""
    low, high = challenge(lobby, {"low": 100, "high": 900}, 103)
    rows = wire(2) + entry(high, "high", 900, 1) + entry(low, "low", 100, 2)
    assert ask(lobby, GetRanks, 103, 0, 10) == rows
