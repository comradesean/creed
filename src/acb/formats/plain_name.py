"""Names of files that come from outside, by the rules of Windows on every system."""

import re

# A backslash parts folders on Windows, and a colon follows a drive or parts a file from a stream.
_FORBIDDEN = re.compile(r"[\\:\x00-\x1f\x7f]")
# Windows takes these for a device in any folder and with any extension.
_DEVICE = re.compile(
    r"(CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(COM|LPT)[0-9¹²³]) *(\..*)?", re.IGNORECASE
)


def is_plain_name(name: str) -> bool:
    """Whether `name`, with `/` between its folders, can only mean something inside the folder
    that it is looked up in. A link in there may still lead out."""
    return not _FORBIDDEN.search(name) and all(map(_is_plain_part, name.split("/")))


def _is_plain_part(part: str) -> bool:
    # Windows drops dots and spaces at the end. This refuses "." and ".." too.
    return bool(part) and part[-1] not in ". " and not _DEVICE.fullmatch(part)
