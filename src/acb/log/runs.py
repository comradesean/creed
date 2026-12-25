"""Deletes the event logs of older runs, and nothing else. When in doubt, it keeps."""

import os
import re
import stat
import sys
from collections.abc import Callable
from contextlib import suppress
from datetime import datetime
from pathlib import Path

from acb.log.event import EventLog

if sys.platform != "win32":
    import fcntl

# The numbers count from 2: the first has none.
_NUMBER = r"([2-9]|[1-9][0-9]+)"
#: As `RunFolder` names a run and `FileSink` a part.
_RUN = re.compile(rf"([0-9]{{4}}(?:-[0-9]{{2}}){{5}})(?:-{_NUMBER})?")
_PART = re.compile(rf"events(?:\.{_NUMBER})?\.jsonl")
_RECORDING = ".acbcap"

_events = EventLog("server")


def clean_up(runs: Path, keep: int, current: Path) -> int:
    """Keeps the event logs of the newest `keep` runs, of which `current` is one.

    Only runs that started before `current` lose theirs. One with a traffic recording is left
    whole. Returns how many runs lost their events. A failure is logged and not raised.
    """
    if keep < 1:
        raise ValueError(f"cannot keep {keep} runs")
    cleaned = 0
    failures = []
    try:
        older = _older(runs, current)
    except OSError as error:
        kind = type(error).__name__
        _events.warning(
            "server.runs_not_listed", "older runs could not be listed: {kind}", kind=kind
        )
        return 0
    for folder in older[keep - 1 :]:
        try:
            cleaned += _delete_events(folder)
        except OSError as error:
            failures.append(type(error).__name__)
    if cleaned:
        _events.info(
            "server.runs_cleaned",
            "the event logs of {count} older runs were deleted",
            count=cleaned,
        )
    if failures:
        _events.warning(
            "server.runs_not_cleaned",
            "the event logs of {count} older runs could not be deleted, or not all: {kind}",
            count=len(failures),
            kind=failures[0],
        )
    return cleaned


def _older(runs: Path, current: Path) -> list[Path]:
    """The runs before `current`, the newest first."""
    now = _start(current.name)
    if now is None:
        return []
    found = []
    for name in os.listdir(runs):
        start = _start(name)
        if start and start < now and _is_plain(runs / name, stat.S_ISDIR):
            found.append((start, runs / name))
    return [path for _, path in sorted(found, reverse=True)]


def _start(name: str) -> tuple[datetime, int] | None:
    """When the run of this name started, and its number within that second."""
    match = _RUN.fullmatch(name)
    if match is None:
        return None
    try:
        return datetime.strptime(match[1], "%Y-%m-%d-%H-%M-%S"), int(match[2] or 1)
    except ValueError:  # such as a month 13
        return None


def _delete_events(folder: Path) -> bool:
    """Deletes the parts in `folder`, and `folder` if that was all. Returns whether it had any."""
    names = os.listdir(folder)
    if any(_RECORDING in name.lower() for name in names):
        return False
    parts = []
    for name in names:
        match = _PART.fullmatch(name)
        if match and _is_plain(folder / name, stat.S_ISREG):
            parts.append((int(match[1] or 1), folder / name))
    # A server that still runs has only its newest part open. As that comes first and cannot
    # be deleted, the others stay too.
    for _, path in sorted(parts, reverse=True):
        _refuse_if_written(path)
        path.unlink()
    if parts:
        with suppress(OSError):  # it is not empty
            folder.rmdir()
    return bool(parts)


def _is_plain(path: Path, is_kind: Callable[[int], bool]) -> bool:
    """Whether it is of this kind itself, and no link or junction to one."""
    try:
        status = os.lstat(path)
    except OSError:
        return False
    # Windows marks everything that stands for something elsewhere with this bit.
    link = getattr(status, "st_reparse_tag", 0) & 0x2000_0000
    return is_kind(status.st_mode) and not link


def _refuse_if_written(path: Path) -> None:
    """Raises `OSError` if a `FileSink` has the file open. On Windows deleting it does that."""
    if sys.platform != "win32":
        with open(path, "rb") as file:
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
