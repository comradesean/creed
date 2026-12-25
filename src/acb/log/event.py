"""Named events, and the log of an area that takes them.

What is logged is the business of who logs it: never a ticket, a key or a password.
"""

import hashlib
import logging
import traceback
from collections import deque
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

type Value = str | int | float | bool | None | tuple["Value", ...]

AREAS = (
    "server",
    "web",
    "connection",
    "call",
    "matchmaking",
    "player",
    "account",
    "overlay",
    "statistics",
)

#: The names that an entry of the file has besides the fields, see `as_json`, and
#: the arguments of a call that are not fields.
_RESERVED = frozenset(
    ("time", "level", "area", "event", "text", "connection", "address", "player", "trace")
    + ("error", "messages")
)

#: Characters of a text in a field. Above the 1,024 of a body as hex, the longest that is meant.
_MOST_TEXT = 2_000

_MOST_FRAMES = 20
_MOST_EXCEPTIONS = 50


@dataclass(frozen=True)
class Who:
    """Whom an event is about, as far as it is known."""

    connection: int = 0  # 0: none
    address: str = ""
    player: str = ""
    principal: int = 0


def address_text(host: str, port: int | str) -> str:
    """How `Who.address` is written."""
    return f"{host}:{port}"


def label(token: str) -> str:
    """What a log says in the place of a secret token: enough to tell two apart."""
    return hashlib.sha256(token.encode()).hexdigest()[:8] if token else "-"


@dataclass(frozen=True, slots=True, eq=False)
class Event:
    """The `msg` of a log record. Nothing can change it, so any thread may write it."""

    name: str
    #: A `str.format` text over the fields. A list reads "1, 2", and an empty one "none".
    template: str
    who: Who | None
    fields: Mapping[str, Value]
    #: The type and the trace of the exception, if there was one.
    error: str = ""
    trace: str = ""

    def __str__(self) -> str:
        return self.template.format_map({n: _shown(value) for n, value in self.fields.items()})


def _shown(value: Value) -> Value:
    """A list as a reader wants it."""
    if isinstance(value, tuple):
        return ", ".join(map(str, value)) or "none"
    return value


class EventLog:
    """Takes the events of one area. An event that nobody wants ends at the check of its level.

    An `error` is logged without its messages, which can hold what a client sent, unless
    the call says `messages=True`.
    """

    def __init__(self, area: str) -> None:
        if area not in AREAS:
            raise ValueError(f"no such area: {area!r}")
        self._logger = logging.getLogger(f"acb.{area}")

    def enabled(self, level: int) -> bool:
        return self._logger.isEnabledFor(level)

    def debug(
        self,
        name: str,
        text: str,
        /,
        *,
        who: Who | None = None,
        error: BaseException | None = None,
        messages: bool = False,
        **fields: object,
    ) -> None:
        self._take(logging.DEBUG, name, text, who, error, messages, fields)

    def info(
        self,
        name: str,
        text: str,
        /,
        *,
        who: Who | None = None,
        error: BaseException | None = None,
        messages: bool = False,
        **fields: object,
    ) -> None:
        self._take(logging.INFO, name, text, who, error, messages, fields)

    def warning(
        self,
        name: str,
        text: str,
        /,
        *,
        who: Who | None = None,
        error: BaseException | None = None,
        messages: bool = False,
        **fields: object,
    ) -> None:
        self._take(logging.WARNING, name, text, who, error, messages, fields)

    def error(
        self,
        name: str,
        text: str,
        /,
        *,
        who: Who | None = None,
        error: BaseException | None = None,
        messages: bool = False,
        **fields: object,
    ) -> None:
        self._take(logging.ERROR, name, text, who, error, messages, fields)

    def log(
        self,
        level: int,
        name: str,
        text: str,
        /,
        *,
        who: Who | None = None,
        error: BaseException | None = None,
        messages: bool = False,
        **fields: object,
    ) -> None:
        self._take(level, name, text, who, error, messages, fields)

    def _take(
        self,
        level: int,
        name: str,
        text: str,
        who: Who | None,
        error: BaseException | None,
        messages: bool,
        fields: dict[str, object],
    ) -> None:
        if not self._logger.isEnabledFor(level):
            return
        # Something else was meant as a field.
        if not isinstance(error, BaseException | None):
            raise _reserved("error")
        if not isinstance(messages, bool):
            raise _reserved("messages")
        kind = trace = ""
        if error is not None:
            # Now, as the exception can change before the event is written.
            kind = type(error).__name__
            trace = trace_of(error, messages=messages)
        event = Event(name, text, _checked(who), _kept(who, fields), kind, trace)
        # The record names the caller of `info` and the like.
        self._logger.log(level, event, stacklevel=3)


