"""Every event has a literal name and text, and its row in docs/logging.md."""

import ast
import logging
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from string import Formatter

import pytest

from acb.log import AREAS, EventLog
from acb.log.event import _RESERVED
from acb.log.viewer import PRINCIPAL_FIELDS, PRINCIPAL_LISTS

ROOT = Path(__file__).parents[2]
SOURCE = ROOT / "src" / "acb"

METHODS = {"debug": "DEBUG", "info": "INFO", "warning": "WARNING", "error": "ERROR"}
LEVELS = set(METHODS.values())
#: The arguments of a call that are not fields.
NO_FIELDS = {"who", "error", "messages"}
#: What a record without a name of its own becomes. The writer makes it from the record.
MESSAGE = "log.message"
#: It stands in the place of another event, and so in the area of that one.
ANY_AREA = {"log.unreadable": "that of the event"}
#: The fields that hold no principal. A new field goes here, or into the lists of the viewer.
NO_PRINCIPALS = """
    account action admitted attempt balance board body body_cut build call call_id call_ms_95
    call_ms_half call_ms_longest calls calls_failed calls_refused code connections
    datagrams_dropped loop_late_ms most_players_online players_online requests_refused_busy
    sessions web_failed web_requests
    all_modes co_op free_for_all monday team templar_update
    connection_id console_levels count credential_edits cross_mode database ended expected
    experience fields file file_levels found fragment_pace_ms friends given_up granted_privileges
    command field folder has_quit
    http_port identity issuer item keep_runs kept kills kind left left_over length limit listen
    login_port method milliseconds mission mode name names note optional output part parts
    path peer_port_remap player_known players policy port price private private_slots privileges
    project_legacy properties protocol public public_slots python reason recruits refused reliable
    reply_size reward run_folder run_megabytes save_time score seconds secure_port segments sent
    sent_again sequence service session sign_in_screen sign_up_units signature size starting_xp
    statistic statistics status step still_waiting succeeded ticket_trust title titles token_label
    told_address too_long total traffic_log type units unlocked value vport waited_ms
    waiting waits week
"""
EVENT_NAME = re.compile(r"[a-z]+(_[a-z]+)*\.[a-z]+(_[a-z]+)*")


@dataclass
class Found:
    """An event as the code or the guide has it."""

    areas: set[str] = field(default_factory=set)
    levels: set[str] = field(default_factory=set)
    fields: set[str] = field(default_factory=set)


@dataclass
class Call:
    name: str
    area: str
    levels: set[str]  # those that it can choose
    fields: set[str]


def literal(node: ast.expr | None, what: str) -> str:
    # The parser joins literals that follow each other. An f-string is no `Constant`.
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    raise ValueError(f"the {what} is not a literal")


def event_logs(tree: ast.Module) -> dict[str, str]:
    """The area of each `EventLog` of a module, by the name it has there."""
    logs = {}
    made: list[ast.Call] = []
    for node in tree.body:
        if isinstance(node, ast.Assign) and is_event_log(node.value):
            assert isinstance(node.value, ast.Call)
            [target] = node.targets
            assert isinstance(target, ast.Name)
            logs[target.id] = literal(node.value.args[0], "area")
            made.append(node.value)
    for node in ast.walk(tree):
        if is_event_log(node) and node not in made:
            raise ValueError(f"line {node.lineno}: an EventLog that is not a name of the module")
    refuse_other_names(tree, {id(call.func) for call in made})
    return logs


def refuse_other_names(tree: ast.Module, known: set[int]) -> None:
    """Raises `ValueError` where an `EventLog`, or the class, could go by a name we do not see."""
    for node in ast.walk(tree):
        problem = ""
        if isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if alias.name == "EventLog" and alias.asname:
                    problem = "EventLog under another name"
                # `_log`, or what else a module calls its own.
                elif alias.name.startswith("_"):
                    problem = f"{alias.name} is imported from another module"
        elif isinstance(node, ast.Attribute) and node.attr == "EventLog":
            problem = "EventLog as part of a module"
        elif isinstance(node, ast.Attribute) and node.attr == "_log":
            problem = "the _log of another module"
        elif isinstance(node, ast.Name) and node.id == "EventLog" and id(node) not in known:
            problem = "EventLog is used for something else"
        if problem:
            raise ValueError(f"line {getattr(node, 'lineno', 0)}: {problem}")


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
    functions = [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef)]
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
            # The innermost is the last, as `walk` goes from the outside in.
            around = [f for f in functions if any(node is each for each in ast.walk(f))]
            yield one_call(node, method, logs[log.id], around[-1] if around else tree)
        except ValueError as error:
            raise ValueError(f"line {node.lineno}: {error}") from error
    for node in ast.walk(tree):
        used = isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and node.id in logs
        if used and id(node) not in seen:
            raise ValueError(f"line {node.lineno}: {node.id} is used for something else")


def one_call(node: ast.Call, method: str, area: str, scope: ast.AST) -> Call:
    if method not in {*METHODS, "log"}:
        raise ValueError(f"no such method: {method}")
    arguments = node.args[1:] if method == "log" else node.args
    if len(arguments) != 2:
        raise ValueError("not a name and a text")
    levels = levels_of(node.args[0], scope) if method == "log" else {METHODS[method]}
    name = literal(arguments[0], "name")
    text = literal(arguments[1], "text")
    if not EVENT_NAME.fullmatch(name):
        raise ValueError(f"{name!r} is not like thing.happened")
    fields = set()
    for keyword in node.keywords:
        if keyword.arg is None:
            raise ValueError("fields that cannot be seen here")
        fields.add(keyword.arg)
    reserved = _RESERVED | ({"principal"} if "who" in fields else set())
    fields -= NO_FIELDS
    if wrong := fields & reserved:
        raise ValueError(f"reserved: {sorted(wrong)}")
    if missing := placeholders(text) - fields:
        raise ValueError(f"no field for {sorted(missing)}")
    return Call(name, area, levels, fields)


