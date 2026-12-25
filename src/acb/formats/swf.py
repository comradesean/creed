"""The page files (`.feu`) of the Uplay overlay: tags, matrices and bit fields.

A page is an SWF file, version 8, whose signature reads `UEF` and not `FWS`. All else is as in SWF:

    0x00  3 bytes  "UEF"            0x03  u8  version
    0x04  u32      size of the file
    0x08  RECT     the stage, in bits, then u16 frame rate and u16 number of frames
    then the tags, each a u16 of code * 64 + size. A size of 63 stands for a u32 that follows.

Two codes are Ubisoft's own: 254 is an image in a file beside the page, and 253 is such a font. The
format has no table of offsets and no checksum, so a tag may grow if the sizes around it do. Whole
numbers are little endian. Distances are in twips, 20 to a pixel.
"""

import struct
from collections.abc import Iterator
from dataclasses import dataclass
from enum import IntEnum

TWIPS = 20

_SIGNATURE = b"UEF\x08"
_FILE_SIZE = struct.Struct("<4xI")
_LONG = 0x3F

# The tags that define a character, whose number comes first in them: shapes, bitmaps, buttons,
# texts, fonts, a sound, sprites, morphing shapes, video, and Ubisoft's two.
_DEFINITIONS = frozenset(
    (2, 22, 32, 83, 6, 20, 21, 35, 36, 90, 7, 34, 11, 33, 37, 10, 48, 75, 91, 14, 39, 46, 84, 60)
) | {253, 254}


class BadSwf(ValueError):
    """Bytes that are no such page. The message says what is wrong, in one line."""


class Code(IntEnum):
    END = 0
    SHOW_FRAME = 1
    DEFINE_SHAPE = 2
    PLACE_OBJECT_2 = 26
    DEFINE_SPRITE = 39
    DO_INIT_ACTION = 59
    EXTERNAL_IMAGE = 254


@dataclass(frozen=True, slots=True)
class Tag:
    """Where a tag is: its header begins at `start`, its contents go from `body` to `end`."""

    code: int
    start: int
    body: int
    end: int


@dataclass(frozen=True, slots=True)
class Placement:
    depth: int
    character: int | None
    name: str | None


# Bit fields


