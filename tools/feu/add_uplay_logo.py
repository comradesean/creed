#!/usr/bin/env python3
"""Put the Uplay logo back in the corner of the carousel.

    python3 tools/feu/add_uplay_logo.py Main.feu Main.logo.feu \\
        --png runtime/assets/uplay/logo/uplay_logo.png [--x 40] [--y 70] [--depth 10]

Why this exists. `UplayContext.mapInjections` maps `_contextView.uPlayLogo` into
the injection point `uplayIconContainer`, and `uplay.ui.components.UplayIcon`
consumes it -- but the sprite is not on the stage and, unlike `avatarPanelView`,
is not exported under any character either. The 2024 sunset repackaging removed
the art, not just the placement, so `add_stage_placements.py` cannot help: there
is nothing to place. `UplayIcon` attaches no art of its own -- it takes the
container and wires `onRelease` to navigate home -- so whatever is placed **is**
the logo.

## The rule this tool exists to work around

**A file added to the archive is never loaded. Only filenames the package
already contained can carry art.**

That was established by elimination, on hardware, and it is worth writing down
because nothing about it is visible from the file: a new image draws nothing,
silently, while being correctly named, correctly referenced, listed in
`FileList.txt`, and byte-identical in format to files that work. The proof was
to ship the same art twice in one build -- once as a new
`Bitmaps/uplay_logo.png`, once overwriting the existing
`Bitmaps/videoplayer_smallBgBar.png`. Only the second drew.

So this tool **never adds a file**. It picks an existing image nobody looks at,
rewrites that image's declared dimensions in place, and the build ships our art
under that name.

## What it does to Main.feu

1. Finds the carrier's external-image tag (**254**: `u16 char, u16 width,
   u16 height, NUL-terminated name`) and rewrites width and height in place.
   Same length, so nothing moves.
2. Appends a `DefineShape` with a bitmap fill on the carrier's character, a
   one-frame sprite holding it, and a root placement named `uPlayLogo`.

Two details of the shape are copied from the exporter rather than reasoned out,
because both fail silently when guessed:

- **An external image is not a display object.** It has to be wrapped in a
  `DefineShape` carrying a type `0x43` fill -- clipped, non-smoothed -- scaled
  by 20, twips per pixel.
- **The rectangle has to be wound the exporter's way.** `fill1` is the fill on
  one side of the path, so tracing the outline the other way puts the bitmap
  outside its own boundary: a correct, well-formed, invisible shape. Char 352
  starts at the far corner and goes left, up, right, down.

The art is Ubisoft's own, off the disc: `UPlayBrowserMedia.ubf` entry
`media/UplayLinkApp/Uplay_uplay_logo_MapDesc.png`, 256x128.
"""
import argparse
import struct

IMAGE_CHAR = 904
SHAPE_CHAR = 905
SPRITE_CHAR = 906
INSTANCE_NAME = "uPlayLogo"
DEFAULT_IMAGE = "Bitmaps/uplay_logo.png"

# The image whose name and slot our art travels in.
#
# It is the small background bar behind the help video player's scrubber, which
# is reachable only by opening a help video, and there is a second identical bar
# (`videoplayer_longBgBar.png`) still carrying the original art. Losing it costs
# a strip of chrome on a page almost nobody opens.
DEFAULT_CARRIER = "Bitmaps/videoplayer_smallBgBar.png"

TAG_END = 0
TAG_SHOWFRAME = 1
TAG_DEFINESHAPE = 2
TAG_PLACEOBJECT2 = 26
TAG_DEFINESPRITE = 39
TAG_EXTERNALIMAGE = 254

# Depth 10 puts the logo above `carouselContainer` (9) and below `pagePanel`
# (11): over the carousel it belongs to, under any page drawn on top of it. The
# account strip is at 8, behind the carousel, because that one is background.
DEFAULT_DEPTH = 10

