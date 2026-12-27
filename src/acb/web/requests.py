"""Reading the XML that the Uplay overlay posts, or that somebody else does in its place.

Elements are found by their names without the prefix, in whatever namespace.
docs/mainfeu-map.md, 3.2, has the documents that the overlay makes.
"""

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import date
from urllib.parse import unquote
from xml.parsers import expat

from acb.web.documents import plain

# For any other the parser asks Python, which loads a module by the name in the document.
_ENCODINGS = ("utf-8", "utf-16")

# Of a body. The longest that the overlay sends has 31. Each takes far more memory and time than its
# few characters, and all players wait while Python reads them.
_MOST_ELEMENTS = 256

_LINE_END = re.compile("[\n\r\x85\u2028\u2029]")
# White space at the end of a text, as it is or from `escape`. For the text in reverse: searched for
# at the end of the text itself, a long run in its middle would take the square of its length.
_BLANK_END = re.compile(r"(?:\s|(?:[9A-Da-d]0|02)%)*")
_DATE = re.compile("([0-9]{1,2})-([0-9]{1,2})-([0-9]{4})")


class BadRequest(ValueError):
    """The body is not what the overlay sends. The message says why, without anything of it.
    `fault` is the name of the refusal for the overlay."""

    def __init__(self, reason: str, fault: str = "InvalidParameter") -> None:
        super().__init__(reason)
        self.fault = fault


@dataclass
class _Element:
    name: str
    parent: int  # its place in the list of all elements, or -1
    pieces: list[str] = field(default_factory=list, repr=False)

    @property
    def text(self) -> str:
        """Only its own, not that of the elements inside."""
        return "".join(self.pieces)


def read_value(body: bytes, name: str) -> str | None:
    """The text of the first element with this name that has any, or `None`."""
    texts = (each.text.strip() for each in _elements(body) if each.name == name)
    return next(filter(None, texts), None)


def read_fields(body: bytes, item: str, name: str, value: str) -> dict[str, str]:
    """What a list of `item` holds, of which each has a `name` and a `value`. A value can be
    empty, and keeps its spaces. Of several with the same name the last counts."""
    elements = _elements(body)
    found: dict[int, dict[str, str]] = {
        place: {} for place, each in enumerate(elements) if each.name == item
    }
    for each in elements:
        if each.parent in found:
            found[each.parent][each.name] = each.text
    fields = {}
    for entry in found.values():
        key = entry.get(name, "").strip()
        if not key:
            raise BadRequest("it has a field without a name")
        fields[key] = entry.get(value, "")
    return fields


@dataclass(frozen=True)
class Edit:
    """What a player changes in the profile. The repr has no value of it."""

    changes: Mapping[str, str | int | bool] = field(repr=False)  # by the names of `Account`
    password: str | None = field(repr=False)
    left_out: tuple[str, ...]  # fields that we do not know, or whose value cannot be read


def read_edit(body: bytes, call: str) -> Edit:
    """`call` is `Profile` or `UserInfos`. A value beyond its limit is a `BadRequest`."""
    item, name, readers = _EDITS[call]
    given = {key.lower(): value for key, value in read_fields(body, item, name, "Value").items()}
    changes: dict[str, str | int | bool] = {}
    left_out = []
    for key, text in given.items():
        column, read = readers.get(key, ("", _unknown))
        value = read(text)
        if value is None:
            left_out.append(key)
        else:
            changes[column] = value
    password = changes.pop("password", None)
    return Edit(changes, None if password is None else str(password), tuple(left_out))


def _unknown(text: str) -> None:
    return None


def _checked(text: str) -> str:
    if _LINE_END.search(text) or plain(text) != text:
        raise BadRequest("a value has a line end or a character that XML forbids")
    return text


