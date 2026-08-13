#!/usr/bin/env python3
"""Put the bottom button-prompt bar back on the stage.

    python3 tools/feu/add_bottom_bar.py Main.feu Main.bar.feu [--y 607] [--depth 12]

Why this exists. `UplayContext.mapInjections` maps `_contextView.bottomNavigationView`
into the injection point `bottomNavigationContainer`, and
`uplay.ui.managers.BottomNavigationManager` consumes it -- but like `uPlayLogo`
the sprite is neither on the stage nor exported under any character. The 2024
sunset repackaging removed it, so there is nothing for
`add_stage_placements.py` to place.

Unlike the logo, **no art has to be supplied**: everything the bar is made of
survived.

## What the manager expects

    BottomNavigationManager.init()
        _buttonOBJ[EXIT]   = new BottomNavigationButton(_view.exit)
        _buttonOBJ[BACK]   = new BottomNavigationButton(_view.back)
        _buttonOBJ[SELECT] = new BottomNavigationButton(_view.select)
        _buttonOBJ[SEARCH] = new BottomNavigationButton(_view.search)

Four **named children**, and nothing else. It then positions three of them
itself -- see below -- so the only coordinate that has to be authored is Exit's.

Each child is a `BottomNavigationBtn`, character **18**, which survived intact
and already contains what the button class writes into: `bck_holder` at (0, 0)
for the icon, and `label` at (33, 2) for the text.

## Where the icons come from

    XBOXPS3SearchIcon = "iconLeftButtonPS3Xbox"   exported char 596, attachMovie
    PS3BACKIcon       = "../PS3/circle.png"       external file
    PS3EXITIcon       = "../PS3/triangle.png"
    PS3SELECTIcon     = "../PS3/X.png"

The three external ones are loaded through `FlashImageLoader` and resolve
relative to the SWF, so they must sit at `PS3/` beside `Main/` in the archive.
They are on the disc -- `UPlayBrowserMedia.ubf` entries `media/PS3/*.png` -- and
are **not** in the downloaded package, which is consistent with the whole bar
having been stripped together. The build has to add them.

Search is the useful control here: its icon is inside the SWF, so if the search
button draws its glyph and the other three do not, the `PS3/` path is wrong
rather than the container.

## Positions -- only one of the four is authored

`BottomNavigationManager.updatePosition` lays out three of them itself:

    SELECT.x = SELECT_POSX - (SELECT.width - BTN_WIDTH)     # 450 and 89
    BACK.x   = EXIT.width + EXIT.x + 30
    SEARCH.x = BACK.x + BACK.width + 30

So **only `exit` needs a position**; Back and Search chain off it, and with Exit
at 124 they land on the retail 227 and 343 by themselves. The others are still
placed at their measured coordinates, because they are what the bar looks like
before the manager runs and a wrong value would flash on the first frame.

Select is the exception: it is pinned to `SELECT_POSX`, which this build sets to
**450**. The retail overlay put it at 1095, so its constant differed -- the
sunset build was re-laid out. `--select-posx` patches that constant in place;
it is a 4-byte integer inside a Push, so the edit changes no lengths.

Measured off unscaled 1280x720 captures: the glyphs sit at x 124, 227, 343 and
1095 with their tops at y 607. `bck_holder` is at the button clip's own origin,
so a glyph's left edge is its clip's x.

Which buttons show is the manager's business, not ours: the carousel shows Exit
and Select, a list adds Back and Search, and a detail page drops Search again.
All four are placed and the manager hides what does not apply.
"""
import argparse
import struct

SPRITE_CHAR = 907
BUTTON_CHAR = 18                     # BottomNavigationBtn, exported and intact
INSTANCE_NAME = "bottomNavigationView"

# name, x. Measured from the retail overlay; the manager decides visibility.
BUTTONS = [
    ("exit", 124.0),
    ("back", 227.0),
    ("search", 343.0),
    ("select", 1095.0),
]

TAG_END = 0
TAG_SHOWFRAME = 1
TAG_PLACEOBJECT2 = 26
TAG_DEFINESPRITE = 39

# Depth 12 puts the bar above `pagePanel` (11), so it stays visible over a page
# -- which is what the captures show: the prompts are drawn on every screen.
DEFAULT_DEPTH = 12
DEFAULT_Y = 607.0

# The Push that sets BottomNavigationManager.SELECT_POSX, with its 4-byte
# integer operand. Matched whole so this cannot land on another constant.
SELECT_POSX_SIG = bytes.fromhex("96090004010844 07".replace(" ", ""))
SELECT_POSX_AT = 8          # offset of the int32 within the signature
SELECT_POSX_WAS = 450

# Where the retail overlay's Select sat. The manager subtracts the button's
# width overshoot from this, so the rendered x trails it slightly.
DEFAULT_SELECT_POSX = 1085


class Bits:
    def __init__(self):
        self.b = []

    def u(self, v, n):
        self.b += [(v >> i) & 1 for i in range(n - 1, -1, -1)]

    def s(self, v, n):
        self.u(v & ((1 << n) - 1), n)

    def bytes(self):
        while len(self.b) % 8:
            self.b.append(0)
        out = bytearray()
        for i in range(0, len(self.b), 8):
            v = 0
            for bit in self.b[i:i + 8]:
                v = (v << 1) | bit
            out.append(v)
        return bytes(out)


