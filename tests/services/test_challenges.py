"""The challenges of the single-player game, and the reports of 1.05 about a match.

No reader of protocol 0x73 was ever recorded, so what the game does with these replies is a guess.
"""

import logging
import time
from pathlib import Path

import pytest
from consoles import Console, Lobby
from server_log import caught

from acb.messages.common import ResultRange, StatValue, VariantType
from acb.messages.player_stats import (
    SendPlayerStats,
    SendPlayerStatsReply,
    SubmittedPart,
    SubmittedStatistic,
)
from acb.messages.rome_leaderboard import (
    GetFriendScores,
    GetFriendScoresReply,
    GetPlayerRanks,
    GetPlayerRanksReply,
    GetRanks,
    GetRanksCount,
    GetRanksCountReply,
    GetRanksNearPlayer,
    GetRanksNearPlayerReply,
    GetRanksReply,
    LeaderboardEntry,
    StatboardEntry,
    SubmitStats,
    SubmitStatsReply,
)
from acb.messages.sony_np import LookupSceNpIds, LookupSceNpIdsReply
from acb.messages.virgin import SendInformation, SendInformationReply
from acb.rmc import ReplyEnvelope, Request, RequestEnvelope, decode_envelope
from acb.services.dispatcher import tick_storage_failures

DENIED = 0x80010009
REPORTS = (Path(__file__).parents[1] / "fixtures" / "virgin_bodies.hex").read_text().split()

#: Logged by the Go server (internal/services/ac2romeleaderboard_test.go).
LOGGED = {
    "0700000000000000071c0000": (7, 7175),
    "1f000000000000006c0f0000": (31, 3948),
    "67000000000000002a000000": (103, 42),
    "6b0000000000000009030000": (107, 777),
}


def fill(lobby: Lobby, count: int, mission: int = 7) -> list[int]:
    """testplayer1 leads, and each next one is a rank lower. Returns their principals."""
    principals = []
    for number in range(1, count + 1):
        principal = lobby.database.players.principal_for(f"testplayer{number}")
        lobby.database.leaderboards.submit(principal, mission, 1000 * number, 0)
        principals.append(principal)
    return principals


def write_protect(lobby: Lobby) -> None:
    lobby.database._connection.execute("PRAGMA query_only = ON")


def submit(console: Console, milliseconds: int, mission: int = 7) -> None:
    request = SubmitStats(mission_type=mission, time_in_milliseconds=milliseconds)
    assert console.ask(request, SubmitStatsReply) == SubmitStatsReply()


def send_result(console: Console) -> None:
    """What a match earned: 250 experience."""
    earned = SubmittedPart(part=1, value=StatValue(int32=250, type_tag=VariantType.INT32))
    result = SendPlayerStats(statistics=[SubmittedStatistic(statistic=1, parts=[earned])])
    assert console.ask(result, SendPlayerStatsReply) == SendPlayerStatsReply()


def raw(console: Console, lobby: Lobby, kind: type[Request], body: bytes) -> bytes:
    """The body of the reply to these very bytes."""
    call = RequestEnvelope(kind.protocol, 3, kind.method, body)
    answer = lobby.dispatcher.answer(call.encode(), console.caller)
    assert answer is not None
    envelope = decode_envelope(answer)
    assert isinstance(envelope, ReplyEnvelope)
    return envelope.body


def ranks(lobby: Lobby, offset: int, size: int) -> list[int]:
    request = GetRanks(mission_type=7, range=ResultRange(offset=offset, size=size))
    return [row.rank for row in lobby.host.ask(request, GetRanksReply).entries]


def near(lobby: Lobby, principal: int, count: int) -> list[int]:
    request = GetRanksNearPlayer(mission_type=7, player_id=principal, count=count)
    return [row.rank for row in lobby.host.ask(request, GetRanksNearPlayerReply).entries]


def count(lobby: Lobby, mission: int = 7) -> int:
    return lobby.host.ask(GetRanksCount(mission_type=mission), GetRanksCountReply).count


def scores(lobby: Lobby) -> list[tuple[int, ...]]:
    return lobby.database._connection.execute(
        "SELECT principal, mission, milliseconds, friends FROM challenge_scores ORDER BY entry"
    ).fetchall()


def reports(lobby: Lobby) -> list[tuple[int, ...]]:
    return lobby.database._connection.execute(
        "SELECT principal, session, has_quit, unique_player_max, game_mode, score, kill_number"
        ' FROM match_reports ORDER BY principal, session, "begin"'
    ).fetchall()


