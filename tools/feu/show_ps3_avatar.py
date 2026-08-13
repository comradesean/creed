#!/usr/bin/env python3
"""Stop Main.feu from hiding the account strip's avatar on PS3.

    python3 tools/feu/show_ps3_avatar.py Main.feu Main.avatar.feu

Why this exists. The overlay resolves the player's avatar perfectly well on PS3
-- the identifier comes from the bootstrap, `IconCollection` looks it up in
`Games/Common/iconList.xml`, and the art is still on Ubisoft's content host --
and then five `if (platform != "PS3")` guards throw the result away:

    AvatarPanelMediator._onCarouselReady   skips __set__icon and __set__progress
    AvatarPanelMediator._onAvatarUpdate    skips __set__icon after a change
    AvatarPanel.appear                     skips the imageContainer fade-in,
                                           and skips showQuote()
    ProfileDetailPage._setupAvatar         skips the large avatar on the
                                           profile page
    ChangeQuotePage._setupAvatar           skips it beside the quote editor

**This whole edit is optional.** Everything else done to this package repairs
what the 2024 sunset repackaging deleted. This one overrides a decision Ubisoft
made deliberately: the console shipped without a Uplay avatar, suppressed in two
independent ways -- these guards, and `platforms="pc,xbox360"` on the Change Icon
menu entry, the only use of that attribute in the file. Video of the retail
overlay agrees. Skipping it leaves the authentic PS3 strip: name, current game,
quote and unit balance, no picture.

The first is why no picture ever appears; `appear` has already set
`imageContainer._y = 100; _alpha = 0` unconditionally, so even a loaded image
would sit invisible and 156 px out of place. The second is why choosing a new
icon would not refresh it. The third also explains a smaller oddity: on PS3 the
quote does not fade in with the rest of the strip but waits for the first page
navigation, because `showQuote()` is on the far side of the same branch.

Whatever the reason was -- the Xbox build showed a console persona where PS3 and
PC show a Uplay icon, so this may be a decision that outlived its cause -- the
data is present and the drawing is suppressed.

How the patch works. Each guard compiles to `Equals2; Not; Not; If <rel16>`,
where the branch is taken when the platform *is* PS3 and jumps over the work.
Setting the branch offset to zero makes `If` pop its value and fall through to
the very next instruction, so the guarded calls always run. Two bytes per site,
**no change in length**, so no tag, `FileLength` or manifest fix-up is needed.

The sites are found by their exact byte signature rather than by offset, because
`add_stage_placements.py` inserts earlier in the file and would move them. The
expected number of matches is asserted: this refuses to run rather than patch
something it does not recognise.
"""
import struct
import sys

# Each entry is (what it controls, the exact byte run, how many are expected).
#
# The run is: Push constant8 <index>, Equals2, Not, Not, If <rel16>. The constant
# index is the pool slot holding "PS3" and differs between the two classes, which
# is why the signatures are not identical.
GATES = [
    (
        "AvatarPanelMediator -- the icon on load, and again after a change",
        bytes.fromhex("960200083e4912129d02003100"),
        2,
    ),
    (
        "AvatarPanel.appear -- the image fade-in, and showQuote()",
        bytes.fromhex("96020008834912129d02007400"),
        1,
    ),
    (
        "ProfileDetailPage._setupAvatar -- the avatar on the profile page",
        bytes.fromhex("960200083e4912129d02009900"),
        1,
    ),
    (
        "ChangeQuotePage._setupAvatar -- the avatar beside the quote editor",
        bytes.fromhex("96020008534912129d02009900"),
        1,
    ),
]

# Offset of the rel16 within each signature, and its width.
REL_AT = 11


def main():
    if len(sys.argv) != 3:
        raise SystemExit(f"usage: {sys.argv[0]} <in.feu> <out.feu>")
    src, dst = sys.argv[1], sys.argv[2]

    d = bytearray(open(src, "rb").read())
    declared, = struct.unpack_from("<I", d, 4)
    if declared != len(d):
        raise SystemExit(f"FileLength says {declared} but the file is {len(d)} bytes")

    patched = 0
    for label, sig, expected in GATES:
        found = []
        i = d.find(sig)
        while i >= 0:
            found.append(i)
            i = d.find(sig, i + 1)

        if len(found) != expected:
            raise SystemExit(
                f"expected {expected} site(s) for {label}, found {len(found)}; "
                "refusing to patch a file this was not written against"
            )

        for off in found:
            rel_off = off + REL_AT
            rel, = struct.unpack_from("<h", d, rel_off)
            struct.pack_into("<h", d, rel_off, 0)
            print(f"  0x{off + REL_AT - 3:06X}  If {rel:+} -> 0  {label}")
            patched += 1

    if struct.unpack_from("<I", d, 4)[0] != len(d):
        raise SystemExit("length changed; that should be impossible here")

    open(dst, "wb").write(d)
    print(f"\n{src} -> {dst}: {patched} branches neutralised, {len(d)} bytes (unchanged)")


if __name__ == "__main__":
    main()
