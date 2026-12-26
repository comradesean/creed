"""Writes the log on a thread of its own, so that no output can hold up the game.

A stuck console makes the thread wait. What comes meanwhile stays in the queue, and what
finds it full is counted. The file always has an event before the console does.
"""

import copy
import errno
import io
import json
import logging
import os
import sys
import threading
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from queue import SimpleQueue
from typing import NamedTuple, Protocol

from acb.log.event import Event, Value
from acb.log.format import as_json, as_line, error_of

if sys.platform != "win32":
    import fcntl

_PARTS = 5
#: How many seconds a stop waits, after its deadline, for a write to the file to end.
_LAST_WAIT = 1.0


class PartlyWritten(OSError):
    """A write ended early, by the error that is its `__cause__`."""

    def __init__(self, count: int) -> None:
        super().__init__(f"only {count} written")
        self.count = count


class Sink(Protocol):
    """Where records are written. Only one thread at a time uses it.

    An error of `write` means that none was written, unless it is `PartlyWritten`.
    """

    def write(self, records: list[logging.LogRecord]) -> None: ...

    def close(self) -> None: ...


@dataclass(frozen=True)
class Output:
    sink: Sink
    wants: Callable[[logging.LogRecord], bool]


class ConsoleSink:
    """Writes lines to a file descriptor.

    Not through `sys.stderr`: Python fails at its exit if a thread is stuck in there.
    """

    def __init__(self, fd: int = 2) -> None:
        self._fd: int | None = None
        # Where the last write ended within a line.
        self._cut_off = False
        # Without a console, descriptor 2 can belong to any file or connection opened since.
        if fd == 2 and sys.__stderr__ is None:
            return
        # A copy, for the same reason: another may close the original.
        with suppress(OSError):
            self._fd = os.dup(fd)

    def write(self, records: list[logging.LogRecord]) -> None:
        if self._fd is None:
            raise OSError(errno.EBADF, os.strerror(errno.EBADF))
        lines = [b"\n"] if self._cut_off else []
        lines += _lines(records, lambda record: as_line(json.loads(as_json(record))))
        data = b"".join(lines)
        written = 0
        try:
            while written < len(data):
                written += _some(os.write(self._fd, memoryview(data)[written:]))
        except OSError:
            if written:
                self._cut_off = data[written - 1 : written] != b"\n"
            raise
        self._cut_off = False

    def close(self) -> None:
        fd, self._fd = self._fd, None
        if fd is not None:
            os.close(fd)


class FileSink:
    """Writes `events.jsonl`, `events.2.jsonl` and so on, and keeps the newest five.

    Each has up to a fifth of `limit`, which is in bytes. After an error the file is
    opened anew, as its folder may be back.
    """

    def __init__(self, folder: Path, limit: int) -> None:
        self._folder = folder
        self._part_limit = limit // _PARTS
        #: The numbers of the parts there are, the last one being written.
        self._parts = [1]
        self._open: io.FileIO | None = None
        self._size = 0
        self._lines_written = 0  # by the current `write`

    def open(self) -> None:
        """Opens the part that is written next, which `write` otherwise does itself.

        So a start can fail if there can be no file.
        """
        try:
            self._opened()
        except OSError:
            with suppress(OSError):
                self.close()
            raise

    def write(self, records: list[logging.LogRecord]) -> None:
        self._lines_written = 0
        try:
            waiting: list[bytes] = []
            size = self._opened()
            for line in _lines(records, as_json):
                if size and size + len(line) > self._part_limit:
                    self._append(b"".join(waiting))
                    waiting.clear()
                    self._next_part()
                    size = self._opened()
                waiting.append(line)
                size += len(line)
            self._append(b"".join(waiting))
        except OSError as error:
            with suppress(OSError):
                self.close()
            if self._lines_written:
                raise PartlyWritten(self._lines_written) from error
            raise

    def close(self) -> None:
        file, self._open = self._open, None
        if file is not None:
            file.close()

    def _opened(self) -> int:
        """Opens the current part if it is not open, and returns its size."""
        if self._open is None:
            self._open = open(self._path(self._parts[-1]), "a+b", buffering=0)  # noqa: SIM115
            if sys.platform != "win32":
                # Tells `clean_up` of another server that this one still runs. Windows deletes
                # no open file.
                with suppress(OSError):
                    fcntl.flock(self._open, fcntl.LOCK_SH | fcntl.LOCK_NB)
            self._size = self._open.seek(0, os.SEEK_END)
            if self._size:
                self._open.seek(-1, os.SEEK_END)
                if self._open.read(1) != b"\n":
                    # A write was cut off, which may not spoil the next entry.
                    self._size += _some(self._open.write(b"\n"))
        return self._size

    def _append(self, data: bytes) -> None:
        assert self._open is not None
        rest = memoryview(data)
        while rest:
            written = _some(self._open.write(rest))
            self._size += written
            self._lines_written += bytes(rest[:written]).count(b"\n")
            rest = rest[written:]

    def _next_part(self) -> None:
        self.close()
        self._parts.append(self._parts[-1] + 1)
        for number in self._parts[:-_PARTS]:
            # Windows deletes no file that someone reads. The next part tries again.
            with suppress(OSError):
                self._path(number).unlink(missing_ok=True)
                self._parts.remove(number)

    def _path(self, number: int) -> Path:
        return self._folder / ("events.jsonl" if number == 1 else f"events.{number}.jsonl")


