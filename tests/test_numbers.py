"""The live numbers: what is counted, and the file that they go into."""

import errno
import json
import os
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import asdict, replace
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
from server_log import caught

from acb import numbers, status_file
from acb.log import STATUS_FILE
from acb.numbers import Known, Numbers, Outcome, Seen, SlowCall, Summary
from acb.status_file import StatusFile, StatusRounds
from acb.storage import Database, StorageError

ANSWERED, REFUSED, FAILED = Outcome.ANSWERED, Outcome.REFUSED, Outcome.FAILED


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def live(clock: Clock) -> Numbers:
    return Numbers(clock)


def test_a_percentile_is_the_border_of_its_bucket(live: Numbers, clock: Clock) -> None:
    for _ in range(94):
        live.call("Login", 0.0011, ANSWERED)
    live.call("Login", 0.002, ANSWERED)  # a border belongs to its own bucket
    for _ in range(5):
        live.call("Login", 0.03, ANSWERED)
    summary = live.summary(clock.now)
    assert (summary.call_ms_half, summary.call_ms_95, summary.call_ms_longest) == (2, 2, 30)
    live.call("Login", 0.03, ANSWERED)
    assert live.summary(clock.now).call_ms_95 == 50


def test_above_the_last_border_a_percentile_is_the_longest_time(
    live: Numbers, clock: Clock
) -> None:
    live.call("LinkAccount", 15.25, ANSWERED)
    summary = live.summary(clock.now)
    assert (summary.call_ms_half, summary.call_ms_95, summary.call_ms_longest) == (15250,) * 3


def test_without_calls_the_times_are_zero(live: Numbers, clock: Clock) -> None:
    summary = live.summary(clock.now)
    assert (summary.call_ms_half, summary.call_ms_95, summary.call_ms_longest) == (0, 0, 0)
    assert summary.slowest_calls == ()


def test_old_times_leave_after_five_minutes(live: Numbers, clock: Clock) -> None:
    live.call("Login", 0.7, ANSWERED)
    live.loop_late(0.25)
    begin = clock.now
    clock.now = begin + 299
    live.call("Register", 0.0001, REFUSED)
    summary = live.summary(clock.now)
    assert (summary.call_ms_longest, summary.loop_late_ms) == (700, 250)
    assert [each.kind for each in summary.slowest_calls] == ["Login", "Register"]
    assert (summary.calls, summary.calls_last_minute) == (2, 1)
    clock.now = begin + 300
    summary = live.summary(clock.now)
    assert (summary.call_ms_longest, summary.loop_late_ms) == (0.1, 0)
    assert [each.kind for each in summary.slowest_calls] == ["Register"]
    clock.now = begin + 10_000  # and without a call in between
    summary = live.summary(clock.now)
    assert (summary.calls, summary.calls_last_minute, summary.calls_refused) == (2, 0, 1)
    assert (summary.call_ms_half, summary.slowest_calls) == (0, ())


def test_the_last_minute(live: Numbers, clock: Clock) -> None:
    for _ in range(3):
        live.call("Login", 0.001, ANSWERED)
        clock.now += 25
    assert live.summary(clock.now - 25).calls_last_minute == 3
    assert live.summary(clock.now).calls_last_minute == 2


def test_what_went_wrong_in_the_last_minute(live: Numbers, clock: Clock) -> None:
    def last_minute() -> tuple[int, int, int, int]:
        found = live.summary(clock.now)
        return (
            found.calls_refused_last_minute,
            found.calls_failed_last_minute,
            found.warnings_last_minute,
            found.errors_last_minute,
        )

    live.call("Login", 0.001, REFUSED)
    live.call("Login", 0.001, FAILED)
    live.call("Login", 0.001, FAILED)
    live.look = lambda: Seen(warnings=3, errors=4)
    assert last_minute() == (1, 2, 3, 4)
    assert last_minute() == (1, 2, 3, 4)  # each is counted once
    clock.now += 30
    live.call("Login", 0.001, REFUSED)
    live.look = lambda: Seen(warnings=5, errors=4)
    assert last_minute() == (2, 2, 5, 4)
    clock.now += 30
    assert last_minute() == (1, 0, 2, 0)
    clock.now += 30
    assert last_minute() == (0, 0, 0, 0)
    summary = live.summary(clock.now)
    assert (summary.calls_refused, summary.calls_failed) == (2, 2)
    assert (summary.warnings, summary.errors) == (5, 4)


