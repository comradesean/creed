"""The edits of the overlay's page, `Main/Main.feu` in its package.

Ubisoft's last package, of 2024, shows a picture that sends the player to a website, and nothing
else. The program is all still in the page, but calls and pictures that it needs were taken out.
Six edits put them back. docs/uplay-package.md tells how each was found and what it does on the
screen, and docs/mainfeu-map.md what the page consists of.

An address is an offset in the original page of 710,244 bytes, unless it says otherwise. The code
in the page is the bytecode of ActionScript 2. Each edit checks what it replaces, so that another
page is refused and not damaged.
"""

import re
import struct
from bisect import bisect_right
from collections.abc import Mapping
from dataclasses import dataclass

from acb.formats.swf import (
    TWIPS,
    BadSwf,
    BitWriter,
    Code,
    Placement,
    define_external_image,
    define_sprite,
    defined_character,
    place,
    read_placement,
    signed_width,
    tag,
    tags,
    with_file_size,
)


class PageError(ValueError):
    """Not the page that the edits were made for. The message says where it differs, in one line."""


def edit_page(page: bytes, logo_size: tuple[int, int]) -> bytes:
    """The page with all six edits. `logo_size` is that of `Main/Bitmaps/uplay_logo.png`.

    Raises `PageError` for any other page than the original.
    """
    try:
        page = restore_bootstrap(page)
        page = highlight_format(page)
        page = add_stage_placements(page)
        page = show_ps3_avatar(page)
        page = add_uplay_logo(page, logo_size)
        return add_bottom_bar(page)
    except BadSwf as error:
        raise PageError(str(error)) from None


def _replace(page: bytes, old: bytes, new: bytes, what: str, count: int = 1) -> bytes:
    """Replaces code by code of the same length, so that no size and no jump changes."""
    assert len(old) == len(new)
    if (found := page.count(old)) != count:
        raise PageError(f"{what}: found {found} times and not {count}")
    return page.replace(old, new)


# The names that a block of code uses by number


def _pool(page: bytes, offset: int) -> list[str] | None:
    """The names of the ConstantPool at `offset`, or `None` if there is none."""
    if page[offset : offset + 1] != b"\x88" or offset + 5 > len(page):
        return None
    length, count = struct.unpack_from("<HH", page, offset + 1)
    end = offset + 3 + length
    if length < 4 or not count or end > len(page):
        return None
    names = page[offset + 5 : end].split(b"\0")
    if len(names) != count + 1 or names[-1]:
        return None
    return [name.decode("latin-1") for name in names[:-1]]


def _pools(page: bytes) -> dict[int, list[str]]:
    """All of them by offset, ascending."""
    found = ((match.start(), _pool(page, match.start())) for match in re.finditer(b"\x88", page))
    return {offset: names for offset, names in found if names is not None}


# 1. The calls that start the overlay
#
# `UplayContext.startup()` maps 13 events to commands, while `ReturnToGameCommand._unmapEvents`
# undoes 24. So 13 mappings were cut, and the start ends after `RetrieveIconListCommand`: nothing
# listens to its ICON_LIST_RETRIEVED. `ConfigureCarouselCommand`, four links further, is the only
# code that hides the splash screen.
#
# The mappings below are those of `_unmapEvents`, which was left whole. Only the last value of each
# is inferred, because `unmapEvent` does not take it: whether the mapping ends after one event. The
# 13 that are left have it for what happens once. A wrong one would show as a feature that works
# exactly once.

_ORIGINAL_SIZE = 710_244
_INIT_TAG = 0x131E3  # the DoInitAction with the class UplayContext
_INIT_SIZE = 0x131E5
_INIT_POOL = 0x131EB
_GUARD = 0x13B36  # an If that jumps over the class when it is there already
_STARTUP = 0x147D8  # the DefineFunction2 of startup()
_STARTUP_SIZE = 0x147E1
_SPLICE = 0x14D65  # after the last mapping, before dispatchEvent(ContextEvent.STARTUP)

# The numbers in the pool at _INIT_POOL. The pool is not changed: a name that it lacks is pushed
# as text, which keeps the edit to one place.
_POOLED = {
    "uplay": 0x01,
    "controller": 0x12,
    "navigation": 0x47,
    "bootstrap": 0x7B,
    "__get__commandMap": 0x7E,
    "mapEvent": 0x7F,
    "events": 0x80,
    "BootstrapEvent": 0x81,
    "application": 0x8D,
}