class Counts(NamedTuple):
    """What a `Writer` got since it was made."""

    warnings: int
    errors: int
    lost: int  # events that are missing in the file, also those that only the console wanted


class _Waiting(NamedTuple):
    record: logging.LogRecord
    for_file: bool
    for_console: bool


class Writer(logging.Handler):
    """Takes records from any thread, and writes them to a file and then to the console."""

    def __init__(self, file: Output, console: Output, size: int = 10_000) -> None:
        super().__init__()
        self._file = file
        self._console = console
        self._size = size

        # Guards the queue, and is never held for longer than it takes to change it. The
        # same thread can take it twice: collecting garbage can log, at any point.
        self._queue_lock = threading.RLock()
        self._waiting: list[_Waiting] = []
        self._dropped = 0
        self._all_dropped = 0  # since the start, as the next two
        self._warnings = 0
        self._errors = 0
        self._stopping = False
        # Has something in it when the thread has to look at the queue. What is put in while
        # nobody waits stays, also when this very thread logs between its look and its wait.
        self._wake: SimpleQueue[None] = SimpleQueue()

        # Held to take events and write them to the file, but not to write to the console.
        # Who holds it may use the file, and the thread only until `_handed_over`.
        self._file_lock = threading.Lock()
        self._handed_over = False
        self._file_failure_told = False
        self._missed = 0  # by the file, since it last worked
        self._all_missed = 0  # since the start, without what was dropped
        self._console_failure_told = False
        self._console_got_all = True

        # A daemon, as Python would wait for any other at its exit.
        self._thread = threading.Thread(target=self._run, name="acb-log", daemon=True)
        self._thread.start()

    def handle(self, record: logging.LogRecord) -> bool:
        # Without the lock of the handler, which would be held while a text is made.
        passed = self.filter(record)
        if passed:
            self.emit(passed if isinstance(passed, logging.LogRecord) else record)
        return bool(passed)

    def emit(self, record: logging.LogRecord) -> None:
        """Puts the record in the queue. Never waits for an output."""
        for_file, for_console = self._file.wants(record), self._console.wants(record)
        if not (for_file or for_console):
            return
        if not isinstance(record.msg, Event):
            record = _snapshot(record)
        with self._queue_lock:
            if self._stopping:
                return
            if record.levelno >= logging.ERROR:
                self._errors += 1
            elif record.levelno >= logging.WARNING:
                self._warnings += 1
            if len(self._waiting) >= self._size:
                self._dropped += 1
                self._all_dropped += 1
                return
            first = not self._waiting
            self._waiting.append(_Waiting(record, for_file, for_console))
            if first:
                self._wake.put(None)

    def counts(self) -> Counts:
        """Never waits for an output. The writer's own warnings are not among them."""
        with self._queue_lock:
            lost = self._all_dropped + self._all_missed
            return Counts(self._warnings, self._errors, lost)

    def stop(self, deadline: float) -> bool:
        """Writes what is waiting and closes the outputs. Returns whether the console got all.

        If the thread is still busy at `deadline`, a time of `time.monotonic`, the rest goes
        to the file only. The console is then left open, as closing it could wait too.

        False speaks only about the console. That the rest could not be written to the file is
        told to nobody, as nothing is left to tell it to. A file that hangs can hold this up:
        `_LAST_WAIT` longer if the thread is in it, and without a limit while the rest is written.
        """
        with self._queue_lock:
            self._stopping = True
            self._wake.put(None)
        self._thread.join(max(0.0, deadline - time.monotonic()))
        if not self._thread.is_alive():
            if not self._handed_over:
                _close(self._file.sink)
                _close(self._console.sink)
            return self._console_got_all
        # The thread has it only while it writes to the file. If that is stuck, too, there
        # is nothing left to write to.
        if self._file_lock.acquire(timeout=_LAST_WAIT):
            try:
                if not self._handed_over:
                    self._handed_over = True
                    self._console_got_all = False
                    self._write_file([one.record for one in self._take() if one.for_file])
                    _close(self._file.sink)
            finally:
                self._file_lock.release()
        return False

    def _run(self) -> None:
        while self._wait():
            with self._file_lock:
                if self._handed_over:
                    return
                batch = self._take()
                failure = self._write_file([one.record for one in batch if one.for_file])
                for_console = [one.record for one in batch if one.for_console]
                telling = False
                if failure and not self._file_failure_told:
                    report = _failed("file", failure)
                    if telling := self._console.wants(report):
                        for_console.append(report)

            failure, _ = _write(self._console.sink, for_console)  # this can take for ever

            with self._file_lock:
                if self._handed_over:
                    return
                if not failure:
                    self._file_failure_told |= telling
                    continue
                self._console_got_all = False
                if not self._console_failure_told:
                    report = _failed("console", failure)
                    if self._file.wants(report):
                        self._console_failure_told = not self._write_file([report])
        with self._file_lock:
            if not self._handed_over:
                self._write_file([])

    def _write_file(self, records: list[logging.LogRecord]) -> str:
        """Writes the records to the file, after the number of those that it missed before them.

        Returns the type of the error if that failed. The console is not told the number: it is
        not about what is missing there. Who calls this holds the lock of the file.
        """
        if self._missed:
            text = "{count} events are missing here, as the file could not be written"
            gap = _warning("log.missed", text, count=self._missed)
            if self._file.wants(gap):
                records = [gap, *records]
        failure, written = _write(self._file.sink, records)
        # An earlier gap that could not be told is among them, with its number.
        self._missed = sum(map(_events_in, records[written:]))
        # Those that are told by a number were counted before.
        self._all_missed += sum(not _is_gap(record) for record in records[written:])
        return failure

    def _wait(self) -> bool:
        """Waits for events. Returns whether there are any, or else the writer stops."""
        while True:
            with self._queue_lock:
                if self._waiting:
                    return True
                if self._stopping:
                    return False
            self._wake.get()

    def _take(self) -> list[_Waiting]:
        """Empties the queue. What was dropped came after all that is in it."""
        with self._queue_lock:
            batch, self._waiting = self._waiting, []
            dropped, self._dropped = self._dropped, 0
        if dropped:
            record = _warning("log.dropped", "{count} events were dropped", count=dropped)
            batch.append(_Waiting(record, self._file.wants(record), self._console.wants(record)))
        return batch


