"""Shows the log of a run as the console does.

It only reads, and is never in the way of a server that writes, moves on or cleans up.
"""

import errno
import json
import os
import sys
import time
from collections import deque
from collections.abc import Callable, Iterator, Mapping
from contextlib import closing, suppress
from dataclasses import dataclass, field
from datetime import datetime
from io import BufferedReader
from pathlib import Path
from typing import TextIO

from acb.log.format import as_line
from acb.log.runs import is_folder, parts_in, runs_in, start_of
from acb.log.setup import LEVELS, OFF

if sys.platform == "win32":
    import _winapi
    import msvcrt

#: How many seconds pass between two looks for what is new.
_LOOK = 0.25

#: What `as_line` needs. In every entry these are texts.
_NEEDED = ("time", "level", "area", "event", "text")

#: How often a part or a folder that is refused is tried, and the seconds between two tries.
_TRIES = 5
_TRY_AGAIN = 0.05

#: The fields that hold a principal, and those that can hold a list of them. A test compares them
#: with the guide.
PRINCIPAL_FIELDS = (
    *("principal", "previous", "source", "signed_in_as"),
    *("claimed", "ticket_for", "taken_for"),
)
PRINCIPAL_LISTS = ("principals", "introduced", "unreachable", "offline")  # the last can be a count

#: As versions before `events.jsonl` wrote it.
_PLAIN_TEXT = "events.log"


class NothingToShow(Exception):
    """There is no run or no event; the message says so."""


class OutputClosed(Exception):
    """Nobody reads the output any more."""


@dataclass
class Filter:
    """Which entries are shown: those that fit everything that is given."""

    player: str = ""  # a name in any case, or a principal
    connection: int | None = None
    session: int | None = None
    areas: tuple[str, ...] = ()
    events: tuple[str, ...] = ()  # "session" is every "session.*"
    level: int = 0
    #: The principals that the player was seen with in this run.
    _principals: set[int] = field(default_factory=set, init=False)

    def start_run(self) -> None:
        """To be called before each run, as each gives out its principals anew."""
        self._principals.clear()

    def wants(self, entry: Mapping[str, object]) -> bool:
        # First, as it learns also from what the others leave out.
        if self.player and not self._is_player(entry):
            return False
        if self.connection is not None and not _is(entry.get("connection"), self.connection):
            return False
        if self.session is not None and not _of_session(entry, self.session):
            return False
        if self.areas and entry["area"] not in self.areas:
            return False
        name = str(entry["event"])
        if self.events and not any(name == e or name.startswith(f"{e}.") for e in self.events):
            return False
        # A level that we do not know is not hidden.
        return LEVELS.get(str(entry["level"]), OFF) >= self.level

    def _is_player(self, entry: Mapping[str, object]) -> bool:
        """Whether an event is about the player, or names their principal anywhere.

        A principal can have two names: unless tickets are enforced, a game can use that of
        another player, see `connection.ticket_of_another`. Then the events of both are shown
        for either name, as many have only the principal.
        """
        if str(entry.get("player") or "").casefold() == self.player.casefold():
            principal = entry.get("principal")
            if type(principal) is int:
                self._principals.add(principal)
            return True
        return any(one in self._principals or str(one) == self.player for one in _named(entry))


def _named(entry: Mapping[str, object]) -> Iterator[int]:
    """The principals that an event names."""
    values = [entry.get(name) for name in PRINCIPAL_FIELDS]
    for name in PRINCIPAL_LISTS:
        found = entry.get(name)
        if isinstance(found, list):
            values += found
    return (value for value in values if type(value) is int)


def _is(value: object, number: int) -> bool:
    """Not only `==`: to Python, `true` is also 1."""
    return type(value) is int and value == number


def _of_session(entry: Mapping[str, object], number: int) -> bool:
    if _is(entry.get("session"), number):
        return True
    # As `player.offline` has them.
    lists = (entry.get(name) for name in ("ended", "left"))
    return any(_is(one, number) for found in lists if isinstance(found, list) for one in found)


