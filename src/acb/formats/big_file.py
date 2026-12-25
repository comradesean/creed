"""The GEAR BigFile, the archive that the Uplay overlay's package is, and the package's manifest.

All numbers are little endian. docs/uplay.md tells how the layout was found.

    0x00  16 bytes        "[ GEAR BigFile ]"
    0x10  u32             version, 111 in every archive seen
    0x14  u32             0xAA080004
    0x18  u32             number of entries
    0x1C  u32             a number of the archive's own
    0x20  count * u64     where the data of each entry begins
          count * u32     its size
          count * u32     the CRC-32 of its name
          count * u8      0 in every archive seen
          the data, without gaps

The index is sorted by the CRC-32, because the overlay looks a name up by it. The data has another
order, and one entry, `FileList.txt`, lists the names in that order. The package is such an archive
in a zlib stream; the one on the disc is not packed.
"""

import re
import struct
import zlib
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import pairwise
from posixpath import normpath
from typing import Self
from xml.sax.saxutils import escape, unescape

from acb.formats import deflate

#: Most bytes of an archive that is read, packed and unpacked. The package has 3 million.
SIZE_LIMIT = 64 * 1024 * 1024

_TAG = b"[ GEAR BigFile ]"
_MAGIC = 0xAA080004
_HEADER = struct.Struct("<16s4I")
_INDEX_ROW = 8 + 4 + 4 + 1
_LIST = "FileList.txt"
_LINE_END = "\r\n"
# The archives seen have some 120 entries. The limits keep a made-up one from filling the memory.
_MOST_ENTRIES = 65_536
# No archive seen has other characters in a name, so how it would encode them is not known. A file's
# name has at most 255 on Windows.
_NAME = re.compile(r"[ -~]{1,255}")

_ZLIB = b"\x78"  # how a zlib stream with the usual window begins
_LEVEL = 6  # the one that gives the original package

_PACKED_SIZE = re.compile(rb'(?<=<BigFile Size=")\d+(?=">)')
_FILES = re.compile(rb"(?<=<FileList>).*(?=</FileList>)", re.DOTALL)
_FILE = re.compile(r'<File Size="\d+">([^<]+)</File>')


class BadBigFile(ValueError):
    """Bytes that are no such archive, or no manifest of one. The message says what is wrong and
    where, in one line."""


@dataclass
class _Entry:
    content: bytes
    flag: int = 0


class BigFile:
    """An archive in memory. It is always whole: what `read` cannot make sense of, it refuses."""

    def __init__(
        self, version: int, number: int, entries: dict[str, _Entry], *, packed: bool
    ) -> None:
        """`entries` are in the order of the data, with a list that names them. Use `read`."""
        self._version = version
        self._number = number
        self._entries = entries
        self._packed = packed

    @classmethod
    def read(cls, data: bytes) -> Self:
        """Raises `BadBigFile`."""
        if packed := data.startswith(_ZLIB):
            data = _unpack(data)
        if len(data) > SIZE_LIMIT:
            raise BadBigFile("it is larger than 64 MB")
        if len(data) < _HEADER.size or not data.startswith(_TAG):
            raise BadBigFile("it does not begin with the header of a GEAR BigFile")
        _, version, magic, count, number = _HEADER.unpack_from(data)
        if magic != _MAGIC:
            raise BadBigFile(f"the number at 0x14 is {magic:#010x} and not {_MAGIC:#010x}")
        if count > _MOST_ENTRIES:
            raise BadBigFile(f"it has {count} entries, and at most {_MOST_ENTRIES} are read")
        start = _HEADER.size + count * _INDEX_ROW
        if start > len(data):
            raise BadBigFile(f"an index of {count} entries does not fit in {len(data)} bytes")
        values = struct.unpack_from(f"<{count}Q{count}I{count}I{count}B", data, _HEADER.size)
        offsets, sizes, hashes, flags = (values[count * n : count * (n + 1)] for n in range(4))
        for place, (before, after) in enumerate(pairwise(hashes), 1):
            if before >= after:
                raise BadBigFile(f"the index is not sorted by hash at entry {place}")
        for place, (offset, size) in enumerate(zip(offsets, sizes, strict=True)):
            if offset < start:
                raise BadBigFile(f"the data of entry {place} begins within the index")
            if offset + size > len(data):
                raise BadBigFile(f"the data of entry {place} runs past the end of the archive")

        places = {hash_: place for place, hash_ in enumerate(hashes)}
        place = places.get(_hash(_LIST), -1)
        if place < 0:
            raise BadBigFile(f"no entry has the hash of {_LIST}, which lists the names")
        names = _listed(data[offsets[place] : offsets[place] + sizes[place]], count)
        entries: dict[str, _Entry] = {}
        end = start
        for name in names:
            if name in entries:
                raise BadBigFile(f"{_LIST} has {name} twice")
            if (place := places.get(_hash(name), -1)) < 0:
                raise BadBigFile(f"no entry has the hash of {name}")
            if offsets[place] != end:
                raise BadBigFile(
                    f"the data of {name} begins at {offsets[place]:#x} and not at {end:#x}, "
                    f"where its place in {_LIST} puts it"
                )
            end += sizes[place]
            entries[name] = _Entry(data[offsets[place] : end], flags[place])
        if end != len(data):
            raise BadBigFile(f"bytes that belong to no entry follow the data: {len(data) - end}")
        return cls(version, number, entries, packed=packed)

    @property
    def names(self) -> list[str]:
        """In the order of the data."""
        return list(self._entries)

    def get(self, name: str) -> bytes:
        """Raises `KeyError` for a name that is not there."""
        return self._entries[name].content

    def put(self, name: str, content: bytes) -> None:
        """Replaces the entry, or adds one at the end of the data.

        The end matters: the manifest lists the files in the order of the data. Raises
        `ValueError` for a name that the archive cannot hold.
        """
        if name in self._entries and name != _LIST:
            self._entries[name].content = content
            return
        if name == _LIST or not _NAME.fullmatch(name):
            shown = repr(name) if len(name) < 50 else f"one of {len(name)} characters"
            raise ValueError(f"not a name for an entry: {shown}")
        if len(self._entries) >= _MOST_ENTRIES:
            raise ValueError(f"the archive has {_MOST_ENTRIES} entries, which is the most")
        for other in self._entries:
            if _hash(other) == _hash(name):
                raise ValueError(f"{name} has the same hash as {other}")
        self._entries[name] = _Entry(content)
        listed = "".join(entry + _LINE_END for entry in self._entries)
        self._entries[_LIST].content = listed.encode("ascii")

    def write(self) -> bytes:
        """The archive, made anew in every case, and packed if it was read so."""
        offset = _HEADER.size + len(self._entries) * _INDEX_ROW
        rows = []
        for name, entry in self._entries.items():
            rows.append((_hash(name), offset, len(entry.content), entry.flag))
            offset += len(entry.content)
        rows.sort()
        count = len(rows)
        data = b"".join(
            (
                _HEADER.pack(_TAG, self._version, _MAGIC, count, self._number),
                struct.pack(f"<{count}Q", *(offset for _, offset, _, _ in rows)),
                struct.pack(f"<{count}I", *(size for _, _, size, _ in rows)),
                struct.pack(f"<{count}I", *(hash_ for hash_, _, _, _ in rows)),
                bytes(flag for _, _, _, flag in rows),
                *(entry.content for entry in self._entries.values()),
            )
        )
        return deflate.compress(data, _LEVEL) if self._packed else data


