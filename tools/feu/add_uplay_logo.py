#!/usr/bin/env python3
"""Put the Uplay logo back in the corner of the carousel.

    python3 tools/feu/add_uplay_logo.py Main.feu Main.logo.feu [--x 40] [--y 24] [--depth 10]

Why this exists. `UplayContext.mapInjections` maps `_contextView.uPlayLogo` into
the injection point `uplayIconContainer`, and `uplay.ui.components.UplayIcon`
consumes it -- but the sprite is not on the stage and, unlike `avatarPanelView`,
is not exported under any character either. The 2024 sunset repackaging removed
the art, not just the placement, so `add_stage_placements.py` cannot bring it
back: there is nothing to place.

`UplayIcon` attaches no art of its own. All it does is take the container and
wire `onRelease` to navigate home, so whatever is placed *is* the logo.

What makes this cheap. This build does not embed its bitmaps. It references them
by filename through Scaleform's external-image tag, **254**, whose body is:

    u16 characterId, u16 width, u16 height, NUL-terminated filename

with 107 loose PNGs sitting beside the .feu in the archive under `Main/Bitmaps/`.
So restoring the logo needs no shape authoring and no image embedding -- one tag
naming a file, a one-frame sprite to hold it, and a placement.

The art is Ubisoft's own, taken from the disc rather than invented:
`UPlayBrowserMedia.ubf` entry `media/UplayLinkApp/Uplay_uplay_logo_MapDesc.png`,
256x128. The blue "Uplay beta" wordmark from the loading screen is a different
thing -- `StartLoadingPage/Bitmaps/` holds it as separate 20x20 and 64x64 layers
that are composed and animated in code, which would have to be reinvented.

Character ids 904, 905 and 906 are used; 903 is the highest the file defines.
"""
import argparse
import os
import struct
import sys

IMAGE_CHAR = 904
SHAPE_CHAR = 905
SPRITE_CHAR = 906
IMAGE_NAME = "Bitmaps/uplay_logo.png"
INSTANCE_NAME = "uPlayLogo"

TAG_END = 0
TAG_SHOWFRAME = 1
TAG_DEFINESHAPE = 2
TAG_PLACEOBJECT2 = 26
TAG_DEFINESPRITE = 39
TAG_EXTERNALIMAGE = 254

# Depth 10 puts the logo above `carouselContainer` (9) and below `pagePanel`
# (11), so it sits over the carousel it belongs to and a page drawn on top of it
# covers it. The account strip is at 8, behind the carousel; this is chrome and
# goes in front.
DEFAULT_DEPTH = 10
DEFAULT_X = 40.0
DEFAULT_Y = 24.0


def tag(code, body):
    if len(body) >= 0x3F:
        return struct.pack("<HI", (code << 6) | 0x3F, len(body)) + body
    return struct.pack("<H", (code << 6) | len(body)) + body


def external_image(char_id, width, height, name):
    body = struct.pack("<HHH", char_id, width, height) + name.encode("ascii") + b"\0"
    # The tag is written long-form even when it would fit short, which is what
    # every one of the file's own 100-odd image tags does.
    return struct.pack("<HI", (TAG_EXTERNALIMAGE << 6) | 0x3F, len(body)) + body


def matrix(tx_twips, ty_twips):
    """No scale, no rotation, just a translation, byte-aligned."""
    bits = [0, 0]  # HasScale, HasRotate

    def signed_bits(*vs):
        n = 1
        while any(not (-(1 << (n - 1)) <= v <= (1 << (n - 1)) - 1) for v in vs):
            n += 1
        return n

    n = signed_bits(tx_twips, ty_twips)
    for v in (n, tx_twips & ((1 << n) - 1), ty_twips & ((1 << n) - 1)):
        pass
    bits += [(n >> i) & 1 for i in range(4, -1, -1)]
    for v in (tx_twips, ty_twips):
        v &= (1 << n) - 1
        bits += [(v >> i) & 1 for i in range(n - 1, -1, -1)]
    out = bytearray()
    for i in range(0, len(bits), 8):
        chunk = bits[i:i + 8] + [0] * (8 - len(bits[i:i + 8]))
        b = 0
        for bit in chunk:
            b = (b << 1) | bit
        out.append(b)
    return bytes(out)


def scaled_matrix(tx_twips, ty_twips, scale):
    """Translation plus a uniform scale, for the diagnostic control."""
    m = Bits()
    fixed = int(round(scale * 65536))
    m.u(1, 1)
    n = _sbits(fixed)
    m.u(n, 5)
    m.s(fixed, n)
    m.s(fixed, n)
    m.u(0, 1)
    n2 = _sbits(tx_twips, ty_twips)
    m.u(n2, 5)
    m.s(tx_twips, n2)
    m.s(ty_twips, n2)
    return m.bytes()


