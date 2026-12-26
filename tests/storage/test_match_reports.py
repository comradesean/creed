"""What is kept of the reports of 1.05 about a match."""

import time
from collections.abc import Iterator
from dataclasses import astuple, replace

import pytest

from acb.storage import Database, MatchReport, StorageError

BEGIN, END = 0x1F_AA32_7032, 0x1F_AA32_70F4
HIGHEST = 0xFFFF_FFFF_FFFF_FFFF

OPENING = MatchReport(
    session=2,
    begin=BEGIN,
    end=0,
    host=True,
    has_quit=False,
    unique_player_max=6,
    game_mode=13,
    platform=0,
    score=0,
    kill_number=0,
)
CLOSING = replace(OPENING, end=END, score=3450, kill_number=2)
QUIT = replace(OPENING, end=END, has_quit=True, unique_player_max=0, game_mode=4)


@pytest.fixture
def database() -> Iterator[Database]:
    database = Database(None)
    yield database
    database.close()


@pytest.fixture
def player(database: Database) -> int:
    return database.players.principal_for("testplayer1")


def stored(database: Database) -> list[tuple[int, ...]]:
    """The rows without the time, as SQLite has them."""
    return database._connection.execute(
        'SELECT principal, session, "begin", "end", host, has_quit, unique_player_max,'
        " game_mode, platform, score, kill_number FROM match_reports"
        ' ORDER BY principal, session, "begin"'
    ).fetchall()


def test_the_second_report_of_a_match_replaces_the_first(database: Database, player: int) -> None:
    database.match_reports.record(player, OPENING)
    assert stored(database) == [(player, *astuple(OPENING))]
    changed = replace(CLOSING, host=False, unique_player_max=5, game_mode=8, platform=1)
    database.match_reports.record(player, changed)
    assert stored(database) == [(player, *astuple(changed))]


def test_who_quits_keeps_the_mode_and_the_players(database: Database, player: int) -> None:
    database.match_reports.record(player, OPENING)
    kept = replace(QUIT, game_mode=13, unique_player_max=6)
    for _ in range(2):
        database.match_reports.record(player, QUIT)
        assert stored(database) == [(player, *astuple(kept))]


def test_a_quit_without_an_earlier_report_is_kept_as_it_came(
    database: Database, player: int
) -> None:
    database.match_reports.record(player, QUIT)
    assert stored(database) == [(player, *astuple(QUIT))]


def test_a_session_number_that_is_used_again_is_another_match(
    database: Database, player: int
) -> None:
    later = replace(OPENING, begin=BEGIN + 1, game_mode=7)
    database.match_reports.record(player, CLOSING)
    database.match_reports.record(player, later)
    assert stored(database) == [(player, *astuple(CLOSING)), (player, *astuple(later))]


def test_each_player_of_a_match_has_a_report(database: Database, player: int) -> None:
    other = database.players.principal_for("testplayer2")
    database.match_reports.record(player, CLOSING)
    database.match_reports.record(other, QUIT)
    assert stored(database) == [(player, *astuple(CLOSING)), (other, *astuple(QUIT))]


def test_numbers_of_64_bits(database: Database, player: int) -> None:
    """SQLite has only signed ones, so the upper half is stored as negative numbers."""
    highest = replace(OPENING, session=HIGHEST, begin=HIGHEST, end=HIGHEST)
    middle = replace(OPENING, session=1 << 63, begin=1 << 63, end=(1 << 63) - 1)
    for report in highest, highest, middle:
        database.match_reports.record(player, report)
    lowest = -(1 << 63)
    assert [row[1:4] for row in stored(database)] == [
        (lowest, lowest, (1 << 63) - 1),
        (-1, -1, -1),
    ]


def test_the_signed_values_of_the_wire(database: Database, player: int) -> None:
    low = replace(
        OPENING,
        unique_player_max=-(1 << 31),
        game_mode=-128,
        platform=-1,
        score=-50,
        kill_number=-(1 << 31),
    )
    database.match_reports.record(player, low)
    assert stored(database) == [(player, *astuple(low))]


def test_the_newest_reports_of_a_player_are_kept(
    database: Database, player: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = 1_800_000_000
    monkeypatch.setattr(time, "time", lambda: now)
    other = database.players.principal_for("testplayer2")
    database.match_reports.record(other, OPENING)
    # The numbers of sessions fall, as after a restart of the server.
    for number in range(150):
        now += 60
        database.match_reports.record(player, replace(OPENING, session=1000 - number))
    sessions = [row[1] for row in stored(database) if row[0] == player]
    assert sessions == [*range(851, 951)]
    # The second report of the oldest makes it the newest, and takes no place.
    now += 60
    database.match_reports.record(player, replace(CLOSING, session=950))
    database.match_reports.record(player, replace(OPENING, session=5))
    sessions = [row[1] for row in stored(database) if row[0] == player]
    assert sessions == [5, *range(851, 949), 950]
    assert [row[1] for row in stored(database) if row[0] == other] == [2]


def test_a_new_report_is_kept_if_the_clock_was_set_back(
    database: Database, player: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = 1_800_000_000
    monkeypatch.setattr(time, "time", lambda: now)
    for number in range(100):
        database.match_reports.record(player, replace(OPENING, session=1000 + number))
    now -= 3600
    database.match_reports.record(player, OPENING)
    database.match_reports.record(player, QUIT)
    kept = replace(QUIT, game_mode=13, unique_player_max=6)
    assert stored(database)[0] == (player, *astuple(kept))
    assert len(stored(database)) == 100


def test_new_reports_push_out_those_of_a_clock_that_was_ahead(
    database: Database, player: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = 1_800_000_000
    monkeypatch.setattr(time, "time", lambda: now)
    for number in range(100):
        database.match_reports.record(player, replace(OPENING, session=1000 + number))
    now -= 86_400
    for number in range(2):
        database.match_reports.record(player, replace(OPENING, session=1 + number))
    sessions = [row[1] for row in stored(database)]
    assert sessions[:2] == [1, 2]
    assert len(sessions) == 100


def test_a_report_to_a_closed_database_is_an_error(database: Database, player: int) -> None:
    database.close()
    with pytest.raises(StorageError):
        database.match_reports.record(player, OPENING)
