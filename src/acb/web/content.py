"""The files that the Uplay overlay downloads: its package, its texts and its pictures.

They all lie in one folder, which `python -m acb overlay build` makes. A path comes from the client
and is refused unless it is a plain name of something in there, by the rules of Windows on every
system.
"""

import os
import re
import stat
from collections.abc import Iterable
from pathlib import Path

from acb.web.listener import Response, WebRequest
from acb.web.overlay_api import log_missing_file, log_unknown_call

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

# A backslash parts folders on Windows, and a colon follows a drive or parts a file from a stream.
_FORBIDDEN = re.compile(r"[\\:\x00-\x1f\x7f]")
# Windows takes these for a device in any folder and with any extension.
_DEVICE = re.compile(
    r"(CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(COM|LPT)[0-9¹²³]) *(\..*)?", re.IGNORECASE
)


class ContentFolder:
    """Answers what is below `/u/Uplay/`. The folder may be made or filled later."""

    def __init__(self, folder: Path) -> None:
        self._folder = folder

    def answer(self, request: WebRequest) -> Response:
        # First, so that a purchase, which is a POST, is told as well.
        if _SERVICE_CALL in request.path.lower():
            log_unknown_call(request)
            return Response(404)
        if request.method != "GET":
            return Response(405, headers={"Allow": "GET"})
        name = request.path.removeprefix(_PREFIX)
        try:
            data = self._read(name)
            if data is None and _TEXTS.fullmatch(name):
                name = _ENGLISH
                data = self._read(name)
        except ValueError:
            return Response(400)
        if data is None:
            log_missing_file(name, expected=name.endswith(_FILM) or name in _LOST)
            return Response(404)
        content_type = _TYPES.get(os.path.splitext(name)[1].lower(), _OTHER_TYPE)
        return Response(200, data, {"Content-Type": content_type})

    def missing(self, images: Iterable[str] = ()) -> list[str]:
        """What the overlay cannot do without and would not get, with `images` among it."""
        return [name for name in dict.fromkeys((*_NEEDED, *images)) if not self._has(name)]

    def _has(self, name: str) -> bool:
        try:
            return self._find(name) is not None
        except ValueError:
            return False

    def _read(self, name: str) -> bytes | None:
        """`None` for a file that is not there or cannot be used. Raises like `_find`."""
        path = self._find(name)
        if path is None:
            return None
        try:
            with path.open("rb") as file:
                data = file.read(_SIZE_LIMIT + 1)  # it may have grown
        except OSError:
            return None
        return data if len(data) <= _SIZE_LIMIT else None

    def _find(self, name: str) -> Path | None:
        """Where the file is, or `None` without one of a size that can be served.

        Raises `ValueError` for a name that is refused.
        """
        if not _is_plain(name):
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
        return path


def _is_plain(name: str) -> bool:
    return not _FORBIDDEN.search(name) and all(map(_is_plain_part, name.split("/")))


def _is_plain_part(part: str) -> bool:
    # Windows drops dots and spaces at the end. This refuses "." and ".." too.
    return bool(part) and part[-1] not in ". " and not _DEVICE.fullmatch(part)