def show(
    runs: Path,
    run: str,
    wanted: Filter,
    out: TextIO,
    tell: Callable[[str], None],
    *,
    follow: bool = False,
    wait: Callable[[], None] = lambda: time.sleep(_LOOK),
) -> None:
    """Writes the wanted events of a run to `out`: of the one named `run`, or of the newest.

    `follow` goes on until Ctrl-C, and to each newer run unless `run` names one. `tell` gets what
    else there is to say. Raises `NothingToShow`, `OutputClosed`, or `OSError` if something
    cannot be read or written.
    """
    viewer = _Viewer(wanted, out, tell, follow, wait)
    try:
        folder: Path | None = _chosen(runs, run)
        while folder:
            folder = viewer.show_run(folder, None if run else runs)
    except KeyboardInterrupt:
        pass
    except NothingToShow:
        viewer.finish()
        raise
    viewer.finish()


def _chosen(runs: Path, run: str) -> Path:
    try:
        # Only what is listed there. So a path, or a name such as "..", is no run.
        if run and run in os.listdir(runs) and is_folder(runs / run):
            return runs / run
        found = [] if run else runs_in(runs)
    except (FileNotFoundError, NotADirectoryError):
        found = []
    if run:
        raise NothingToShow(f"there is no run named {run} in {runs}")
    if not found:
        raise NothingToShow(f"there is no run in {runs}")
    return found[-1]


class _Viewer:
    def __init__(
        self,
        wanted: Filter,
        out: TextIO,
        tell: Callable[[str], None],
        follow: bool,
        wait: Callable[[], None],
    ) -> None:
        self._wanted = wanted
        self._out = out
        self._tell_now = tell
        self._follow = follow
        self._wait = wait
        self._damaged = 0
        # Whether the next run is one that was reached by following.
        self._reached = False

    def show_run(self, folder: Path, runs: Path | None) -> Path | None:
        """Shows one run. Returns the next one to follow, which can only be in `runs`."""
        self._wanted.start_run()
        events = 0
        reached, self._reached = self._reached, True
        told_empty = False
        with closing(_Parts(folder, self._tell, from_start=reached)) as parts:
            while True:
                # Before the last look at this one, as a server writes no more once the next runs.
                newer = _next(runs, folder) if self._follow and runs else None
                over = newer is not None or not self._follow
                for line in parts.lines(to_the_end=over):
                    events += self._show(line)
                if not parts.found and (folder / _PLAIN_TEXT).is_file():
                    raise NothingToShow(
                        f"the log of the run {folder.name} is plain text: {folder / _PLAIN_TEXT}"
                    )
                if over:
                    break
                if not events and not told_empty:
                    self._tell(f"the run {folder.name} has no events yet")
                    told_empty = True
                self._flush()
                self._wait()
        if newer:
            self._tell(f"a newer run has started: {newer.name}")
        elif not events:
            raise NothingToShow(f"the run {folder.name} has no events")
        return newer

    def finish(self) -> None:
        self._flush()
        if self._damaged:
            lines = (
                "1 damaged line was"
                if self._damaged == 1
                else f"{self._damaged} damaged lines were"
            )
            self._tell(f"{lines} skipped")

    def _show(self, line: bytes) -> bool:
        """Shows a line of the file if it is wanted. Returns whether it is an event."""
        try:
            entry = _entry(line)
            shown = as_line(entry) if self._wanted.wants(entry) else None
        # `OSError` and `OverflowError` are for times that this system cannot convert.
        except (ValueError, RecursionError, OverflowError, OSError):
            self._damaged += 1
            return False
        if shown is not None:
            self._output(lambda: self._out.write(f"{shown}\n"))
        return True

    def _tell(self, text: str) -> None:
        self._flush()  # so that it comes after the events before it
        self._tell_now(text)

    def _flush(self) -> None:
        self._output(self._out.flush)

    def _output(self, action: Callable[[], object]) -> None:
        try:
            action()
        except OSError as error:
            # Windows has the second for a pipe that nobody reads.
            if error.errno in (errno.EPIPE, errno.EINVAL):
                raise OutputClosed from None
            raise


def _entry(line: bytes) -> dict[str, object]:
    """Raises `ValueError` if the line is no entry, or what a time raises that is none here."""
    # Not left to `json`, which would also take other encodings.
    entry = json.loads(line.decode("utf-8"))
    if not isinstance(entry, dict) or not all(isinstance(entry.get(n), str) for n in _NEEDED):
        raise ValueError("no entry")
    # Fails for a time that `as_line` cannot show, also if the entry is not wanted.
    datetime.fromisoformat(entry["time"]).astimezone()
    return entry


