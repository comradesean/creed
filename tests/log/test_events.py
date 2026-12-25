"""Every event has a literal name and text, and its row in docs/logging.md."""

import ast
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from string import Formatter

import pytest

ROOT = Path(__file__).parents[2]
SOURCE = ROOT / "src" / "acb"

#: Still log without an `EventLog`. A module that no longer does fails here until it is taken out.
PLAIN = {
    "game/invitations.py",
    "game/sessions.py",
    "services/authentication.py",
    "services/game_session.py",
    "services/nat_traversal.py",
    "services/players.py",
    "services/secure.py",
    "services/settings.py",
}

METHODS = {"debug": "DEBUG", "info": "INFO", "warning": "WARNING", "error": "ERROR", "log": ""}
#: The arguments of a call that are not fields.
NO_FIELDS = {"who", "error", "messages"}
#: What a record without a name of its own becomes. The writer makes it from the record.
MESSAGE = "log.message"
EVENT_NAME = re.compile(r"[a-z]+(_[a-z]+)*\.[a-z]+(_[a-z]+)*")


@dataclass
class Found:
    """An event as the code or the guide has it."""

    areas: set[str] = field(default_factory=set)
    levels: set[str] = field(default_factory=set)  # without those that are only known later
    fields: set[str] = field(default_factory=set)
    any_level: bool = False


@dataclass
class Call:
    name: str
    area: str
    level: str  # empty: known only when it runs
    fields: set[str]


def literal(node: ast.expr | None, what: str) -> str:
    # The parser joins literals that follow each other. An f-string is no `Constant`.
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    raise ValueError(f"the {what} is not a literal")


def event_logs(tree: ast.Module) -> dict[str, str]:
    """The area of each `EventLog` of a module, by the name it has there."""
    logs = {}
    made = []
    for node in tree.body:
        if isinstance(node, ast.Assign) and is_event_log(node.value):
            assert isinstance(node.value, ast.Call)
            [target] = node.targets
            assert isinstance(target, ast.Name)
            logs[target.id] = literal(node.value.args[0], "area")
            made.append(node.value)
    others = [n for n in ast.walk(tree) if is_event_log(n) and n not in made]
    if others:
        raise ValueError(f"line {others[0].lineno}: an EventLog that is not a name of the module")
    return logs


def is_event_log(node: ast.AST) -> bool:
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and (node.func.id == "EventLog")
    )


def calls(source: str) -> Iterator[Call]:
    """The calls of each `EventLog` in a module. Raises `ValueError` for one that breaks a rule."""
    tree = ast.parse(source)
    logs = event_logs(tree)
    seen = set()
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
            continue
        log, method = node.func.value, node.func.attr
        if not (isinstance(log, ast.Name) and log.id in logs):
            continue
        seen.add(id(log))
        if method == "enabled":
            continue
        try:
            yield one_call(node, method, logs[log.id])
        except ValueError as error:
            raise ValueError(f"line {node.lineno}: {error}") from error
    for node in ast.walk(tree):
        used = isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and node.id in logs
        if used and id(node) not in seen:
            raise ValueError(f"line {node.lineno}: {node.id} is used for something else")


def one_call(node: ast.Call, method: str, area: str) -> Call:
    if method not in METHODS:
        raise ValueError(f"no such method: {method}")
    arguments = node.args[1:] if method == "log" else node.args
    if len(arguments) != 2:
        raise ValueError("not a name and a text")
    name = literal(arguments[0], "name")
    text = literal(arguments[1], "text")
    if not EVENT_NAME.fullmatch(name):
        raise ValueError(f"{name!r} is not like thing.happened")
    fields = set()
    for keyword in node.keywords:
        if keyword.arg is None:
            raise ValueError("fields that cannot be seen here")
        fields.add(keyword.arg)
    fields -= NO_FIELDS
    placeholders = {part for _, part, _, _ in Formatter().parse(text) if part is not None}
    if missing := placeholders - fields:
        raise ValueError(f"no field for {sorted(missing)}")
    return Call(name, area, METHODS[method], fields)


