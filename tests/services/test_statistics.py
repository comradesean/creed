"""What the game sends after a match and in single player, and what is kept of it."""

import json
import logging
import sqlite3
import time
from collections.abc import Iterator
from contextlib import closing
from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from consoles import Lobby
from server_log import caught

from acb.game import TemplarRules
from acb.log import Who
from acb.messages.common import StatValue, VariantType
from acb.messages.player_stats import (
    ReadPlayerStats,
    ReadPlayerStatsReply,
    SendPlayerStats,
    SendPlayerStatsReply,
    StatQuery,
    SubmittedPart,
    SubmittedStatistic,
)
from acb.messages.single_player_stats import SpStatistic, WritePlayerStats, WritePlayerStatsReply
from acb.messages.sony_np import LookupPrincipalIds, LookupPrincipalIdsReply
from acb.rmc import ReplyEnvelope, Request, RequestEnvelope, decode_envelope
from acb.services import Caller, Session
from acb.services.stored_players import LostEvents
from acb.storage import Database, SinglePlayerValue, StorageError
from acb.storage.statistics import MOST_STATISTICS

DENIED = 0x80010009
FIXTURE = Path(__file__).parents[1] / "fixtures" / "writeplayerstats.hex"


@pytest.fixture
def kept(lobby: Lobby) -> int:
    """The host, who has 1000 experience, and 7 and 9 in statistic 2, of this week."""
    values, principal = {(1, 1): 1000, (2, 1): 7, (2, 2): 9}, lobby.host.principal
    lobby.database.templar_weeks(TemplarRules()).record(principal, values, datetime.now(UTC))
    lobby.database.statistics.record(principal, values)
    return principal


@pytest.fixture
def file_lobby(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Lobby]:
    """A lobby whose database is in a file, which a test can look into."""
    database = Database(tmp_path / "acb.sqlite")
    monkeypatch.setattr("consoles.Database", lambda path: database)
    yield Lobby()
    database.close()


def part(
    which: int,
    value: int,
    policy: int = 2,
    kind: int = VariantType.INT32,
    int64: int = 0,
    double_bits: int = 0,
) -> SubmittedPart:
    content = StatValue(int32=value, int64=int64, double_bits=double_bits, type_tag=kind)
    return SubmittedPart(part=which, value=content, write_policy=policy)


def result(**statistics: list[SubmittedPart]) -> SendPlayerStats:
    """`s1` is statistic 1."""
    return SendPlayerStats(
        statistics=[
            SubmittedStatistic(statistic=int(name[1:]), parts=parts)
            for name, parts in statistics.items()
        ]
    )


def send(lobby: Lobby, request: SendPlayerStats) -> None:
    assert lobby.host.ask(request, SendPlayerStatsReply) == SendPlayerStatsReply()


def single_player_rows(folder: Path) -> list[tuple[int, ...]]:
    with closing(sqlite3.connect(folder / "acb.sqlite")) as raw:
        return raw.execute(
            "SELECT principal, board, property FROM single_player_statistics ORDER BY 1, 2, 3"
        ).fetchall()


# After a match


def test_a_match_is_added_to_the_experience_and_logged(
    lobby: Lobby, kept: int, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, "acb")
    caplog.clear()
    send(lobby, result(s1=[part(1, 250, 0)], s2=[part(1, 8), part(5, 3)]))
    assert lobby.database.statistics.of(kept) == {(1, 1): 1250, (2, 1): 8, (2, 2): 9, (2, 5): 3}
    [record] = caplog.records
    [event] = caught(caplog, "statistics.stored")
    assert (record.name, record.levelno) == ("acb.statistics", logging.INFO)
    assert event.who == lobby.host.caller.who
    assert dict(event.fields) == {"statistics": 2, "parts": 3, "experience": 250, "total": 1250}


def test_a_result_without_experience_tells_the_old_total(
    lobby: Lobby, kept: int, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, "acb")
    send(lobby, result(s2=[part(1, 8)]))
    [event] = caught(caplog, "statistics.stored")
    assert (event.fields["experience"], event.fields["total"]) == (0, 1000)


