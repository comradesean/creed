"""Reading the XML that the Uplay overlay posts, or that somebody else does in its place.

Elements are found by their names without the prefix, in whatever namespace.
docs/mainfeu-map.md, 3.2, has the documents that the overlay makes.
"""

from dataclasses import dataclass, field
from xml.parsers import expat

# For any other the parser asks Python, which loads a module by the name in the document.
_ENCODINGS = ("utf-8", "utf-16")


class BadRequest(ValueError):
    """The body is not what the overlay sends. The message says why, without anything of it."""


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
