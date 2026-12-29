#!/usr/bin/env python3
"""Put back the root-timeline placements the 2024 sunset build deleted from Main.feu.

    python3 tools/feu/add_stage_placements.py Main.feu Main.placed.feu [--y 56]

Why this exists. `Main.feu` exports a sprite named `avatarPanelView` and never
places it on the stage. `UplayContext.mapInjections` still maps
`_contextView.avatarPanelView` into the injection point `avatarPanelContainer`,
and `Injector.mapValue` stores a mapping whatever its value is, so
`AvatarPanel.container` ends up `undefined`. Every write it makes -- `init`,
`appear`, `__set__icon`, `__set__userName`, `__set__quote`, `__set__tokens` --
then lands on `undefined` and is silently discarded. That is why the account
strip in the top right (avatar, name, "Playing ...", quote, unit balance) does
not draw, and why nothing is logged when it fails to.

`bottomNavigationView` (the button-prompt bar) and `uPlayLogo` go the same way:
mapped by name in `mapInjections`, consumed by `BottomNavigationManager` and
`UplayIcon`, and never placed.

What this can and cannot restore. `avatarPanelView` is character 593, a real
329-byte sprite with seven authored children, so placing it restores the actual
panel. The other two are **not exported at all** -- no character in the file
carries either name -- so there is nothing authored to place. They are given
character 278, the empty 8-byte one-frame sprite the file already reuses as a
generic container for `carouselContainer` and `Splash`. That is enough for a
manager that attaches its own children and not enough for one that expects
authored art. See --avatar-only if they cause trouble.

The one thing that cannot be read out of the file is the y coordinate. `_x` is
always overwritten at runtime by `alignCenter`/`alignRight` (anchorCenter 640,
anchorRight 1193 on a 1280x720 stage), but `_y` is authored and never assigned
by code, and no intact build of this package exists to read it from -- the
disc's own media archive has no `Main` directory. The default below is instead
measured off video of the retail overlay; see DEFAULT_Y.

The package the game downloads was rebuilt with `gearbig pack` (`cmd/tools/gearbig` in the tag `go-final`), which
recomputes the BigFile's absolute-offset index. `Main.pkg` declares the .feu's
length as well, so that number has to move with it.
"""
import argparse
import struct
import sys

# The placements to add, as (name, character, depth).
#
# Depth is z-order: the display list is sorted by it regardless of the order the
# tags appear in. The account strip goes at **8**, between `bgView` (7) and
# `carouselContainer` (9), because it belongs *behind* the carousel -- confirmed
# on console, where placing it at 13 drew it over the top.
#
# That also says something about the vacant depths. 13, 15 and 17 sit between
# `pagePanel` (11) and `Splash` (19) and look like the obvious home for three
# deleted placements, but at least one of the three did not live there. The
# other two are guesses for the same reason and are kept only because there is
# nothing better to guess.
PLACEMENTS = [
    ("avatarPanelView", 593, 8),
    ("bottomNavigationView", 278, 15),
    ("uPlayLogo", 278, 17),
]

# The root timeline as it must be found before anything is written. Refusing to
# run against a build that does not match this is the whole safety margin.
EXPECTED_ROOT = [
    (1, 633, None),
    (3, 630, None),
    (5, 627, None),
    (7, 637, "bgView"),
    (9, 278, "carouselContainer"),
    (11, 624, "pagePanel"),
    (19, 278, "Splash"),
]

TAG_PLACEOBJECT2 = 26
TAG_SHOWFRAME = 1
TAG_END = 0

# Default y, in pixels. The panel's children sit at -86 (the avatar, which
# `appear` tweens to -56), -3 (username and unit count), +30 (the background
# plate), +34 ("Playing ..."), and +66 (the quote).
#
# This value is **measured, not reasoned**. The first attempt was 70, argued
# from the child offsets above, and on the console it put the strip hard against
# the carousel. Normalising a screenshot to the retail overlay's 1280x720 gives:
#
#                       plate bottom   carousel card top   gap
#     retail                    150.0               167.0  17.0
#     ours at y=70              174.6               177.7   3.1
#
# so 56 = 70 - 14, which reproduces retail's spacing. Note that what is matched
# is the *gap*, not the absolute position: our carousel sits about 11 px lower
# than the reference frame's, and matching the plate's absolute y instead would
# have moved it 25 px and overshot.
DEFAULT_Y = 56


class BitWriter:
    def __init__(self):
        self.bits = []

    def u(self, value, n):
        for i in range(n - 1, -1, -1):
            self.bits.append((value >> i) & 1)

    def s(self, value, n):
        self.u(value & ((1 << n) - 1), n)

    def bytes(self):
        out = bytearray()
        for i in range(0, len(self.bits), 8):
            chunk = self.bits[i:i + 8]
            chunk += [0] * (8 - len(chunk))
            byte = 0
            for b in chunk:
                byte = (byte << 1) | b
            out.append(byte)
        return bytes(out)


class BitReader:
    def __init__(self, data, offset):
        self.d, self.o, self.b = data, offset, 0

    def u(self, n):
        v = 0
        for _ in range(n):
            v = (v << 1) | ((self.d[self.o] >> (7 - self.b)) & 1)
            self.b += 1
            if self.b == 8:
                self.b, self.o = 0, self.o + 1
        return v

    def s(self, n):
        v = self.u(n)
        return v - (1 << n) if n and (v >> (n - 1)) else v

    def align(self):
        if self.b:
            self.b, self.o = 0, self.o + 1
        return self.o