def test_a_value_above_2_31_is_read_back_the_same(lobby: Lobby) -> None:
    send(lobby, result(s2=[part(1, -2), part(200, 5)]))
    assert lobby.database.statistics.of(lobby.host.principal) == {(2, 1): 0xFFFF_FFFE, (2, 200): 5}
    request = ReadPlayerStats(queries=[StatQuery(statistic=2, parts=[1, 200])])
    [player] = lobby.host.ask(request, ReadPlayerStatsReply).containers
    assert [each.value.int32 for each in player.statistics[0].parts] == [-2, 5]


def test_the_leftovers_of_a_value_are_not_kept(lobby: Lobby, kept: int) -> None:
    send(lobby, result(s2=[part(1, 8, int64=0xFFFF_FFFF_FFFF_FFFF, double_bits=0x7FF0 << 48 | 1)]))
    assert lobby.database.statistics.of(kept)[2, 1] == 8


def test_the_last_of_two_equal_parts_counts(lobby: Lobby, kept: int) -> None:
    twice = result(s1=[part(1, 9999, 0), part(1, 100, 0)], s2=[part(1, 1), part(1, 8)])
    twice.statistics.append(SubmittedStatistic(statistic=1, parts=[part(1, 250, 0)]))
    send(lobby, twice)
    assert lobby.database.statistics.of(kept) == {(1, 1): 1250, (2, 1): 8, (2, 2): 9}


@pytest.mark.parametrize("kind", [each for each in range(7) if each != VariantType.INT32])
def test_a_value_of_another_type_changes_nothing(
    lobby: Lobby, kept: int, caplog: pytest.LogCaptureFixture, kind: int
) -> None:
    before = lobby.database.statistics.of(kept)
    send(lobby, result(s1=[part(1, 250, 0, kind)], s2=[part(1, 0, kind=kind)]))
    assert lobby.database.statistics.of(kept) == before
    [event] = caught(caplog, "statistics.unknown_type")
    assert dict(event.fields) == {"count": 2, "statistic": 1, "part": 1, "type": kind}
    assert not caught(caplog, "statistics.unexpected_policy")
    caplog.clear()
    send(lobby, result(s2=[part(1, 0, kind=kind), part(5, 10)]))
    assert lobby.database.statistics.of(kept) == {**before, (2, 5): 10}


def test_another_policy_is_stored_by_the_rule_and_reported(
    lobby: Lobby, kept: int, caplog: pytest.LogCaptureFixture
) -> None:
    send(lobby, result(s1=[part(1, 250, 0)], s2=[part(1, 8, 2)]))
    assert not caplog.records
    send(lobby, result(s1=[part(1, 250, 2)], s2=[part(1, 5, 0), part(2, 6, 2), part(3, 1, 0)]))
    assert lobby.database.statistics.of(kept) == {(1, 1): 1500, (2, 1): 5, (2, 2): 15, (2, 3): 1}
    [event] = caught(caplog, "statistics.unexpected_policy")
    assert dict(event.fields) == {"count": 3, "statistic": 1, "part": 1, "policy": 2}


def result_of_1_05(score: int, improved: int) -> SendPlayerStats:
    """What the game sends after a match of its first group of modes."""
    week = [part(1, score), part(2, 1, 0), part(3, improved, 0)]
    best = {"s4": [part(1, 35), part(2, score), *(part(which, 0) for which in range(3, 11))]}
    return result(
        s1=[part(1, 250, 0)],
        s10=[part(1, 60)],
        s11=[part(1, 60)],
        s2=week,
        s32=week,
        **(best if improved else {}),
    )


def set_day(monkeypatch: pytest.MonkeyPatch, day: int) -> None:
    """Noon of this day of August 2026, UTC. Week 35 is from the 24th, a Monday, to the 30th."""
    now = datetime(2026, 8, day, 12, tzinfo=UTC).timestamp()
    monkeypatch.setattr(time, "time", lambda: now)


