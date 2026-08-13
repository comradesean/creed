#!/usr/bin/env python3
"""Make a hovered list row draw its text again.

    python3 tools/feu/highlight_format.py Main.feu Main.fixed.feu

The symptom: on the rewards, actions and profile pages, hovering a row makes its
name and its unit count vanish. The row's background and its little "u" icon
still draw. Moving off restores the text.

Why. `ListItem` builds three text formats. Two are `_label.getNewTextFormat()`,
which carries the field's own size and font binding. The third is not:

    _highlightTextFormat = new TextFormat()   // no size, ever
    _highlightTextFormat.color = 16777215
    _highlightTextFormat.font  = "ArialUplayMedium"

It is the only text format in the whole file built from a bare `new TextFormat()`
without a size. Hovering applies it and the text stops rendering; rolling off
re-applies a `getNewTextFormat()`-derived format and the text comes back -- which
is the proof that `setTextFormat` itself is fine and this one object is not.

The "u" icon survives because it is a graphic, not a text field, so no format is
applied to it at all. The *number* disappears with the name because
`UplayListItem` applies this same broken format to its units field, rather than
the correctly-built `_unitHighlightTextFormat` it makes two lines earlier and
then never uses.

Two readings of the underlying fault were left open: that the missing size is
fatal, or that naming any font is fatal because the font is an external asset
with no glyph table in the SWF. Repointing the name alone was tried, on the
console, and changed nothing. This patch is deliberately immune to which is
right: it takes the format from the field, and drops the font assignment.

The result is the row's own font in white, which is what the retail video shows,
rather than the designers' heavier weight -- that weight does not exist in any
file the overlay ships.

**Nothing changes length.** The rewritten window is the same 55 bytes, so no
jump, no function codesize, no tag and no file length moves. Both sites are
found by pattern rather than by offset, and each pattern is unique in the file.
"""
import sys

# --- ListItem: build the highlight format from the field, and drop the font ---
#
# 96 0f 00 …            _highlightTextFormat = new TextFormat()
# 96 04 00 … 07 ffffff  .color = 16777215
# 96 04 00 … 08 22 08 23 .font = <name>
LIST_ITEM_OLD = bytes.fromhex(
    "96 0f 00 04 01 08 20 06 00 00 00 00 00 00 00 00 08 21 40 4f"
    "96 04 00 04 01 08 20 4e 96 07 00 08 1f 07 ff ff ff 00 4f"
    "96 04 00 04 01 08 20 4e 96 04 00 08 22 08 23 4f".replace(" ", "")
)

# _highlightTextFormat = _label.getNewTextFormat()  -- byte for byte the
# _selectedTextFormat statement that sits just above it, with its one constant
# index changed from c30 to c32, so every name it needs is already in the pool.
_FROM_FIELD = bytes.fromhex(
    "96 11 00 04 01 08 20 06 00 00 00 00 00 00 00 00 04 01 08 18 4e"
    "96 02 00 08 1d 52 4f".replace(" ", "")
)
# .color = 16777215, unchanged from the original.
_COLOUR = bytes.fromhex("96 04 00 04 01 08 20 4e 96 07 00 08 1f 07 ff ff ff 00 4f".replace(" ", ""))
# Jump over the slack the shorter code leaves, so the dead bytes never execute.
_SLACK = bytes.fromhex("99 02 00 03 00 17 17 17".replace(" ", ""))

LIST_ITEM_NEW = _FROM_FIELD + _COLOUR + _SLACK

# --- UplayListItem: point the units field at the format built for it ---
#
# The push of c32 '_highlightTextFormat' becomes c17 '_unitHighlightTextFormat',
# which is derived from units_txt and so keeps the count at its authored size
# and right alignment instead of inheriting the label's.
UNITS_OLD = bytes.fromhex(
    "96 04 00 04 01 08 20 4e 96 09 00 07 01 00 00 00 04 01 08 06 4e"
    "96 02 00 08 0f 4e 96 02 00 08 22 52 17".replace(" ", "")
)
UNITS_NEW = bytearray(UNITS_OLD)
UNITS_NEW[6] = 0x11  # c32 -> c17
UNITS_NEW = bytes(UNITS_NEW)


def one(d, old, new, what):
    """Replace the single occurrence of old, or explain why it cannot."""
    if len(old) != len(new):
        raise SystemExit(f"{what}: replacement is {len(new)} bytes, not {len(old)}")
    found = d.count(old)
    if found == 0:
        if d.count(new):
            raise SystemExit(f"{what}: already patched")
        raise SystemExit(f"{what}: not found -- is this the build this was read from?")
    if found > 1:
        raise SystemExit(f"{what}: {found} matches, expected exactly one")
    at = d.find(old)
    print(f"  {what}: {len(old)} bytes at 0x{at:06X}")
    return d.replace(old, new, 1)


def fix(d):
    if d[:4] != b"UEF\x08":
        raise SystemExit("not a .feu container")
    before = len(d)
    d = one(d, LIST_ITEM_OLD, LIST_ITEM_NEW, "ListItem highlight format")
    d = one(d, UNITS_OLD, UNITS_NEW, "UplayListItem units format")
    if len(d) != before:
        raise SystemExit(f"length changed by {len(d) - before}; it must not")
    print(f"  size unchanged at {len(d)} bytes, so no length field moves")
    return d


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("usage: highlight_format.py <in.feu> <out.feu>")
    with open(sys.argv[1], "rb") as f:
        src = f.read()
    with open(sys.argv[2], "wb") as f:
        f.write(fix(src))