# Event class, event, package of the command, command, whether it ends after one event.
_MAPPINGS = (
    ("BootstrapEvent", "ICON_LIST_RETRIEVED", "bootstrap", "CallGlobalServiceCommand", True),
    ("BootstrapEvent", "GLOBAL_SERVICE_RETRIEVED", "bootstrap", "RetrieveHelpRootCommand", True),
    ("BootstrapEvent", "HELP_SERVICE_RETRIEVED", "bootstrap", "ConfigureViewsCommand", True),
    ("BootstrapEvent", "VIEWS_CONFIGURED", "bootstrap", "ConfigureCarouselCommand", True),
    ("UpdateEvent", "CHANGE_QUOTE", "navigation", "EditUserProfileCommand", False),
    ("UpdateEvent", "CHANGE_AVATAR", "navigation", "EditUserProfileCommand", False),
    ("UpdateEvent", "CHANGE_EMAIL_PASS", "navigation", "EditUserInfoCommand", False),
    ("UpdateEvent", "CHANGE_USER_INFO", "navigation", "EditUserInfoCommand", False),
    ("UpdateEvent", "CHANGE_OPTIN", "navigation", "EditUserInfoCommand", False),
    ("UpdateEvent", "UPDATE_PS3_REWARD_STATUS", "navigation", "UpdatePS3RewardCommand", False),
    ("UpdateEvent", "BUY_REWARD", "navigation", "BuyRewardCommand", False),
    ("UpdateEvent", "DOWNLOAD_REWARD", "navigation", "DownloadRewardCommand", False),
    ("TrackingEvent", "TRACKING_ACTION", "application", "TrackingCommand", False),
)

_GET_VARIABLE, _GET_MEMBER, _CALL_METHOD, _POP = b"\x1c", b"\x4e", b"\x52", b"\x17"


def restore_bootstrap(page: bytes) -> bytes:
    """Adds the 13 mappings that startup() lacks."""
    if len(page) != _ORIGINAL_SIZE:
        raise PageError(f"it has {len(page)} bytes and not {_ORIGINAL_SIZE}")
    # The sizes and the jump that span the place of the new code are among it.
    for offset, layout, *expected in (
        (0, "<4sI", b"UEF\x08", _ORIGINAL_SIZE),
        (_INIT_TAG, "<HI", Code.DO_INIT_ACTION * 64 + 0x3F, 7199),
        (_GUARD, "<BHh", 0x9D, 2, 4811),
        (_STARTUP, "<B", 0x8E),
        (_STARTUP_SIZE, "<H", 1483),
        (_SPLICE - 1, "<B5s", _POP[0], _push_name("uplay")),
    ):
        if list(struct.unpack_from(layout, page, offset)) != expected:
            raise PageError(f"what is at {offset:#x} is not as in the original")
    names = _pool(page, _INIT_POOL) or []
    for name, number in _POOLED.items():
        if names[number : number + 1] != [name]:
            raise PageError(f"name {number} at {_INIT_POOL:#x} is not {name}")

    added = b"".join(_map_event(*mapping) for mapping in _MAPPINGS)
    changed = bytearray(page)
    for offset, layout, before in (
        (_INIT_SIZE, "<I", 7199),
        (_GUARD + 3, "<h", 4811),
        (_STARTUP_SIZE, "<H", 1483),
    ):
        struct.pack_into(layout, changed, offset, before + len(added))
    changed[_SPLICE:_SPLICE] = added
    return with_file_size(bytes(changed))


def _push_name(name: str) -> bytes:
    if name in _POOLED:
        return bytes((0x96, 2, 0, 0x08, _POOLED[name]))
    text = name.encode("ascii") + b"\0"
    return struct.pack("<BHB", 0x96, len(text) + 1, 0) + text


def _map_event(event_class: str, event: str, package: str, command: str, only_once: bool) -> bytes:
    """One mapping, as the 13 others are written. The last argument is pushed first, and the stack
    is afterwards as it was before."""

    def member_of_uplay(*path: str) -> bytes:
        members = b"".join(_push_name(name) + _GET_MEMBER for name in path)
        return _GET_VARIABLE + members

    uplay = _push_name("uplay")
    return b"".join(
        (
            bytes((0x96, 4, 0, 0x05, only_once, 0x08, _POOLED["uplay"])),
            member_of_uplay("events", event_class),
            uplay,
            member_of_uplay("controller", package, command),
            uplay,
            member_of_uplay("events", event_class, event),
            # The number of arguments of mapEvent, 4, waits below the call that gets the map,
            # which has none (a double 0) and is made on register 1, `this`.
            struct.pack("<BHBiBdBB", 0x96, 18, 0x07, 4, 0x06, 0.0, 0x04, 1),
            bytes((0x08, _POOLED["__get__commandMap"])),
            _CALL_METHOD,
            _push_name("mapEvent") + _CALL_METHOD,
            _POP,
        )
    )