def update_manifest(manifest: bytes, archive: BigFile, packed_size: int) -> bytes:
    """`manifest`, a `Main.pkg`, with the files and sizes of `archive`, a file of `packed_size`.

    It lists the files in the order of the data, without the archive's own list. A file that it
    has already keeps its spelling, and nothing else in the document changes. Raises `BadBigFile`
    for another document.
    """
    listed = _only(_FILES, manifest, "<FileList>")
    _only(_PACKED_SIZE, manifest, "<BigFile Size>")
    try:
        written = _FILE.findall(listed.decode("utf-8"))
    except UnicodeDecodeError:
        raise BadBigFile("the manifest's <FileList> is not UTF-8") from None
    spelling = {_entry_name(path): path for path in written}
    files = "".join(
        f'<File Size="{len(archive.get(name))}">{spelling.get(name) or _path(name)}</File>'
        for name in archive.names
        if name != _LIST
    )
    # By a function, as the paths have backslashes.
    manifest = _FILES.sub(lambda _: files.encode("utf-8"), manifest)
    return _PACKED_SIZE.sub(b"%d" % packed_size, manifest)


def _unpack(data: bytes) -> bytes:
    stream = zlib.decompressobj()
    try:
        unpacked = stream.decompress(data, SIZE_LIMIT + 1)
    except zlib.error as error:
        raise BadBigFile(f"its zlib stream is damaged: {error}") from None
    if len(unpacked) > SIZE_LIMIT:
        raise BadBigFile("it is larger than 64 MB when unpacked")
    if not stream.eof:
        raise BadBigFile(f"its zlib stream is cut off after {len(data)} bytes")
    if stream.unused_data:
        raise BadBigFile(f"bytes after the end of its zlib stream: {len(stream.unused_data)}")
    return unpacked


def _hash(name: str) -> int:
    return zlib.crc32(name.encode("ascii"))


def _listed(content: bytes, count: int) -> Sequence[str]:
    """The names in the list, which must be `count`. They are counted before memory is taken."""
    text = content.decode("latin-1").removesuffix(_LINE_END)
    if (found := text.count(_LINE_END) + 1) != count:
        raise BadBigFile(f"{_LIST} has {found} names for {count} entries")
    names = text.split(_LINE_END)
    for number, name in enumerate(names, 1):
        if not _NAME.fullmatch(name):
            raise BadBigFile(f"name {number} in {_LIST} is empty, too long or has an odd character")
    return names


def _only(pattern: re.Pattern[bytes], manifest: bytes, what: str) -> bytes:
    found: list[bytes] = pattern.findall(manifest)
    if len(found) != 1:
        raise BadBigFile(f"the manifest has {len(found)} of {what} and not one")
    return found[0]


# A path in the manifest starts from the folder of the package's name, which is `Main`. The original
# has both kinds of slashes, even in one path.


def _entry_name(path: str) -> str:
    return normpath(unescape(path).replace("\\", "/"))


def _path(name: str) -> str:
    if name.startswith("Main/"):
        return escape("Main\\" + name.removeprefix("Main/"))
    return escape("Main\\..\\" + name.replace("/", "\\"))