def _next(runs: Path, folder: Path) -> Path | None:
    """The run that started next after the one in `folder`."""
    this = start_of(folder.name)
    if this is None:
        return None
    try:
        newer = runs_in(runs, lambda start: start > this)
    except FileNotFoundError:
        return None
    return newer[0] if newer else None


class _Parts:
    """Reads the parts of a run's log in order, while the server may write and delete them.

    Each part is opened as soon as it is seen. One that is deleted later can still be read.
    """

    def __init__(self, folder: Path, tell: Callable[[str], None], *, from_start: bool) -> None:
        self._folder = folder
        self._tell = tell
        self._open: deque[tuple[int, BufferedReader]] = deque()
        #: The number of the newest part that was opened, or 0.
        self.found = 0
        # The number of the part that is read, or 0 before the first. None if the log may have
        # lost its first parts long ago, which is not worth telling.
        self._reading = 0 if from_start else None
        self._looked = 0.0
        # The start of a line whose end is not written yet.
        self._begun = b""

    def close(self) -> None:
        while self._open:
            self._open.popleft()[1].close()

    def lines(self, *, to_the_end: bool) -> Iterator[bytes]:
        """The lines that were not read yet. The last may have no end, which only
        `to_the_end` gives: then nothing more is expected."""
        self._look()
        while self._open:
            if time.monotonic() - self._looked >= _LOOK:
                self._look()
            number, file = self._open[0]
            if number != self._reading:
                self._begin(number)
            # Known before the read: once there is a next part, this one does not grow.
            complete = len(self._open) > 1
            self._begun += file.readline()
            ended = self._begun.endswith(b"\n")
            if not ended and not complete and not to_the_end:
                return
            if self._begun:
                line, self._begun = self._begun, b""
                yield line
            if ended:
                continue
            if not complete:
                return
            self._open.popleft()
            file.close()

    def _begin(self, number: int) -> None:
        """Tells what is missing before this part."""
        missing = 0 if self._reading is None else number - self._reading - 1
        self._reading = number
        if missing:
            parts = "a part" if missing == 1 else f"{missing} parts"
            self._tell(f"events are missing here: {parts} of the log had been deleted")

    def _look(self) -> None:
        """Opens the parts that are new."""
        self._looked = time.monotonic()
        parts = self._new_parts()
        if parts:
            # A list made while files appear can have a file and not the one made before it.
            parts = self._new_parts()
        elif not self.found:
            self._reading = 0  # it is empty, so all its parts are still to come
        for number, path in parts:
            if file := self._try_to_open(path):
                self._open.append((number, file))
                self.found = number

    def _try_to_open(self, path: Path) -> BufferedReader | None:
        """Opens a part, or returns None if it is gone."""

        def once() -> BufferedReader | None:
            try:
                return _opened(path)
            except FileNotFoundError:
                return None
            except PermissionError:
                if self._is_listed(path.name):
                    raise
                return None

        return _patiently(once)

    def _is_listed(self, name: str) -> bool:
        try:
            return name in os.listdir(self._folder)
        except FileNotFoundError:
            return False

    def _new_parts(self) -> list[tuple[int, Path]]:
        try:
            parts = _patiently(lambda: parts_in(self._folder))
        except FileNotFoundError:
            return []
        return [part for part in parts if part[0] > self.found]


def _patiently[T](action: Callable[[], T]) -> T:
    """Tries again for a moment while it is refused.

    Windows answers so while a file or a folder is being deleted.
    """
    for _ in range(_TRIES - 1):
        with suppress(PermissionError):
            return action()
        time.sleep(_TRY_AGAIN)
    return action()


def _opened(path: Path) -> BufferedReader:
    """Opens a file to read it, so that others can write and delete it meanwhile."""
    return open(path, "rb", opener=_shared)


if sys.platform == "win32":

    def _shared(path: str, flags: int) -> int:
        # `os.open` would refuse everybody else to delete it.
        share = 0x1 | 0x2 | 0x4  # to read, write and delete
        handle = _winapi.CreateFile(
            path, _winapi.GENERIC_READ, share, _winapi.NULL, _winapi.OPEN_EXISTING, 0, _winapi.NULL
        )
        return msvcrt.open_osfhandle(handle, flags)

else:
    _shared = os.open
