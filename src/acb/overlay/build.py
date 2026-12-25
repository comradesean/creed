"""The build of the folder that the Uplay overlay downloads from: the command `overlay build`.

It takes Ubisoft's original files, as docs/uplay-package.md lists them, and never changes them.
"""

import os
import re
import struct
from collections.abc import Callable
from contextlib import suppress
from hashlib import sha1
from pathlib import Path

from acb.formats.big_file import BadBigFile, BigFile, update_manifest
from acb.overlay.page_edits import PageError, edit_page

_ARCHIVE = "package-original/Main.pkz.cpf"
_MANIFEST = "package-original/Main.pkg"
_SPLASH = "splash/uplay-splash.png"
_LOGO = "logo/uplay_logo.png"
_BUTTONS = ("X.png", "circle.png", "triangle.png")

#: What the package is made of, with the SHA-1 of each. Another file would give another package.
KNOWN_INPUTS = {
    _ARCHIVE: "8414b692172d214638f382cae2429a60e60eef51",
    _MANIFEST: "067b0a3098706a266f78c054b379c9368b24c2bf",
    _SPLASH: "3833d9559cc6f51a9328985f2cfb0399d5a999f5",
    _LOGO: "c092e8665582d2aa41023370db67878ed62a67d9",
    "ps3buttons/X.png": "b2b792fe8c84e5c11fddc3828c1e1f2c10a6376d",
    "ps3buttons/circle.png": "c2d81e0871ad220f4a4c2144eff1f37090ce12c9",
    "ps3buttons/triangle.png": "9bdd8380f1879298357ea7d795496bf03f4648ff",
}

# What is copied as it is comes from here. The package that the Go server had lies there too.
_CONTENT = "content"
_PACKAGE = "Packages/1.0.1/Main.pkz.cpf"
_PACKAGE_MANIFEST = "Packages/1.0.1/Main.pkg"
# Without these the overlay does not get past its start.
_NEEDED = ("UPlay10/Localized/en-us.xml", "Games/Common/iconList.xml")

# The caption of the panels Shop and Share, which never opened: "Visit us at Uplay.com", which is
# gone. `Carousel_comingsoon2` beside it has the better text, and nothing in the page asks for it.
_TEXTS = re.compile(r"UPlay10/Localized/[^/]+\.xml")
_CAPTION = re.compile(rb'(?P<before>name="Carousel_comingsoon"[^>]*\stext=")[^"]*(?=")')
_NEW_CAPTION = rb"\g<before>Coming Soon"

# "Change icon" in the menu of the profile. It goes with the player's picture in the page.
_PLATFORMS = b'platforms="pc,xbox360"'
_WITH_PS3 = b'platforms="pc,xbox360,ps3"'


class BuildError(Exception):
    """The message says what is wrong with which file, in one line."""


def build(source: Path, target: Path, *, replace: bool, tell: Callable[[str], None]) -> None:
    """Makes `target` from the files in `source`, or brings it up to date.

    Everything is read and made before the first file is written. A file in `target` that differs
    is kept unless `replace` is given, and one that has no counterpart is left alone.
    """
    if target.resolve().is_relative_to(source.resolve()):
        raise BuildError(f"{target} lies in {source}, whose files must stay as they are")
    inputs = _known_inputs(source)
    files = _copied(source / _CONTENT, tell)
    tell("making the package, which takes some seconds")
    files |= _package(inputs)
    _write(files, target, replace=replace, tell=tell)


def _known_inputs(source: Path) -> dict[str, bytes]:
    inputs = {name: _read(source / name) for name in KNOWN_INPUTS}
    for name, content in inputs.items():
        if sha1(content).hexdigest() != KNOWN_INPUTS[name]:
            raise BuildError(
                f"{source / name} is not the original file: its SHA-1 is not {KNOWN_INPUTS[name]}"
            )
    return inputs


def _copied(folder: Path, tell: Callable[[str], None]) -> dict[str, bytes]:
    """The files beside the package by name, with the new caption in the texts."""
    files = {name: _read(folder / name) for name in _NEEDED}
    for path in sorted(folder.rglob("*")):
        name = path.relative_to(folder).as_posix()
        if name in (_PACKAGE, _PACKAGE_MANIFEST) or not path.is_file():
            continue
        content = _read(path)
        if _TEXTS.fullmatch(name):
            content, found = _CAPTION.subn(_NEW_CAPTION, content)
            if not found:
                tell(f"{path} has no text Carousel_comingsoon, and is copied as it is")
        files[name] = content
    return files


def _package(inputs: dict[str, bytes]) -> dict[str, bytes]:
    try:
        archive = BigFile.read(inputs[_ARCHIVE])
        # The width and height in the header of the PNG.
        width, height = struct.unpack_from(">II", inputs[_LOGO], 16)
        archive.put("Main/Main.feu", edit_page(archive.get("Main/Main.feu"), (width, height)))
        # The page asks for the splash picture by the name of the one that Ubisoft put there last.
        archive.put("Main/Bitmaps/old_gen_redirect.png", inputs[_SPLASH])
        settings = archive.get("Main/config.xml")
        if settings.count(_PLATFORMS) != 1:
            raise BuildError(f"{_ARCHIVE}: Main/config.xml is not the original")
        archive.put("Main/config.xml", settings.replace(_PLATFORMS, _WITH_PS3))
        # New files go to the end, in this order.
        archive.put("Main/Bitmaps/uplay_logo.png", inputs[_LOGO])
        for name in _BUTTONS:
            archive.put(f"PS3/{name}", inputs[f"ps3buttons/{name}"])
        packed = archive.write()
        manifest = update_manifest(inputs[_MANIFEST], archive, len(packed))
    except (PageError, BadBigFile) as error:
        raise BuildError(f"{_ARCHIVE} or {_MANIFEST}: {error}") from None
    return {_PACKAGE: packed, _PACKAGE_MANIFEST: manifest}


def _read(path: Path) -> bytes:
    try:
        return path.read_bytes()
    except FileNotFoundError:
        raise BuildError(
            f"there is no {path}. docs/uplay-package.md tells where it is from"
        ) from None
    except OSError as error:
        raise BuildError(f"{path} cannot be read: {error.strerror}") from None


def _write(
    files: dict[str, bytes], target: Path, *, replace: bool, tell: Callable[[str], None]
) -> None:
    to_write = []
    kept = 0
    for name, content in files.items():
        path = target / name
        present = _read(path) if path.exists() else None
        if present is None or (replace and present != content):
            to_write.append(name)
        elif present != content:
            kept += 1
            tell(f"kept {path}, which differs. With --replace it is written anew")
    for name in to_write:
        path = target / name
        try:
            _put(path, files[name])
        except OSError as error:
            raise BuildError(
                f"{target} is incomplete, as {path} cannot be written: {error.strerror}"
            ) from None
    equal = len(files) - len(to_write) - kept
    tell(f"{target}: {len(to_write)} files written, {equal} were there already, {kept} kept")


def _put(path: Path, content: bytes) -> None:
    """Completely or not at all, as the server may be reading there."""
    path.parent.mkdir(parents=True, exist_ok=True)
    unfinished = path.with_name(path.name + ".part")
    try:
        unfinished.write_bytes(content)
        os.replace(unfinished, path)
    except OSError:
        with suppress(OSError):
            unfinished.unlink()
        raise
