"""The log as the server starts it: what reaches which output, and what is left afterwards."""

import json
import logging
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from acb.log import AREAS, OFF, EventLog, Levels, LogSettings, start_logging, stop_logging
from acb.log import setup as log_setup
from acb.log.writer import Writer

LOGGERS = ["acb", "asyncio", *(f"acb.{area}" for area in AREAS)]
#: Those that the other modules still log with.
OLD_LOGGERS = ["acb.app", "acb.capture", "acb.game", "acb.prudp", "acb.services"]


@pytest.fixture(autouse=True)
def _no_log_left_open() -> Iterator[None]:
    yield
    stop_logging()


def entries(folder: Path) -> list[dict[str, Any]]:
    stop_logging()
    text = (folder / "events.jsonl").read_text(encoding="ascii")
    return [json.loads(line) for line in text.splitlines()]


def names(folder: Path) -> list[str]:
    return [entry["event"] for entry in entries(folder)]


def state() -> list[tuple[int, bool, list[logging.Handler]]]:
    loggers = [logging.getLogger(name) for name in LOGGERS + OLD_LOGGERS]
    return [(logger.level, logger.propagate, list(logger.handlers)) for logger in loggers]


def settings(console: Levels, file: Levels) -> LogSettings:
    return LogSettings(console=console, file=file)


def test_the_defaults() -> None:
    assert LogSettings() == LogSettings(Levels(logging.INFO), Levels(logging.INFO), 30, 100)


def test_the_level_of_an_area() -> None:
    levels = Levels(logging.WARNING, {"call": logging.DEBUG, "web": OFF})
    assert [levels.of(area) for area in ("call", "web", "server")] == [10, OFF, 30]
    assert str(levels) == "WARNING, call DEBUG, web OFF"
    assert str(Levels()) == "INFO"


def test_an_event_reaches_both_outputs(tmp_path: Path, capfd: pytest.CaptureFixture[str]) -> None:
    start_logging(tmp_path, LogSettings())
    EventLog("call").info("call.answered", "call {number}", number=5)
    EventLog("call").debug("call.detail", "")
    [entry] = entries(tmp_path)
    assert (entry["event"], entry["area"], entry["number"]) == ("call.answered", "call", 5)
    [line] = capfd.readouterr().err.splitlines()
    assert line.endswith("INFO    call         call 5")