def _write(sink: Sink, records: list[logging.LogRecord]) -> tuple[str, int]:
    """Writes the records. Returns the type of the error if that failed, and how many of them
    were written."""
    if records:
        try:
            sink.write(records)
        except PartlyWritten as error:
            return type(error.__cause__).__name__, error.count
        except Exception as error:  # noqa: BLE001 - the thread has to go on
            return type(error).__name__, 0
    return "", len(records)


def _events_in(record: logging.LogRecord) -> int:
    """How many events are missing if this record is."""
    if isinstance(record.msg, Event):
        if record.msg.name in ("log.dropped", "log.missed"):
            count = record.msg.fields["count"]
            assert isinstance(count, int)
            return count
        if record.msg.name == "log.failed":
            return 0  # it is told later
    return 1


def _is_gap(record: logging.LogRecord) -> bool:
    """Whether it only tells about others, or about the log."""
    own = ("log.dropped", "log.missed", "log.failed")
    return isinstance(record.msg, Event) and record.msg.name in own


def _close(sink: Sink) -> None:
    with suppress(OSError):
        sink.close()


def _lines(
    records: Sequence[logging.LogRecord], form: Callable[[logging.LogRecord], str]
) -> Iterator[bytes]:
    """Each record in its form, or a warning in the place of one that has none."""
    for record in records:
        try:
            text = form(record)
        except Exception as error:  # noqa: BLE001 - its neighbours can be written
            text = form(_unreadable(record, error))
        yield text.encode("ascii") + b"\n"


def _some(count: int | None) -> int:
    """How much was written. Nothing is an error, or the rest would be tried for ever."""
    if not count:
        raise OSError(errno.EIO, "nothing was written")
    return count


def _snapshot(record: logging.LogRecord) -> logging.LogRecord:
    """A copy of a plain record with its text and trace as they are now."""
    try:
        text = record.getMessage()
        kind, trace = error_of(record)
    except Exception as error:  # noqa: BLE001 - logging must not end the caller's work
        return _unreadable(record, error)
    result = copy.copy(record)
    template = text.replace("{", "{{").replace("}", "}}")
    result.msg = Event("log.message", template, None, {}, kind, trace)
    result.args = result.exc_info = None
    return result


def _unreadable(record: logging.LogRecord, error: Exception) -> logging.LogRecord:
    """Stands in the place of a record that has no text. Says nothing of its contents."""
    name = record.msg.name if isinstance(record.msg, Event) else "log.message"
    text = "{name} could not be written: {kind}"
    result = _warning("log.unreadable", text, name=name, kind=type(error).__name__)
    result.name, result.created = record.name, record.created
    return result


def _failed(output: str, kind: str) -> logging.LogRecord:
    text = "the log could not be written to the {output}: {kind}"
    return _warning("log.failed", text, output=output, kind=kind)


def _warning(name: str, text: str, /, **fields: Value) -> logging.LogRecord:
    """A record of the writer itself, which cannot log in the usual way."""
    return logging.makeLogRecord(
        {
            "name": "acb.server",
            "levelno": logging.WARNING,
            "levelname": "WARNING",
            "msg": Event(name, text, None, fields),
        }
    )