# Scores


def test_the_logged_submissions_are_stored(lobby: Lobby) -> None:
    for body in LOGGED:
        assert raw(lobby.host, lobby, SubmitStats, bytes.fromhex(body)) == b""
    principal = lobby.host.principal
    assert scores(lobby) == [(principal, *score, 0) for score in LOGGED.values()]


def test_a_submission_is_logged_and_only_the_number_of_friends_kept(
    lobby: Lobby, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, "acb")
    caplog.clear()
    many = [lobby.guest.principal, 5, 5, *range(300)]
    request = SubmitStats(mission_type=7, friend_ids=many, time_in_milliseconds=0xFFFF_FFFF)
    assert lobby.host.ask(request, SubmitStatsReply) == SubmitStatsReply()
    assert scores(lobby) == [(lobby.host.principal, 7, 0xFFFF_FFFF, 303)]
    [event] = caught(caplog)
    assert (event.name, event.who) == ("statistics.challenge_stored", lobby.host.caller.who)
    assert dict(event.fields) == {"mission": 7, "milliseconds": 0xFFFF_FFFF, "friends": 303}


def test_each_player_whose_score_is_lost_is_named(
    lobby: Lobby, caplog: pytest.LogCaptureFixture
) -> None:
    write_protect(lobby)
    host, guest = lobby.host, lobby.guest
    for console, milliseconds in (host, 5000), (guest, 6000), (host, 7000):
        submit(console, milliseconds)
    lost = caught(caplog, "statistics.challenge_not_stored")
    reason = "attempt to write a readonly database"
    assert [(event.who, dict(event.fields)) for event in lost] == [
        (host.caller.who, {"mission": 7, "milliseconds": 5000, "reason": reason}),
        (guest.caller.who, {"mission": 7, "milliseconds": 6000, "reason": reason}),
    ]
    levels = [r.levelno for r in caplog.records if r.name == "acb.statistics"]
    assert levels == [logging.ERROR] * 2
    assert len(caught(caplog, "server.storage_failed")) == 1
    tick_storage_failures(time.monotonic() + 11)
    [event] = caught(caplog, "statistics.not_stored_left_out")
    assert dict(event.fields) == {"count": 1, "call": "SubmitStats"}
    assert event.who is not None
    assert event.who.principal == host.principal
    assert not caught(caplog, "statistics.challenge_stored")
    assert scores(lobby) == []


def test_a_lost_score_does_not_hide_a_lost_result(
    lobby: Lobby, caplog: pytest.LogCaptureFixture
) -> None:
    write_protect(lobby)
    for _ in range(2):
        submit(lobby.host, 5000)
        send_result(lobby.host)
    [score] = caught(caplog, "statistics.challenge_not_stored")
    [result] = caught(caplog, "statistics.not_stored")
    assert (score.fields["milliseconds"], result.fields["experience"]) == (5000, 250)
    tick_storage_failures(time.monotonic() + 11)
    left_out = caught(caplog, "statistics.not_stored_left_out")
    assert [dict(event.fields) for event in left_out] == [
        {"count": 1, "call": "SubmitStats"},
        {"count": 1, "call": "SendPlayerStats"},
    ]


def test_a_score_is_named_too_if_nothing_can_be_read(
    lobby: Lobby, caplog: pytest.LogCaptureFixture
) -> None:
    lobby.database.close()
    submit(lobby.host, 5000)
    [event] = caught(caplog, "statistics.challenge_not_stored")
    assert event.fields["milliseconds"] == 5000


# The boards


def test_the_named_players_come_in_the_order_of_the_board(lobby: Lobby) -> None:
    first, second, third = fill(lobby, 3)
    asked = [third, 70000, first, third, 0, 0xFFFF_FFFF]
    friends = GetFriendScores(mission_type=7, friend_ids=asked)
    assert lobby.host.ask(friends, GetFriendScoresReply).entries == [
        StatboardEntry(player_id=first, player_name="testplayer1", score=1000),
        StatboardEntry(player_id=third, player_name="testplayer3", score=3000),
    ]
    named = GetPlayerRanks(mission_type=7, player_ids=[third, second])
    assert lobby.host.ask(named, GetPlayerRanksReply).entries == [
        LeaderboardEntry(
            rank=2, entry=StatboardEntry(player_id=second, player_name="testplayer2", score=2000)
        ),
        LeaderboardEntry(
            rank=3, entry=StatboardEntry(player_id=third, player_name="testplayer3", score=3000)
        ),
    ]


