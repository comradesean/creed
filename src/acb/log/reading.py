"""Reads the files of a run beside the server that writes, replaces and deletes them."""

import errno
import os
import sys
import time
from collections.abc import Callable
from contextlib import suppress
from io import BufferedReader
from pathlib import Path
from typing import TextIO

if sys.platform == "win32":
    import _winapi
    import msvcrt

#: How often a file or a folder that is refused is tried, and the seconds between two tries.
_TRIES = 5
_TRY_AGAIN = 0.05


class OutputClosed(Exception):
    """Nobody reads the output any more."""


def to_reader(action: Callable[[], object]) -> None:
    """Runs what writes to an output. Raises `OutputClosed` if nobody reads that."""
    try:
        action()
    except OSError as error:
        # Windows has the second for a pipe that nobody reads.
        if error.errno in (errno.EPIPE, errno.EINVAL):
            raise OutputClosed from None
        raise


def put(out: TextIO, text: str) -> None:
    """Writes `text` so that it is seen at once. Raises like `to_reader`."""
    to_reader(lambda: out.write(text))
    to_reader(out.flush)


def patiently[T](action: Callable[[], T]) -> T:
    """Tries again for a moment while it is refused.

    Windows answers so while a file or a folder is being deleted or replaced.
    """
    for _ in range(_TRIES - 1):
        with suppress(PermissionError):
            return action()
        time.sleep(_TRY_AGAIN)
    return action()


def opened(path: Path) -> BufferedReader:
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