def signed_bits(*values):
    """Smallest width that holds every value as a signed field."""
    n = 1
    while any(not (-(1 << (n - 1)) <= v <= (1 << (n - 1)) - 1) for v in values):
        n += 1
    return n


def matrix(tx_twips, ty_twips):
    """A MATRIX with no scale and no rotation, just a translation."""
    w = BitWriter()
    w.u(0, 1)  # HasScale
    w.u(0, 1)  # HasRotate
    n = signed_bits(tx_twips, ty_twips)
    w.u(n, 5)
    w.s(tx_twips, n)
    w.s(ty_twips, n)
    return w.bytes()


def place_object2(name, char_id, depth, x_px, y_px):
    """A PlaceObject2 tag: character, matrix and name, no move, no clip."""
    body = bytearray()
    body.append(0x02 | 0x04 | 0x20)  # HasCharacter | HasMatrix | HasName
    body += struct.pack("<H", depth)
    body += struct.pack("<H", char_id)
    body += matrix(int(round(x_px * 20)), int(round(y_px * 20)))
    body += name.encode("ascii") + b"\0"

    if len(body) >= 0x3F:
        header = struct.pack("<HI", (TAG_PLACEOBJECT2 << 6) | 0x3F, len(body))
    else:
        header = struct.pack("<H", (TAG_PLACEOBJECT2 << 6) | len(body))
    return header + bytes(body)


def header_end(d):
    """Offset of the first tag: signature, version, length, stage rect, rate, frames."""
    nbits = d[8] >> 3
    return 8 + ((5 + nbits * 4) + 7) // 8 + 4


def walk(d):
    """Yield (code, header_offset, body_offset, length) for every root tag."""
    o = header_end(d)
    while o < len(d) - 1:
        raw, = struct.unpack_from("<H", d, o)
        hdr, o = o, o + 2
        code, ln = raw >> 6, raw & 0x3F
        if ln == 0x3F:
            ln, = struct.unpack_from("<I", d, o)
            o += 4
        yield code, hdr, o, ln
        o += ln
        if code == TAG_END:
            break


def read_place(d, body, ln):
    """Decode enough of a PlaceObject2 to identify it."""
    flags = d[body]
    p = body + 1
    depth, = struct.unpack_from("<H", d, p)
    p += 2
    char = None
    if flags & 0x02:
        char, = struct.unpack_from("<H", d, p)
        p += 2
    if flags & 0x04:
        r = BitReader(d, p)
        if r.u(1):
            n = r.u(5)
            r.s(n), r.s(n)
        if r.u(1):
            n = r.u(5)
            r.s(n), r.s(n)
        n = r.u(5)
        r.s(n), r.s(n)
        p = r.align()
    if flags & 0x08:
        raise SystemExit("a root placement carries a colour transform; refusing to guess")
    if flags & 0x10:
        p += 2
    name = None
    if flags & 0x20:
        end = d.index(b"\0", p)
        name = d[p:end].decode("latin1")
        p = end + 1
    if flags & 0x40:
        p += 2
    if p - body != ln:
        raise SystemExit(f"placement at 0x{body:X} decoded {p - body} of {ln} bytes")
    return depth, char, name


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("src")
    ap.add_argument("dst")
    ap.add_argument("--y", type=float, default=DEFAULT_Y,
                    help=f"y of the account strip, in pixels (default {DEFAULT_Y}); "
                         "not recoverable from the file, measured off retail video")
    ap.add_argument("--avatar-only", action="store_true",
                    help="place only avatarPanelView, leaving the two empty containers out")
    args = ap.parse_args()

    d = bytearray(open(args.src, "rb").read())

    declared, = struct.unpack_from("<I", d, 4)
    if declared != len(d):
        raise SystemExit(f"FileLength says {declared} but the file is {len(d)} bytes")

    # Find the root placements, and refuse anything that is not the build this
    # was written against.
    places, last_end, show_frame = [], None, None
    for code, hdr, body, ln in walk(d):
        if code == TAG_PLACEOBJECT2:
            places.append(read_place(d, body, ln))
            last_end = body + ln
        elif code == TAG_SHOWFRAME:
            show_frame = hdr
            break

    if places != EXPECTED_ROOT:
        print("the root timeline is not the one this tool was written against:", file=sys.stderr)
        for got in places:
            print(f"   found    depth {got[0]:3} char {got[1]} name {got[2]}", file=sys.stderr)
        raise SystemExit(1)
    if show_frame is None or last_end is None or last_end > show_frame:
        raise SystemExit("could not find ShowFrame after the root placements")

    wanted = PLACEMENTS[:1] if args.avatar_only else PLACEMENTS
    for name, char, depth in wanted:
        if any(p[0] == depth for p in places):
            raise SystemExit(f"depth {depth} is already occupied")

    blob = b"".join(place_object2(n, c, dep, 0.0, args.y) for n, c, dep in wanted)

    out = bytearray(d[:last_end]) + blob + bytearray(d[last_end:])
    struct.pack_into("<I", out, 4, len(out))

    open(args.dst, "wb").write(out)

    print(f"{args.src}: {len(d)} bytes -> {args.dst}: {len(out)} bytes (+{len(blob)})")
    print(f"inserted at 0x{last_end:X}, immediately after the last root placement:")
    for name, char, depth in wanted:
        print(f"   depth {depth:3}  char {char:4}  {name}  at y={args.y:g}")
    print("\nnext: repack with `gearbig pack` of the tag `go-final`, and correct the")
    print("<File Size=...>Main\\Main.feu</File> line in Main.pkg to the new length.")


if __name__ == "__main__":
    main()