# Placed so the logo's visible ink lands where the retail overlay put it.
#
# Measured off an unscaled 1280x720 capture of the real thing: its logo ink
# occupies x 105..324, y 40..117 -- 220x78 -- and its top sits 12 px above the
# account strip's, which is the independent cross-check.
#
# Our asset is the same mark without the "beta" wordmark: 190x81 of ink, inset
# (33, 23) inside its own 256x128 rectangle. Subtracting the inset from the
# retail corner gives 105-33 and 40-23. The heights differ by 3 px because this
# is the disc's link-app logo rather than the overlay's own; scaling by 78/81
# would close that, at the cost of resampling a 256x128 bitmap.
DEFAULT_X = 72.0
DEFAULT_Y = 17.0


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


def external_image(char_id, width, height, name):
    """Scaleform's tag 254: u16 char, u16 width, u16 height, NUL-terminated name.

    Written long-form even when it would fit short, which is what all 111 of the
    file's own image tags do.
    """
    body = struct.pack("<HHH", char_id, width, height) + name.encode("ascii") + b"\0"
    return struct.pack("<HI", (TAG_EXTERNALIMAGE << 6) | 0x3F, len(body)) + body


def matrix(tx_twips, ty_twips):
    m = Bits()
    m.u(0, 1)                       # HasScale
    m.u(0, 1)                       # HasRotate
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


def define_shape(shape_id, bitmap_id, width_px, height_px):
    w, h = width_px * 20, height_px * 20
    body = bytearray(struct.pack("<H", shape_id))

    bounds = Bits()
    nb = _sbits(0, w, h)
    bounds.u(nb, 5)
    for v in (0, w, 0, h):
        bounds.s(v, nb)
    body += bounds.bytes()

    def bitmap_fill(bid):
        out = bytearray([0x43])     # clipped, non-smoothed
        out += struct.pack("<H", bid)
        m = Bits()
        m.u(1, 1)
        scale = 20 * 65536 + 20     # twips per pixel, nudged as the exporter does
        n = _sbits(scale)
        m.u(n, 5)
        m.s(scale, n)
        m.s(scale, n)
        m.u(0, 1)
        m.u(0, 5)
        out += m.bytes()
        return bytes(out)

    # A placeholder style first, then the real one, mirroring the exporter.
    body.append(2)
    body += bitmap_fill(0xFFFF)
    body += bitmap_fill(bitmap_id)
    body.append(0)                  # no line styles

    sh = Bits()
    sh.u(2, 4)                      # NumFillBits
    sh.u(0, 4)                      # NumLineBits
    for bit in (0, 0, 0, 1, 0, 1):  # StyleChange: fill1 and moveTo
        sh.u(bit, 1)
    mb = _sbits(0, w, h)
    sh.u(mb, 5)
    sh.s(w, mb)                     # start at the far corner, as char 352 does
    sh.s(h, mb)
    sh.u(2, 2)                      # fill style 2 -- the real bitmap
    for vertical, delta in ((0, -w), (1, -h), (0, w), (1, h)):
        nbits = max(2, _sbits(delta))
        sh.u(1, 1)
        sh.u(1, 1)
        sh.u(nbits - 2, 4)
        sh.u(0, 1)                  # not a general line
        sh.u(vertical, 1)
        sh.s(delta, nbits)
    sh.u(0, 6)                      # EndShapeRecord
    body += sh.bytes()
    return tag(TAG_DEFINESHAPE, bytes(body))


def sprite(char_id, inner_char):
    inner = place(inner_char, 1) + tag(TAG_SHOWFRAME, b"") + tag(TAG_END, b"")
    return tag(TAG_DEFINESPRITE, struct.pack("<HH", char_id, 1) + inner)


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


