"""The writer: nothing it does may hold up who logs, or lose or repeat an event."""

import errno
import io
import json
import logging
import os
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from acb.log import Event, EventLog, as_json
from acb.log.writer import ConsoleSink, FileSink, Output, Writer

EVENTS = EventLog("call")
#: Only reached when something is wrong.
LONG = 30.0


class Kept:
    """A sink that keeps what it gets."""

    def __init__(self) -> None:
        self.batches: list[list[logging.LogRecord]] = []
        self.closed = 0
        self.written_when_closed = 0

    def write(self, records: list[logging.LogRecord]) -> None:
        # Counted, as the writer would catch an error.
        self.written_when_closed += bool(self.closed)
        self.batches.append(records)

    def close(self) -> None:
        self.closed += 1

    def entries(self) -> list[dict[str, Any]]:
        return [json.loads(as_json(record)) for batch in self.batches for record in batch]

    def names(self) -> list[str]:
        return [entry["event"] for entry in self.entries()]

    def numbers(self) -> list[int]:
        return [entry["number"] for entry in self.entries() if "number" in entry]


class Stuck(Kept):
    """A sink that nobody reads until its `release`."""

    def __init__(self) -> None:
        super().__init__()
        self.entered = threading.Event()
        self.release = threading.Event()

    def write(self, records: list[logging.LogRecord]) -> None:
        self.entered.set()
        assert self.release.wait(LONG)
        super().write(records)


class Failing(Kept):
    """A sink whose first writes fail."""

    def __init__(self, failures: int) -> None:
        super().__init__()
        self.failures = failures
        self.tried = threading.Semaphore(0)

    def write(self, records: list[logging.LogRecord]) -> None:
        try:
            if self.failures:
                self.failures -= 1
                raise PermissionError("secret-path")
            super().write(records)
        finally:
            self.tried.release()


def everything(record: logging.LogRecord) -> bool:
    return True


type Start = Callable[..., Writer]


@pytest.fixture
def start() -> Iterator[Start]:
    """Starts a writer that gets the events of two loggers."""
    loggers = [logging.getLogger(name) for name in ("acb", "asyncio")]
    before = [(logger.level, logger.propagate) for logger in loggers]
    writers: list[Writer] = []

    def started(file: Any, console: Any, size: int = 10_000) -> Writer:
        writer = Writer(
            *(x if isinstance(x, Output) else Output(x, everything) for x in (file, console)), size
        )
        writers.append(writer)
        for logger in loggers:
            logger.addHandler(writer)
            logger.setLevel(logging.DEBUG)
            logger.propagate = False
        return writer

    yield started
    for writer in writers:
        for logger in loggers:
            logger.removeHandler(writer)
        for output in (writer._file, writer._console):
            if isinstance(output.sink, Stuck):
                output.sink.release.set()
        writer.stop(time.monotonic() + LONG)
        ended(writer)
        for output in (writer._file, writer._console):
            assert getattr(output.sink, "written_when_closed", 0) == 0
    for logger, (level, propagate) in zip(loggers, before, strict=True):
        logger.setLevel(level)
        logger.propagate = propagate


def log(*numbers: int) -> None:
    for number in numbers:
        EVENTS.info("call.answered", "call {number}", number=number)


def finish(writer: Writer) -> bool:
    return writer.stop(time.monotonic() + LONG)


def ended(writer: Writer) -> None:
    writer._thread.join(LONG)
    assert not writer._thread.is_alive()


# Never waiting


def test_a_stuck_sink_holds_up_nobody(start: Start) -> None:
    file, console = Kept(), Stuck()
    writer = start(file, console)
    log(-1)
    assert console.entered.wait(LONG)
    times = []
    for number in range(20_000):
        before = time.perf_counter()
        log(number)
        times.append(time.perf_counter() - before)
    assert sorted(times)[int(len(times) * 0.99)] < 0.005
    console.release.set()
    assert finish(writer)
    for sink in (file, console):
        assert sink.numbers() == [-1, *range(10_000)]
        assert sink.names()[-1] == "log.dropped"
        dropped = sink.entries()[-1]
        assert (dropped["count"], dropped["level"], dropped["area"]) == (
            10_000,
            "WARNING",
            "server",
        )


