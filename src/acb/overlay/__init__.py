"""The package that the Uplay overlay downloads: the owner's commands `overlay`."""

import re
from collections.abc import Callable, Sequence
from pathlib import Path

from acb.formats.big_file import SIZE_LIMIT, BadBigFile, BigFile
from acb.formats.plain_name import is_plain_name

Say = Callable[[str], None]

# They lead nowhere, but Windows would refuse such a file after others are written.
_NOT_ON_WINDOWS = re.compile(r'[<>"|?*]')


class PackageError(Exception):
    """The message says what is wrong with which file, in one line."""


def list_package(file: Path, say: Say) -> None:
    """Each entry, in the order of the data."""
    archive = _parse(file, _read(file))
    say(f"{'SIZE':>10}  NAME")
    for name in archive.names:
        say(f"{len(archive.get(name)):>10}  {name}")


def extract_package(file: Path, folder: Path, say: Say) -> None:
    """Writes each entry as a file in `folder`, which is new or empty.

    Nothing is written unless every name is good.
    """
    archive = _parse(file, _read(file))
    if problem := _problem_with(archive.names):
        raise PackageError(f"{file}: {problem}. Nothing was written")
    if folder.exists() and any(folder.iterdir()):
        raise PackageError(f"{folder} is not empty. Nothing was written")
    try:
        for name in archive.names:
            path = folder / name
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as target:
                target.write(archive.get(name))
    except OSError as error:
        raise PackageError(f"{folder} is incomplete, as writing failed: {error}") from None
    say(f"{len(archive.names)} files are now in {folder}")


def verify_package(file: Path, say: Say) -> None:
    """Whether the archive is sound, and written again is the same file."""
    data = _read(file)
    archive = _parse(file, data)
    say(f"writing {file} again to compare; a large one takes minutes")
    if archive.write() != data:
        raise PackageError(f"{file}: it can be read, but writing it again gives other bytes")
    say(
        f"{file} is good: {len(archive.names)} entries, each with its name and hash, and writing "
        "it again gives the same bytes"
    )


def _read(file: Path) -> bytes:
    with file.open("rb") as source:
        return source.read(SIZE_LIMIT + 1)  # one more than `BigFile` takes


def _parse(file: Path, data: bytes) -> BigFile:
    try:
        return BigFile.read(data)
    except BadBigFile as error:
        raise PackageError(f"{file}: {error}") from None


def _problem_with(names: Sequence[str]) -> str:
    """Why files of these names cannot be written side by side, or nothing."""
    files: dict[str, str] = {}  # by the name in small letters, as Windows sees no difference
    for name in names:
        if not is_plain_name(name) or _NOT_ON_WINDOWS.search(name):
            return f"{name} is not a plain name of a file in the folder"
        if other := files.get(name.lower()):
            return f"{other} and {name} are the same file on Windows"
        files[name.lower()] = name
    # The folders are looked up and not kept: a name can have more than a hundred.
    for folder, name in files.items():
        while "/" in folder:
            folder = folder.rpartition("/")[0]
            if other := files.get(folder):
                return f"{other} is a file, but {name} needs a folder in its place"
    return ""