def png_size(path):
    b = open(path, "rb").read(24)
    if b[:8] != b"\x89PNG\r\n\x1a\n":
        raise SystemExit(f"{path} is not a PNG")
    return struct.unpack(">II", b[16:24])


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("src")
    ap.add_argument("dst")
    ap.add_argument("--png", required=True, help="the logo, read for its dimensions")
    ap.add_argument("--image-name", default=DEFAULT_IMAGE,
                    help="the filename the logo ships under, added to the archive")
    ap.add_argument("--carrier", default=None,
                    help="instead of adding a file, ship the art under this EXISTING image's "
                         "name and rewrite its declared size. Only needed with a gearbig that "
                         "cannot rebuild the archive's name table.")
    ap.add_argument("--x", type=float, default=DEFAULT_X)
    ap.add_argument("--y", type=float, default=DEFAULT_Y)
    ap.add_argument("--depth", type=int, default=DEFAULT_DEPTH)
    args = ap.parse_args()

    w, h = png_size(args.png)
    d = bytearray(open(args.src, "rb").read())
    declared, = struct.unpack_from("<I", d, 4)
    if declared != len(d):
        raise SystemExit(f"FileLength says {declared} but the file is {len(d)} bytes")

    carrier_at = carrier_char = None
    used_depths, last_place, highest = set(), None, 0
    want = (args.carrier.encode("ascii") + b"\0") if args.carrier else None
    for code, hdr, body, ln in walk(d):
        if want and code == TAG_EXTERNALIMAGE and d[body + 6:body + ln] == want:
            carrier_at = body
            carrier_char, = struct.unpack_from("<H", d, body)
        if code in (2, 6, 8, 20, 21, 22, 32, 35, 36, 39, 46, 84, 254):
            cid, = struct.unpack_from("<H", d, body)
            highest = max(highest, cid)
            if cid in (IMAGE_CHAR, SHAPE_CHAR, SPRITE_CHAR):
                raise SystemExit(f"character {cid} is already defined")
        elif code == TAG_PLACEOBJECT2:
            used_depths.add(struct.unpack_from("<H", d, body + 1)[0])
            last_place = body + ln
        elif code == TAG_SHOWFRAME:
            break

    if args.carrier and carrier_at is None:
        raise SystemExit(f"no external-image tag names {args.carrier}")
    if args.depth in used_depths:
        raise SystemExit(f"depth {args.depth} is already occupied")
    if last_place is None:
        raise SystemExit("no root placements found; run add_stage_placements.py first")
    if highest >= SHAPE_CHAR:
        raise SystemExit(f"character ids up to {highest} are in use")

    if args.carrier:
        ow, oh = struct.unpack_from("<HH", d, carrier_at + 2)
        struct.pack_into("<HH", d, carrier_at + 2, w, h)
        image_char = carrier_char
        head = b""
        note = f"carrier char {carrier_char}: {ow}x{oh} -> {w}x{h}  {args.carrier}"
    else:
        image_char = IMAGE_CHAR
        head = external_image(IMAGE_CHAR, w, h, args.image_name)
        note = f"image  char {IMAGE_CHAR}  {w}x{h}  {args.image_name}"

    blob = (head
            + define_shape(SHAPE_CHAR, image_char, w, h)
            + sprite(SPRITE_CHAR, SHAPE_CHAR)
            + place(SPRITE_CHAR, args.depth, args.x, args.y, INSTANCE_NAME))

    out = bytearray(d[:last_place]) + blob + bytearray(d[last_place:])
    struct.pack_into("<I", out, 4, len(out))
    open(args.dst, "wb").write(out)

    print(f"{args.src}: {len(d)} -> {args.dst}: {len(out)} bytes (+{len(blob)})")
    print(f"  {note}")
    print(f"  shape  char {SHAPE_CHAR}, sprite char {SPRITE_CHAR}")
    print(f"  placed at depth {args.depth}, ({args.x:g}, {args.y:g}), named {INSTANCE_NAME}")
    if args.carrier:
        print(f"\nremember: the build must copy the logo over Main/{args.carrier}")
    else:
        print(f"\nremember: the build must place the logo at Main/{args.image_name}")


if __name__ == "__main__":
    main()
