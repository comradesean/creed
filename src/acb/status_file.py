"""Writes the live numbers to `status.json` in the folder of the run, again and again.

A file and not a port: nothing new can be reached from the internet.
"""

import os
import threading
import time
from dataclasses import replace
from pathlib import Path
from queue import SimpleQueue

from acb.log import STATUS_FILE, STATUS_FILE_BESIDE, EventLog
from acb.numbers import Numbers, Summary

_ROUND = 5.0  # seconds between two writes
_HISTORY = 300.0  # seconds between two events with the numbers
# How long a stop waits for the disk, for the write that runs and the last one together.
_STOP_LIMIT = 3.0  # seconds
# On Windows nobody can replace a file that a program has open, such as `python -m acb status` or a
# virus scanner. That passes, so only so many rounds in a row are told.
_ROUNDS_IN_USE = 3
_TRY_AGAIN = 0.05  # seconds, for the last write, as there is no next round
# A write that has not come back for so many rounds hangs. Before that the disk is only slow.
_ROUNDS_HANGING = 3

_log = EventLog("server")


class StatusFile:
    """Replaces the file on a thread, so that a slow disk does not hold up the event loop.

    The thread stays, as the start of one held the loop for up to 60 ms on a busy PC. All methods
    are for one thread. Who reads the file finds a whole one at any time.
    """

    def __init__(self, folder: Path) -> None:
        self._path = folder / STATUS_FILE
        self._beside = folder / STATUS_FILE_BESIDE
        self._thread: threading.Thread | None = None
        # What to write, and for the last one until when to try. `None` ends the thread.
        self._work: SimpleQueue[tuple[Summary, float] | None] = SimpleQueue()
        self._idle = threading.Event()
        self._idle.set()
        # For the thread while it writes, and for the others while it is idle.
        self._failures = 0  # in a row
        self._left_out = 0  # rounds, since the write that runs began
        self._told_lock = threading.Lock()  # guards the next one
        self._told = False  # since it last worked

    def write(self, summary: Summary) -> bool:
        """Has it written. False if the last one is not done yet: this one is then left out."""
        if not self._idle.is_set():
            self._left_out += 1
            if self._left_out == _ROUNDS_HANGING:
                self._tell("the disk does not answer")
            return False
        self._left_out = 0
        self._give(summary, 0.0)
        return True

    def close(self, summary: Summary | None) -> None:
        """Writes this, if there is any, as the last one, with `stopped`, and ends the thread. A
        disk that hangs leaves it out."""
        end = time.monotonic() + _STOP_LIMIT
        if self._idle.wait(_STOP_LIMIT) and summary:
            self._give(replace(summary, stopped=True), end)
        self._work.put(None)
        if self._thread:
            self._thread.join(max(0.0, end - time.monotonic()))

    def _give(self, summary: Summary, end: float) -> None:
        if self._thread is None:
            # A daemon, as Python would wait at its exit for any other that hangs.
            thread = threading.Thread(target=self._run, name="acb-status", daemon=True)
            try:
                thread.start()
            except RuntimeError as error:  # the system gives no more threads
                self._failed(error)
                return
            self._thread = thread
        self._idle.clear()
        self._work.put((summary, end))

    def _run(self) -> None:
        while work := self._work.get():
            try:
                self._write(*work)
            finally:
                self._idle.set()

    def _write(self, summary: Summary, end: float) -> None:
        """With an `end`, a time of `time.monotonic`, it is the last one, and is tried again up to
        then while the file is in use."""
        while True:
            try:
                self._beside.write_bytes(summary.encode())
                os.replace(self._beside, self._path)
            except Exception as error:  # noqa: BLE001 - the next round tries again
                in_use = isinstance(error, PermissionError)
                if in_use and time.monotonic() + 2 * _TRY_AGAIN < end:
                    time.sleep(_TRY_AGAIN)
                    continue
                self._failed(error, may_pass=in_use and not end)
            else:
                self._failures = 0
                with self._told_lock:
                    self._told = False
            return

    def _failed(self, error: Exception, *, may_pass: bool = False) -> None:
        self._failures += 1
        if may_pass and self._failures < _ROUNDS_IN_USE:
            return
        self._tell((isinstance(error, OSError) and error.strerror) or type(error).__name__)

    def _tell(self, reason: str) -> None:
        with self._told_lock:
            if self._told:
                return
            self._told = True
        _log.warning(
            "server.status_not_written",
            "the live numbers cannot be written to their file, so those in it are old: {reason}",
            reason=reason,
        )


class StatusRounds:
    """Has the numbers written every 5 seconds, and logs some of them every 5 minutes, for who
    looks back later. The caller says what time it is, by the clock of the `Numbers`."""

    def __init__(self, numbers: Numbers, file: StatusFile) -> None:
        self._numbers = numbers
        self._file = file
        self._begun = False
        self._last: Summary | None = None
        self._next = 0.0
        self._next_event = 0.0
        self._anybody = False  # was online since the last event
        self._calls = 0  # at the last event

    def begin(self, now: float) -> None:
        """The next `tick` writes the first one. Without this nothing is ever written."""
        self._begun = True
        self._next = now
        self._next_event = now + _HISTORY

    def tick(self, now: float) -> None:
        """To be called again and again."""
        if not self._begun or now < self._next:
            return
        self._next = now + _ROUND
        summary = self._last = self._numbers.summary(now)
        self._file.write(summary)
        self._anybody |= summary.players_online > 0
        if now >= self._next_event:
            self._next_event = now + _HISTORY
            if self._anybody or summary.calls != self._calls:
                _log_numbers(summary)
            self._anybody, self._calls = False, summary.calls

    def close(self, now: float) -> None:
        """Writes the last one. If that cannot be collected, the one before is written as the
        last, so that the file still tells of the stop."""
        if not self._begun:
            return
        try:
            self._last = self._numbers.summary(now)
        finally:
            self._file.close(self._last)


def _log_numbers(summary: Summary) -> None:
    _log.info(
        "server.numbers",
        "{players_online} players online, {sessions} sessions, {calls} calls since the start; "
        "95 % of the last calls took up to {call_ms_95} ms",
        players_online=summary.players_online,
        most_players_online=summary.most_players_online,
        sessions=summary.sessions,
        connections=summary.connections,
        calls=summary.calls,
        calls_refused=summary.calls_refused,
        calls_failed=summary.calls_failed,
        call_ms_half=summary.call_ms_half,
        call_ms_95=summary.call_ms_95,
        call_ms_longest=summary.call_ms_longest,
        loop_late_ms=summary.loop_late_ms,
        web_requests=summary.web_requests,
        web_failed=summary.web_failed,
        datagrams_dropped=summary.datagrams_dropped,
        requests_refused_busy=summary.requests_refused_busy,
    )
