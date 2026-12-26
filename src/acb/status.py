"""The command `status`: tells whether the server runs, and how it is doing, from its live numbers.

It only reads the files that a server writes. So it needs no running server, and is never in the
way of one.
"""

import json
import os
import re
import shlex
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, fields, replace
from datetime import UTC, datetime, timedelta
from enum import IntEnum
from pathlib import Path
from typing import Any, TextIO, get_origin

from acb.log import STATUS_FILE
from acb.log.reading import opened, patiently, put
from acb.log.runs import runs_in
from acb.numbers import VERSION, SlowCall, Summary
from acb.own_command import own_command

if sys.platform == "win32":
    import ctypes
    import msvcrt

__all__ = ["Found", "NoNumbers", "follow", "look", "running"]

# The server writes every 5 seconds, so it has left out several rounds by then.
_SILENT_AFTER = timedelta(seconds=20)
_ROUND = 5.0  # seconds between two looks of `follow`
_MOST_BYTES = 100_000  # a real file has about 1,500
_LONGEST_KIND = 100  # characters
_MOST = 10**15  # no server counts that far, and a longer number would break the table
# After the clock was set back: a server that runs writes within its round of 5 seconds.
_LOOKS_AHEAD = 12
_BETWEEN_LOOKS = 0.5  # seconds

_WIDE = 80  # columns, which the longest line needs
_ANEW = "This is shown anew every 5 seconds, until Ctrl-C."

_NEW_WINDOW = "\x1b[2J\x1b[H"
# Not the same again: some windows would keep a copy of each.
_WINDOW_AGAIN = "\x1b[H\x1b[J"


class NoNumbers(Exception):
    """There are no numbers to show. The message says why, on one line."""


class _Rank(IntEnum):
    """What a window that is too small keeps longest, the first most of all."""

    STATE = 0
    ONLINE = 1
    TROUBLE = 2  # of what went wrong, the line that tells most
    WRONG_TITLE = 3  # so it goes before that line, but after all others below it
    TITLES = 4  # of the columns
    WRONG = 5
    DONE = 6
    MORE = 7
    SPACE = 8
    HINT = 9
    KINDS = 10
    KIND = 11