def _sbits(*vs):
    n = 1
    while any(not (-(1 << (n - 1)) <= v <= (1 << (n - 1)) - 1) for v in vs):
        n += 1
    return n


def tag(code, body):
    if len(body) >= 0x3F:
        return struct.pack("<HI", (code << 6) | 0x3F, len(body)) + body
    return struct.pack("<H", (code << 6) | len(body)) + body


def matrix(tx_twips, ty_twips):
    m = Bits()
    m.u(0, 1)
    m.u(0, 1)
    n = _sbits(tx_twips, ty_twips)
    m.u(n, 5)
    m.s(tx_twips, n)
    m.s(ty_twips, n)
    return m.bytes()


def place(char_id, depth, x_px=0.0, y_px=0.0, name=None):
    flags = 0x02 | 0x04 | (0x20 if name else 0)
    body = bytearray([flags])
    body += struct.pack("<H", depth)
    body += struct.pack("<H", char_id)
    body += matrix(int(round(x_px * 20)), int(round(y_px * 20)))
    if name:
        body += name.encode("ascii") + b"\0"
    return tag(TAG_PLACEOBJECT2, bytes(body))


def header_end(d):
    nbits = d[8] >> 3
    return 8 + ((5 + nbits * 4) + 7) // 8 + 4


def walk(d):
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


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("src")
    ap.add_argument("dst")
    ap.add_argument("--y", type=float, default=DEFAULT_Y,
                    help=f"the bar's y on a 720-high stage (default {DEFAULT_Y:g})")
    ap.add_argument("--depth", type=int, default=DEFAULT_DEPTH)
    ap.add_argument("--select-posx", type=int, default=DEFAULT_SELECT_POSX,
                    help=f"rewrite BottomNavigationManager.SELECT_POSX, which this build sets to "
                         f"{SELECT_POSX_WAS} and the retail overlay set near 1095 "
                         f"(default {DEFAULT_SELECT_POSX}); 0 leaves it alone")
    args = ap.parse_args()

    d = bytearray(open(args.src, "rb").read())
    declared, = struct.unpack_from("<I", d, 4)
    if declared != len(d):
        raise SystemExit(f"FileLength says {declared} but the file is {len(d)} bytes")

    used_depths, last_place, highest, have_button = set(), None, 0, False
    for code, hdr, body, ln in walk(d):
        if code in (2, 6, 8, 20, 21, 22, 32, 35, 36, 39, 46, 84, 254):
            cid, = struct.unpack_from("<H", d, body)
            highest = max(highest, cid)
            if cid == BUTTON_CHAR and code == TAG_DEFINESPRITE:
                have_button = True
            if cid == SPRITE_CHAR:
                raise SystemExit(f"character {SPRITE_CHAR} is already defined")
        elif code == TAG_PLACEOBJECT2:
            used_depths.add(struct.unpack_from("<H", d, body + 1)[0])
            last_place = body + ln
        elif code == TAG_SHOWFRAME:
            break

    if not have_button:
        raise SystemExit(f"character {BUTTON_CHAR} (BottomNavigationBtn) is not a sprite here")
    if args.depth in used_depths:
        raise SystemExit(f"depth {args.depth} is already occupied")
    if last_place is None:
        raise SystemExit("no root placements found; run add_stage_placements.py first")
    if highest >= SPRITE_CHAR:
        raise SystemExit(f"character ids up to {highest} are in use")

    inner = b""
    for i, (name, x) in enumerate(BUTTONS):
        inner += place(BUTTON_CHAR, 1 + 2 * i, x, 0.0, name)
    inner += tag(TAG_SHOWFRAME, b"") + tag(TAG_END, b"")

    blob = (tag(TAG_DEFINESPRITE, struct.pack("<HH", SPRITE_CHAR, 1) + inner)
            + place(SPRITE_CHAR, args.depth, 0.0, args.y, INSTANCE_NAME))

    posx_note = "left alone"
    if args.select_posx:
        hits = []
        i = d.find(SELECT_POSX_SIG)
        while i >= 0:
            if struct.unpack_from("<i", d, i + SELECT_POSX_AT)[0] == SELECT_POSX_WAS:
                hits.append(i)
            i = d.find(SELECT_POSX_SIG, i + 1)
        if len(hits) != 1:
            raise SystemExit(f"expected one SELECT_POSX = {SELECT_POSX_WAS}, found {len(hits)}")
        struct.pack_into("<i", d, hits[0] + SELECT_POSX_AT, args.select_posx)
        posx_note = f"{SELECT_POSX_WAS} -> {args.select_posx} at 0x{hits[0] + SELECT_POSX_AT:X}"

    out = bytearray(d[:last_place]) + blob + bytearray(d[last_place:])
    struct.pack_into("<I", out, 4, len(out))
    open(args.dst, "wb").write(out)

    print(f"{args.src}: {len(d)} -> {args.dst}: {len(out)} bytes (+{len(blob)})")
    print(f"  sprite char {SPRITE_CHAR}, four instances of char {BUTTON_CHAR}:")
    for name, x in BUTTONS:
        print(f"     {name:8} at x {x:g}")
    print(f"  placed at depth {args.depth}, y {args.y:g}, named {INSTANCE_NAME}")
    print(f"  SELECT_POSX {posx_note}")
    print("\nremember: the build must add PS3/triangle.png, PS3/circle.png and")
    print("PS3/X.png beside Main/ in the archive, from the disc's media/PS3/.")


if __name__ == "__main__":
    main()
