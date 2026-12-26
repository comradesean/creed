"""The command `status`: tells whether the server runs, and how it is doing, from its live numbers.

It only reads the files that a server writes. So it needs no running server, and is never in the
way of one.
"""

import json
import math
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, fields, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, TextIO, get_origin

from acb.log import STATUS_FILE
from acb.log.reading import opened, patiently, put
from acb.log.runs import runs_in
from acb.numbers import VERSION, SlowCall, Summary

if sys.platform == "win32":
    import ctypes
    import msvcrt

__all__ = ["Found", "NoNumbers", "follow", "look"]

# The server writes every 5 seconds, so it has left out several rounds by then.
_SILENT_AFTER = timedelta(seconds=20)
_ROUND = 5.0  # seconds between two looks of `follow`
_MOST_BYTES = 100_000  # a real file has about 1,500
_LONGEST_KIND = 100  # characters

_NEW_WINDOW = "\x1b[2J\x1b[H"
# Not the same again: some windows would keep a copy of each.
_WINDOW_AGAIN = "\x1b[H\x1b[J"


class NoNumbers(Exception):
    """There are no numbers to show. The message says why, on one line."""


@dataclass(frozen=True)
class Found:
    """The live numbers of one run, and how old they are."""

    run: str
    json: str  # the file as it is
    numbers: Summary
    started: datetime  # local time, as is the next one
    written: datetime
    age: timedelta  # below 0 if the clock was set back
    #: A newer run that has no numbers, or "".
    newer: str = ""

    @property
    def is_running(self) -> bool:
        return not self.numbers.stopped and self.age <= _SILENT_AFTER

    @property
    def is_fresh(self) -> bool:
        """Whether it runs for certain: a time that lies ahead can be of a run long ago."""
        return self.is_running and self.age >= -_SILENT_AFTER

    @property
    def sentence(self) -> str:
        if self.is_running:
            return f"The server has been running since {_clock(self.started)}{self._duration()}."
        if self.numbers.stopped:
            return f"The server was stopped at {_clock(self.written)}."
        last = _clock(self.written)
        return f"The server does not answer: its last numbers are from {last}."

    def text(self) -> str:
        """All that a person wants to know, on lines of less than 80 characters."""
        parts = (self._about(), self._players(), self._speed(), self._counts())
        return "\n".join("".join(f"{line}\n" for line in part) for part in parts)

    def _about(self) -> list[str]:
        lines = [self.sentence]
        if self.is_running:
            lines += [f"These are its numbers from {_clock(self.written)}, of the run {self.run}."]
            if not self.is_fresh:
                lines += ["The clock was set back since then, so it may have ended meanwhile."]
            return lines
        if self.numbers.stopped:
            lines += ["If nobody stopped it, its log tells why:", f"  {self._logs}"]
        else:
            lines += [
                "It hangs, or was ended without a stop, or it cannot write to its disk.",
                "Its log may tell more:",
                f"  {self._logs}",
            ]
        lines += [
            f"It had been running since {_clock(self.started)}{self._duration()}.",
            f"These are the last numbers of the run {self.run}.",
        ]
        if self.newer:
            lines += [f"A newer run, {self.newer}, has no numbers."]
        return lines

    def _duration(self) -> str:
        """Nothing if the clock was set back meanwhile."""
        minutes = (self.written - self.started) // timedelta(minutes=1)
        if minutes < 0:
            return ""
        hours, minutes = divmod(minutes, 60)
        days, hours = divmod(hours, 24)
        parts = [(days, "day"), (hours, "hour"), (minutes, "minute")]
        while parts and not parts[0][0]:
            parts.pop(0)
        words = " ".join(_count(number, name) for number, name in parts[:2] if number)
        return f" ({words or 'less than a minute'})"

    def _players(self) -> list[str]:
        numbers = self.numbers
        lines = ["Players"]
        # At its stop a server has nobody left, which says nothing about before.
        if not numbers.stopped:
            sessions = _count(numbers.sessions, "session")
            lines += [
                _row(
                    "Online now" if self.is_running else "Online then",
                    _count(numbers.players_online, "player"),
                ),
                _row(
                    "In a match or a lobby",
                    f"{_count(numbers.players_in_sessions, 'player')}, in {sessions}",
                ),
            ]
        known = _count(numbers.players_known, "player")
        accounts = _count(numbers.accounts_known, "Ubisoft account")
        return [
            *lines,
            _row("The most at a time", _count(numbers.most_players_online, "player")),
            _row("Known to the server", f"{known} and {accounts}"),
        ]

    def _speed(self) -> list[str]:
        numbers = self.numbers
        lines = [
            f"How fast it answers, in {self._the} last 5 minutes",
            "  A call is one question of the game, such as for the list of friends.",
        ]
        if numbers.slowest_calls:
            lines += [
                _row("Half of the calls", f"at most {_time(numbers.call_ms_half)}"),
                _row("95 of 100 calls", f"at most {_time(numbers.call_ms_95)}"),
                _row("The slowest call", _time(numbers.call_ms_longest)),
            ]
        else:
            lines += ["  No call came in that time."]
        lines += [_row("The longest standstill", _time(numbers.loop_late_ms))]
        if numbers.slowest_calls:
            lines += [
                "  The slowest kinds of calls, by their names in the log, and the longest time:"
            ]
            width = max(len(call.kind) for call in numbers.slowest_calls)
            for call in numbers.slowest_calls:
                longest = _time(call.longest_ms)
                lines += [f"    {call.kind:{width}}  {longest:16}  {_count(call.count, 'call')}"]
        return lines

    def _counts(self) -> list[str]:
        numbers = self.numbers
        lines = [
            _counted("What it did", f"{self._the} last minute", "since the start"),
            _counted("  Calls answered", numbers.calls_last_minute, numbers.calls),
            _counted("  Web requests answered", "", numbers.web_requests),
            "What went wrong",
            _counted(
                "  Calls refused, such as a wrong password",
                numbers.calls_refused_last_minute,
                numbers.calls_refused,
            ),
            _counted(
                "  Calls failed by an error in the server",
                numbers.calls_failed_last_minute,
                numbers.calls_failed,
            ),
            _counted("  Warnings", numbers.warnings_last_minute, numbers.warnings),
            _counted("  Errors", numbers.errors_last_minute, numbers.errors),
            _counted("  Web requests failed by the server", "", numbers.web_failed),
            _counted("  Packets dropped, as too many came", "", numbers.datagrams_dropped),
            _counted("  Turned away, as the server was busy", "", numbers.requests_refused_busy),
            _counted("  Events missing in the log", "", numbers.log_events_lost),
        ]
        if numbers.warnings or numbers.errors:
            lines += ["This shows the warnings and errors:", f"  {self._logs} --level warning"]
        return lines

    @property
    def _logs(self) -> str:
        """Names the run, as `logs` shows the newest one otherwise."""
        return f"python -m acb logs --run {self.run}"

    @property
    def _the(self) -> str:
        return "the" if self.is_running else "its"


