#!/usr/bin/env python3
"""Point the overlay's highlighted-row text at a font that exists.

    python3 tools/feu/highlight_font.py Main.feu Main.fixed.feu

Why. A row under the cursor is drawn with a text format that sets both a colour
and a font: white, in "ArialUplayMedium". Nothing registers a font by that name.
The string appears four times in Main.feu and nowhere else in anything the
overlay ships or the disc carries -- the package's own Arial.ffd calls itself
"Arial", the disc's bold one calls itself "Arial Medium", the font embedded in
the SWF is "Arial", and the browser executable does not mention it in either
encoding. So the highlighted row asks for a font that does not exist and draws
nothing, which is why a reward's name and price vanish under the cursor on the
rewards, actions and profile pages.

Retail video shows that row as the same text in white. That is what this
restores: the colour is left alone and only the font name is repointed at
"Arial", which is the one the rest of the interface already draws with.

The edit is four ConstantPool strings. A pool is the first action of its tag, so
shortening one moves every instruction after it by the same amount and no
relative jump, function codesize or exception range changes meaning -- they are
all measured between points that moved together. Three lengths do have to be
corrected: the pool's own, the enclosing tag's, and the file's.

Adding the disc's bold font to the package instead was tried first. It did not
help -- the name still would not have matched -- and it cost every atlas page
after the first, so glyphs went missing across the whole interface. The name was
never the file's to give.
"""
import struct
import sys

WANTED = b"ArialUplayMedium\0"
REPLACEMENT = b"Arial\0"
DELTA = len(WANTED) - len(REPLACEMENT)  # 11 bytes recovered per occurrence

TAGS_START = 0x15
CONSTANT_POOL = 0x88
LONG_LENGTH = 0x3F


def tags(d):
    """Walk the tag stream, yielding (header offset, code, body offset, length)."""
    i = TAGS_START
    while i < len(d) - 1:
        header = struct.unpack_from("<H", d, i)[0]
        code, length = header >> 6, header & 0x3F
        at = i + 2
        long_form = length == LONG_LENGTH
        if long_form:
            length = struct.unpack_from("<I", d, at)[0]
            at += 4
        if code == 0:
            return
        yield i, code, at, length, long_form
        i = at + length


def pools(d):
    """Offsets of every ConstantPool action, with the byte length of each."""
    out = []
    for i in range(len(d) - 6):
        if d[i] != CONSTANT_POOL:
            continue
        length = struct.unpack_from("<H", d, i + 1)[0]
        if length < 4 or i + 3 + length > len(d):
            continue
        count = struct.unpack_from("<H", d, i + 3)[0]
        if count == 0 or count > 5000:
            continue
        parts = d[i + 5:i + 3 + length].split(b"\0")
        if len(parts) == count + 1 and parts[-1] == b"":
            out.append((i, length))
    return out


def fix(d):
    """Return the patched file, or raise if the input is not what was read."""
    if d[:4] != b"UEF\x08":
        raise SystemExit("not a .feu container")
    if struct.unpack_from("<I", d, 4)[0] != len(d):
        raise SystemExit("FileLength does not match the file size")

    hits = []
    at = d.find(WANTED)
    while at >= 0:
        hits.append(at)
        at = d.find(WANTED, at + 1)
    if not hits:
        raise SystemExit("no highlighted-row font to repoint; already done?")
    print(f"repointing {len(hits)} font reference(s) at {REPLACEMENT[:-1].decode()}")

    pool_at = pools(d)
    tag_at = list(tags(d))
    out = bytearray(d)

    # Latest first, so the offsets of the earlier ones stay valid as we go.
    for hit in sorted(hits, reverse=True):
        pool = next(((o, n) for o, n in pool_at if o < hit < o + 3 + n), None)
        if pool is None:
            raise SystemExit(f"the string at 0x{hit:X} is not inside a ConstantPool")
        pool_off, pool_len = pool

        tag = next((t for t in tag_at if t[2] <= pool_off < t[2] + t[3]), None)
        if tag is None:
            raise SystemExit(f"the pool at 0x{pool_off:X} is in no tag")
        tag_off, code, body, tag_len, long_form = tag

        # The pool must lead its tag's action stream, or shortening it would
        # move code relative to something that did not move.
        if pool_off not in (body, body + 2):
            raise SystemExit(f"the pool at 0x{pool_off:X} does not lead tag {code}")

        out[hit:hit + len(WANTED)] = REPLACEMENT
        struct.pack_into("<H", out, pool_off + 1, pool_len - DELTA)
        if long_form:
            struct.pack_into("<I", out, tag_off + 2, tag_len - DELTA)
        else:
            struct.pack_into("<H", out, tag_off, (code << 6) | (tag_len - DELTA))
        print(f"  0x{hit:06X}  pool 0x{pool_off:06X} {pool_len}->{pool_len - DELTA}"
              f"  tag {code} {tag_len}->{tag_len - DELTA}")

    struct.pack_into("<I", out, 4, len(out))
    print(f"  FileLength {len(d)} -> {len(out)}")
    return bytes(out)


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("usage: highlight_font.py <in.feu> <out.feu>")
    with open(sys.argv[1], "rb") as f:
        src = f.read()
    with open(sys.argv[2], "wb") as f:
        f.write(fix(src))