# 2. The text of the row under the cursor
#
# `ListItem` makes its format for that row with `new TextFormat()` and names a font,
# "ArialUplayMedium", which no file registers. Naming any font leaves the text blank. The console
# showed that: without the font the name of a row was drawn, while the number of units beside it,
# whose format still named the font, was not. So every such assignment is taken out. The row then
# has its own font in white. The heavier font that was meant is in no file of the overlay.
#
# All of it is found by its code, which occurs once in the page, and keeps its length.

# _highlightTextFormat = new TextFormat(); .color = 0xFFFFFF; .font = "ArialUplayMedium"
_ROW_FORMAT = bytes.fromhex(
    "960f00 0401 0820 060000000000000000 0821 40 4f"
    "960400 0401 0820 4e 960700 081f 07ffffff00 4f"
    "960400 0401 0820 4e 960400 0822 0823 4f"
)
# _highlightTextFormat = _label.getNewTextFormat(), as the statement above it does for another
# format; .color as before; and a jump over the 3 bytes that are left.
_ROW_FORMAT_OF_LABEL = bytes.fromhex(
    "961100 0401 0820 060000000000000000 0401 0818 4e 960200 081d 52 4f"
    "960400 0401 0820 4e 960700 081f 07ffffff00 4f"
    "990200 0300 171717"
)
# `UplayListItem` gives the number of units the format of the name, name 0x20. It has made one for
# the units, name 0x11 _unitHighlightTextFormat, and never uses it.
_UNITS_FORMAT = (
    "960400 0401 08{} 4e 960900 0701000000 0401 0806 4e 960200 080f 4e 960200 0822 52 17"
)

# <format>.font = <name>, by the numbers of both names
_FONT_ASSIGNMENT = re.compile(rb"\x96\x04\x00\x04.\x08.\x4e\x96\x04\x00\x08(.)\x08.\x4f", re.DOTALL)
# A jump over the other 11 of its 16 bytes.
_NO_ASSIGNMENT = bytes.fromhex("990200 0b00") + _POP * 11


def highlight_format(page: bytes) -> bytes:
    """Lets the row under the cursor show its text."""
    page = _replace(page, _ROW_FORMAT, _ROW_FORMAT_OF_LABEL, "the format of a row")
    before, after = (bytes.fromhex(_UNITS_FORMAT.format(name)) for name in ("20", "11"))
    page = _replace(page, before, after, "the format of a row's units")

    pools = _pools(page)
    offsets = list(pools)
    changed = bytearray(page)
    dropped = 0
    for match in _FONT_ASSIGNMENT.finditer(page):
        # Numbers mean the names of the last pool before them.
        before_it = bisect_right(offsets, match.start())
        names = pools[offsets[before_it - 1]] if before_it else []
        if names[match[1][0] : match[1][0] + 1] == ["font"]:
            changed[match.start() : match.end()] = _NO_ASSIGNMENT
            dropped += 1
    # The number of units of a row, the rows of the history, and the buttons of a reward's page.
    if dropped != 3:
        raise PageError(f"other assignments of a font: found {dropped} times and not 3")
    return bytes(changed)


# What stands on the stage


@dataclass(frozen=True, slots=True)
class _Stage:
    """The first frame of the page."""

    placements: list[Placement]
    end: int  # of the last placement
    characters: Mapping[int, int]  # the code of the tag that defines each


def _stage(page: bytes) -> _Stage:
    placements = []
    characters = {}
    end = 0
    for found in tags(page):
        if found.code == Code.SHOW_FRAME:
            break
        if found.code == Code.PLACE_OBJECT_2:
            placements.append(read_placement(page, found))
            end = found.end
        elif (character := defined_character(page, found)) is not None:
            characters[character] = found.code
    if not end:
        raise PageError("nothing is placed in its first frame")
    return _Stage(placements, end, characters)


def _add_to_stage(page: bytes, stage: _Stage, added: bytes) -> bytes:
    """Puts tags behind the last placement. The order on the screen is that of the depths."""
    return with_file_size(page[: stage.end] + added + page[stage.end :])


def _require_free(stage: _Stage, first_character: int, depth: int) -> None:
    """The numbers from `first_character` on, and the depth, must not be in use."""
    if (highest := max(stage.characters, default=0)) >= first_character:
        raise PageError(f"character {highest} is there already")
    if any(placement.depth == depth for placement in stage.placements):
        raise PageError(f"something is at depth {depth} already")