def writer_calls() -> Iterator[Call]:
    """The warnings of the writer, which cannot log in the usual way."""
    tree = ast.parse((SOURCE / "log" / "writer.py").read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "_warning"
        ):
            fields = {keyword.arg for keyword in node.keywords if keyword.arg}
            yield Call(literal(node.args[0], "name"), "server", "WARNING", fields)


def modules() -> list[Path]:
    return sorted(SOURCE.rglob("*.py"))


def in_code() -> dict[str, Found]:
    found: dict[str, Found] = {}
    every = [*writer_calls()]
    for path in modules():
        every += calls(path.read_text(encoding="utf-8"))
    for call in every:
        event = found.setdefault(call.name, Found())
        event.areas.add(call.area)
        event.fields |= call.fields
        if call.level:
            event.levels.add(call.level)
        else:
            event.any_level = True
    return found


def in_guide() -> dict[str, Found]:
    """The rows of the table of events: name, area, level, fields, meaning."""
    found = {}
    text = (ROOT / "docs" / "logging.md").read_text(encoding="utf-8")
    for line in text.splitlines():
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if not (line.startswith("| `") and len(cells) == 5 and "." in cells[0]):
            continue
        name, area, levels, fields, meaning = cells
        name = name.strip("`")
        assert name not in found, f"{name} is there twice"
        assert meaning, f"{name} has no meaning"
        found[name] = Found({area}, set(levels.split(", ")), set(re.findall(r"`(\w+)`", fields)))
    return found


def test_the_guide_has_every_event_and_no_other() -> None:
    code, guide = in_code(), in_guide()
    assert guide.keys() - {MESSAGE} == code.keys()
    assert MESSAGE in guide


def test_the_guide_is_right_about_every_event() -> None:
    guide = in_guide()
    wrong = []
    for name, event in in_code().items():
        told = guide.get(name, Found())
        if event.areas != told.areas:
            wrong.append(f"{name}: area {event.areas}, not {told.areas}")
        if event.fields != told.fields:
            wrong.append(f"{name}: fields {event.fields ^ told.fields} differ")
        if not (event.levels <= told.levels if event.any_level else event.levels == told.levels):
            wrong.append(f"{name}: level {event.levels}, not {told.levels}")
    assert not wrong, "\n".join(wrong)


def test_only_the_modules_of_the_list_log_in_another_way() -> None:
    plain = set()
    for path in modules():
        name = path.relative_to(SOURCE).as_posix()
        if not name.startswith("log/") and "getLogger" in path.read_text(encoding="utf-8"):
            plain.add(name)
    assert plain == PLAIN


HEAD = '_log = EventLog("web")\n'


def test_a_good_call_is_found() -> None:
    source = HEAD + '_log.log(level, "web.request", "{method} " "{status:#x}", method=1, status=2)'
    assert list(calls(source)) == [Call("web.request", "web", "", {"method", "status"})]


@pytest.mark.parametrize(
    ("source", "problem"),
    [
        ('_log.info(name, "text")', "the name is not a literal"),
        ('_log.info("web.request", text)', "the text is not a literal"),
        ('_log.info("web.request", f"{text}")', "the text is not a literal"),
        ('_log.info("request", "text")', "not like"),
        ('_log.info("web.request", "{size}")', "no field for"),
        ('_log.info("web.request", "{size[0]}", size=1)', "no field for"),
        ('_log.info("web.request", "{error}", error=e)', "no field for"),
        ('_log.info("web.request", "{}", size=1)', "no field for"),
        ('_log.info("web.request", "text", **fields)', "cannot be seen"),
        ('_log.info("web.request")', "not a name and a text"),
        ("other = _log", "used for something else"),
        ('def f():\n    log = EventLog("web")', "not a name of the module"),
    ],
)
def test_a_call_that_breaks_a_rule_is_found(source: str, problem: str) -> None:
    with pytest.raises(ValueError, match=problem):
        list(calls(HEAD + source))
