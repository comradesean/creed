"""Cleaning up: which event logs of older runs go, and that nothing else ever does."""

import logging
import os
import sys
from collections.abc import Callable, Iterator
from datetime import datetime
from pathlib import Path

import pytest

from acb.capture import RunFolder
from acb.log import Event
from acb.log.runs import clean_up
from acb.log.writer import FileSink

CURRENT = "2026-12-24-18-05-09"
OLD = "2026-12-01-10-00-00"
OLDER = "2026-11-30-10-00-00"


@pytest.fixture(autouse=True)
def _on(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG, "acb")


@pytest.fixture
def runs(tmp_path: Path) -> Path:
    folder = tmp_path / "runs"
    make(folder / CURRENT)
    return folder


def make(folder: Path, *names: str) -> Path:
    folder.mkdir(parents=True)
    for name in names or ("events.jsonl",):
        (folder / name).write_text("{}\n", encoding="utf-8")
    return folder


def clean(runs: Path, keep: int = 1) -> int:
    return clean_up(runs, keep, runs / CURRENT)


def everything(folder: Path) -> list[str]:
    return sorted(path.relative_to(folder).as_posix() for path in folder.rglob("*"))


def logged(caplog: pytest.LogCaptureFixture) -> list[tuple[str, int, object]]:
    found = []
    for record in caplog.records:
        assert record.name == "acb.server"
        assert isinstance(record.msg, Event)
        assert str(record.msg)
        found.append((record.msg.name, record.levelno, record.msg.fields["count"]))
    return found


def test_the_newest_runs_are_kept_and_the_current_is_one(
    runs: Path, caplog: pytest.LogCaptureFixture
) -> None:
    names = [f"2026-12-{day:02}-10-00-00" for day in range(1, 8)]
    for name in names:
        make(runs / name, "events.jsonl", "events.2.jsonl", "events.10.jsonl")
    assert clean(runs, keep=4) == 4
    assert sorted(path.name for path in runs.iterdir()) == [*names[4:], CURRENT]
    assert logged(caplog) == [("server.runs_cleaned", logging.INFO, 4)]


def test_nothing_to_do_is_not_logged(runs: Path, caplog: pytest.LogCaptureFixture) -> None:
    make(runs / OLD)
    assert clean(runs, keep=2) == 0
    assert (runs / OLD / "events.jsonl").exists()
    assert caplog.records == []


def test_runs_of_the_same_second_are_in_the_order_of_their_start(tmp_path: Path) -> None:
    paths = [RunFolder.create(tmp_path, datetime(2026, 12, 24)).path for _ in range(11)]
    for path in paths:
        (path / "events.jsonl").touch()
    assert clean_up(tmp_path, 2, paths[-1]) == 9
    assert set(tmp_path.iterdir()) == set(paths[-2:])


def test_a_run_that_is_not_older_is_kept(runs: Path) -> None:
    # Of a server that started a moment later, or of a clock that was wrong.
    make(runs / f"{CURRENT}-2")
    make(runs / "2027-01-01-00-00-00")
    before = everything(runs)
    assert clean(runs) == 0
    assert everything(runs) == before


def test_a_current_folder_of_another_name_cleans_nothing(runs: Path) -> None:
    make(runs / OLD)
    assert clean_up(runs, 1, runs / "mine") == 0
    assert (runs / OLD).exists()


@pytest.mark.parametrize("keep", [0, -1])
def test_at_least_one_run_is_kept(runs: Path, keep: int) -> None:
    make(runs / OLD)
    with pytest.raises(ValueError):
        clean(runs, keep)
    assert (runs / OLD / "events.jsonl").exists()


@pytest.mark.parametrize("recording", ["traffic.acbcap", "TRAFFIC.ACBCAP", "match 1.acbcap.bak"])
def test_a_run_with_a_recording_is_left_whole(runs: Path, recording: str) -> None:
    make(runs / OLD, "events.jsonl", "events.2.jsonl", recording)
    before = everything(runs)
    assert clean(runs) == 0
    assert everything(runs) == before


def test_other_files_of_a_run_stay(runs: Path) -> None:
    own = ["RPCS3-A-step5.log", "events.log", "events-copy.jsonl", "events.old.jsonl"]
    own += ["events.1.jsonl", "events.02.jsonl", "events.jsonl.bak", "my events.jsonl"]
    make(runs / OLD, "events.jsonl", "events.2.jsonl", *own)
    make(runs / OLDER, "events.log")
    assert clean(runs) == 1
    assert sorted(path.name for path in (runs / OLD).iterdir()) == sorted(own)
    assert everything(runs / OLDER) == ["events.log"]
    assert clean(runs) == 0


def test_the_live_numbers_go_with_the_log(runs: Path, caplog: pytest.LogCaptureFixture) -> None:
    make(runs / OLD, "events.jsonl", "status.json", "status.json.tmp")
    make(runs / OLDER, "events.jsonl", "status.json", "notes.txt")
    assert clean(runs) == 2
    assert everything(runs) == [OLDER, f"{OLDER}/notes.txt", CURRENT, f"{CURRENT}/events.jsonl"]


def test_live_numbers_that_were_left_go_later(runs: Path, caplog: pytest.LogCaptureFixture) -> None:
    """Such as those that a program had open when the log was deleted."""
    make(runs / OLD, "status.json")
    assert clean(runs) == 0
    assert everything(runs) == [CURRENT, f"{CURRENT}/events.jsonl"]
    assert caplog.records == []