def test_nobody_named_is_nobody(lobby: Lobby) -> None:
    fill(lobby, 3)
    assert lobby.host.ask(GetFriendScores(mission_type=7), GetFriendScoresReply).entries == []
    assert lobby.host.ask(GetPlayerRanks(mission_type=7), GetPlayerRanksReply).entries == []


def test_the_count_is_of_players(lobby: Lobby) -> None:
    fill(lobby, 3)
    submit(lobby.host, 500)
    assert (count(lobby), count(lobby, 8)) == (3, 0)


def test_a_range_counts_from_0(lobby: Lobby) -> None:
    fill(lobby, 5)
    assert ranks(lobby, 0, 2) == [1, 2]
    assert ranks(lobby, 1, 3) == [2, 3, 4]
    assert ranks(lobby, 3, 256) == [4, 5]
    assert ranks(lobby, 5, 10) == ranks(lobby, 0xFFFF_FFFF, 10) == ranks(lobby, 0, 0) == []


def test_the_rows_near_a_player_stay_inside_the_board(lobby: Lobby) -> None:
    players = fill(lobby, 10)
    assert near(lobby, players[4], 3) == [4, 5, 6]
    assert near(lobby, players[4], 4) == [3, 4, 5, 6]
    assert near(lobby, players[4], 1) == [5]
    assert near(lobby, players[0], 3) == [1, 2, 3]
    assert near(lobby, players[9], 3) == [8, 9, 10]
    assert near(lobby, players[4], 10) == near(lobby, players[9], 256) == [*range(1, 11)]
    assert near(lobby, players[4], 0) == []


def test_who_is_not_on_the_board_gets_its_top(lobby: Lobby) -> None:
    fill(lobby, 3)
    assert near(lobby, 70000, 2) == [1, 2]
    without_a_score = lobby.database.players.principal_for("testplayer9")
    assert near(lobby, without_a_score, 2) == [1, 2]


def test_every_principal_of_a_row_has_an_identity(lobby: Lobby) -> None:
    """The client asks for it, and a row that it cannot resolve is a known crash."""
    fill(lobby, 3)
    request = GetRanks(mission_type=7, range=ResultRange(size=10))
    principals = [row.entry.player_id for row in lobby.host.ask(request, GetRanksReply).entries]
    known = lobby.host.ask(LookupSceNpIds(pids=principals), LookupSceNpIdsReply)
    assert list(known.npids) == principals


@pytest.mark.parametrize(
    ("most", "more"),
    [
        (GetFriendScores(friend_ids=[1] * 256), GetFriendScores(friend_ids=[1] * 257)),
        (GetPlayerRanks(player_ids=[1] * 256), GetPlayerRanks(player_ids=[1] * 257)),
        (GetRanks(range=ResultRange(size=256)), GetRanks(range=ResultRange(size=257))),
        (GetRanksNearPlayer(count=256), GetRanksNearPlayer(count=257)),
    ],
    ids=["GetFriendScores", "GetPlayerRanks", "GetRanks", "GetRanksNearPlayer"],
)
def test_more_than_256_is_refused(lobby: Lobby, most: Request, more: Request) -> None:
    assert isinstance(lobby.host.envelope(most), ReplyEnvelope)
    assert lobby.host.refusal(more) == DENIED


def test_a_board_of_a_failing_database_is_empty(lobby: Lobby) -> None:
    [player] = fill(lobby, 1)
    lobby.database.close()
    friends = GetFriendScores(mission_type=7, friend_ids=[player])
    assert lobby.host.ask(friends, GetFriendScoresReply).entries == []
    named = GetPlayerRanks(mission_type=7, player_ids=[player])
    assert lobby.host.ask(named, GetPlayerRanksReply).entries == []
    assert ranks(lobby, 0, 10) == near(lobby, player, 10) == []
    assert count(lobby) == 0


# Reports about a match


@pytest.fixture
def newer(lobby: Lobby) -> Lobby:
    """Its clients are not known to be 1.0, which has no such call."""
    for console in lobby.host, lobby.guest:
        console.caller.session.build = None
    return lobby