def test_a_stuck_file_holds_up_nobody(start: Start) -> None:
    file, console = Stuck(), Kept()
    writer = start(file, console)
    log(0)
    assert file.entered.wait(LONG)
    log(1, 2)
    file.release.set()
    assert finish(writer)
    assert file.numbers() == console.numbers() == [0, 1, 2]


def test_the_warning_of_dropped_events_stands_where_they_would(start: Start) -> None:
    file, console = Kept(), Stuck()
    writer = start(file, console, size=2)
    log(0)
    assert console.entered.wait(LONG)
    log(1, 2, 3, 4, 5)
    # The second batch is in the file when the console is entered again.
    console.entered.clear()
    console.release.set()
    assert console.entered.wait(LONG)
    log(6)
    assert finish(writer)
    names = ["call.answered"] * 3 + ["log.dropped", "call.answered"]
    assert file.names() == console.names() == names
    assert file.numbers() == [0, 1, 2, 6]
    assert file.entries()[3]["count"] == 3


def test_a_slow_text_of_one_thread_holds_up_no_other(start: Start) -> None:
    entered, release = threading.Event(), threading.Event()

    class Slow:
        def __str__(self) -> str:
            entered.set()
            assert release.wait(LONG)
            return "slow"

    file = Kept()
    writer = start(file, Kept())
    slow = threading.Thread(target=logging.getLogger("asyncio").info, args=("%s", Slow()))
    slow.start()
    assert entered.wait(LONG)
    quick = threading.Thread(target=log, args=(1,), daemon=True)
    quick.start()
    quick.join(LONG / 2)
    assert not quick.is_alive()
    release.set()
    slow.join(LONG)
    assert finish(writer)
    assert file.names() == ["call.answered", "log.message"]


def test_an_event_of_the_writers_own_thread_is_not_left_lying(start: Start) -> None:
    class Logging(list[Any]):
        """A queue that is logged to right after the writer found it empty, as collecting
        garbage can do."""

        def __bool__(self) -> bool:
            found = bool(len(self))
            if not found and threading.current_thread() is writer._thread and not logged:
                logged.append(True)
                log(1)
            return found

    class Preparing(Kept):
        def write(self, records: list[logging.LogRecord]) -> None:
            super().write(records)
            if len(self.batches) == 1:
                writer._waiting = Logging()
            else:
                written.set()

    logged: list[bool] = []
    written = threading.Event()
    file = Preparing()
    writer = start(file, Kept())
    log(0)
    assert written.wait(5)
    assert file.numbers() == [0, 1]


def test_an_event_that_nobody_wants_takes_no_place(start: Start) -> None:
    file, console = Kept(), Kept()
    writer = start(
        Output(file, lambda record: record.levelno >= logging.WARNING),
        Output(console, lambda record: record.levelno >= logging.ERROR),
        size=1,
    )
    for _ in range(100):
        EVENTS.info("a.info", "")
    EVENTS.warning("a.warning", "")
    assert finish(writer)
    assert (file.names(), console.names()) == (["a.warning"], [])
    assert console.batches == []