def _short(most: int, fault: str = "InvalidParameter") -> Callable[[str], str]:
    """The page sends the quote and the names through `escape`, and a `<` of the quote as `&lt;`
    before that. It undoes that itself when it reads the menu, so the text is stored as it comes,
    but for white space at its end: the keyboard of the console can leave a line end there. The
    limit is for what the player typed."""

    def read(text: str) -> str:
        blank = _BLANK_END.match(text[::-1])
        text = text[: len(text) - (blank.end() if blank else 0)]
        typed = _checked(unquote(text)).replace("&lt;", "<").replace("&gt;", ">")
        if len(typed) > most:
            raise BadRequest("a text is too long", fault)
        return text

    return read


def _like(pattern: str) -> Callable[[str], str]:
    def read(text: str) -> str:
        if not re.fullmatch(pattern, text):
            raise BadRequest("a value is not of its kind")
        return text

    return read


def _birth_date(text: str) -> int | None:
    """Day, month and year, as the number of the wire, whose fields are in `acb.wire.Moment`."""
    found = _DATE.fullmatch(text.strip())
    if found is None:
        return None
    day, month, year = map(int, found.groups())
    try:
        date(year, month, day)
    except ValueError:
        return None
    return year << 26 | month << 22 | day << 17


def _flag(text: str) -> bool | None:
    return {"true": True, "false": False}.get(text.strip().lower())


type _Reader = Callable[[str], str | int | bool | None]

# For each call the element of a field, that of its name, and the fields: by their names in small
# letters, the name in `Account` and what reads the value.
_EDITS: dict[str, tuple[str, str, dict[str, tuple[str, _Reader]]]] = {
    "Profile": (
        "UserProfileData",
        "Field",
        {
            "quote": ("quote", _short(25, "UseOfRestrictedWord")),
            "avatar": ("avatar", _like("-1|[0-9]{1,4}")),
        },
    ),
    "UserInfos": (
        "KeyValuePair",
        "Key",
        {
            "password": ("password", _checked),
            "email": ("email", str.strip),
            "firstname": ("first_name", _short(64)),
            "lastname": ("last_name", _short(64)),
            "dateofbirth": ("date_of_birth", _birth_date),
            "birthdate": ("date_of_birth", _birth_date),
            "gender": ("gender", _like("[A-Za-z]")),
            "optinubisoft": ("opt_in", _flag),
            "optinthirdparty": ("third_party_opt_in", _flag),
        },
    ),
}


def _elements(body: bytes) -> list[_Element]:
    """All elements in their order. A flat list, so that no depth is too much."""
    elements: list[_Element] = []
    open_ones: list[int] = []

    def declared(version: str, encoding: str | None, standalone: int) -> None:
        if encoding is not None and encoding.lower() not in _ENCODINGS:
            raise BadRequest("it has another encoding")

    def document_type(*_: object) -> None:
        """Comes before the parser reads any entity, so none is ever expanded."""
        raise BadRequest("it has a document type")

    def start(name: str, attributes: object) -> None:
        if len(elements) == _MOST_ELEMENTS:
            raise BadRequest("it has too many elements")
        parent = open_ones[-1] if open_ones else -1
        open_ones.append(len(elements))
        elements.append(_Element(name.rpartition(":")[2], parent))

    def end(name: str) -> None:
        open_ones.pop()

    def text(data: str) -> None:
        elements[open_ones[-1]].pieces.append(data)

    # Without its support for namespaces: with that the parser puts the whole namespace before the
    # name of every element and attribute, and a small body takes hundreds of megabytes.
    parser = expat.ParserCreate()
    parser.buffer_text = True  # or it would call for each line of a text
    parser.XmlDeclHandler = declared
    parser.StartDoctypeDeclHandler = document_type
    parser.StartElementHandler = start
    parser.EndElementHandler = end
    parser.CharacterDataHandler = text
    try:
        parser.Parse(body, True)
    except BadRequest:
        raise
    except (expat.ExpatError, ValueError):  # the second for characters that Python refuses
        raise BadRequest("it is no XML that can be read") from None
    return elements
