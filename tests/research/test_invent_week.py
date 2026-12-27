"""The invented week of live test 5, on databases that are made here."""

import subprocess
import sys
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from acb.game import ModeGroup, TemplarRules
from acb.services.grade_updates import GradeUpdates, WeeklyTime
from acb.storage import Database

_TOOL = Path(__file__).parents[2] / "research" / "tools" / "invent_week.py"
_SUNDAY = datetime(2026, 12, 27, 9, tzinfo=UTC)


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    """One made for a test, with the copy of a database that has a player."""
    (tmp_path / "THIS-IS-A-TEST").touch()
    with closing(Database(tmp_path / "data" / "acb.sqlite")) as database:
        principal = database.players.principal_for("testplayer1", starting_xp=1000)
        database.statistics.record(principal, {(1, 1): 5000, (11, 2): 700})
    return tmp_path


def _write(folder: Path, name: str = "testplayer1", now: datetime = _SUNDAY) -> int:
    from invent_week import InventedWeek, database_of

    with closing(Database(database_of(folder))) as database:
        return InventedWeek(database, now).write(name)


def _refusal(folder: Path, name: str = "testplayer1") -> str:
    from invent_week import Refused

    with pytest.raises(Refused) as refused:
        _write(folder, name)
    return str(refused.value)


def _turn(database: Database, now: datetime, at: str) -> None:
    weeks = database.templar_weeks(TemplarRules())
    GradeUpdates(weeks, WeeklyTime.parse(at), lambda: now).catch_up()


def _figures(database: Database) -> dict[tuple[int, int], int]:
    principal = database.players.principal_of("testplayer1")
    assert principal is not None
    return database.statistics.of(principal)


def test_the_turn_gives_the_figures_of_the_guide(folder: Path) -> None:
    """Those in the tables of research/notes/live-test-5.md: grade, position in it, players in it,
    position in the pyramid, players in it, score."""
    assert _write(folder) == 24
    with closing(Database(folder / "data" / "acb.sqlite")) as database:
        before = _figures(database)
        _turn(database, _SUNDAY, "sunday 23:59")  # the setting of the first start
        assert _figures(database) == before
        _turn(database, _SUNDAY + timedelta(minutes=10), "sunday 09:10")
        after = _figures(database)
        rows = database.leaderboards.board(3, 1)
        best = [row.name for row in rows[:2]]

    assert {
        group: tuple(after[group.grade_statistic, part] for part in (2, 3, 4, 1, 5, 6))
        for group in ModeGroup
    } == {
        ModeGroup.FREE_FOR_ALL: (6, 2, 3, 9, 25, 10_800),
        ModeGroup.CO_OP: (9, 3, 3, 17, 21, 5_400),
        ModeGroup.TEAM: (5, 1, 1, 4, 11, 2_200),
        ModeGroup.ALL: (7, 1, 3, 11, 25, 18_400),
    }
    assert (len(rows), best) == (25, ["INVENTED_01", "INVENTED_02"])


def test_the_player_keeps_everything_else_and_has_scores_of_both_weeks(folder: Path) -> None:
    with closing(Database(folder / "data" / "acb.sqlite")) as database:
        before = _figures(database)
    _write(folder)
    with closing(Database(folder / "data" / "acb.sqlite")) as database:
        after = _figures(database)
    assert {key: after[key] for key in before} == before
    # This week's, as the game reads them: week 52, and its best matches.
    assert [after[4, part] for part in range(1, 11)] == [52, 1500, 1000, 0, 800, 0, 0, 0, 0, 0]
    assert [after[32, part] for part in (1, 2, 3)] == [3300, 3, 3]


def test_a_folder_that_is_not_marked_is_refused(folder: Path) -> None:
    (folder / "THIS-IS-A-TEST").unlink()
    kept = (folder / "data" / "acb.sqlite").read_bytes()
    assert "THIS-IS-A-TEST" in _refusal(folder)
    assert (folder / "data" / "acb.sqlite").read_bytes() == kept


def test_the_folder_of_the_server_is_refused_also_with_the_mark(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import invent_week

    monkeypatch.setattr(invent_week, "_REPOSITORY", folder.resolve())
    assert "holds the server itself" in _refusal(folder)


def test_a_link_to_another_database_is_refused(folder: Path, tmp_path: Path) -> None:
    marked = tmp_path / "marked"
    (marked / "data").mkdir(parents=True)
    (marked / "THIS-IS-A-TEST").touch()
    (marked / "data" / "acb.sqlite").hardlink_to(folder / "data" / "acb.sqlite")
    assert "is a link" in _refusal(marked)


def test_a_player_who_is_not_there_is_refused_and_nothing_is_written(folder: Path) -> None:
    assert 'no player "Testplayer1"' in _refusal(folder, "Testplayer1")
    with closing(Database(folder / "data" / "acb.sqlite")) as database:
        assert database.players.principal_of("INVENTED_01") is None
        assert database.templar_weeks(TemplarRules()).last_turned() is None


def test_a_second_time_is_refused(folder: Path) -> None:
    _write(folder)
    assert "already" in _refusal(folder)


def test_a_week_whose_grades_are_made_is_refused(folder: Path) -> None:
    with closing(Database(folder / "data" / "acb.sqlite")) as database:
        _turn(database, _SUNDAY, "monday 00:00")
    assert "too late" in _refusal(folder)


def test_the_command(folder: Path) -> None:
    def run(*arguments: str) -> subprocess.CompletedProcess[str]:
        command = [sys.executable, str(_TOOL), *arguments]
        return subprocess.run(command, capture_output=True, text=True, timeout=60, check=False)

    done = run(str(folder), "testplayer1")
    assert (done.returncode, done.stderr) == (0, "")
    assert done.stdout.startswith("24 invented players and testplayer1 have results of last week")
    again = run(str(folder), "testplayer1")
    assert (again.returncode, again.stdout) == (1, "")
    assert again.stderr.startswith("error: the invented players are there already")