class BitWriter:
    """Fills each byte from its highest bit."""

    def __init__(self) -> None:
        self._value = 0
        self._width = 0

    def unsigned(self, value: int, width: int) -> None:
        self._value = self._value << width | value
        self._width += width

    def signed(self, value: int, width: int) -> None:
        self.unsigned(value & ((1 << width) - 1), width)

    def to_bytes(self) -> bytes:
        """With zeros up to the end of the last byte."""
        padding = -self._width % 8
        return (self._value << padding).to_bytes((self._width + padding) // 8)


class BitReader:
    def __init__(self, data: bytes, offset: int) -> None:
        self._data = data
        self._bit = offset * 8

    def unsigned(self, width: int) -> int:
        """Raises `BadSwf` at the end of the data."""
        end = self._bit + width
        if end > len(self._data) * 8:
            raise BadSwf("a bit field runs past the end of the page")
        value = int.from_bytes(self._data[self._bit // 8 : (end + 7) // 8])
        self._bit = end
        return value >> (-end % 8) & ((1 << width) - 1)

    def byte_offset(self) -> int:
        """Where the next whole byte begins."""
        return (self._bit + 7) // 8


def signed_width(*values: int) -> int:
    """The fewest bits that hold each value with its sign."""
    return max((value if value >= 0 else ~value).bit_length() + 1 for value in values)


# Reading


def tags(page: bytes) -> Iterator[Tag]:
    """The tags of the page itself, not those within its sprites. Raises `BadSwf`."""
    if not page.startswith(_SIGNATURE):
        raise BadSwf("it does not begin as a page of the overlay")
    if len(page) < 9 or (size := _FILE_SIZE.unpack_from(page)[0]) != len(page):
        raise BadSwf("the size in its header is not its size")
    stage = BitReader(page, 8)
    stage.unsigned(4 * stage.unsigned(5))
    offset = stage.byte_offset() + 4
    code = -1
    while code != Code.END:
        start = offset
        if start + 2 > size:
            raise BadSwf("it has no tag that ends it")
        [head] = struct.unpack_from("<H", page, start)
        code, length = divmod(head, 64)
        body = start + 2
        if length == _LONG:
            if start + 6 > size:
                raise BadSwf(f"the tag at {start:#x} is cut off")
            [length] = struct.unpack_from("<I", page, body)
            body += 4
        offset = body + length
        if offset > size:
            raise BadSwf(f"the tag at {start:#x} runs past the end of the page")
        yield Tag(code, start, body, offset)


def defined_character(page: bytes, tag: Tag) -> int | None:
    """The number of the character that the tag defines, if it defines one."""
    if tag.code not in _DEFINITIONS or tag.end - tag.body < 2:
        return None
    return int.from_bytes(page[tag.body : tag.body + 2], "little")


def read_placement(page: bytes, tag: Tag) -> Placement:
    """What a PlaceObject2 puts where. Raises `BadSwf`, also for what no root placement has."""
    wrong = BadSwf(f"the placement at {tag.start:#x} is not of a known form")
    body = page[tag.body : tag.end]
    if len(body) < 5:
        raise wrong
    flags = body[0]
    # A change of what is there already, a transformed colour, a clip or actions.
    if flags & (0x01 | 0x08 | 0x40 | 0x80):
        raise wrong
    [depth] = struct.unpack_from("<H", body, 1)
    offset = 3
    character = name = None
    if flags & 0x02:
        [character] = struct.unpack_from("<H", body, offset)
        offset += 2
    if flags & 0x04:
        matrix = BitReader(body, offset)
        for _ in ("scale", "rotation"):
            if matrix.unsigned(1):
                matrix.unsigned(2 * matrix.unsigned(5))
        matrix.unsigned(2 * matrix.unsigned(5))
        offset = matrix.byte_offset()
    if flags & 0x10:
        offset += 2
    if flags & 0x20:
        end = body.find(b"\0", offset)
        if end < 0:
            raise wrong
        name = body[offset:end].decode("latin-1")
        offset = end + 1
    if offset != len(body):
        raise wrong
    return Placement(depth, character, name)


# Writing


def with_file_size(page: bytes) -> bytes:
    """The page with its own size in its header."""
    return page[:4] + struct.pack("<I", len(page)) + page[8:]


def tag(code: int, body: bytes = b"", *, long: bool = False) -> bytes:
    """`long` writes the size as a u32 even if it is small."""
    if long or len(body) >= _LONG:
        return struct.pack("<HI", code * 64 + _LONG, len(body)) + body
    return struct.pack("<H", code * 64 + len(body)) + body


def place(character: int, depth: int, x: int = 0, y: int = 0, name: str = "") -> bytes:
    """A PlaceObject2 at `x`, `y` in pixels, neither scaled nor turned."""
    x, y = x * TWIPS, y * TWIPS
    matrix = BitWriter()
    matrix.unsigned(0, 2)  # no scale, no rotation
    width = signed_width(x, y)
    matrix.unsigned(width, 5)
    matrix.signed(x, width)
    matrix.signed(y, width)
    flags = 0x02 | 0x04 | (0x20 if name else 0)
    body = struct.pack("<BHH", flags, depth, character) + matrix.to_bytes()
    if name:
        body += name.encode("ascii") + b"\0"
    return tag(Code.PLACE_OBJECT_2, body)


def define_sprite(character: int, placements: bytes) -> bytes:
    """A sprite of one frame."""
    frame = placements + tag(Code.SHOW_FRAME) + tag(Code.END)
    return tag(Code.DEFINE_SPRITE, struct.pack("<HH", character, 1) + frame)


def define_external_image(character: int, width: int, height: int, name: str) -> bytes:
    """An image that is a file beside the page. All 111 of the overlay's page have the long form."""
    body = struct.pack("<HHH", character, width, height) + name.encode("ascii") + b"\0"
    return tag(Code.EXTERNAL_IMAGE, body, long=True)