def look(runs: Path, now: datetime) -> Found:
    """The numbers of the newest run in `runs` that still writes them, or else of the newest that
    has any. Raises `NoNumbers`."""
    try:
        folders = patiently(lambda: runs_in(runs))[::-1]
    except (FileNotFoundError, NotADirectoryError):
        folders = []
    except OSError as error:
        raise NoNumbers(f"the folder of the runs cannot be read: {runs}: {_why(error)}") from None
    newest: Found | NoNumbers | None = None
    without = ""  # the newest run that has none, if it is newer than those that have
    for folder in folders:
        try:
            found = _read(folder, now)
        except FileNotFoundError:
            if not newest:
                without = without or folder.name
        except NoNumbers as problem:
            newest = newest or problem
        else:
            if found.is_fresh:
                return found
            newest = newest or found
    if isinstance(newest, Found):
        return replace(newest, newer=without)
    if newest:
        raise newest
    text = f"there is no run with live numbers in {runs}. "
    if without:
        text += f"What the newest one, {without}, did is shown by: python -m acb logs. "
    raise NoNumbers(f"{text}This starts the server: python -m acb serve")


def follow(
    runs: Path,
    out: TextIO,
    *,
    wait: Callable[[], None] = lambda: time.sleep(_ROUND),
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> bool:
    """Shows the numbers again and again until Ctrl-C, in a window always in the same place. Goes
    on without any, as a server may start. Returns whether one ran at the end. Raises
    `OutputClosed`."""
    running = False
    try:
        in_place = _takes_escapes(out)
        before = _NEW_WINDOW if in_place else ""
        while True:
            try:
                found = look(runs, clock())
            except NoNumbers as problem:
                running, text = False, f"{problem}\n"
            else:
                running, text = found.is_running, found.text()
            text = f"{before}{text}\nThis is shown anew every 5 seconds, until Ctrl-C.\n"
            put(out, text)
            before = _WINDOW_AGAIN if in_place else "\n"
            wait()
    except KeyboardInterrupt:
        return running


def _read(folder: Path, now: datetime) -> Found:
    """Raises `FileNotFoundError` if the run has no numbers, and `NoNumbers` if they are of no
    use."""
    path = folder / STATUS_FILE

    def once() -> bytes:
        with opened(path) as file:
            return file.read(_MOST_BYTES + 1)

    try:
        data = patiently(once)
    except FileNotFoundError:
        raise
    except OSError as error:
        raise NoNumbers(f"the live numbers cannot be read: {path}: {_why(error)}") from None
    try:
        if len(data) > _MOST_BYTES:
            raise ValueError("too long")
        # The server writes nothing but ASCII, and a window can take the rest for commands.
        text = data.decode("ascii")
        content = json.loads(text)
        if isinstance(content, dict) and _is_later(content.get("version")):
            raise NoNumbers(
                f"the live numbers are of a later version of the server, not known here: {path}"
            )
        numbers = _summary(content)
        started, written = _local(numbers.started), _local(numbers.written)
    # `OSError` and `OverflowError` are for times that this system cannot convert.
    except (ValueError, RecursionError, OverflowError, OSError):
        raise NoNumbers(
            f"the live numbers cannot be read, as their file is damaged: {path}"
        ) from None
    return Found(folder.name, text, numbers, started, written, now - written)


def _is_later(version: object) -> bool:
    return type(version) is int and version > VERSION


def _summary(content: object) -> Summary:
    """Raises `ValueError` or `OverflowError` if anything is missing or not as the server writes
    it. What else is there is left out: a change that matters has another version."""
    values = _checked(Summary, content)
    calls = values["slowest_calls"] = tuple(
        SlowCall(**_checked(SlowCall, call)) for call in values["slowest_calls"]
    )
    if values["version"] != VERSION or not all(_is_name(call.kind) for call in calls):
        raise ValueError("not as the server writes it")
    return Summary(**values)


def _checked(kind: type[Summary | SlowCall], content: object) -> dict[str, Any]:
    if not isinstance(content, dict):
        raise ValueError("no object")  # noqa: TRY004 - as for all that is damaged
    values = {}
    for field in fields(kind):
        value = content.get(field.name)
        wanted = list if get_origin(field.type) is tuple else field.type
        if wanted is float and type(value) is int:
            value = float(value)
        if type(value) is not wanted:
            raise ValueError(f"{field.name} is missing or of another type")
        if isinstance(value, int | float) and not 0 <= value < math.inf:
            raise ValueError(f"{field.name} is out of range")
        values[field.name] = value
    return values


def _is_name(kind: str) -> bool:
    """Whether it can be the name of a class, and so is harmless in a window."""
    return kind.isidentifier() and len(kind) <= _LONGEST_KIND


def _local(text: str) -> datetime:
    when = datetime.fromisoformat(text)
    if when.tzinfo is None:
        raise ValueError("a time without its zone")
    return when.astimezone()


def _why(error: OSError) -> str:
    return error.strerror or type(error).__name__


def _clock(when: datetime) -> str:
    return f"{when:%Y-%m-%d %H:%M:%S}"


def _count(number: int, thing: str) -> str:
    return f"{number:,} {thing}" if number == 1 else f"{number:,} {thing}s"


def _time(milliseconds: float) -> str:
    if 0 < milliseconds < 0.05:
        return "less than 0.1 milliseconds"
    if milliseconds >= 999.5:
        return f"{milliseconds / 1000:,.1f} seconds"
    text = f"{milliseconds:.0f}"
    if milliseconds < 9.95:
        text = f"{milliseconds:.1f}".removesuffix(".0")
    return f"{text} millisecond" if text == "1" else f"{text} milliseconds"


def _row(name: str, value: str) -> str:
    return f"  {name:26}{value}"


def _counted(name: str, last_minute: int | str, in_all: int | str) -> str:
    """A row with two columns of numbers, or of their titles."""
    left, right = (f"{each:,}" if isinstance(each, int) else each for each in (last_minute, in_all))
    return f"{name:43}{left:>16}{right:>18}"


def _takes_escapes(out: TextIO) -> bool:
    """Whether `out` is a window that can be cleared. An older one of Windows has to be asked for
    it first, and may not know how."""
    if not out.isatty():
        return False
    if sys.platform == "win32":
        kernel = ctypes.WinDLL("kernel32")
        handle = ctypes.c_void_p(msvcrt.get_osfhandle(out.fileno()))
        mode = ctypes.c_uint32()
        if not kernel.GetConsoleMode(handle, ctypes.byref(mode)):
            return False
        # ENABLE_PROCESSED_OUTPUT and ENABLE_VIRTUAL_TERMINAL_PROCESSING
        return bool(kernel.SetConsoleMode(handle, mode.value | 0x1 | 0x4))
    return True
