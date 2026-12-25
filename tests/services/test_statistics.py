"""What the game sends after a match and in single player, and what is kept of it."""

import logging
import sqlite3
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path

import pytest
from consoles import Lobby
from server_log import caught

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
from acb.storage import Database, StorageError

DENIED = 0x80010009
FIXTURE = Path(__file__).parents[1] / "fixtures" / "writeplayerstats.hex"


@pytest.fixture
def kept(lobby: Lobby) -> int:
    """The host, who has 1000 experience, and 7 and 9 in statistic 2."""
    lobby.database.statistics.record(lobby.host.principal, {(1, 1): 1000, (2, 1): 7, (2, 2): 9})
    return lobby.host.principal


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
    send(lobby, result(s2=[part(1, 0, kind=kind), part(2, 10)]))
    assert lobby.database.statistics.of(kept) == {**before, (2, 2): 10}


def test_another_policy_is_stored_by_the_rule_and_reported(
    lobby: Lobby, kept: int, caplog: pytest.LogCaptureFixture
) -> None:
    send(lobby, result(s1=[part(1, 250, 0)], s2=[part(1, 8, 2)]))
    assert not caplog.records
    send(lobby, result(s1=[part(1, 250, 2)], s2=[part(1, 5, 0), part(2, 6, 2)]))
    assert lobby.database.statistics.of(kept) == {(1, 1): 1500, (2, 1): 5, (2, 2): 6}
    [event] = caught(caplog, "statistics.unexpected_policy")
    assert dict(event.fields) == {"count": 2, "statistic": 1, "part": 1, "policy": 2}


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
    send(lobby, result(**{f"s{number + 2}": many for number in range(statistics)}))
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


def test_a_result_that_is_not_logged_as_stored_is_not_stored(
    lobby: Lobby, kept: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    before = lobby.database.statistics.of(kept)

    def fails(principal: int) -> dict[tuple[int, int], int]:
        raise StorageError("disk I/O error")

    with monkeypatch.context() as patch:
        patch.setattr(lobby.database.statistics, "of", fails)
        send(lobby, result(s1=[part(1, 250, 0)], s2=[part(1, 8)]))
    assert lobby.database.statistics.of(kept) == before


def test_reading_is_refused_when_storage_fails(lobby: Lobby, kept: int) -> None:
    """Zeros would become permanent: the game adds its next match to what it is sent."""
    request = ReadPlayerStats(queries=[StatQuery(statistic=2, parts=[1])])
    assert lobby.host.ask(request, ReadPlayerStatsReply)
    lobby.database.close()
    assert lobby.host.refusal(request) == DENIED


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
    assert dict(event.fields) == {"claimed": guest.principal}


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