def test_live_numbers_in_use_are_no_failure_of_the_log(
    runs: Path, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(path: Path, missing_ok: bool = False) -> None:
        if path.name == "status.json":
            raise PermissionError
        unlink(path, missing_ok)

    unlink = Path.unlink
    make(runs / OLD, "events.jsonl", "status.json", "status.json.tmp")
    with monkeypatch.context() as patch:
        patch.setattr(Path, "unlink", refuse)
        assert clean(runs) == 1
    assert logged(caplog) == [("server.runs_cleaned", logging.INFO, 1)]
    assert everything(runs / OLD) == ["status.json"]
    assert clean(runs) == 0
    assert not (runs / OLD).exists()


def test_the_live_numbers_of_a_recorded_run_stay(runs: Path) -> None:
    make(runs / OLD, "events.jsonl", "status.json", "traffic.acbcap")
    before = everything(runs)
    assert clean(runs) == 0
    assert everything(runs) == before


def test_a_folder_named_like_a_part_stays(runs: Path) -> None:
    make(runs / OLD / "events.jsonl", "kept")
    make(runs / OLDER / "deeper")
    before = everything(runs)
    assert clean(runs) == 0
    assert everything(runs) == before


def test_an_empty_folder_that_lost_nothing_stays(runs: Path) -> None:
    (runs / OLD).mkdir()
    assert clean(runs) == 0
    assert (runs / OLD).is_dir()


@pytest.mark.parametrize(
    "name",
    [
        "photos",
        f"{OLD}-backup",
        f"{OLD}-1",
        f"{OLD}-02",
        f"{OLD} (2)",
        f"copy of {OLD}",
        "2026-13-01-10-00-00",
        "2026-02-30-10-00-00",
        "2026-12-01",
        "2026-12-01-10-00",
        "\u0662\u0660\u0662\u0666-12-01-10-00-00",
    ],
)
def test_a_foreign_folder_is_not_touched(runs: Path, name: str) -> None:
    make(runs / name)
    assert clean(runs) == 0
    assert (runs / name / "events.jsonl").exists()


def test_what_is_no_run_takes_no_place_of_one(runs: Path) -> None:
    (runs / "2026-12-20-10-00-00").write_text("a file named like a run", encoding="utf-8")
    make(runs / "2026-12-19-10-00-00-backup")
    make(runs / OLD)
    before = everything(runs)
    assert clean(runs, keep=2) == 0
    assert clean(runs, keep=1) == 1
    assert everything(runs) == [name for name in before if not name.startswith(OLD)]


# Links


def symlink(link: Path, target: Path) -> None:
    try:
        link.symlink_to(target, target_is_directory=target.is_dir())
    except OSError:
        pytest.skip("this account may not make symbolic links")


def junction(link: Path, target: Path) -> None:
    if sys.platform != "win32":
        pytest.skip("only Windows has junctions")
    import _winapi

    _winapi.CreateJunction(str(target), str(link))


@pytest.mark.parametrize("make_link", [symlink, junction])
def test_a_run_that_is_a_link_is_not_followed(
    runs: Path, tmp_path: Path, make_link: Callable[[Path, Path], None]
) -> None:
    elsewhere = make(tmp_path / "elsewhere")
    make_link(runs / OLD, elsewhere)
    assert (runs / OLD / "events.jsonl").exists()
    assert clean(runs) == 0
    assert (runs / OLD / "events.jsonl").exists()
    assert everything(elsewhere) == ["events.jsonl"]


@pytest.mark.parametrize("make_link", [symlink, junction])
def test_a_link_within_a_run_is_kept(
    runs: Path, tmp_path: Path, make_link: Callable[[Path, Path], None]
) -> None:
    elsewhere = make(tmp_path / "elsewhere")
    make(runs / OLD, "events.2.jsonl")
    make_link(runs / OLD / "events.jsonl", elsewhere)
    assert clean(runs) == 1
    assert [path.name for path in (runs / OLD).iterdir()] == ["events.jsonl"]
    assert everything(elsewhere) == ["events.jsonl"]


# In use, and failures


@pytest.fixture
def running(runs: Path) -> Iterator[Path]:
    """The folder of another server that still runs, with parts it has closed."""
    folder = runs / OLDER
    folder.mkdir()
    sink = FileSink(folder, 1_000)
    padding = "x" * 300
    records = [logging.makeLogRecord({"name": "acb.call", "msg": padding}) for _ in range(3)]
    sink.write(records)
    yield folder
    sink.close()


def test_a_server_that_still_runs_keeps_all_its_parts(
    runs: Path, running: Path, caplog: pytest.LogCaptureFixture
) -> None:
    make(runs / OLD)
    parts = ["events.2.jsonl", "events.3.jsonl", "events.jsonl"]
    assert everything(running) == parts
    assert clean(runs) == 1  # and goes on with the others
    assert everything(running) == parts
    assert not (runs / OLD).exists()
    assert logged(caplog) == [
        ("server.runs_cleaned", logging.INFO, 1),
        ("server.runs_not_cleaned", logging.WARNING, 1),
    ]


def test_a_folder_that_cannot_be_deleted_is_no_failure(
    runs: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def refuse(self: Path) -> None:
        raise PermissionError

    make(runs / OLD)
    monkeypatch.setattr(Path, "rmdir", refuse)
    assert clean(runs) == 1
    assert everything(runs / OLD) == []
    assert logged(caplog) == [("server.runs_cleaned", logging.INFO, 1)]


def test_runs_that_cannot_be_listed_is_a_warning(
    runs: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def refuse(path: object) -> list[str]:
        raise PermissionError("private")

    make(runs / OLD)
    monkeypatch.setattr(os, "listdir", refuse)
    assert clean(runs) == 0
    [record] = caplog.records
    assert record.levelno == logging.WARNING
    assert "PermissionError" in record.getMessage()
    assert "private" not in record.getMessage()
