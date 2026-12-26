"""The files that the Uplay overlay downloads: its package, its texts and its pictures.

They all lie in one folder, which `python -m acb overlay build` makes. A path comes from the client
and is refused unless it is a plain name of something in there, by the rules of Windows on every
system.
"""

import os
import re
import stat
import threading
from collections.abc import Iterable
from pathlib import Path
from typing import NamedTuple
from weakref import WeakValueDictionary

from acb.formats.plain_name import is_plain_name
from acb.web.listener import Response, WebRequest
from acb.web.overlay_events import log_missing_file, log_unknown_call

_PREFIX = "/u/Uplay/"
# What the overlay puts after the address of its services. Without an address it asks here.
_SERVICE_CALL = "/xml/"

_ENGLISH = "UPlay10/Localized/en-us.xml"
_TEXTS = re.compile(r"UPlay10/Localized/[^/]+\.xml")
_NEEDED = (
    "Packages/1.0.1/Main.pkg",
    "Packages/1.0.1/Main.pkz.cpf",
    _ENGLISH,
    "Games/Common/iconList.xml",
)
# The overlay asks for a film beside each picture, and does without. These two pictures of players
# are in its list, but no copy of them is known.
_FILM = ".bik"
_LOST = ("Games/SC5/profile/SamFisher_s.png", "Games/SKT/profile/Shaun_s.png")

_TYPES = {
    ".xml": "text/xml",
    ".pkg": "text/xml",
    ".jpg": "image/jpeg",
    ".png": "image/png",
}
_OTHER_TYPE = "application/octet-stream"
_SIZE_LIMIT = 64 * 1024 * 1024
# The copies that stay after they were sent, all together.
_KEPT_LIMIT = 8 * 1024 * 1024


class _File(NamedTuple):
    """A file as it was found. One that the owner replaces is another."""

    path: Path
    size: int
    mtime_ns: int


class _Copy:
    """The bytes of a file, or `None` until they are read."""

    def __init__(self) -> None:
        self.reading = threading.Lock()
        self.data: bytes | None = None


class _Copies:
    """One copy of each file for all who are sent it, and for a while after."""

    def __init__(self) -> None:
        self._lock = threading.Lock()  # not held while a file is read
        # A copy is in here for as long as somebody has it, however large it is.
        self._in_use: WeakValueDictionary[_File, _Copy] = WeakValueDictionary()
        self._kept: dict[_File, _Copy] = {}  # the last that was asked for is the last

    def get(self, file: _File) -> _Copy:
        """Without `data` if the file cannot be read. Who comes while another reads it waits."""
        with self._lock:
            copy = self._in_use.get(file)
            if copy is None:
                copy = self._in_use[file] = _Copy()
        with copy.reading:
            if copy.data is None:
                copy.data, unchanged = _load(file)
                if not unchanged:
                    self._forget(file, copy)
        self._keep(file, copy)
        return copy

    def _forget(self, file: _File, copy: _Copy) -> None:
        with self._lock:
            if self._in_use.get(file) is copy:
                del self._in_use[file]

    def _keep(self, file: _File, copy: _Copy) -> None:
        with self._lock:
            if file.size > _KEPT_LIMIT or self._in_use.get(file) is not copy:
                return
            self._kept.pop(file, None)
            self._kept[file] = copy
            while sum(each.size for each in self._kept) > _KEPT_LIMIT:
                del self._kept[next(iter(self._kept))]


def _load(file: _File) -> tuple[bytes | None, bool]:
    """What is in the file, and whether it is still the one that was found."""
    try:
        with file.path.open("rb") as opened:
            data = opened.read(file.size + 1)  # room for the whole limit would take 64 MB
            if len(data) > file.size:  # it has grown
                data += opened.read(_SIZE_LIMIT + 1 - len(data))
            status = os.fstat(opened.fileno())
    except OSError:
        return None, False
    if len(data) > _SIZE_LIMIT:
        return None, False
    found = _File(file.path, status.st_size, status.st_mtime_ns)
    return data, found == file and len(data) == file.size


class ContentFolder:
    """Answers what is below `/u/Uplay/`. The folder may be made or filled later."""

    def __init__(self, folder: Path) -> None:
        self._folder = folder
        self._copies = _Copies()

    def answer(self, request: WebRequest) -> Response:
        # First, so that a purchase, which is a POST, is told as well.
        if _SERVICE_CALL in request.path.lower():
            log_unknown_call(request)
            return Response(404)
        if request.method != "GET":
            return Response(405, headers={"Allow": "GET"})
        name = request.path.removeprefix(_PREFIX)
        try:
            copy = self._read(name)
            if copy is None and _TEXTS.fullmatch(name):
                name = _ENGLISH
                copy = self._read(name)
        except ValueError:
            return Response(400)
        if copy is None or copy.data is None:
            log_missing_file(name, expected=name.endswith(_FILM) or name in _LOST)
            return Response(404)
        content_type = _TYPES.get(os.path.splitext(name)[1].lower(), _OTHER_TYPE)
        return Response(200, copy.data, {"Content-Type": content_type}, held=copy)

    def missing(self, images: Iterable[str] = ()) -> list[str]:
        """What the overlay cannot do without and would not get, with `images` among it."""
        return [name for name in dict.fromkeys((*_NEEDED, *images)) if not self._has(name)]

    def _has(self, name: str) -> bool:
        try:
            return self._find(name) is not None
        except ValueError:
            return False

    def _read(self, name: str) -> _Copy | None:
        """`None` for a file that is not there or cannot be used. Raises like `_find`."""
        file = self._find(name)
        if file is None:
            return None
        copy = self._copies.get(file)
        return None if copy.data is None else copy

    def _find(self, name: str) -> _File | None:
        """The file, or `None` without one of a size that can be served.

        Raises `ValueError` for a name that is refused.
        """
        if not is_plain_name(name):
            raise ValueError("not a plain name")
        try:
            folder = os.path.realpath(self._folder, strict=True)
            path = Path(os.path.realpath(os.path.join(folder, name), strict=True))
            status = path.stat()
        except OSError:
            return None
        if not path.is_relative_to(folder):
            raise ValueError("a link out of the folder")
        if not stat.S_ISREG(status.st_mode) or status.st_size > _SIZE_LIMIT:
            return None
        return _File(path, status.st_size, status.st_mtime_ns)
