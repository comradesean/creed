"""Renders docs/protocol/reference.md from the message classes.

It needs the repository: the open calls are read from research's list of calls.
"""

import json
import pkgutil
from collections.abc import Iterable, Mapping, Sequence
from enum import IntEnum
from importlib import import_module
from inspect import cleandoc
from pathlib import Path
from types import ModuleType
from typing import Any

from acb import messages
from acb.builds.base import GameBuild
from acb.rmc import Protocol, Reply, Request, ServerRequest
from acb.wire import Bytes, List, Map, Nested, Record
from acb.wire.fields import Field

#: The root of the repository, which is not there when the package is installed elsewhere.
ROOT = Path(__file__).parents[2]
REFERENCE = ROOT / "docs" / "protocol" / "reference.md"


class NoRepository(Exception):
    pass


def render_reference(build: GameBuild) -> str:
    """The whole reference as Markdown, with `\\n` line endings."""
    call_list = ROOT / build.call_list
    if not call_list.is_file():
        raise NoRepository(
            f"{build.call_list} is not under {ROOT}: the reference is made from a clone of the "
            "repository, not from an installed package"
        )
    modules = [
        import_module(f"{messages.__name__}.{info.name}")
        for info in sorted(pkgutil.iter_modules(messages.__path__), key=lambda info: info.name)
    ]
    others = [
        request
        for module in modules
        for request in getattr(module, "CALLS", ())
        if build.calls.find(request.protocol, request.method) is not request
    ]
    blocks = [_introduction(build, others)]
    protocol = None
    for request in build.calls:
        if request.protocol != protocol:
            protocol = request.protocol
            blocks.append(f"## {protocol.name} (0x{protocol:02x})")
            blocks.extend(_module_docs(r for r in build.calls if r.protocol == protocol))
        blocks.extend(_call(request, build.calls.reply_to(request), _backing(build, request)))
    blocks.append("## Records")
    blocks.append("The records inside the calls above, and those that fill one of their buffers.")
    for name, record in sorted(_records(modules).items()):
        blocks.append(f"### {name}")
        blocks.extend(_layout(record, "It has no fields."))
    blocks.append("## Named values")
    blocks.append("Numbers that some fields hold. Another number is allowed on the wire.")
    blocks.extend(_enums(modules))
    blocks.append("## Calls of other versions")
    blocks.append(f"These are not calls of version {build.name}.")
    for request in others:
        blocks.extend(_module_docs([request]))
        blocks.extend(_call(request, _reply_of(request), ""))
    blocks.append("## Open questions")
    blocks.append(
        f"The rows of `{build.call_list}` that are open. What is not settled about calls that "
        "are described is in [open-questions.md](../../research/notes/open-questions.md)."
    )
    blocks.append(open_calls(json.loads(call_list.read_text(encoding="utf-8"))))
    return "\n\n".join(blocks) + "\n"


def open_calls(rows: Sequence[Mapping[str, Any]]) -> str:
    """A table of the open rows of the list of calls. A row without a method is a protocol."""
    table = []
    for row in rows:
        if row["status"] != "open":
            continue
        number = int(row["protocol"], 16)
        name = f" {Protocol(number).name}" if number in set(Protocol) else ""
        unknown = row["method"] is None
        table.append(
            (
                row["program"],
                f"{row['protocol']}{name}",
                "-" if unknown else str(row["method"]),
                "protocol registered, its calls unknown" if unknown else row["name"] or "-",
                row["registered_at"] or "-",
            )
        )
    return _table(("Program", "Protocol", "Method", "Call", "Registered at"), table)


def _introduction(build: GameBuild, others: Sequence[type[Request]]) -> str:
    named = ", ".join(f"`{request.__name__}`" for request in others)
    return f"""\
# Protocol reference: version {build.name}

This file is generated from the classes in `src/acb/`. Do not edit it. Change the class, then
run `python -m acb docs`.

How to read it:

- Numbers are little-endian. A call's fields are in wire order. There are no offsets, as many
  fields have no fixed length.
- **Meaning** is `confirmed` if the purpose of the field is proven, `hypothesis` if it is
  inferred, and `unknown` if it is not known.
- **Evidence** is an address in a program of the game, or a capture. A docstring says which
  program where it is not the 1.0 multiplayer program.
- `String` is Latin-1 text behind a u16 length that counts its closing zero. `Buffer` and
  `QBuffer` are bytes behind a u32 and a u16 length. A list or map starts with a u32 count.
- Each call says what backs its request. Every captured reply but that of `InitiateProbe` is
  our own server's, so it shows what the game accepts, not what the game's own service sent.

Calls that only another version of the game has are at the end: {named}."""