class _Block:
    """Lines that are shown together or not at all."""

    def __init__(self, rank: _Rank, *lines: str) -> None:
        self.rank = rank
        self.lines = lines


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
    options: str = ""  # that a command needs to find the same runs

    @property
    def is_running(self) -> bool:
        return not self.numbers.stopped and abs(self.age) <= _SILENT_AFTER

    @property
    def is_ahead(self) -> bool:
        """Whether the clock was set back since a server wrote these. One that runs writes new
        ones in a moment."""
        return not self.numbers.stopped and self.age < -_SILENT_AFTER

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
        return "".join(f"{line}\n" for block in self.blocks() for line in block.lines)

    def blocks(self, width: int = _WIDE) -> list[_Block]:
        """The same in parts, for a window with so many columns."""
        space = _Block(_Rank.SPACE, "")
        parts = (self._players(), self._speed(), self._counts(narrow=width < _WIDE))
        return [*self._about(), *(block for part in parts for block in (space, *part))]

    def _about(self) -> list[_Block]:
        def hint(*lines: str) -> None:
            blocks.append(_Block(_Rank.HINT, *lines))

        blocks = [_Block(_Rank.STATE, self.sentence)]
        if self.is_running:
            hint(f"These are its numbers from {_clock(self.written)}, of the run {self.run}.")
            return blocks
        if self.numbers.stopped:
            hint("If nobody stopped it, its log tells why:", f"  {self._logs}")
        else:
            if self.is_ahead:
                hint("The clock was set back since then, and no new numbers came.")
            hint("It hangs, or was ended without a stop, or it cannot write to its disk.")
            hint("Its log may tell more:", f"  {self._logs}")
        hint(f"It had been running since {_clock(self.started)}{self._duration()}.")
        hint(f"These are the last numbers of the run {self.run}.")
        if self.newer:
            hint(f"A newer run, {self.newer}, has no numbers.")
        return blocks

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

    def _players(self) -> list[_Block]:
        numbers = self.numbers
        blocks = [_Block(_Rank.MORE, "Players")]
        # At its stop a server has nobody left, which says nothing about before.
        if not numbers.stopped:
            name = "Online now" if self.is_running else "Online then"
            online = _count(numbers.players_online, "player")
            inside = _count(numbers.players_in_sessions, "player")
            sessions = _count(numbers.sessions, "session")
            blocks += [
                _Block(_Rank.ONLINE, _row(name, online)),
                _Block(_Rank.MORE, _row("In a match or a lobby", f"{inside}, in {sessions}")),
            ]
        most = _count(numbers.most_players_online, "player")
        known = _count(numbers.players_known, "player")
        accounts = _count(numbers.accounts_known, "Ubisoft account")
        return [
            *blocks,
            _Block(_Rank.MORE, _row("The most at a time", most)),
            _Block(_Rank.MORE, _row("Known to the server", f"{known} and {accounts}")),
        ]

    def _speed(self) -> list[_Block]:
        numbers = self.numbers
        rows = ["  No call came in that time."]
        if numbers.slowest_calls:
            rows = [
                _row("Half of the calls", f"at most {_time(numbers.call_ms_half)}"),
                _row("95 of 100 calls", f"at most {_time(numbers.call_ms_95)}"),
                _row("The slowest call", _time(numbers.call_ms_longest)),
            ]
        rows += [_row("The longest standstill", _time(numbers.loop_late_ms))]
        blocks = [
            _Block(_Rank.MORE, f"How fast it answers, in {self._the} last 5 minutes"),
            _Block(
                _Rank.HINT, "  A call is one question of the game, such as for the list of friends."
            ),
            *(_Block(_Rank.MORE, row) for row in rows),
        ]
        if numbers.slowest_calls:
            title = "  The slowest kinds of calls, by their names in the log, and the longest time:"
            blocks += [_Block(_Rank.KINDS, title)]
            width = max(len(call.kind) for call in numbers.slowest_calls)
            for call in numbers.slowest_calls:
                row = f"    {call.kind:{width}}  {_time(call.longest_ms):16}  "
                blocks += [_Block(_Rank.KIND, row + _count(call.count, "call"))]
        return blocks

    def _counts(self, *, narrow: bool) -> list[_Block]:
        def add(rank: _Rank, name: str, last_minute: int | str, in_all: int | str) -> None:
            left, right = (
                f"{each:,}" if isinstance(each, int) else each for each in (last_minute, in_all)
            )
            row = f"{name:42}{left:>7}{right:>9}" if narrow else f"{name:43}{left:>16}{right:>18}"
            blocks.append(_Block(rank, row))

        numbers = self.numbers
        blocks: list[_Block] = []
        titles = ("minute", "in all") if narrow else (f"{self._the} last minute", "since the start")
        add(_Rank.TITLES, "What it did", *titles)
        add(_Rank.DONE, "  Calls answered", numbers.calls_last_minute, numbers.calls)
        add(_Rank.DONE, "  Web requests answered", "", numbers.web_requests)
        blocks += [_Block(_Rank.WRONG_TITLE, "What went wrong")]
        wrong: list[tuple[str, int | str, int | str]] = [
            (
                "Calls refused, such as a wrong password",
                numbers.calls_refused_last_minute,
                numbers.calls_refused,
            ),
            (
                "Calls failed by an error in the server",
                numbers.calls_failed_last_minute,
                numbers.calls_failed,
            ),
            ("Warnings", numbers.warnings_last_minute, numbers.warnings),
            ("Errors", numbers.errors_last_minute, numbers.errors),
            ("Web requests failed by the server", "", numbers.web_failed),
            ("Packets dropped, as too many came", "", numbers.datagrams_dropped),
            ("Turned away, as the server was busy", "", numbers.requests_refused_busy),
            ("Events missing in the log", "", numbers.log_events_lost),
        ]
        # The first with something in the last minute, or else since the start.
        most = next((row for row in wrong if row[1]), None) or next(
            (row for row in wrong if row[2]), wrong[0]
        )
        for row in wrong:
            name, last_minute, in_all = row
            rank = _Rank.TROUBLE if row is most else _Rank.WRONG
            add(rank, f"  {name}", last_minute, in_all)
        if numbers.warnings or numbers.errors:
            log = f"  {self._logs} --level warning"
            blocks += [_Block(_Rank.HINT, "This shows the warnings and errors:", log)]
        return blocks

    @property
    def _logs(self) -> str:
        """Names the run, as `logs` shows the newest one otherwise."""
        return own_command(f"logs{self.options} --run {self.run}")

    @property
    def _the(self) -> str:
        return "the" if self.is_running else "its"


def look(
    runs: Path,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    *,
    settings: Path | None = None,
    wait: Callable[[float], None] = time.sleep,
) -> Found:
    """The numbers of the newest run in `runs` that still writes them, or else of the newest that
    has any. The commands in the text have `settings`, if it is given. Raises `NoNumbers`.

    Only after the clock was set back it takes some seconds: whether the server runs is then seen
    from whether new numbers come.
    """
    options = _options(settings)
    found = _newest(runs, clock(), options)
    for _ in range(_LOOKS_AHEAD):
        if not found.is_ahead:
            break
        wait(_BETWEEN_LOOKS)
        found = _newest(runs, clock(), options)
    return found