def test_both_reports_of_a_match_have_the_same_begin() -> None:
    """Why `begin` can be in the key: each closing report follows its opening one."""
    opened = set()
    closed = 0
    for body in REPORTS:
        report = SendInformation.decode(bytes.fromhex(body))
        match = (report.pid, report.session_id, report.begin)
        if report.end.packed:
            assert match in opened
            closed += 1
        else:
            assert match not in opened
            opened.add(match)
    assert (len(opened), closed) == (10, 9)


def test_the_logged_reports_leave_one_row_for_each_match(newer: Lobby) -> None:
    consoles = {65536: newer.host, 65537: newer.guest}
    for body in REPORTS:
        console = consoles[SendInformation.decode(bytes.fromhex(body)).pid]
        assert raw(console, newer, SendInformation, bytes.fromhex(body)) == b""
    assert reports(newer) == [
        # session, has_quit, unique_player_max, game_mode, score, kill_number
        (65536, 2, 1, 2, 2, 0, 0),
        (65536, 3, 1, 2, 7, 0, 0),
        (65536, 3, 1, 2, 2, 0, 0),
        (65536, 10, 0, 2, 8, 3450, 2),
        (65536, 20, 0, 2, 13, 3450, 10),
        (65537, 2, 0, 2, 2, 0, 0),
        (65537, 3, 0, 2, 7, 500, 0),
        (65537, 3, 0, 2, 2, 0, 0),
        (65537, 10, 0, 2, 8, 0, 0),
        (65537, 20, 0, 2, 13, 100, 0),
    ]


def test_a_match_report_is_logged(newer: Lobby, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, "acb")
    caplog.clear()
    raw(newer.host, newer, SendInformation, bytes.fromhex(REPORTS[7]))
    [event] = caught(caplog)
    assert (event.name, event.who) == ("statistics.match_reported", newer.host.caller.who)
    assert dict(event.fields) == {
        "session": 10,
        "ended": True,
        "has_quit": False,
        "score": 3450,
        "kills": 2,
    }


def test_a_match_report_is_always_the_callers(
    newer: Lobby, caplog: pytest.LogCaptureFixture
) -> None:
    request = SendInformation(pid=newer.guest.principal, session_id=0xFFFF_FFFF_FFFF_FFFF)
    assert newer.host.ask(request, SendInformationReply) == SendInformationReply()
    assert [row[:2] for row in reports(newer)] == [(newer.host.principal, -1)]
    [event] = caught(caplog, "statistics.of_another")
    assert dict(event.fields) == {"claimed": newer.guest.principal, "call": "SendInformation"}
    caplog.clear()
    for own in 0, newer.host.principal:
        newer.host.ask(SendInformation(pid=own), SendInformationReply)
    assert not caught(caplog, "statistics.of_another")


def test_a_lost_match_report_does_not_hide_a_lost_result(
    newer: Lobby, caplog: pytest.LogCaptureFixture
) -> None:
    """1.05 sends both at the end of a match, and only the result is worth anything."""
    write_protect(newer)
    assert newer.host.ask(SendInformation(), SendInformationReply) == SendInformationReply()
    send_result(newer.host)
    failed = [event.fields["call"] for event in caught(caplog, "server.storage_failed")]
    assert failed == ["SendInformation", "SendPlayerStats"]
    assert len(caught(caplog, "statistics.not_stored")) == 1


# Both


def test_who_is_no_stored_player_stores_nothing(
    newer: Lobby, caplog: pytest.LogCaptureFixture
) -> None:
    caller = newer.host.caller
    for caller.principal, caller.name in (105, "Tracking"), (0, ""):
        caplog.clear()
        submit(newer.host, 5000)
        assert newer.host.ask(SendInformation(), SendInformationReply) == SendInformationReply()
        ignored = caught(caplog, "statistics.of_nobody")
        assert [event.fields["call"] for event in ignored] == ["SubmitStats", "SendInformation"]
        assert not caught(caplog, "server.storage_failed")
    assert scores(newer) == reports(newer) == []


@pytest.mark.parametrize("kind", [SubmitStats, SendInformation])
def test_what_cannot_be_read_is_a_success_too(
    newer: Lobby, caplog: pytest.LogCaptureFixture, kind: type[Request]
) -> None:
    assert raw(newer.host, newer, kind, kind().encode()[:-1]) == b""
    assert len(caught(caplog, "call.unreadable")) == 1
    assert scores(newer) == reports(newer) == []