def test_an_area_differs_from_the_default(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    console = Levels(logging.WARNING, {"matchmaking": logging.DEBUG})
    start_logging(tmp_path, settings(console, Levels(logging.ERROR)))
    for area in ("matchmaking", "call"):
        events = EventLog(area)
        assert events.enabled(logging.DEBUG) == (area == "matchmaking")
        assert not EventLog("call").enabled(logging.INFO)
        for level in (logging.DEBUG, logging.INFO, logging.WARNING, logging.ERROR):
            events.log(level, "a.event", "{area_} {level_}", area_=area, level_=level)
    assert [(e["area"], e["level"]) for e in entries(tmp_path)] == [
        ("matchmaking", "ERROR"),
        ("call", "ERROR"),
    ]
    shown = [tuple(line.split()[-2:]) for line in capfd.readouterr().err.splitlines()]
    assert shown == [("matchmaking", str(level)) for level in (10, 20, 30, 40)] + [
        ("call", "30"),
        ("call", "40"),
    ]


def test_the_file_can_take_more_than_the_console(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    start_logging(tmp_path, settings(Levels(OFF), Levels(logging.DEBUG)))
    EventLog("web").debug("web.detail", "small")
    EventLog("web").error("web.failed", "large")
    assert names(tmp_path) == ["web.detail", "web.failed"]
    assert capfd.readouterr().err == ""


def test_off_for_both_ends_at_the_first_check(tmp_path: Path) -> None:
    off = Levels(areas={"call": OFF})
    start_logging(tmp_path, settings(off, off))
    assert not EventLog("call").enabled(logging.ERROR)
    assert EventLog("web").enabled(logging.INFO)
    start_logging(tmp_path, settings(Levels(OFF), Levels(OFF)))
    for area in AREAS:
        assert not EventLog(area).enabled(logging.ERROR)
    for name in ("asyncio", *OLD_LOGGERS):
        assert not logging.getLogger(name).isEnabledFor(logging.CRITICAL)


@pytest.mark.parametrize("name", ["asyncio", *OLD_LOGGERS])
def test_other_loggers_have_the_level_of_the_server(
    tmp_path: Path, capfd: pytest.CaptureFixture[str], name: str
) -> None:
    levels = Levels(logging.ERROR, {"server": logging.INFO})
    start_logging(tmp_path, settings(levels, levels))
    logging.getLogger(name).debug("small")
    logging.getLogger(name).info("login of %s", "test\nplayer\x1b[2J\u20ac")
    [entry] = entries(tmp_path)
    assert (entry["area"], entry["text"]) == ("server", "login of test\nplayer\x1b[2J\u20ac")
    [line] = capfd.readouterr().err.splitlines()
    assert line.endswith(r"server       login of test\nplayer\x1b[2J" + r"\u20ac")


def test_a_plain_call_of_the_web_has_its_own_level(tmp_path: Path) -> None:
    levels = Levels(logging.ERROR, {"web": logging.DEBUG})
    start_logging(tmp_path, settings(levels, levels))
    logging.getLogger("acb.web").debug("asked")
    [entry] = entries(tmp_path)
    assert (entry["area"], entry["text"]) == ("web", "asked")


def test_the_size_of_a_run_is_limited(tmp_path: Path) -> None:
    start_logging(tmp_path, LogSettings(console=Levels(OFF), run_megabytes=1))
    for _ in range(300):
        EventLog("call").info("call.answered", "{text_}", text_="x" * 5_000)
    stop_logging()
    sizes = [path.stat().st_size for path in tmp_path.iterdir()]
    assert len(sizes) == 5
    assert 600_000 < sum(sizes) <= 1_000_000


# Start and stop


def test_stopping_leaves_the_loggers_as_they_were(tmp_path: Path) -> None:
    before, threads = state(), set(threading.enumerate())
    start_logging(tmp_path, LogSettings())
    start_logging(tmp_path, LogSettings(file=Levels(logging.DEBUG)))  # in place of the first
    for name in ("acb", "asyncio"):
        logger = logging.getLogger(name)
        assert [type(each) for each in logger.handlers].count(Writer) == 1
        assert not logger.propagate
    assert len(set(threading.enumerate()) - threads) == 1
    stop_logging()
    stop_logging()
    assert state() == before
    assert set(threading.enumerate()) == threads


@pytest.mark.parametrize("name", LOGGERS)
def test_a_logger_gets_back_what_it_had(tmp_path: Path, name: str) -> None:
    logger = logging.getLogger(name)
    before = logger.level, logger.propagate
    try:
        logger.setLevel(logging.CRITICAL)
        logger.propagate = False
        start_logging(tmp_path, LogSettings())
        assert logger.level == logging.INFO
        stop_logging()
        assert (logger.level, logger.propagate) == (logging.CRITICAL, False)
    finally:
        logger.setLevel(before[0])
        logger.propagate = before[1]


def test_the_file_is_there_at_once(tmp_path: Path) -> None:
    start_logging(tmp_path, settings(Levels(OFF), Levels(OFF)))
    assert [path.name for path in tmp_path.iterdir()] == ["events.jsonl"]


def test_without_a_file_there_is_no_start(tmp_path: Path) -> None:
    before, threads = state(), set(threading.enumerate())
    with pytest.raises(OSError):
        start_logging(tmp_path / "missing", LogSettings())
    assert state() == before
    assert set(threading.enumerate()) == threads


def test_without_a_thread_there_is_no_start(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(thread: threading.Thread) -> None:
        raise RuntimeError("can't start new thread")

    before = state()
    monkeypatch.setattr(threading.Thread, "start", refuse)
    with pytest.raises(RuntimeError):
        start_logging(tmp_path, LogSettings())
    assert state() == before
    (tmp_path / "events.jsonl").unlink()  # so it is closed


def test_a_stop_that_is_not_in_time_is_no_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    deadlines = []

    def late(writer: Writer, deadline: float) -> bool:
        deadlines.append(deadline - time.monotonic())
        stop(writer, deadline)
        return False

    stop = Writer.stop
    before = state()
    monkeypatch.setattr(log_setup.Writer, "stop", late)
    start_logging(tmp_path, LogSettings())
    stop_logging()
    assert [round(left) for left in deadlines] == [2]
    assert state() == before


# Moved from the first event log


def test_a_traceback_goes_to_the_file_only(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    start_logging(tmp_path, LogSettings())
    try:
        raise ValueError("first\nsecond")
    except ValueError:
        logging.getLogger("asyncio").exception("failed")
    [entry] = entries(tmp_path)
    assert entry["trace"].startswith("ValueError at ")
    [line] = capfd.readouterr().err.splitlines()
    assert line.endswith("failed: ValueError")


def test_a_record_that_cannot_be_written_does_not_show_its_arguments(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    start_logging(tmp_path, LogSettings())
    logging.getLogger("acb.services").info("%d", "testplayer1")
    [entry] = entries(tmp_path)
    assert entry["event"] == "log.unreadable"
    shown = capfd.readouterr().err
    assert shown.count("\n") == 1
    assert "testplayer1" not in shown + json.dumps(entry)