def running(runs: Path) -> str:
    """The run whose server runs now, or "" if none does as far as its live numbers tell."""
    try:
        found = _newest(runs, datetime.now(UTC), "")
    except NoNumbers:
        return ""
    return found.run if found.is_running else ""


def _newest(runs: Path, now: datetime, options: str) -> Found:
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
            if found.is_running:
                return replace(found, options=options)
            newest = newest or found
    if isinstance(newest, Found):
        return replace(newest, newer=without, options=options)
    if newest:
        raise newest
    text = f"there is no run with live numbers in {runs}. "
    if without:
        text += (
            f"What the newest one, {without}, did is shown by: {own_command(f'logs{options}')}. "
        )
    raise NoNumbers(f"{text}This starts the server: {own_command(f'serve{options}')}")


def _options(settings: Path | None) -> str:
    """What a command needs to take the same settings."""
    if settings is None:
        return ""
    text = str(settings)
    if sys.platform != "win32":
        return f" --config {shlex.quote(text)}"
    return f' --config "{text}"' if re.search(r"[^\w.:\\/-]", text) else f" --config {text}"


def follow(
    runs: Path,
    out: TextIO,
    *,
    settings: Path | None = None,
    wait: Callable[[], None] = lambda: time.sleep(_ROUND),
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> bool:
    """Shows the numbers again and again until Ctrl-C. A window has them always in the same place,
    and as much of them as fits. Goes on without any, as a server may start. Returns whether one
    ran at the end. Raises `OutputClosed`."""
    running = begun = False
    end = [_Block(_Rank.SPACE, ""), _Block(_Rank.MORE, _ANEW)]
    try:
        with _cleared(out) as in_place:
            try:
                while True:
                    size = _size(out) if in_place else None
                    try:
                        found = look(runs, clock, settings=settings)
                    except NoNumbers as problem:
                        running, blocks = False, [_Block(_Rank.STATE, str(problem))]
                    else:
                        running = found.is_running
                        blocks = found.blocks(size.columns) if size else found.blocks()
                    if size:
                        text = _fitted([*blocks, *end], size)
                        text = (_WINDOW_AGAIN if begun else _NEW_WINDOW) + text
                    else:
                        lines = [line for block in (*blocks, *end) for line in block.lines]
                        text = ("\n" if begun else "") + "".join(f"{line}\n" for line in lines)
                    put(out, text)
                    begun = True
                    wait()
            finally:
                if in_place and begun:
                    put(out, "\n")  # for the prompt, as the last line has no end
    except KeyboardInterrupt:
        return running


def _fitted(blocks: list[_Block], size: os.terminal_size) -> str:
    """What fits in a window of this size, without an end of the last line, which would move all
    up. The highest rank goes first, and of one rank the last."""

    def rows(block: _Block) -> int:
        # A line that just fills a row can take the next one too.
        return sum(len(line) // columns + 1 for line in block.lines)

    columns, height = max(size.columns, 1), max(size.lines, 1)
    left = list(blocks)
    while len(left) > 1 and sum(map(rows, left)) > height:
        del left[max(range(len(left)), key=lambda place: (left[place].rank, place))]
    text = "\n".join(line for block in left for line in block.lines)
    return text if sum(map(rows, left)) <= height else text[: columns * height - 1]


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
        if isinstance(value, int | float) and not 0 <= value <= _MOST:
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


def _size(out: TextIO) -> os.terminal_size:
    try:
        return os.get_terminal_size(out.fileno())
    except OSError:  # the window is gone, or does not tell
        return os.terminal_size((80, 24))


@contextmanager
def _cleared(out: TextIO) -> Iterator[bool]:
    """Tells whether `out` is a window that can be cleared. An older one of Windows has to be
    asked for that first, and may not know how. Its mode is put back at the end."""
    if not out.isatty():
        yield False
        return
    if sys.platform != "win32":
        yield True
        return
    kernel = ctypes.WinDLL("kernel32")
    handle = ctypes.c_void_p(msvcrt.get_osfhandle(out.fileno()))
    mode = ctypes.c_uint32()
    if not kernel.GetConsoleMode(handle, ctypes.byref(mode)):
        yield False
        return
    try:
        # ENABLE_PROCESSED_OUTPUT and ENABLE_VIRTUAL_TERMINAL_PROCESSING
        yield bool(kernel.SetConsoleMode(handle, mode.value | 0x1 | 0x4))
    finally:
        kernel.SetConsoleMode(handle, mode)