def test_the_outcomes_are_counted_apart(live: Numbers, clock: Clock) -> None:
    for outcome, count in ((ANSWERED, 3), (REFUSED, 2), (FAILED, 1)):
        for _ in range(count):
            live.call("Login", 0.001, outcome)
    summary = live.summary(clock.now)
    assert (summary.calls, summary.calls_refused, summary.calls_failed) == (6, 2, 1)


def test_the_slowest_calls_come_first(live: Numbers, clock: Clock) -> None:
    for number in range(1, 8):
        live.call(f"Call{number}", number / 1000, ANSWERED)
        clock.now += 10  # also from several parts of the time
    live.call("Call6", 0.0001, ANSWERED)
    assert live.summary(clock.now).slowest_calls == (
        SlowCall("Call7", 1, 7),
        SlowCall("Call6", 2, 6),
        SlowCall("Call5", 1, 5),
        SlowCall("Call4", 1, 4),
        SlowCall("Call3", 1, 3),
    )


def test_memory_does_not_grow(live: Numbers, clock: Clock) -> None:
    for number in range(100_000):
        live.call(f"Kind{number % 1000}", 0.001, ANSWERED)
        clock.now += 0.02  # 2,000 seconds in all
    assert len(live._slices) <= 60
    assert all(len(each.kinds) <= numbers._MOST_KINDS + 1 for each in live._slices)
    summary = live.summary(clock.now)
    assert summary.calls == 100_000
    assert len(summary.slowest_calls) == 5


def test_kinds_beyond_the_most_count_as_unknown(live: Numbers, clock: Clock) -> None:
    for number in range(numbers._MOST_KINDS):
        live.call(f"Kind{number}", 0.001, ANSWERED)
    live.call("Late", 1.0, ANSWERED)
    assert live.summary(clock.now).slowest_calls[0] == SlowCall("unknown", 1, 1000)


