"""An invented page file that the edits of the Uplay overlay's page accept.

It has the size of Ubisoft's page and the short pieces that the edits look for, at the places where
they look, and zeros everywhere else.
"""

import struct

SIZE = 710_244
INIT_TAG = 0x131E3
INIT_POOL = 0x131EB
GUARD = 0x13B36
STARTUP = 0x147D8
STARTUP_SIZE = 0x147E1
SPLICE = 0x14D65
CODE = 0x20000  # of all that is found by its bytes

POOL = {
    0x01: "uplay",
    0x12: "controller",
    0x47: "navigation",
    0x7B: "bootstrap",
    0x7E: "__get__commandMap",
    0x7F: "mapEvent",
    0x80: "events",
    0x81: "BootstrapEvent",
    0x8D: "application",
}
ROW_FORMAT = bytes.fromhex(
    "960f00040108200600000000000000000821404f"
    "960400040108204e960700081f07ffffff004f"
    "960400040108204e960400082208234f"
)
UNITS_FORMAT = bytes.fromhex("960400040108204e9609000701000000040108064e960200080f4e96020008225217")
FONT = bytes.fromhex("960400040108034e960400080108024f")  # name 1 is "font"
OTHER = bytes.fromhex("960400040108034e960400080008024f")
GUARD_PICTURE = bytes.fromhex("960200083e4912129d02003100")
GUARD_APPEAR = bytes.fromhex("96020008834912129d02007400")
GUARD_PROFILE = bytes.fromhex("960200083e4912129d02009900")
GUARD_QUOTE = bytes.fromhex("96020008534912129d02009900")
SELECT_X = bytes.fromhex("9609000401084407c2010000")

# Depth, character, flags, matrix and name. One is scaled and one is turned.
STAGE = (
    (1, 633, b"\x84\x00", ""),
    (3, 630, b"\x42\x00", ""),
    (5, 627, b"\x00", ""),
    (7, 637, b"\x00", "bgView"),
    (9, 278, b"\x00", "carouselContainer"),
    (11, 624, b"\x00", "pagePanel"),
    (19, 278, b"\x00", "Splash"),
)


def long_tag(code: int, body: bytes) -> bytes:
    return struct.pack("<HI", code * 64 + 63, len(body)) + body


def sprite(character: int) -> bytes:
    return long_tag(39, struct.pack("<HHH", character, 1, 0))


def pool(names: list[str]) -> bytes:
    text = "".join(name + "\0" for name in names).encode()
    return struct.pack("<BHH", 0x88, len(text) + 2, len(names)) + text


def page(more: bytes = b"") -> bytes:
    """`more` are tags before the placements."""
    data = bytearray(SIZE)

    def put(offset: int, content: bytes) -> int:
        data[offset : offset + len(content)] = content
        return offset + len(content)

    def fill(offset: int, end: int) -> None:
        put(offset, struct.pack("<HI", 77 * 64 + 63, end - offset - 6))

    # A stage whose four values have 16 bits, the frame rate and one frame.
    put(0, b"UEF\x08" + struct.pack("<I", SIZE) + b"\x80")
    fill(put(0x15, sprite(18) + sprite(593)), INIT_TAG)

    put(INIT_TAG, long_tag(59, bytes(7199)))
    put(INIT_POOL, pool([POOL.get(number, f"name{number}") for number in range(158)]))
    put(GUARD, struct.pack("<BHh", 0x9D, 2, 4811))
    put(STARTUP, b"\x8e")
    put(STARTUP_SIZE, struct.pack("<H", 1483))
    put(SPLICE - 1, b"\x17" + bytes.fromhex("9602000801"))

    fill(INIT_TAG + 6 + 7199, CODE)
    pieces = (
        pool(["other", "font", "a name"]), ROW_FORMAT, UNITS_FORMAT, FONT, OTHER, FONT, FONT,
        GUARD_PICTURE, GUARD_PICTURE, GUARD_APPEAR, GUARD_PROFILE, GUARD_QUOTE, SELECT_X,
    )  # fmt: skip
    end = put(CODE, long_tag(77, b"\0".join(pieces)))
    end = put(end, more)
    for depth, character, matrix, name in STAGE:
        named = name.encode() + b"\0" if name else b""
        body = struct.pack("<BHH", 0x26 if name else 0x06, depth, character) + matrix + named
        end = put(end, struct.pack("<H", 26 * 64 + len(body)) + body)
    fill(end, SIZE - 4)
    put(SIZE - 4, struct.pack("<HH", 64, 0))  # the end of the frame and of the page
    return bytes(data)