def test_records_from_four_threads(start: Start, tmp_path: Path) -> None:
    console = Kept()
    writer = start(FileSink(tmp_path, 10**8), console)
    threads = [
        threading.Thread(target=log, args=range(first, first + 1000))
        for first in range(0, 4000, 1000)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(LONG)
    assert finish(writer)
    in_file = [entry["number"] for entry in entries_in(tmp_path)]
    assert sorted(in_file) == list(range(4000))
    assert console.numbers() == in_file
    for first in range(0, 4000, 1000):
        own = [number for number in in_file if first <= number < first + 1000]
        assert own == sorted(own)


# The stop


def test_a_console_that_is_released_in_time_loses_nothing(start: Start) -> None:
    file, console = Kept(), Stuck()
    writer = start(file, console)
    log(0)
    assert console.entered.wait(LONG)
    log(*range(1, 9_999))
    results: list[bool] = []
    stopping = threading.Thread(target=lambda: results.append(finish(writer)))
    stopping.start()
    console.release.set()
    stopping.join(LONG)
    assert results == [True]
    assert file.numbers() == console.numbers() == list(range(9_999))
    assert (file.closed, console.closed) == (1, 1)


def test_a_console_that_is_released_after_the_stop(start: Start) -> None:
    file, console = Kept(), Stuck()
    writer = start(file, console)
    log(0)
    assert console.entered.wait(LONG)
    log(1, 2, 3)
    assert writer.stop(time.monotonic()) is False
    assert file.numbers() == [0, 1, 2, 3]
    assert (file.closed, console.closed) == (1, 0)
    log(4)  # too late for both
    console.release.set()
    ended(writer)
    assert file.numbers() == [0, 1, 2, 3]
    assert console.numbers() == [0]
    assert (file.closed, console.closed) == (1, 0)
    assert writer.stop(time.monotonic()) is False


def test_a_console_that_is_released_while_the_stop_writes(start: Start) -> None:
    console = Stuck()

    class Releasing(Kept):
        def write(self, records: list[logging.LogRecord]) -> None:
            if self.batches:  # this is `stop`
                assert threading.current_thread() is not writer._thread
                console.release.set()
                # The thread leaves the console now, and may not come between.
                writer._thread.join(0.2)
                assert writer._thread.is_alive()
            super().write(records)

    file = Releasing()
    writer = start(file, console)
    log(0)
    assert console.entered.wait(LONG)
    log(1, 2, 3)
    assert writer.stop(time.monotonic()) is False
    ended(writer)
    assert file.numbers() == [0, 1, 2, 3]
    assert console.numbers() == [0]
    assert (file.closed, console.closed) == (1, 0)


def test_a_console_that_fails_after_the_stop_is_not_told_to_the_file(start: Start) -> None:
    class Broken(Stuck):
        def write(self, records: list[logging.LogRecord]) -> None:
            super().write(records)
            raise BrokenPipeError

    file, console = Kept(), Broken()
    writer = start(file, console)
    log(0)
    assert console.entered.wait(LONG)
    assert writer.stop(time.monotonic()) is False
    console.release.set()
    ended(writer)
    assert file.names() == ["call.answered"]


def test_what_was_dropped_is_told_by_the_stop_too(start: Start) -> None:
    file, console = Kept(), Stuck()
    writer = start(file, console, size=2)
    log(0)
    assert console.entered.wait(LONG)
    log(1, 2, 3)
    assert writer.stop(time.monotonic()) is False
    assert file.names() == ["call.answered"] * 3 + ["log.dropped"]


def test_a_stuck_file_does_not_hold_up_the_stop(
    start: Start, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("acb.log.writer._LAST_WAIT", 0.01)
    file = Stuck()
    writer = start(file, Kept())
    log(0)
    assert file.entered.wait(LONG)
    assert writer.stop(time.monotonic()) is False
    assert file.closed == 0


STUCK_PROGRAM = """
import logging, sys, time
from pathlib import Path
from acb.log import EventLog
from acb.log.writer import ConsoleSink, FileSink, Output, Writer

everything = lambda record: True
file = Output(FileSink(Path(sys.argv[1]), 10**8), everything)
writer = Writer(file, Output(ConsoleSink(), everything))
logger = logging.getLogger("acb")
logger.addHandler(writer)
logger.setLevel(logging.INFO)
for number in range(9_000):
    EventLog("call").info("call.answered", "call {number}", number=number)
print(writer.stop(time.monotonic() + 0.5), writer._thread.is_alive())
"""


def test_a_process_ends_cleanly_while_nobody_reads_its_console(tmp_path: Path) -> None:
    with subprocess.Popen(
        [sys.executable, "-c", STUCK_PROGRAM, str(tmp_path)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    ) as process:
        try:
            assert process.wait(LONG) == 0
        finally:
            process.kill()
        assert process.stdout is not None and process.stderr is not None
        assert process.stdout.read().split() == [b"False", b"True"]
        shown = process.stderr.read()
    assert b"call.answered" not in shown
    assert b"Fatal" not in shown and b"Traceback" not in shown
    assert [entry["number"] for entry in entries_in(tmp_path)] == list(range(9_000))


# Failures


def test_a_sink_that_fails_goes_on_and_is_told_once(start: Start) -> None:
    file, console = Failing(2), Kept()
    writer = start(file, console)
    for number in range(3):
        log(number)
        assert file.tried.acquire(timeout=LONG)
    assert finish(writer)
    assert file.numbers() == [2]
    assert console.numbers() == [0, 1, 2]
    [failed] = [entry for entry in console.entries() if entry["event"] == "log.failed"]
    assert (failed["level"], failed["area"]) == ("WARNING", "server")
    assert (failed["output"], failed["kind"]) == ("file", "PermissionError")
    assert "secret" not in json.dumps(failed)


def test_a_console_that_fails_is_told_to_the_file(start: Start) -> None:
    file, console = Kept(), Failing(2)
    writer = start(file, console)
    for number in range(3):
        log(number)
        assert console.tried.acquire(timeout=LONG)
    assert finish(writer) is False  # it did not get all
    assert file.numbers() == [0, 1, 2]
    assert console.numbers() == [2]
    [failed] = [entry for entry in file.entries() if entry["event"] == "log.failed"]
    assert (failed["output"], failed["kind"]) == ("console", "PermissionError")


def test_a_failure_that_could_not_be_told_is_told_later(start: Start) -> None:
    file, console = Failing(2), Failing(1)
    writer = start(file, console)
    log(0)  # the file fails, then the console, then the file again with the report
    assert console.tried.acquire(timeout=LONG)
    for _ in range(2):
        assert file.tried.acquire(timeout=LONG)
    file.failures = 1
    log(1)
    assert finish(writer) is False
    assert console.names() == ["call.answered", "log.failed"]


def test_an_event_without_a_text_leaves_a_warning_in_its_place(
    start: Start, tmp_path: Path
) -> None:
    reading, writing = os.pipe()
    writer = start(FileSink(tmp_path, 10**8), ConsoleSink(writing))
    os.close(writing)
    log(0)
    EVENTS.info("a.broken", "{missing}", private="secret")
    logging.getLogger("asyncio").info("%d", "secret")
    log(1)
    assert finish(writer)
    with open(reading, "rb") as pipe:
        shown = pipe.read()
    entries = entries_in(tmp_path)
    names = [entry["event"] for entry in entries]
    assert names == ["call.answered", "log.unreadable", "log.unreadable", "call.answered"]
    found = [(entry["name"], entry["kind"], entry["level"]) for entry in entries[1:3]]
    assert found == [("a.broken", "KeyError", "WARNING"), ("log.message", "TypeError", "WARNING")]
    assert "secret" not in json.dumps(entries)
    assert shown.count(b"\n") == 4
    assert b"secret" not in shown


# A gap in the file


def log_and_wait(file: Failing, *numbers: int) -> None:
    """Has each event written, or not, in a batch of its own."""
    for number in numbers:
        log(number)
        assert file.tried.acquire(timeout=LONG)


def test_the_file_tells_how_many_events_it_missed(start: Start) -> None:
    file, console = Failing(3), Kept()
    writer = start(file, console)
    log_and_wait(file, 0, 1, 2, 3, 4)
    file.failures = 1
    log_and_wait(file, 5, 6)
    assert finish(writer)
    names = ["log.missed", "call.answered", "call.answered", "log.missed", "call.answered"]
    assert file.names() == names
    assert file.numbers() == [3, 4, 6]
    first, second = [entry for entry in file.entries() if entry["event"] == "log.missed"]
    assert (first["count"], first["level"], first["area"]) == (3, "WARNING", "server")
    assert second["count"] == 1
    # The console got all of them, and one word about the file.
    assert console.numbers() == list(range(7))
    assert console.names().count("log.failed") == 1
    assert "log.missed" not in console.names()


def test_what_was_dropped_is_missing_in_the_file_too(start: Start) -> None:
    file, console = Failing(0), Stuck()
    writer = start(file, console, size=2)
    log_and_wait(file, 0)
    assert console.entered.wait(LONG)
    file.failures = 1
    log(1, 2, 3, 4, 5)  # the last three are dropped
    console.release.set()
    assert file.tried.acquire(timeout=LONG)
    log(6)
    assert finish(writer)
    assert file.numbers() == [0, 6]
    [missed] = [entry for entry in file.entries() if entry["event"] == "log.missed"]
    assert missed["count"] == 5


def test_the_hand_over_at_the_stop_tells_what_was_missed(start: Start) -> None:
    file, console = Failing(1), Stuck()
    writer = start(file, console)
    log_and_wait(file, 0)
    assert console.entered.wait(LONG)
    log(1, 2)
    assert writer.stop(time.monotonic()) is False
    assert file.names() == ["log.missed", "call.answered", "call.answered"]
    assert file.entries()[0]["count"] == 1
    assert file.numbers() == [1, 2]
    assert file.closed == 1


def test_a_file_that_fails_in_the_hand_over_is_closed(start: Start) -> None:
    file, console = Failing(2), Stuck()
    writer = start(file, console)
    log_and_wait(file, 0)
    assert console.entered.wait(LONG)
    log(1, 2)
    assert writer.stop(time.monotonic()) is False
    assert (file.names(), file.closed) == ([], 1)


def test_a_file_that_works_again_only_at_the_stop(start: Start) -> None:
    file = Failing(1)
    writer = start(file, Kept())
    log_and_wait(file, 0)
    assert finish(writer)
    assert file.names() == ["log.missed"]
    assert file.closed == 1


def test_a_file_without_warnings_gets_none_about_a_gap(start: Start) -> None:
    file = Failing(1)
    writer = start(
        Output(file, lambda record: record.levelno != logging.WARNING),
        Kept(),
    )
    log_and_wait(file, 0, 1)
    assert finish(writer)
    assert file.names() == ["call.answered"]


def test_only_what_is_not_in_the_file_is_counted(
    start: Start, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A disk that is full takes the first part of a write."""

    class Full(io.FileIO):
        """Takes a line and a half of the first long write, and then fails once."""

        def write(self, data: Any) -> int:
            data = bytes(data)
            if cut.is_set() and not failed.is_set():
                failed.set()
                raise OSError(errno.ENOSPC, "full")
            if data.count(b"\n") >= 3 and not cut.is_set():
                cut.set()
                data = data[: data.index(b"\n") + 21]
            return super().write(data)

    cut, failed = threading.Event(), threading.Event()
    monkeypatch.setattr(
        "acb.log.writer.open", lambda path, mode, buffering: Full(path, mode), raising=False
    )
    console = Stuck()
    writer = start(FileSink(tmp_path, 10**8), console)
    log(0)
    assert console.entered.wait(LONG)
    log(1, 2, 3, 4)
    console.release.set()
    assert failed.wait(LONG)
    log(5)
    assert finish(writer)
    lines = (tmp_path / "events.jsonl").read_bytes().splitlines()
    whole = [json.loads(line) for line in lines if line.endswith(b"}")]
    assert len(whole) == len(lines) - 1
    assert [entry.get("number") for entry in whole] == [0, 1, None, 5]
    assert (whole[2]["event"], whole[2]["count"]) == ("log.missed", 3)


# What is passed on


def test_an_event_is_passed_on_as_it_is(start: Start) -> None:
    file, console = Kept(), Kept()
    writer = start(file, console)
    log(1)
    assert finish(writer)
    assert file.batches[0][0] is console.batches[0][0]
    assert isinstance(file.batches[0][0].msg, Event)


def test_a_plain_record_is_a_snapshot(start: Start) -> None:
    file, console = Kept(), Stuck()
    writer = start(file, console)
    log(0)
    assert console.entered.wait(LONG)
    players = [1, 2]
    error = ValueError("secret")
    record = logging.makeLogRecord(
        {
            "name": "asyncio",
            "levelno": logging.ERROR,
            "levelname": "ERROR",
            "msg": "{%s}",
            "args": (players,),
            "exc_info": (ValueError, error, None),
        }
    )
    writer.handle(record)
    players.append(3)
    error.__cause__ = OSError()
    console.release.set()
    assert finish(writer)
    entry = file.entries()[1]
    assert (entry["event"], entry["area"], entry["level"]) == ("log.message", "server", "ERROR")
    assert (entry["text"], entry["trace"]) == ("{[1, 2]}: ValueError", "ValueError")
    assert record.args == (players,)  # other handlers get it unchanged


# The console


def shown_by(sink: ConsoleSink, reading: int, count: int) -> bytes:
    """What `count` records look like, read a little at a time."""
    result = bytearray()

    def read() -> None:
        while part := os.read(reading, 1000):
            result.extend(part)

    reader = threading.Thread(target=read)
    reader.start()
    sink.write([record_of(number) for number in range(count)])
    sink.close()
    reader.join(LONG)
    os.close(reading)
    return bytes(result)


def record_of(number: int, padding: str = "") -> logging.LogRecord:
    return logging.makeLogRecord(
        {"name": "acb.call", "levelname": "INFO", "msg": f"call {number} {padding}".rstrip()}
    )


def test_the_console_gets_whole_lines_though_it_takes_a_part(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reading, writing = os.pipe()
    sink = ConsoleSink(writing)
    os.close(writing)  # the sink has its own
    write = os.write
    monkeypatch.setattr(os, "write", lambda fd, data: write(fd, data[:7]))
    lines = shown_by(sink, reading, 200).decode("ascii").splitlines()
    assert [line[13:] for line in lines] == [f"INFO    call         call {n}" for n in range(200)]


def test_a_line_that_was_cut_off_does_not_spoil_the_next(monkeypatch: pytest.MonkeyPatch) -> None:
    reading, writing = os.pipe()
    sink = ConsoleSink(writing)
    os.close(writing)
    write = os.write
    results = iter([5, 0])
    with monkeypatch.context() as patch:
        patch.setattr(os, "write", lambda fd, data: write(fd, data[: next(results)]))
        with pytest.raises(OSError):
            sink.write([record_of(1)])
    first, second = shown_by(sink, reading, 1).decode("ascii").splitlines()
    assert len(first) == 5
    assert second.endswith("  call 0")


@pytest.mark.parametrize("fd", [-1, None])
def test_a_missing_console_is_an_error_of_each_write(fd: int | None) -> None:
    if fd is None:
        reading, fd = os.pipe()
        os.close(reading)
        os.close(fd)
    sink = ConsoleSink(fd)
    for _ in range(2):
        with pytest.raises(OSError) as caught:
            sink.write([record_of(1)])
        assert caught.value.errno == errno.EBADF
    sink.close()


def test_a_process_without_stderr_has_no_console(monkeypatch: pytest.MonkeyPatch) -> None:
    # Its descriptor 2 may be any file or connection that was opened since.
    monkeypatch.setattr(sys, "__stderr__", None)
    with pytest.raises(OSError):
        ConsoleSink().write([record_of(1)])


def test_a_missing_console_leaves_the_file_going(start: Start, tmp_path: Path) -> None:
    writer = start(FileSink(tmp_path, 10**8), ConsoleSink(-1))
    log(0, 1, 2)
    assert finish(writer) is False
    entries = entries_in(tmp_path)
    assert [entry["number"] for entry in entries if "number" in entry] == [0, 1, 2]
    assert [entry["event"] for entry in entries].count("log.failed") == 1


# The parts of the file


def parts_in(folder: Path) -> list[int]:
    """The numbers of the parts, in order."""
    names = [path.name.split(".") for path in folder.iterdir()]
    assert {(name[0], name[-1]) for name in names} <= {("events", "jsonl")}
    return sorted(int(name[1]) if len(name) == 3 else 1 for name in names)


def part(folder: Path, number: int) -> Path:
    return folder / ("events.jsonl" if number == 1 else f"events.{number}.jsonl")


def entries_in(folder: Path) -> list[dict[str, Any]]:
    data = b"".join(part(folder, number).read_bytes() for number in parts_in(folder))
    assert data.endswith(b"\n")
    assert b"\r" not in data
    return [json.loads(line) for line in data.splitlines()]


def numbers_in(folder: Path) -> list[int]:
    return [int(entry["text"].split()[1]) for entry in entries_in(folder)]


@pytest.mark.parametrize("batch", [1, 7, 500])
def test_the_parts_keep_the_newest_within_the_limit(batch: int, tmp_path: Path) -> None:
    sink = FileSink(tmp_path, 10_000)
    for first in range(0, 500, batch):
        sink.write([record_of(number) for number in range(first, min(first + batch, 500))])
        sizes = [path.stat().st_size for path in tmp_path.iterdir()]
        assert max(sizes) <= 2_000
        assert len(sizes) <= 5
    sink.close()
    numbers = numbers_in(tmp_path)
    assert numbers == list(range(numbers[0], 500))
    assert len(parts_in(tmp_path)) == 5
    assert parts_in(tmp_path)[0] > 1


def test_the_first_parts_are_named_in_order(tmp_path: Path) -> None:
    sink = FileSink(tmp_path, 10_000)
    sink.write([record_of(number, "x" * 1_500) for number in range(3)])
    sink.close()
    names = {path.name for path in tmp_path.iterdir()}
    assert names == {"events.jsonl", "events.2.jsonl", "events.3.jsonl"}


def test_an_event_larger_than_a_part_has_one_of_its_own(tmp_path: Path) -> None:
    sink = FileSink(tmp_path, 1_000)
    sink.write([record_of(number, "x" * 500) for number in range(3)])
    sink.close()
    assert parts_in(tmp_path) == [1, 2, 3]


def test_a_part_that_cannot_be_deleted_goes_later(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(path: Path, missing_ok: bool = False) -> None:
        raise PermissionError

    sink = FileSink(tmp_path, 10_000)
    with monkeypatch.context() as patch:
        patch.setattr(Path, "unlink", refuse)
        sink.write([record_of(number, "x" * 1_500) for number in range(7)])
    assert numbers_in(tmp_path) == list(range(7))
    sink.write([record_of(7, "x" * 1_500)])
    sink.close()
    assert numbers_in(tmp_path) == [3, 4, 5, 6, 7]


def test_a_file_that_is_taken_away_is_opened_again(tmp_path: Path) -> None:
    folder = tmp_path / "run"
    sink = FileSink(folder, 10_000)
    with pytest.raises(OSError):
        sink.write([record_of(0)])
    folder.mkdir()
    sink.write([record_of(1)])
    assert sink._open is not None
    os.close(sink._open.fileno())
    with pytest.raises(OSError):
        sink.write([record_of(2)])
    sink.write([record_of(3)])
    sink.close()
    sink.close()
    assert numbers_in(folder) == [1, 3]


def test_opening_makes_the_first_part_and_says_if_it_cannot(tmp_path: Path) -> None:
    sink = FileSink(tmp_path, 10_000)
    sink.open()
    assert parts_in(tmp_path) == [1]
    sink.write([record_of(0)])
    sink.close()
    assert numbers_in(tmp_path) == [0]
    with pytest.raises(OSError):
        FileSink(tmp_path / "missing", 10_000).open()


def test_an_entry_that_was_cut_off_does_not_spoil_the_next(tmp_path: Path) -> None:
    (tmp_path / "events.jsonl").write_bytes(b'{"time": "20')
    sink = FileSink(tmp_path, 10_000)
    sink.write([record_of(0)])
    sink.close()
    cut, whole = (tmp_path / "events.jsonl").read_bytes().splitlines()
    assert cut == b'{"time": "20'
    assert json.loads(whole)["text"] == "call 0"


# What the live numbers get


def test_warnings_and_errors_are_counted(start: Start) -> None:
    writer = start(Kept(), Kept())
    log(1)
    for _ in range(2):
        EVENTS.warning("call.refused", "text")
    EVENTS.error("call.unhandled", "text")
    assert writer.counts() == (2, 1, 0)


def test_the_lost_events_are_counted_once(start: Start) -> None:
    file, console = Failing(0), Stuck()
    writer = start(file, console, size=2)
    log_and_wait(file, 0)
    assert console.entered.wait(LONG)
    file.failures = 2
    log(1, 2, 3, 4, 5)  # the last three are dropped
    assert writer.counts().lost == 3
    console.release.set()
    assert file.tried.acquire(timeout=LONG)  # 1 and 2 are missing, and that some were dropped
    log(6)
    assert file.tried.acquire(timeout=LONG)
    log(7)
    assert finish(writer)
    assert file.numbers()[0] == 0
    [missed] = [entry for entry in file.entries() if entry["event"] == "log.missed"]
    assert writer.counts().lost == missed["count"] == 6 - (6 in file.numbers())