def test_the_matches_of_1_05_are_counted(
    lobby: Lobby, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    set_day(monkeypatch, 26)
    for score, improved in (500, 1), (700, 1), (700, 0):
        send(lobby, result_of_1_05(score, improved))
    assert not caplog.records
    stored = lobby.database.statistics.of(lobby.host.principal)
    assert stored == {
        (1, 1): 750,
        (10, 1): 60,
        (11, 1): 60,
        **{(statistic, 1): 700 for statistic in (2, 32)},
        **{(statistic, 2): 3 for statistic in (2, 32)},
        **{(statistic, 3): 2 for statistic in (2, 32)},
        (4, 1): 35,
        (4, 2): 700,
        **{(4, which): 0 for which in range(3, 11)},
    }


def test_the_game_reads_the_grade_that_its_matches_made(
    lobby: Lobby, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    caplog.set_level(logging.INFO, "acb")
    set_day(monkeypatch, 26)
    weeks = lobby.database.templar_weeks(TemplarRules())
    weeks.begin(date(2026, 8, 17))
    send(lobby, result_of_1_05(500, 1))
    weeks.turn(date(2026, 8, 24))
    query = StatQuery(statistic=33, parts=list(range(1, 9)))
    [player] = lobby.host.ask(ReadPlayerStats(queries=[query]), ReadPlayerStatsReply).containers
    assert [each.value.int32 for each in player.statistics[0].parts] == [1, 1, 1, 1, 1, 500, 1, 1]
    assert not caught(caplog, "statistics.late_week")

    send(lobby, result_of_1_05(700, 1))
    [event] = caught(caplog, "statistics.late_week")
    assert event.who == lobby.host.caller.who
    assert dict(event.fields) == {"week": 35}
    assert not [record for record in caplog.records if record.levelno > logging.INFO]
    stored = lobby.database.statistics.of(lobby.host.principal)
    assert (stored[1, 1], stored[4, 2], stored[2, 2], stored[33, 6]) == (500, 700, 0, 500)


def test_a_result_that_is_lost_counts_for_no_week(
    lobby: Lobby, monkeypatch: pytest.MonkeyPatch
) -> None:
    set_day(monkeypatch, 26)
    lobby.database._connection.execute(
        "CREATE TRIGGER broken BEFORE INSERT ON statistics"
        " BEGIN SELECT raise(ABORT, 'invented'); END"
    )
    send(lobby, result_of_1_05(500, 1))
    weeks = lobby.database._connection.execute("SELECT count(*) FROM templar_weeks")
    assert weeks.fetchone() == (0,)


def test_a_result_of_no_near_week_is_reported_and_stored(
    lobby: Lobby, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    set_day(monkeypatch, 23)
    send(lobby, result_of_1_05(500, 1))
    [record] = caplog.records
    [event] = caught(caplog, "statistics.unknown_week")
    assert record.levelno == logging.WARNING
    assert dict(event.fields) == {"week": 35}
    assert lobby.database.statistics.of(lobby.host.principal)[2, 1] == 500


def test_the_captured_result_of_1_0_is_stored_as_it_came(
    lobby: Lobby, caplog: pytest.LogCaptureFixture
) -> None:
    calls = json.loads((FIXTURE.parent / "calls.json").read_text())
    [body] = [call["body"] for call in calls if call["call"] == "SendPlayerStats"]
    request = SendPlayerStats.decode(bytes.fromhex(body))
    sent = {
        (each.statistic, one.part): one.value.int32
        for each in request.statistics
        for one in each.parts
    }
    assert {statistic for statistic, _ in sent} == {1, 11}
    for _ in range(2):
        send(lobby, request)
    assert not caplog.records
    stored = lobby.database.statistics.of(lobby.host.principal)
    assert stored == {**sent, (1, 1): 2 * sent[1, 1]}


def test_grades_from_a_client_are_not_stored(
    lobby: Lobby, kept: int, caplog: pytest.LogCaptureFixture
) -> None:
    lobby.database.statistics.record(kept, {(3, 2): 7})
    before = lobby.database.statistics.of(kept)
    # Neither the policy nor the type of what is refused is told as well.
    grades = [part(2, 1, 0), part(6, 9999, kind=VariantType.EMPTY)]
    send(lobby, result(s3=grades, s13=grades, s23=grades, s33=grades, s2=[part(1, 8)]))
    assert lobby.database.statistics.of(kept) == {**before, (2, 1): 8}
    [record] = caplog.records
    [event] = caught(caplog, "statistics.grades_from_client")
    assert record.levelno == logging.WARNING
    assert event.who == lobby.host.caller.who
    assert dict(event.fields) == {"count": 8, "statistic": 3, "part": 2}


@pytest.mark.parametrize("statistic", [3, 13, 23, 33])
def test_each_statistic_of_the_grades_is_refused(
    lobby: Lobby, caplog: pytest.LogCaptureFixture, statistic: int
) -> None:
    send(lobby, result(**{f"s{statistic}": [part(1, 1)]}))
    assert lobby.database.statistics.of(lobby.host.principal) == {}
    assert len(caught(caplog, "statistics.grades_from_client")) == 1


@pytest.mark.parametrize(
    ("statistics", "parts", "kept_"),
    [(64, 1, True), (65, 1, False), (1, 256, True), (1, 257, False)],
)
def test_an_enormous_result_is_not_stored(
    lobby: Lobby,
    caplog: pytest.LogCaptureFixture,
    statistics: int,
    parts: int,
    kept_: bool,
) -> None:
    many = [part(which % 256, 5) for which in range(parts)]
    send(lobby, result(**{f"s{number + 100}": many for number in range(statistics)}))
    stored = lobby.database.statistics.of(lobby.host.principal)
    assert len(stored) == (statistics * parts if kept_ else 0)
    warned = caught(caplog, "statistics.result_too_long")
    assert [dict(event.fields) for event in warned] == (
        [] if kept_ else [{"statistics": statistics, "parts": statistics * parts}]
    )


def test_a_result_that_cannot_be_stored_is_still_a_success(
    lobby: Lobby, caplog: pytest.LogCaptureFixture
) -> None:
    lobby.database.close()
    send(lobby, result(s1=[part(1, 250, 0)]))
    report = WritePlayerStats(board_id=1, stats=[SpStatistic(property_id=1)])
    assert lobby.host.ask(report, WritePlayerStatsReply) == WritePlayerStatsReply()
    failed = caught(caplog, "server.storage_failed")
    assert [event.fields["call"] for event in failed] == ["SendPlayerStats", "WritePlayerStats"]
    assert not caught(caplog, "statistics.stored")


def write_protect(lobby: Lobby) -> None:
    lobby.database._connection.execute("PRAGMA query_only = ON")


def test_each_player_whose_result_is_lost_is_named(
    lobby: Lobby, kept: int, caplog: pytest.LogCaptureFixture
) -> None:
    """All players of a match send at about the same time."""
    write_protect(lobby)
    host, guest = lobby.host, lobby.guest
    for console, earned in (host, 250), (guest, 300), (host, 40), (host, 50):
        request = result(s1=[part(1, earned, 0)], s2=[part(1, 8), part(5, 3)])
        assert console.ask(request, SendPlayerStatsReply) == SendPlayerStatsReply()
    lost = caught(caplog, "statistics.not_stored")
    reason = "attempt to write a readonly database"
    counts = {"statistics": 2, "parts": 3, "reason": reason}
    assert [(event.who, dict(event.fields)) for event in lost] == [
        (host.caller.who, {"experience": 250, **counts}),
        (guest.caller.who, {"experience": 300, **counts}),
    ]
    levels = [r.levelno for r in caplog.records if r.name == "acb.statistics"]
    assert levels == [logging.ERROR] * 2
    # The dispatcher still hears of it.
    assert len(caught(caplog, "server.storage_failed")) == 1
    assert not caught(caplog, "statistics.stored")
    assert lobby.database.statistics.of(kept)[1, 1] == 1000


def test_the_lost_results_that_are_not_logged_are_counted(
    lobby: Lobby, caplog: pytest.LogCaptureFixture
) -> None:
    write_protect(lobby)
    for _ in range(3):
        send(lobby, result(s1=[part(1, 250, 0)]))
    lobby.dispatcher.tick(time.monotonic())
    assert not caught(caplog, "statistics.not_stored_left_out")
    lobby.dispatcher.tick(time.monotonic() + 11)
    [event] = caught(caplog, "statistics.not_stored_left_out")
    assert dict(event.fields) == {"count": 2, "call": "SendPlayerStats"}
    assert event.who is not None
    assert (event.who.player, event.who.principal) == ("testplayer1", lobby.host.principal)
    send(lobby, result(s1=[part(1, 250, 0)]))
    assert len(caught(caplog, "statistics.not_stored")) == 2
    lobby.dispatcher.close()
    assert len(caught(caplog, "statistics.not_stored_left_out")) == 1


def test_who_lost_something_is_forgotten(lobby: Lobby, caplog: pytest.LogCaptureFixture) -> None:
    write_protect(lobby)
    send(lobby, result(s1=[part(1, 250, 0)]))
    # What the dispatcher remembers until the stop is one for each kind of call.
    assert list(lobby.failures._limits) == ["SendPlayerStats"]
    lost = LostEvents("SendPlayerStats")
    now = time.monotonic()
    for number in range(20_000):
        lost.allows(Caller(("192.0.2.1", 3074), Session(), 65536 + number, "testplayer1"), now)
    assert len(lost) <= 10_000
    lost.tick(now + 11)
    assert len(lost) == 0
    told = caught(caplog, "statistics.not_stored_left_out")
    assert [(event.who, event.fields["count"]) for event in told] == [(Who(), 19_000)]


def test_a_result_is_named_too_if_nothing_can_be_read(
    lobby: Lobby, caplog: pytest.LogCaptureFixture
) -> None:
    lobby.database.close()
    send(lobby, result(s1=[part(1, 250, 0)]))
    [event] = caught(caplog, "statistics.not_stored")
    assert event.fields["experience"] == 250


@pytest.mark.parametrize("value", [-1, -50, -(1 << 31)])
@pytest.mark.parametrize("which", [1, 2])
def test_a_negative_experience_is_not_added(
    lobby: Lobby, kept: int, caplog: pytest.LogCaptureFixture, which: int, value: int
) -> None:
    """As an unsigned number it would put the player at the maximum for good."""
    lobby.database.statistics.record(kept, {(1, 2): 1000})
    other = 3 - which
    send(lobby, result(s1=[part(which, value, 0), part(other, 250, 0)], s2=[part(1, -1)]))
    assert lobby.database.statistics.of(kept) == {
        (1, which): 1000,
        (1, other): 1250,
        (2, 1): 0xFFFF_FFFF,
        (2, 2): 9,
    }
    [event] = caught(caplog, "statistics.negative_increment")
    assert dict(event.fields) == {"count": 1, "statistic": 1, "part": which, "value": value}


def test_a_negative_number_of_matches_is_not_added(
    lobby: Lobby, kept: int, caplog: pytest.LogCaptureFixture
) -> None:
    week = [part(1, 8), part(2, -1, 0), part(3, 1, 0)]
    send(lobby, result(s2=week, s32=week))
    assert lobby.database.statistics.of(kept) == {
        (1, 1): 1000,
        (2, 1): 8,
        (2, 2): 9,
        (2, 3): 1,
        (32, 1): 8,
        (32, 3): 1,
    }
    [event] = caught(caplog, "statistics.negative_increment")
    assert dict(event.fields) == {"count": 2, "statistic": 2, "part": 2, "value": -1}


def test_the_highest_experience_that_is_added(
    lobby: Lobby, kept: int, caplog: pytest.LogCaptureFixture
) -> None:
    send(lobby, result(s1=[part(1, 0x7FFF_FFFF, 0)]))
    assert lobby.database.statistics.of(kept)[1, 1] == 1000 + 0x7FFF_FFFF
    assert not caplog.records


def test_a_result_that_is_not_logged_as_stored_is_not_stored(
    lobby: Lobby, kept: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    before = lobby.database.statistics.of(kept)

    def fails(principal: int, statistic: int, part: int) -> int:
        raise StorageError("disk I/O error")

    with monkeypatch.context() as patch:
        patch.setattr(lobby.database.statistics, "value_of", fails)
        send(lobby, result(s1=[part(1, 250, 0)], s2=[part(1, 8)]))
    assert lobby.database.statistics.of(kept) == before


def test_reading_is_refused_when_storage_fails(lobby: Lobby, kept: int) -> None:
    """Zeros would become permanent: the game adds its next match to what it is sent."""
    request = ReadPlayerStats(queries=[StatQuery(statistic=2, parts=[1])])
    assert lobby.host.ask(request, ReadPlayerStatsReply)
    lobby.database.close()
    assert lobby.host.refusal(request) == DENIED


def test_every_part_that_is_asked_for_is_answered(lobby: Lobby, kept: int) -> None:
    """In the order of the request, repeated ones too, and with zeros for what is not there."""
    lobby.database.statistics.record(kept, {(2, 200): 5, (0xFFFF_FFFF, 1): 6})
    queries = [
        StatQuery(statistic=2, parts=[2, 1, 2, 3, 200, 0x101]),  # of a part the low byte counts
        StatQuery(statistic=7),
        StatQuery(statistic=0xFFFF_FFFF, parts=[1]),
        StatQuery(statistic=1, parts=[1]),
    ]
    names = ["testplayer1", "testplayer9", "testplayer1", "testplayer2"]
    request = ReadPlayerStats(queries=queries, players=names)
    containers = lobby.host.ask(request, ReadPlayerStatsReply).containers
    assert [(each.principal, each.player_name) for each in containers] == [
        (kept, "testplayer1"),
        (0, "testplayer9"),
        (kept, "testplayer1"),
        (lobby.guest.principal, "testplayer2"),
    ]
    own = [[9, 7, 9, 0, 5, 7], [], [6], [1000]]
    nothing = [[0] * 6, [], [0], [0]]
    assert [
        [[part.value.int32 for part in entry.parts] for entry in each.statistics]
        for each in containers
    ] == [own, nothing, own, nothing]


def work(lobby: Lobby, request: Request) -> int:
    """About how many rows and statements SQLite goes through for a call."""
    done = 0

    def step() -> int:
        nonlocal done
        done += 1
        return 0

    sqlite = lobby.database._connection._sqlite
    sqlite.set_progress_handler(step, 1)
    try:
        lobby.host.envelope(request)
    finally:
        sqlite.set_progress_handler(None, 1)
    return done


@pytest.mark.parametrize(
    "request_",
    [
        ReadPlayerStats(queries=[StatQuery(statistic=1, parts=[1])], players=["testplayer1"] * 64),
        ReadPlayerStats(queries=[StatQuery(statistic=1)], players=["testplayer1"] * 64),
        result(s1=[part(1, 250, 0)]),
    ],
    ids=["one part", "no part", "a result"],
)
def test_what_else_a_player_has_stored_costs_nothing(
    lobby: Lobby, kept: int, request_: Request
) -> None:
    """Anybody can store rows of statistics that nobody knows, and they stay in the file."""
    before = work(lobby, request_)
    rows = {(1000 + number // 256, number % 256): 1 for number in range(5000)}
    lobby.database.statistics.record(kept, rows)
    assert work(lobby, request_) <= before + 10


# In single player


def test_the_captured_single_player_call_is_stored(
    file_lobby: Lobby, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, "acb")
    report = WritePlayerStats.decode(bytes.fromhex(FIXTURE.read_text().strip()))
    host = file_lobby.host
    report.pid = host.principal
    for _ in range(2):
        assert host.ask(report, WritePlayerStatsReply) == WritePlayerStatsReply()
        assert single_player_rows(tmp_path) == [(host.principal, 1, n) for n in range(1, 73)]
    with closing(sqlite3.connect(tmp_path / "acb.sqlite")) as raw:
        found = raw.execute(
            "SELECT value_int, value_text, value_real, type_value, write_policy"
            " FROM single_player_statistics ORDER BY property"
        ).fetchall()
    assert found == [
        (s.value_int, s.value_string, s.value_float, s.type_value, s.write_policy)
        for s in report.stats
    ]
    events = caught(caplog, "statistics.single_player_stored")
    assert [dict(event.fields) for event in events] == [{"board": 1, "properties": 72}] * 2
    assert not caught(caplog, "statistics.of_another")


def test_a_report_is_always_the_callers(
    file_lobby: Lobby, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    host, guest = file_lobby.host, file_lobby.guest
    report = WritePlayerStats(
        board_id=3, pid=guest.principal, stats=[SpStatistic(property_id=4, value_int=5)]
    )
    assert host.ask(report, WritePlayerStatsReply) == WritePlayerStatsReply()
    assert single_player_rows(tmp_path) == [(host.principal, 3, 4)]
    [event] = caught(caplog, "statistics.of_another")
    assert dict(event.fields) == {"claimed": guest.principal, "call": "WritePlayerStats"}


# More than a player may have


def fill(lobby: Lobby, principal: int) -> None:
    """Leaves room for one more of each kind."""
    statistics = lobby.database.statistics
    room = MOST_STATISTICS - statistics.count(principal) - 1
    statistics.record(principal, {(1000 + n // 256, n % 256): 1 for n in range(room)})
    for board in range(100, 120):
        values = [SinglePlayerValue(n, 0, "", 0.0, 0, 0) for n in range(250)]
        statistics.record_single_player(principal, board, values[: 249 if board == 119 else 250])


def test_what_finds_no_place_is_told_and_the_rest_stored(
    lobby: Lobby, kept: int, caplog: pytest.LogCaptureFixture
) -> None:
    fill(lobby, kept)
    caplog.set_level(logging.INFO, "acb")
    caplog.clear()
    send(lobby, result(s1=[part(1, 250, 0)], s5=[part(1, 5), part(2, 6), part(3, 7)]))
    [stored] = caught(caplog, "statistics.stored")
    assert dict(stored.fields) == {"statistics": 2, "parts": 2, "experience": 250, "total": 1250}
    stats = [SpStatistic(property_id=n) for n in (1, 2, 3)]
    for board in 100, 99:  # known ones, and new ones
        report = WritePlayerStats(board_id=board, stats=stats)
        assert lobby.host.ask(report, WritePlayerStatsReply) == WritePlayerStatsReply()
    reports = caught(caplog, "statistics.single_player_stored")
    assert [each.fields["properties"] for each in reports] == [3, 1]
    told = caught(caplog, "statistics.no_place")
    assert [(each.who, dict(each.fields)) for each in told] == [
        (
            lobby.host.caller.who,
            {"call": "SendPlayerStats", "count": 2, "too_long": 0, "limit": 5000},
        ),
        (
            lobby.host.caller.who,
            {"call": "WritePlayerStats", "count": 2, "too_long": 0, "limit": 5000},
        ),
    ]


def test_a_text_that_is_too_long_is_not_stored(
    lobby: Lobby, caplog: pytest.LogCaptureFixture
) -> None:
    def report(*texts: str) -> None:
        stats = [SpStatistic(property_id=n, value_string=text) for n, text in enumerate(texts)]
        request = WritePlayerStats(board_id=1, stats=stats)
        assert lobby.host.ask(request, WritePlayerStatsReply) == WritePlayerStatsReply()

    def texts() -> list[str]:
        rows = lobby.database._connection.execute(
            "SELECT value_text FROM single_player_statistics ORDER BY property"
        )
        return [text for (text,) in rows]

    caplog.set_level(logging.INFO, "acb")
    caplog.clear()
    report("known", "a" * 256)
    assert not caught(caplog, "statistics.no_place")
    report("b" * 257, "c", "d" * 5000)
    assert texts() == ["known", "c"]  # the known value stays, and nothing is cut
    [told] = caught(caplog, "statistics.no_place")
    assert dict(told.fields) == {
        "call": "WritePlayerStats",
        "count": 2,
        "too_long": 2,
        "limit": 5000,
    }
    stored = caught(caplog, "statistics.single_player_stored")
    assert [event.fields["properties"] for event in stored] == [2, 1]
    report("e" * 257)
    assert len(caught(caplog, "statistics.single_player_stored")) == 2


def test_a_call_of_which_nothing_is_stored_is_not_logged_as_stored(
    lobby: Lobby, kept: int, caplog: pytest.LogCaptureFixture
) -> None:
    fill(lobby, kept)
    lobby.database.statistics.record(kept, {(5, 1): 1})
    lobby.database.statistics.record_single_player(
        kept, 119, [SinglePlayerValue(249, 0, "", 0.0, 0, 0)]
    )
    caplog.set_level(logging.INFO, "acb")
    caplog.clear()
    send(lobby, result(s5=[part(2, 6)]))
    report = WritePlayerStats(board_id=99, stats=[SpStatistic(property_id=1)])
    lobby.host.ask(report, WritePlayerStatsReply)
    assert [event.name for event in caught(caplog)] == ["statistics.no_place"] * 2


def test_what_finds_no_place_does_not_fill_the_log(
    lobby: Lobby, kept: int, caplog: pytest.LogCaptureFixture
) -> None:
    fill(lobby, kept)
    fill(lobby, lobby.guest.principal)
    caplog.clear()
    request = result(s5=[part(1, 5), part(2, 6)])
    for _ in range(9):
        send(lobby, request)
    lobby.guest.ask(request, SendPlayerStatsReply)  # at another address
    told = caught(caplog, "statistics.no_place")
    assert [each.who for each in told] == [lobby.host.caller.who] * 5 + [lobby.guest.caller.who]
    lobby.dispatcher.tick(time.monotonic() + 61)
    [left_out] = caught(caplog, "statistics.no_place_left_out")
    assert left_out.who is not None
    assert (left_out.who.address, dict(left_out.fields)) == ("192.0.2.1", {"count": 4})


# Who may store


def test_tracking_stores_nothing(
    file_lobby: Lobby, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caller = file_lobby.host.caller
    for caller.principal, caller.name in (105, "Tracking"), (0, ""):
        caplog.clear()
        send(file_lobby, result(s1=[part(1, 250, 0)]))
        report = WritePlayerStats(board_id=1, stats=[SpStatistic(property_id=1)])
        assert file_lobby.host.ask(report, WritePlayerStatsReply) == WritePlayerStatsReply()
        ignored = caught(caplog, "statistics.of_nobody")
        assert [event.fields["call"] for event in ignored] == [
            "SendPlayerStats",
            "WritePlayerStats",
        ]
        assert not caught(caplog, "server.storage_failed")
    with closing(sqlite3.connect(tmp_path / "acb.sqlite")) as raw:
        assert raw.execute("SELECT count(*) FROM statistics").fetchone() == (0,)
    assert single_player_rows(tmp_path) == []


@pytest.mark.parametrize(
    "request_",
    [
        result(s1=[part(1, 250, 0)]),
        WritePlayerStats(board_id=1, stats=[SpStatistic(property_id=1)]),
    ],
    ids=["SendPlayerStats", "WritePlayerStats"],
)
def test_a_call_that_cannot_be_read_is_a_success_too(
    lobby: Lobby, kept: int, request_: Request
) -> None:
    before = lobby.database.statistics.of(kept)
    call = RequestEnvelope(request_.protocol, 7, request_.method, request_.encode()[:-1])
    answer = lobby.dispatcher.answer(call.encode(), lobby.host.caller)
    assert answer is not None
    assert decode_envelope(answer) == ReplyEnvelope(call.protocol, 7, call.method, b"")
    assert lobby.database.statistics.of(kept) == before


# Identities


def test_an_identity_goes_back_as_it_came(lobby: Lobby) -> None:
    known = b"testplayer2\0" + bytes(range(1, 25))
    short = b"testplayer1"
    unknown, nobody = b"testplayer9".ljust(36, b"\0"), bytes(36)
    request = LookupPrincipalIds(npids=[known, unknown, nobody, b"", short])
    reply = lobby.host.ask(request, LookupPrincipalIdsReply)
    assert reply.pids == {known: lobby.guest.principal, short: lobby.host.principal}


def test_the_name_of_an_identity_has_at_most_16_bytes(lobby: Lobby) -> None:
    principal = lobby.database.players.principal_for("testplayer123456")
    identity = b"testplayer123456" + b"\x01" * 20
    reply = lobby.host.ask(LookupPrincipalIds(npids=[identity]), LookupPrincipalIdsReply)
    assert reply.pids == {identity: principal}
    assert lobby.database.players.principal_of("testplayer9") is None