# 3. The player's name, game, quote and units in the upper right
#
# The page has this panel, character 593, and exports it, but does not place it.
# `UplayContext.mapInjections` looks for it on the stage by its name. Without it all that
# `AvatarPanel` writes is lost, without an error.
#
# Two other names that `mapInjections` looks for are missing on the stage too, bottomNavigationView
# and uPlayLogo. No character of the page has them, so edits 5 and 6 make them.

_STAGE = [
    Placement(1, 633, None),
    Placement(3, 630, None),
    Placement(5, 627, None),
    Placement(7, 637, "bgView"),
    Placement(9, 278, "carouselContainer"),
    Placement(11, 624, "pagePanel"),
    Placement(19, 278, "Splash"),
]
_PANEL = 593
# Behind the carousel. At 13, a gap that looks as if it were left by the panel, the console drew
# it over the carousel.
_PANEL_DEPTH = 8
# Measured, as the original tag is lost and only x is set by the code. In a video of the overlay
# as it was sold, on 1280 x 720, the panel's plate ends at 150.0 and a card of the carousel begins
# at 167.0. At y = 70 ours had 174.6 and 177.7, a gap of 3.1 and not 17.0. That is 14 too low. The
# gap counts, because our whole carousel is some 11 pixels lower.
_PANEL_Y = 56


def add_stage_placements(page: bytes) -> bytes:
    """Places the panel of the player."""
    stage = _stage(page)
    if stage.placements != _STAGE:
        raise PageError("other things are on its stage")
    if stage.characters.get(_PANEL) != Code.DEFINE_SPRITE:
        raise PageError(f"character {_PANEL} is no sprite")
    panel = place(_PANEL, _PANEL_DEPTH, y=_PANEL_Y, name="avatarPanelView")
    return _add_to_stage(page, stage, panel)


# 4. The player's picture
#
# The overlay finds the picture on a PS3 too, and then does not show it: `if (platform != "PS3")`
# stands before each of five pieces of code. Ubisoft meant that, so this edit adds something that
# the PS3 never had. It also lets the quote appear together with the panel.
#
# Each is: push "PS3", Equals2, Not, Not, If. The If jumps over the code on a PS3. With a distance
# of 0 it goes on to the code in every case. The number of "PS3" differs between the classes.

_PS3_GUARDS = (
    # _onCarouselReady: the picture and the progress. _onAvatarUpdate: a changed picture.
    ("AvatarPanelMediator", "960200083e 49 12 12 9d0200 3100", 2),
    # The picture fades in, and showQuote().
    ("AvatarPanel.appear", "9602000883 49 12 12 9d0200 7400", 1),
    ("ProfileDetailPage._setupAvatar", "960200083e 49 12 12 9d0200 9900", 1),
    ("ChangeQuotePage._setupAvatar", "9602000853 49 12 12 9d0200 9900", 1),
)


def show_ps3_avatar(page: bytes) -> bytes:
    """Lets the player's picture appear on a PS3."""
    for name, code, count in _PS3_GUARDS:
        guard = bytes.fromhex(code)
        page = _replace(page, guard, guard[:-2] + b"\0\0", f"the guard in {name}", count)
    return page


# 5. The Uplay logo in the upper left
#
# `UplayIcon` takes what is placed as uPlayLogo and only adds what a click does, so what is placed
# is the logo. Its picture was taken out of the package. The one here is from the disc:
# media/UplayLinkApp/Uplay_uplay_logo_MapDesc.png in UPlayBrowserMedia.ubf.

_LOGO_IMAGE, _LOGO_SHAPE, _LOGO_SPRITE = 904, 905, 906
_LOGO_FILE = "Bitmaps/uplay_logo.png"
_LOGO_DEPTH = 10  # over the carousel at 9, under a page at 11
# Measured in a picture of the overlay as it was sold, on 1280 x 720: the drawn part of the logo is
# at x 105 to 324, y 40 to 117, and its top is 12 pixels above that of the player's panel. In our
# picture the drawn part begins at (33, 23).
_LOGO_X, _LOGO_Y = 105 - 33, 40 - 23


def add_uplay_logo(page: bytes, size: tuple[int, int]) -> bytes:
    """Makes the logo and places it."""
    stage = _stage(page)
    _require_free(stage, _LOGO_IMAGE, _LOGO_DEPTH)
    added = (
        define_external_image(_LOGO_IMAGE, *size, _LOGO_FILE)
        + _picture_shape(_LOGO_SHAPE, _LOGO_IMAGE, *size)
        + define_sprite(_LOGO_SPRITE, place(_LOGO_SHAPE, 1))
        + place(_LOGO_SPRITE, _LOGO_DEPTH, _LOGO_X, _LOGO_Y, "uPlayLogo")
    )
    return _add_to_stage(page, stage, added)