def trace_of(error: BaseException, *, messages: bool) -> str:
    """The trace of an exception and of every one behind it.

    Without `messages` it has only their types and where each was raised. Their messages
    and the lines of source could both hold what a client sent.
    """
    if messages:
        return "".join(traceback.format_exception(error)).rstrip("\n")
    lines: list[str] = []
    seen: set[int] = set()
    waiting: list[tuple[str, BaseException | None]] = [("", error)]
    while waiting:
        relation, current = waiting.pop()
        if current is None or id(current) in seen:
            continue
        if len(lines) == _MOST_EXCEPTIONS:
            lines.append("and more")
            break
        seen.add(id(current))
        frames = deque(traceback.walk_tb(current.__traceback__), _MOST_FRAMES)
        codes = [(frame.f_code, line) for frame, line in frames]
        places = ", ".join(f"{c.co_filename}:{line} in {c.co_name}" for c, line in codes)
        lines.append(f"{relation}{type(current).__name__}" + (f" at {places}" if places else ""))
        # The last one is the next to be written.
        waiting += [("after ", current.__context__), ("after ", current.__cause__)]
        if isinstance(current, BaseExceptionGroup):
            waiting += [("part ", part) for part in reversed(current.exceptions)]
    return "\n".join(lines)


def _reserved(name: str) -> ValueError:
    return ValueError(f"a field may not be named {name!r}")


def _checked(who: Who | None) -> Who | None:
    """A copy of `who` with plain values."""
    if who is None:
        return None
    if not isinstance(who, Who):
        raise TypeError(f"who cannot be logged: {type(who).__name__}")
    for name, kind in (("connection", int), ("address", str), ("player", str), ("principal", int)):
        value = getattr(who, name)
        if not isinstance(value, kind):
            raise TypeError(f"the {name} of who cannot be logged: {type(value).__name__}")
    return Who(
        int.__int__(who.connection),
        str.__str__(who.address),
        str.__str__(who.player),
        int.__int__(who.principal),
    )


def _kept(who: Who | None, fields: dict[str, object]) -> Mapping[str, Value]:
    """A copy of the fields that nothing can change."""
    for name in fields:
        if name in _RESERVED or (name == "principal" and who is not None):
            raise _reserved(name)
    return MappingProxyType({name: _plain(name, value) for name, value in fields.items()})


def _cut(text: str) -> str:
    """`text`, or its start and how long it was. It may come from a client, which could fill the
    log with it."""
    if len(text) <= _MOST_TEXT:
        return text
    return f"{text[:_MOST_TEXT]}... ({len(text)} characters)"


def _plain(name: str, value: object) -> Value:
    # A subclass can hold anything and write itself in any way, so only its plain value is kept.
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, str):
        return _cut(str.__str__(value))
    if isinstance(value, int):
        return int.__int__(value)
    if isinstance(value, float):
        return float.__float__(value)
    if isinstance(value, list | tuple):
        return tuple(_plain(name, item) for item in value)
    raise TypeError(f"the field {name!r} cannot be logged: {type(value).__name__}")