def _backing(build: GameBuild, request: type[Request]) -> str:
    if request in build.captured:
        return "The request is in our captures."
    if request in build.logged:
        return "In no capture; a server log holds whole bodies of the request."
    return "No capture and no logged body: the layout rests on the evidence below alone."


def _reply_of(request: type[Request]) -> type[Reply]:
    return next(reply for reply in Reply.__subclasses__() if reply.request is request)


def _call(request: type[Request], reply: type[Reply], backing: str) -> list[str]:
    direction = "server → client" if issubclass(request, ServerRequest) else "client → server"
    return [
        f"### {request.__name__} (0x{request.protocol:02x} method {request.method})",
        f"{direction}. {backing}".rstrip(),
        *_layout(request, "No parameters."),
        f"Reply: `{reply.__name__}`",
        *_layout(reply, "No results."),
    ]


def _doc(cls: type) -> str:
    """The class's own docstring, or nothing."""
    return cleandoc(vars(cls).get("__doc__") or "")


def _layout(record: type[Record], empty: str) -> list[str]:
    parts = [doc for doc in [_doc(record)] if doc]
    # A plain record that this one is built on, whose remarks hold for it too.
    for base in record.__mro__[1:]:
        remarks = issubclass(base, Record) and not issubclass(base, Request | Reply)
        if remarks and base is not Record and _doc(base):
            parts.append(f"As `{base.__name__}`: {_doc(base)}")
    if not record.fields():
        return [*parts, empty]
    rows = ((f"`{f.name}`", _type(f), f.meaning, f.evidence) for f in record.fields())
    return [*parts, _table(("Field", "Type", "Meaning", "Evidence"), rows)]


def _type(field: Field[Any]) -> str:
    match field:
        case Nested():
            return field.record.__name__
        case List():
            return f"list of {_type(field.item)}"
        case Map():
            return f"map of {_type(field.key)} to {_type(field.value)}"
        case Bytes():
            return f"Bytes[{field.min_size}]"
        case _:
            return type(field).__name__


def _table(header: tuple[str, ...], rows: Iterable[tuple[str, ...]]) -> str:
    cells = [header, ("---",) * len(header), *rows]
    return "\n".join(
        "| " + " | ".join(cell.replace("|", "\\|") for cell in line) + " |" for line in cells
    )


def _module_docs(requests: Iterable[type[Request]]) -> list[str]:
    """The docstrings of the modules that declare `requests`, each once."""
    names = dict.fromkeys(request.__module__ for request in requests)
    return [cleandoc(doc) for name in names if (doc := import_module(name).__doc__)]


def _declared[T](modules: Iterable[ModuleType], base: type[T]) -> list[type[T]]:
    return [
        value
        for module in modules
        for value in vars(module).values()
        if isinstance(value, type)
        and issubclass(value, base)
        and value.__module__ == module.__name__
    ]


def _records(modules: Iterable[ModuleType]) -> dict[str, type[Record]]:
    found: dict[str, type[Record]] = {}
    for record in _declared(modules, Record):
        if issubclass(record, Request | Reply):
            continue
        if record.__name__ in found:
            raise ValueError(f"two records are called {record.__name__}")
        found[record.__name__] = record
    return found


def _enums(modules: Iterable[ModuleType]) -> list[str]:
    blocks = []
    for enum in _declared(modules, IntEnum):
        blocks.append(f"### {enum.__name__}")
        if doc := _doc(enum):
            blocks.append(doc)
        rows = ((str(member.value), f"`{member.name}`") for member in enum)
        blocks.append(_table(("Value", "Name"), rows))
    return blocks