def _picture_shape(shape: int, image: int, width: int, height: int) -> bytes:
    """A rectangle filled with the image, which cannot be placed itself.

    It is made as the page's own characters 351 and 352, the splash picture and its shape. Any
    other direction of the outline leaves the picture outside, where it is not drawn.
    """
    width, height = width * TWIPS, height * TWIPS
    bits = signed_width(0, width, height)

    bounds = BitWriter()
    bounds.unsigned(bits, 5)
    for value in (0, width, 0, height):
        bounds.signed(value, bits)

    outline = BitWriter()
    outline.unsigned(2, 4)  # bits for a fill
    outline.unsigned(0, 4)  # bits for a line
    outline.unsigned(0b000101, 6)  # a change of style: the second fill, and a move
    outline.unsigned(bits, 5)
    outline.signed(width, bits)  # from the far corner
    outline.signed(height, bits)
    outline.unsigned(2, 2)
    # Left, up, right and down.
    for vertical, distance in ((0, -width), (1, -height), (0, width), (1, height)):
        length = max(2, signed_width(distance))
        outline.unsigned(0b11, 2)  # a straight edge
        outline.unsigned(length - 2, 4)
        outline.unsigned(0, 1)  # along an axis
        outline.unsigned(vertical, 1)
        outline.signed(distance, length)
    outline.unsigned(0, 6)

    # The first of the two fills has no image, as the program that made the page writes it.
    fills = b"\x02" + _picture_fill(0xFFFF) + _picture_fill(image)
    body = struct.pack("<H", shape) + bounds.to_bytes() + fills + b"\0" + outline.to_bytes()
    return tag(Code.DEFINE_SHAPE, body)


def _picture_fill(image: int) -> bytes:
    """Fill 0x43: cut off at the edges and not smoothed."""
    scale = TWIPS * 0x10000 + 20  # to pixels; the page's own shapes have the 20 more too
    bits = signed_width(scale)
    matrix = BitWriter()
    matrix.unsigned(1, 1)
    matrix.unsigned(bits, 5)
    matrix.signed(scale, bits)
    matrix.signed(scale, bits)
    matrix.unsigned(0, 1)  # no rotation
    matrix.unsigned(0, 5)  # not moved
    return struct.pack("<BH", 0x43, image) + matrix.to_bytes()


# 6. The bar with the buttons at the bottom
#
# `BottomNavigationManager` looks for four children by name in what is placed as
# bottomNavigationView. Each is a `BottomNavigationBtn`, character 18, which the page still has.
# The pictures of three come from the folder PS3 beside Main in the package, and that of `search`
# is in the page. The manager hides the buttons that a page does not need.

_BAR = 907
_BUTTON = 18
_BAR_DEPTH = 12  # over a page at 11, as in pictures of the overlay as it was sold
# Measured there: the left edge of each picture, and the top of all. `updatePosition` places back
# and search by the width of the buttons left of them, and gets the same. It takes the x of `exit`
# as it is.
_BAR_Y = 607
_BUTTONS = (("exit", 124), ("back", 227), ("search", 343), ("select", 1095))
# SELECT_POSX is where the manager puts `select`: 450 in this package. The button ends up some ten
# pixels left of the number, so 1085 comes close to the measured 1095.
_SELECT_X = struct.Struct("<8si")
_SELECT_X_PUSH = bytes.fromhex("960900 0401 0844 07")


def add_bottom_bar(page: bytes) -> bytes:
    """Makes the bar with the buttons and places it."""
    page = _replace(
        page,
        _SELECT_X.pack(_SELECT_X_PUSH, 450),
        _SELECT_X.pack(_SELECT_X_PUSH, 1085),
        "SELECT_POSX = 450",
    )
    stage = _stage(page)
    _require_free(stage, _BAR, _BAR_DEPTH)
    if stage.characters.get(_BUTTON) != Code.DEFINE_SPRITE:
        raise PageError(f"character {_BUTTON} is no sprite")
    buttons = b"".join(
        place(_BUTTON, depth, x, name=name)
        for depth, (name, x) in zip((1, 3, 5, 7), _BUTTONS, strict=True)
    )
    added = define_sprite(_BAR, buttons) + place(
        _BAR, _BAR_DEPTH, y=_BAR_Y, name="bottomNavigationView"
    )
    return _add_to_stage(page, stage, added)