def place(char_id, depth, x_px=0.0, y_px=0.0, name=None, scale=None):
    flags = 0x02 | 0x04 | (0x20 if name else 0)
    body = bytearray([flags])
    body += struct.pack("<H", depth)
    body += struct.pack("<H", char_id)
    if scale is None:
        body += matrix(int(round(x_px * 20)), int(round(y_px * 20)))
    else:
        body += scaled_matrix(int(round(x_px * 20)), int(round(y_px * 20)), scale)
    if name:
        body += name.encode("ascii") + b"\0"
    return tag(TAG_PLACEOBJECT2, bytes(body))


class Bits:
    def __init__(self):
        self.b = []

    def u(self, v, n):
        self.b += [(v >> i) & 1 for i in range(n - 1, -1, -1)]

    def s(self, v, n):
        self.u(v & ((1 << n) - 1), n)

    def align(self):
        while len(self.b) % 8:
            self.b.append(0)

    def bytes(self):
        self.align()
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


def define_shape(shape_id, bitmap_id, width_px, height_px):
    """A rectangle filled with a bitmap, exactly as this file does it elsewhere.

    An external image is not a display object. Every one of the file's own image
    characters is consumed by a DefineShape carrying a **type 0x43** fill --
    clipped, non-smoothed -- that names the image and scales it by 20, twips per
    pixel, so the bitmap covers the rectangle one-to-one. Placing the image
    character directly draws nothing, which is exactly what happened the first
    time this was tried.
    """
    w, h = width_px * 20, height_px * 20

    body = bytearray(struct.pack("<H", shape_id))

    bounds = Bits()
    nb = _sbits(0, w, h)
    bounds.u(nb, 5)
    for v in (0, w, 0, h):
        bounds.s(v, nb)
    body += bounds.bytes()

    # Two fill styles, because that is what this file's own image shapes carry:
    # a placeholder naming bitmap 0xFFFF, then the real one. A single style is
    # legal SWF and did not draw, so the exporter's shape is mirrored exactly
    # rather than reasoned about.
    def bitmap_fill(bid):
        out = bytearray([0x43])
        out += struct.pack("<H", bid)
        m = Bits()
        m.u(1, 1)                   # HasScale
        # Twips per pixel, nudged by one part in 65536 exactly as the exporter
        # does, so the bitmap covers the rectangle with no seam.
        scale = 20 * 65536 + 20
        n = _sbits(scale)
        m.u(n, 5)
        m.s(scale, n)
        m.s(scale, n)
        m.u(0, 1)                   # HasRotate
        m.u(0, 5)                   # translate, zero bits
        out += m.bytes()
        return bytes(out)

    body.append(2)
    body += bitmap_fill(0xFFFF)
    body += bitmap_fill(bitmap_id)

    body.append(0)                  # no line styles

    sh = Bits()
    sh.u(2, 4)                      # NumFillBits
    sh.u(0, 4)                      # NumLineBits

    # StyleChangeRecord: start at the far corner and select the real fill.
    #
    # **The traversal direction matters and this is where the first attempts
    # failed.** `fill1` is the fill on one side of the path, so a rectangle
    # wound the other way puts the bitmap on the outside of its own outline and
    # draws nothing at all -- a correct, well-formed, invisible shape. The order
    # below is the exporter's own, read back out of char 352: begin at (w, h)
    # and go left, up, right, down.
    sh.u(0, 1)                      # not an edge
    sh.u(0, 1)                      # StateNewStyles
    sh.u(0, 1)                      # StateLineStyle
    sh.u(1, 1)                      # StateFillStyle1
    sh.u(0, 1)                      # StateFillStyle0
    sh.u(1, 1)                      # StateMoveTo
    mb = _sbits(0, w, h)
    sh.u(mb, 5)
    sh.s(w, mb)
    sh.s(h, mb)
    sh.u(2, 2)                      # fill style index 2 -- the real bitmap

    # Four straight edges, written as horizontal and vertical records exactly as
    # the exporter does rather than as general lines.
    for vertical, delta in ((0, -w), (1, -h), (0, w), (1, h)):
        nbits = max(2, _sbits(delta))
        sh.u(1, 1)                  # edge
        sh.u(1, 1)                  # straight
        sh.u(nbits - 2, 4)
        sh.u(0, 1)                  # not a general line
        sh.u(vertical, 1)           # 0 horizontal, 1 vertical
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
    w, h = struct.unpack(">II", b[16:24])
    return w, h


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("src")
    ap.add_argument("dst")
    ap.add_argument("--png", required=True, help="the logo PNG, so its size can be read")
    ap.add_argument("--x", type=float, default=DEFAULT_X)
    ap.add_argument("--y", type=float, default=DEFAULT_Y)
    ap.add_argument("--depth", type=int, default=DEFAULT_DEPTH)
    ap.add_argument("--carrier", default=None,
                    help="an EXISTING image filename in the package to carry our art instead of "
                         "adding a new one. Its tag-254 dimensions are rewritten in place (same "
                         "length, so no offsets move) and a second copy of the logo is placed as "
                         "probeCarrier. Tests whether only pre-existing files are reachable.")
    ap.add_argument("--image-name", default=None,
                    help="override the filename the image tag points at. Naming a file that "
                         "already loads (e.g. Bitmaps/unitsIcon2.png) tests whether a NEW image "
                         "character works at all, separately from whether our PNG is readable.")
    ap.add_argument("--diagnose", action="store_true",
                    help="place three extra probes that isolate why a logo will not draw: "
                         "my shape+sprite pipeline driven by Ubisoft's own known-loading image, "
                         "my shape placed bare without the sprite, and my sprite higher up.")
    ap.add_argument("--control", action="store_true",
                    help="also place Ubisoft's own image shape (char 352, the splash) at "
                         "one fifth size just below the logo. A diagnostic: if the control "
                         "draws and the logo does not, the fault is in the generated shape "
                         "and not in the placement.")
    args = ap.parse_args()

    w, h = png_size(args.png)
    image_name = args.image_name or IMAGE_NAME
    if args.image_name:
        # The probe file has its own dimensions; the tag must declare them.
        import re as _re
        alt = _re.sub(r"^Bitmaps/", "", args.image_name)
        for cand in (os.path.join(os.path.dirname(args.png), alt), alt):
            if os.path.exists(cand):
                w, h = png_size(cand)
                break
    d = bytearray(open(args.src, "rb").read())
    declared, = struct.unpack_from("<I", d, 4)
    if declared != len(d):
        raise SystemExit(f"FileLength says {declared} but the file is {len(d)} bytes")

    # Refuse if either character id is already taken, or the depth is occupied.
    used_depths, last_place, highest = set(), None, 0
    for code, hdr, body, ln in walk(d):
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

    if args.depth in used_depths:
        raise SystemExit(f"depth {args.depth} is already occupied by a root placement")
    if last_place is None:
        raise SystemExit("no root placements found; run add_stage_placements.py first")
    if highest >= IMAGE_CHAR:
        raise SystemExit(f"character ids up to {highest} are in use; pick higher ids")

    # Definitions must precede the placement that uses them, and tags inside a
    # frame are processed in order, so all three go in together at the end of
    # the root placement run.
    blob = (external_image(IMAGE_CHAR, w, h, image_name)
            + define_shape(SHAPE_CHAR, IMAGE_CHAR, w, h)
            + sprite(SPRITE_CHAR, SHAPE_CHAR)
            + place(SPRITE_CHAR, args.depth, args.x, args.y, INSTANCE_NAME))

    if args.diagnose:
        # A: my shape and my sprite, but Ubisoft's image (char 351, which is
        #    old_gen_redirect.png and provably loads). Draws => the pipeline is
        #    sound and the fault is our image or its filename.
        blob += define_shape(907, 351, 1280, 720)
        blob += sprite(908, 907)
        blob += place(908, args.depth + 2, args.x, args.y + 150, "probeImage", scale=0.2)
        # B: our own shape placed bare, with no sprite around it. Draws => the
        #    sprite wrapper is the fault.
        blob += place(SHAPE_CHAR, args.depth + 4, args.x, args.y + 300, "probeBare")
        # C: our sprite again, well above everything. Draws => depth was it.
        blob += place(SPRITE_CHAR, 18, args.x + 300, args.y, "probeHigh")

    if args.control:
        blob += place(352, args.depth + 2, args.x, args.y + 160, "logoControl", scale=0.2)

    if args.carrier:
        # Repoint the carrier's declared size to our art, in place.
        want = args.carrier.encode("ascii") + b"\0"
        found = None
        for code, hdr, body, ln in walk(d):
            if code == TAG_EXTERNALIMAGE and d[body + 6:body + ln] == want:
                found = body
                break
        if found is None:
            raise SystemExit(f"no image tag names {args.carrier}")
        carrier_char, ow, oh = struct.unpack_from("<HHH", d, found)
        struct.pack_into("<HH", d, found + 2, w, h)
        print(f"  carrier char {carrier_char}: {ow}x{oh} -> {w}x{h}  {args.carrier}")
        blob += define_shape(909, carrier_char, w, h)
        blob += sprite(910, 909)
        blob += place(910, args.depth + 2, args.x, args.y + 150, "probeCarrier")

    out = bytearray(d[:last_place]) + blob + bytearray(d[last_place:])
    struct.pack_into("<I", out, 4, len(out))
    open(args.dst, "wb").write(out)

    print(f"{args.src}: {len(d)} -> {args.dst}: {len(out)} bytes (+{len(blob)})")
    print(f"  image  char {IMAGE_CHAR}  {w}x{h}  {image_name}")
    print(f"  shape  char {SHAPE_CHAR}  bitmap fill referencing {IMAGE_CHAR}")
    print(f"  sprite char {SPRITE_CHAR}")
    print(f"  placed at depth {args.depth}, ({args.x:g}, {args.y:g}), named {INSTANCE_NAME}")
    print(f"\nremember: copy the PNG into the package as Main/{IMAGE_NAME}")
    print("and add a <File Size=...> line for it to Main.pkg.")


if __name__ == "__main__":
    main()
