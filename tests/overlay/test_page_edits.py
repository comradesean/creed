"""The edits of the overlay's page. All but one test use an invented page, and those with a changed
byte use the original too where it is present."""

import re
import struct
from collections.abc import Callable
from hashlib import sha1
from pathlib import Path

import overlay_page as invented
import pytest

from acb.formats.big_file import BigFile
from acb.formats.swf import Code, Placement, defined_character, read_placement, tags
from acb.overlay.page_edits import PageError, edit_page, restore_bootstrap

PACKAGE = Path(__file__).parents[2] / "runtime/assets/uplay/package-original/Main.pkz.cpf"
LOGO = (256, 128)


def original() -> bytes:
    if not PACKAGE.is_file():
        pytest.skip(f"Ubisoft's package is not here: {PACKAGE}")
    return BigFile.read(PACKAGE.read_bytes()).get("Main/Main.feu")


@pytest.fixture(params=[invented.page, original], ids=["invented", "original"], scope="module")
def page(request: pytest.FixtureRequest) -> bytes:
    made: bytes = request.param()
    return made


def test_the_page_is_the_known_one() -> None:
    edited = edit_page(original(), LOGO)
    assert len(edited) == 712_462
    assert sha1(edited).hexdigest() == "0abd8df84f7714d98da5e14e160aef4b90159aae"


def test_an_invented_page_is_edited_as_by_the_old_scripts() -> None:
    edited = edit_page(invented.page(), LOGO)
    assert len(edited) == 712_462
    # From the six scripts in tools/feu, run one after another.
    assert sha1(edited).hexdigest() == "31edcb8465b1df2e1abfee0357a6e6b8ac91014e"


def test_the_edits_stand_on_the_stage(page: bytes) -> None:
    edited = edit_page(page, LOGO)
    found = list(tags(edited))
    placed = [read_placement(edited, tag) for tag in found if tag.code == Code.PLACE_OBJECT_2]
    assert placed[-3:] == [
        Placement(8, 593, "avatarPanelView"),
        Placement(10, 906, "uPlayLogo"),
        Placement(12, 907, "bottomNavigationView"),
    ]
    defined = {defined_character(edited, tag): tag for tag in found}
    image = defined[904]
    size = struct.unpack_from("<HH", edited, image.body + 2)
    assert (image.code, size) == (Code.EXTERNAL_IMAGE, LOGO)
    assert edited[image.body + 6 : image.end] == b"Bitmaps/uplay_logo.png\0"
    assert defined[905].code == Code.DEFINE_SHAPE
    assert defined[906].code == defined[907].code == Code.DEFINE_SPRITE


def test_the_sizes_around_the_new_code_grow_with_it(page: bytes) -> None:
    edited = restore_bootstrap(page)
    added = 1945
    assert struct.unpack_from("<I", edited, 4) == (len(edited),) == (invented.SIZE + added,)
    assert struct.unpack_from("<I", edited, invented.INIT_TAG + 2) == (7199 + added,)
    assert struct.unpack_from("<h", edited, invented.GUARD + 3) == (4811 + added,)
    assert struct.unpack_from("<H", edited, invented.STARTUP_SIZE) == (1483 + added,)
    after = page[invented.SPLICE : invented.INIT_TAG + 6 + 7199]
    assert edited[invented.SPLICE + added :].startswith(after)


type Where = Callable[[bytes], int]


def at(offset: int) -> Where:
    return lambda page: offset


def within(piece: bytes, offset: int, start: int = 0) -> Where:
    return lambda page: page.index(piece, start) + offset


def last_font(page: bytes) -> int:
    """The end of the last statement that assigns a font."""
    pattern = rb"\x96\x04\x00\x04.\x08.\x4e\x96\x04\x00\x08.\x08.\x4f"
    row = page.index(invented.ROW_FORMAT)
    found = [match.end() - 1 for match in re.finditer(pattern, page, re.DOTALL)]
    return max(end for end in found if end > row + len(invented.ROW_FORMAT))


def placement(number: int, offset: int) -> Where:
    def find(page: bytes) -> int:
        placed = [tag for tag in tags(page) if tag.code == Code.PLACE_OBJECT_2]
        return placed[number].body + offset

    return find


def character(number: int) -> Where:
    def find(page: bytes) -> int:
        [body] = [tag.body for tag in tags(page) if defined_character(page, tag) == number]
        return body

    return find


PLACES = {
    "signature": at(0),
    "size of the file": at(4),
    "code of the class": at(invented.INIT_TAG + 1),
    "size of the class": at(invented.INIT_TAG + 2),
    "guard": at(invented.GUARD),
    "jump of the guard": at(invented.GUARD + 3),
    "startup": at(invented.STARTUP),
    "size of startup": at(invented.STARTUP_SIZE),
    "end of the last mapping": at(invented.SPLICE - 1),
    "begin of the dispatch": at(invented.SPLICE + 4),
    **{
        f"name {name}": within(b"\0" + name.encode() + b"\0", 1, invented.INIT_POOL)
        for name in invented.POOL.values()
    },
    "format of a row": within(invented.ROW_FORMAT, 20),
    "format of the units": within(invented.UNITS_FORMAT, 6),
    "font": last_font,
    "picture on the panel": within(invented.GUARD_PICTURE, 5),
    "fading in": within(invented.GUARD_APPEAR, 5),
    "picture of the profile": within(invented.GUARD_PROFILE, 5),
    "picture of the quote": within(invented.GUARD_QUOTE, 11),
    "place of select": within(invented.SELECT_X, 8),
    "a depth": placement(0, 1),
    "a placed character": placement(4, 3),
    "a placed name": placement(6, 8),
    "flags of a placement": placement(3, 0),
    "panel": character(593),
    "button": character(18),
}


@pytest.mark.parametrize("where", PLACES.values(), ids=PLACES)
def test_another_page_is_refused(page: bytes, where: Where) -> None:
    changed = bytearray(page)
    changed[where(page)] ^= 0x01
    with pytest.raises(PageError) as refused:
        edit_page(bytes(changed), LOGO)
    assert "\n" not in str(refused.value)


def test_a_page_is_edited_only_once(page: bytes) -> None:
    with pytest.raises(PageError, match="712462 bytes"):
        edit_page(edit_page(page, LOGO), LOGO)


@pytest.mark.parametrize("number", [904, 905, 906, 907, 2000])
def test_a_number_that_is_taken_is_not_used_again(number: int) -> None:
    with pytest.raises(PageError, match=f"character {number} is there already"):
        edit_page(invented.page(invented.sprite(number)), LOGO)


@pytest.mark.parametrize(
    ("last_tags", "why"),
    [("ff4f0000", "is cut off"), ("3e130000", "past the end"), ("40134013", "no tag that ends it")],
)
def test_a_page_that_is_cut_off_is_refused(last_tags: str, why: str) -> None:
    page = invented.page()[:-4] + bytes.fromhex(last_tags)
    with pytest.raises(PageError, match=why):
        edit_page(page, LOGO)