def placeholders(text: str) -> set[str]:
    """Those of a `str.format` text, also in the format of another, as in "{size:{width}}"."""
    found = set()
    for _, name, form, _ in Formatter().parse(text):
        if name is not None:
            found |= {name} | placeholders(form or "")
    return found


def levels_of(node: ast.expr, scope: ast.AST) -> set[str]:
    """The levels that an expression can be, also by way of a name that `scope` gives it."""
    if isinstance(node, ast.IfExp):
        return levels_of(node.body, scope) | levels_of(node.orelse, scope)
    if (
        isinstance(node, ast.Attribute)
        and node.attr in LEVELS
        and ast.unparse(node.value) == "logging"
    ):
        return {node.attr}
    if isinstance(node, ast.Name):
        values = [
            each.value
            for each in ast.walk(scope)
            if isinstance(each, ast.Assign)
            and any(isinstance(t, ast.Name) and t.id == node.id for t in each.targets)
        ]
        if values:
            return set().union(*(levels_of(value, scope) for value in values))
    raise ValueError("the level cannot be seen here")


def logs_plainly(source: str) -> bool:
    """Whether a module uses more of `logging` than its levels."""
    tree = ast.parse(source)
    imported = False
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[0] == "logging":
            return True
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.split(".")[0] == "logging":
                    imported = True
                    if alias.asname or alias.name != "logging":
                        return True
    return imported and any(
        isinstance(node, ast.Attribute)
        and isinstance(node.value, ast.Name)
        and node.value.id == "logging"
        and node.attr not in LEVELS
        for node in ast.walk(tree)
    )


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
            name = literal(node.args[0], "name")
            yield Call(name, ANY_AREA.get(name, "server"), {"WARNING"}, fields)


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
        event.levels |= call.levels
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
        if event.levels != told.levels:
            wrong.append(f"{name}: level {event.levels}, not {told.levels}")
    assert not wrong, "\n".join(wrong)


def test_the_viewer_knows_every_field_of_principals() -> None:
    known, others = {*PRINCIPAL_FIELDS, *PRINCIPAL_LISTS}, set(NO_PRINCIPALS.split())
    assert set().union(*(event.fields for event in in_guide().values())) - known == others
    assert not known & others
    text = (ROOT / "docs" / "logging.md").read_text(encoding="utf-8")
    [told] = re.findall(r"The fields of principals are ([^.]*)\.", text)
    assert set(re.findall(r"`(\w+)`", told)) == known


def test_no_module_logs_in_another_way() -> None:
    plain = set()
    for path in modules():
        name = path.relative_to(SOURCE).as_posix()
        if not name.startswith("log/") and logs_plainly(path.read_text(encoding="utf-8")):
            plain.add(name)
    assert not plain


def test_tests_run_with_every_level_on() -> None:
    """So a call with a wrong field fails in any test that reaches it, see conftest.py."""
    assert all(EventLog(area).enabled(logging.DEBUG) for area in AREAS)


HEAD = '_log = EventLog("web")\n'


def test_a_good_call_is_found() -> None:
    source = HEAD + '_log.info("web.request", "{method} " "{status:#x}", method=1, status=2)'
    assert list(calls(source)) == [Call("web.request", "web", {"INFO"}, {"method", "status"})]


@pytest.mark.parametrize(
    "source",
    [
        '_log.log(logging.INFO if quiet else logging.WARNING, "web.request", "")',
        (
            "def f(old):\n"
            "    if old.level == logging.ERROR:\n        level = logging.INFO\n"
            "    else:\n        level = logging.WARNING\n"
            '    _log.log(level, "web.request", "")'
        ),
    ],
    ids=["in the call", "before the call"],
)
def test_the_levels_that_a_call_can_choose_are_found(source: str) -> None:
    [call] = calls(HEAD + source)
    assert call.levels == {"INFO", "WARNING"}


@pytest.mark.parametrize(
    "source",
    [
        "import logging\nlogging.getLogger('acb')",
        "import logging\nlogging.warning('text')",
        "import logging\nlogging.exception('text')",
        "import logging as other\nother.INFO",
        "from logging import warning",
        "def f():\n    import logging\n    logging.info('text')",
    ],
)
def test_another_way_to_log_is_found(source: str) -> None:
    assert logs_plainly(source)


def test_the_levels_of_logging_may_be_used() -> None:
    assert not logs_plainly("import logging\nlevel = logging.INFO")
    assert not logs_plainly("config.logging.console")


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
        ('_log.info("web.request", "{size:{width}}", size=1)', "no field for"),
        ('_log.info("web.request", "text", address="")', "reserved"),
        ('_log.info("web.request", "text", text="")', "reserved"),
        ('_log.info("web.request", "text", who=who, principal=1)', "reserved"),
        ('_log.log(level, "web.request", "text")', "level"),
        ('_log.log(20, "web.request", "text")', "level"),
        ('acb.log.EventLog("web").info("web.request", "text")', "EventLog"),
        ("from acb.log import EventLog as Other", "EventLog"),
        ("Other = EventLog", "EventLog"),
        ("from acb.app import _log as app_log", "imported"),
        ("from .app import _players", "imported"),
        ('app._log.info("web.request", "text")', "another module"),
        ("other = _log", "used for something else"),
        ('def f():\n    log = EventLog("web")', "not a name of the module"),
    ],
)
def test_a_call_that_breaks_a_rule_is_found(source: str, problem: str) -> None:
    with pytest.raises(ValueError, match=problem):
        list(calls(HEAD + source))