def test_many_threads_count_right(live: Numbers, clock: Clock) -> None:
    def ask() -> None:
        for number in range(1000):
            live.web(number % 10 == 0)

    threads = [threading.Thread(target=ask) for _ in range(16)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    summary = live.summary(clock.now)
    assert (summary.web_requests, summary.web_failed) == (16_000, 1_600)


def test_the_loop_is_never_early(live: Numbers, clock: Clock) -> None:
    live.loop_late(-0.01)
    assert live.summary(clock.now).loop_late_ms == 0


def test_what_the_parts_tell_is_in_the_summary(live: Numbers, clock: Clock) -> None:
    names = list(Seen.__dataclass_fields__)
    live.look = lambda: Seen(**{name: number for number, name in enumerate(names, 1)})
    told = asdict(live.summary(clock.now))
    assert [told[name] for name in names] == list(range(1, len(names) + 1))


def test_the_times_have_a_zone(live: Numbers, clock: Clock) -> None:
    summary = live.summary(clock.now)
    started, written = (datetime.fromisoformat(x) for x in (summary.started, summary.written))
    assert started.tzinfo is not None
    assert started <= written
    assert abs(datetime.now().astimezone() - written).total_seconds() < 60


FIELD_NAMES = """
    version started written stopped players_online most_players_online sessions
    players_in_sessions connections calls calls_last_minute calls_refused
    calls_refused_last_minute calls_failed calls_failed_last_minute call_ms_half call_ms_95
    call_ms_longest slowest_calls web_requests web_failed loop_late_ms warnings
    warnings_last_minute errors errors_last_minute datagrams_dropped requests_refused_busy
    players_known accounts_known log_events_lost
"""
FIELDS = FIELD_NAMES.split()


def test_the_guide_has_every_field_of_the_file() -> None:
    assert list(Summary.__dataclass_fields__) == FIELDS
    text = (Path(__file__).parents[1] / "docs" / "logging.md").read_text(encoding="utf-8")
    section = text.split("\n## The live numbers\n")[1].split("\n## ")[0]
    rows = [line.split("|")[1] for line in section.splitlines() if line.startswith("| `")]
    assert [name.strip("` ") for row in rows for name in row.split(",")] == FIELDS


# How many the database has


def test_only_new_players_are_counted_again(tmp_path: Path, clock: Clock) -> None:
    database = Database(tmp_path / "acb.sqlite")
    known = Known(database, clock)
    assert known.read() == (0, 0)
    for number in range(1, 4):
        database.players.principal_for(f"testplayer{number}")
        assert known.read() == (number, 0)
    other = Database(tmp_path / "acb.sqlite")  # such as `python -m acb` beside the server
    other.players.principal_for("testplayer9")
    other.close()
    assert known.read() == (4, 0)
    assert Known(database, clock).read() == (4, 0)
    database.close()
    assert known.read() == (4, 0)


def test_a_database_that_fails_is_not_asked_every_time(
    clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    def count() -> int:
        asked.append(clock.now)
        raise StorageError("database is locked")

    asked: list[float] = []
    database = Database(None)
    database.players.principal_for("testplayer1")
    known = Known(database, clock)
    assert known.read() == (1, 0)
    monkeypatch.setattr(database.players, "count", count)
    for _ in range(13):
        assert known.read() == (1, 0)
        clock.now += 5
    assert len(asked) == 2
    database.close()


# The file


def read(folder: Path) -> dict[str, Any]:
    """On Windows the file cannot be opened in the moment in which it is replaced."""
    limit = time.monotonic() + 10
    while True:
        try:
            found: dict[str, Any] = json.loads((folder / STATUS_FILE).read_bytes())
            return found
        except PermissionError:
            assert time.monotonic() < limit


def written(file: StatusFile) -> None:
    """Waits for the write that runs."""
    assert file._idle.wait(10)


@pytest.fixture
def file(tmp_path: Path) -> Iterator[StatusFile]:
    file = StatusFile(tmp_path)
    yield file
    file._work.put(None)
    if file._thread:
        file._thread.join(10)
        assert not file._thread.is_alive()


@pytest.fixture
def summary(live: Numbers, clock: Clock) -> Summary:
    live.call("Login", 0.0123, ANSWERED)
    return live.summary(clock.now)


def test_the_file_has_every_field(tmp_path: Path, file: StatusFile, summary: Summary) -> None:
    (tmp_path / f"{STATUS_FILE}.tmp").write_text("left by a crash", encoding="utf-8")
    assert file.write(summary)
    written(file)
    found = read(tmp_path)
    assert list(found) == FIELDS
    assert (found["version"], found["stopped"]) == (1, False)
    assert found["slowest_calls"] == [{"kind": "Login", "count": 1, "longest_ms": 12.3}]
    file.close(summary)
    assert read(tmp_path)["stopped"] is True
    assert [path.name for path in tmp_path.iterdir()] == [STATUS_FILE]


def test_the_file_is_always_whole(tmp_path: Path, file: StatusFile, summary: Summary) -> None:
    file.write(summary)
    written(file)
    done = threading.Event()
    seen: list[int] = []

    def look() -> None:
        while not done.is_set():
            seen.append(read(tmp_path)["calls"])
            time.sleep(0.001)

    reader = threading.Thread(target=look)
    reader.start()
    for number in range(300):
        file.write(replace(summary, calls=number, slowest_calls=summary.slowest_calls * 5))
        written(file)
    done.set()
    reader.join(10)
    assert not reader.is_alive()
    assert len(set(seen)) > 1


type Break = Callable[[OSError | None], None]


@pytest.fixture
def broken(monkeypatch: pytest.MonkeyPatch) -> Break:
    """Has each replacement fail with this error, or work again."""
    problem: list[OSError | None] = [None]
    original = os.replace

    def swap(source: Path, target: Path) -> None:
        if problem[0]:
            raise problem[0]
        original(source, target)

    def set_problem(error: OSError | None) -> None:
        problem[0] = error

    monkeypatch.setattr(status_file.os, "replace", swap)
    return set_problem


FULL = OSError(errno.ENOSPC, "No space left on device", "a path")
IN_USE = PermissionError(errno.EACCES, "Permission denied", "a path")


def rounds(file: StatusFile, summary: Summary, count: int) -> None:
    for _ in range(count):
        assert file.write(summary)
        written(file)


def told(caplog: pytest.LogCaptureFixture) -> list[object]:
    return [each.fields["reason"] for each in caught(caplog, "server.status_not_written")]


def test_a_full_disk_is_told_once(
    tmp_path: Path,
    file: StatusFile,
    summary: Summary,
    broken: Break,
    caplog: pytest.LogCaptureFixture,
) -> None:
    broken(FULL)
    rounds(file, summary, 5)
    assert told(caplog) == ["No space left on device"]
    broken(None)
    rounds(file, summary, 1)
    broken(FULL)
    rounds(file, summary, 5)
    assert told(caplog) == ["No space left on device"] * 2


def test_a_file_in_use_is_told_after_three_rounds(
    tmp_path: Path,
    file: StatusFile,
    summary: Summary,
    broken: Break,
    caplog: pytest.LogCaptureFixture,
) -> None:
    for _ in range(3):
        broken(IN_USE)
        rounds(file, summary, 2)
        broken(None)
        rounds(file, summary, 1)
    assert told(caplog) == []
    broken(IN_USE)
    rounds(file, summary, 2)
    assert told(caplog) == []
    rounds(file, summary, 3)
    assert told(caplog) == ["Permission denied"]


def test_the_last_write_waits_for_a_file_in_use(
    tmp_path: Path,
    file: StatusFile,
    summary: Summary,
    broken: Break,
    caplog: pytest.LogCaptureFixture,
) -> None:
    rounds(file, summary, 1)
    broken(IN_USE)
    timer = threading.Timer(0.5, broken, (None,))
    timer.start()
    file.close(summary)
    timer.join()
    assert read(tmp_path)["stopped"] is True
    assert told(caplog) == []


def test_a_last_write_that_fails_is_told(
    tmp_path: Path,
    file: StatusFile,
    summary: Summary,
    broken: Break,
    caplog: pytest.LogCaptureFixture,
) -> None:
    broken(IN_USE)
    began = time.monotonic()
    file.close(summary)
    assert time.monotonic() - began < 4
    assert told(caplog) == ["Permission denied"]


def test_a_thread_that_cannot_start_is_told(
    tmp_path: Path,
    file: StatusFile,
    summary: Summary,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    def refuse(thread: threading.Thread) -> None:
        raise RuntimeError("can't start new thread")

    monkeypatch.setattr(threading.Thread, "start", refuse)
    file.write(summary)
    file.write(summary)
    file.close(summary)
    assert told(caplog) == ["RuntimeError"]


def test_a_slow_disk_leaves_rounds_out(
    tmp_path: Path, file: StatusFile, summary: Summary, monkeypatch: pytest.MonkeyPatch
) -> None:
    release = threading.Event()
    original = os.replace
    replaced: list[None] = []

    def swap(source: Path, target: Path) -> None:
        assert release.wait(20)
        replaced.append(None)
        original(source, target)

    monkeypatch.setattr(status_file.os, "replace", swap)
    assert file.write(summary)
    assert not file.write(summary)
    assert not file.write(summary)
    began = time.monotonic()
    file.close(summary)  # does not wait for longer than its limit
    assert 2 < time.monotonic() - began < 5
    release.set()
    written(file)
    assert len(replaced) == 1
    assert read(tmp_path)["stopped"] is False


def test_a_disk_that_hangs_is_told_once(
    tmp_path: Path,
    file: StatusFile,
    summary: Summary,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    release = threading.Event()
    original = os.replace

    def swap(source: Path, target: Path) -> None:
        assert release.wait(20)
        original(source, target)

    def hang() -> None:
        release.clear()
        assert file.write(summary)

    monkeypatch.setattr(status_file.os, "replace", swap)
    for _ in range(2):  # a round or two are only slow
        hang()
        assert not file.write(summary)
        assert not file.write(summary)
        release.set()
        written(file)
    assert told(caplog) == []
    for times in (1, 2):
        hang()
        for _ in range(5):
            assert not file.write(summary)
        assert told(caplog) == ["the disk does not answer"] * times
        release.set()
        written(file)


def test_a_disk_that_fails_and_then_hangs_is_told_once(
    tmp_path: Path,
    file: StatusFile,
    summary: Summary,
    broken: Break,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    broken(FULL)
    rounds(file, summary, 1)
    release = threading.Event()

    def swap(source: Path, target: Path) -> None:
        assert release.wait(20)
        raise FULL

    monkeypatch.setattr(status_file.os, "replace", swap)
    assert file.write(summary)
    for _ in range(5):
        assert not file.write(summary)
    release.set()
    written(file)
    assert told(caplog) == ["No space left on device"]


def test_the_rounds(tmp_path: Path, file: StatusFile, live: Numbers, clock: Clock) -> None:
    turns = StatusRounds(live, file)
    turns.tick(clock.now)
    turns.close(clock.now)
    assert not list(tmp_path.iterdir())  # it never began
    turns.begin(clock.now)
    turns.tick(clock.now)
    written(file)
    live.call("Login", 0.001, ANSWERED)
    clock.now += 4.9
    turns.tick(clock.now)
    written(file)
    assert read(tmp_path)["calls"] == 0
    clock.now += 0.1
    turns.tick(clock.now)
    written(file)
    assert read(tmp_path)["calls"] == 1
    live.call("Login", 0.001, ANSWERED)
    turns.close(clock.now)
    found = read(tmp_path)
    assert (found["calls"], found["stopped"]) == (2, True)


def test_the_file_is_closed_also_without_the_last_numbers(
    tmp_path: Path, file: StatusFile, live: Numbers, clock: Clock
) -> None:
    def fail() -> Seen:
        raise RuntimeError("invented")

    turns = StatusRounds(live, file)
    turns.begin(clock.now)
    live.call("Login", 0.001, ANSWERED)
    turns.tick(clock.now)
    written(file)
    live.look = fail
    with pytest.raises(RuntimeError):
        turns.close(clock.now)
    assert file._thread
    assert not file._thread.is_alive()
    found = read(tmp_path)
    assert (found["calls"], found["stopped"]) == (1, True)  # those of the last round


def test_a_file_that_never_got_numbers_is_closed(
    tmp_path: Path, file: StatusFile, live: Numbers, clock: Clock
) -> None:
    def fail() -> Seen:
        raise RuntimeError("invented")

    live.look = fail
    turns = StatusRounds(live, file)
    turns.begin(clock.now)
    with pytest.raises(RuntimeError):
        turns.close(clock.now)
    assert not list(tmp_path.iterdir())


def test_the_history_in_the_log(
    tmp_path: Path, file: StatusFile, live: Numbers, clock: Clock, caplog: pytest.LogCaptureFixture
) -> None:
    def pass_five_minutes() -> int:
        caplog.clear()
        for _ in range(60):
            clock.now += 5
            turns.tick(clock.now)
        return len(caught(caplog, "server.numbers"))

    caplog.handler.setLevel(0)
    turns = StatusRounds(live, file)
    turns.begin(clock.now)
    turns.tick(clock.now)
    assert pass_five_minutes() == 0  # nobody was there
    live.call("Login", 0.01, ANSWERED)
    assert pass_five_minutes() == 1
    assert pass_five_minutes() == 0
    live.look = lambda: Seen(players_online=2)
    assert pass_five_minutes() == 1  # who only waits is there too
    [event] = caught(caplog, "server.numbers")
    assert (event.fields["players_online"], event.fields["calls"]) == (2, 1)
    turns.close(clock.now)
