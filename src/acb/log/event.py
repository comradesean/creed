"""Named events, and the log of an area that takes them.

What is logged is the business of who logs it: never a ticket, a key or a password.
"""

import logging
import traceback
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

type Value = str | int | float | bool | None | tuple["Value", ...]

#: The names that an entry of the file has besides the fields, see `as_json`.
_RESERVED = frozenset(
    ("time", "level", "area", "event", "text", "connection", "address", "player", "trace")
)


@dataclass(frozen=True)
class Who:
    """Whom an event is about, as far as it is known."""

    connection: int = 0  # 0: none
    address: str = ""
    player: str = ""
    principal: int = 0


@dataclass(frozen=True, slots=True, eq=False)
class Event:
    """The `msg` of a log record. Nothing can change it, so any thread may write it."""

    name: str
    #: A `str.format` text over the fields.
    template: str
    who: Who | None
    fields: Mapping[str, Value]
    #: The type and the trace of the exception, if there was one.
    error: str = ""
    trace: str = ""

    def __str__(self) -> str:
        return self.template.format_map(self.fields)


class EventLog:
    """Takes the events of one area. An event that nobody wants ends at the check of its level."""

    def __init__(self, area: str) -> None:
        self._logger = logging.getLogger(f"acb.{area}")

    def enabled(self, level: int) -> bool:
        return self._logger.isEnabledFor(level)

    def debug(self, name: str, text: str, /, *, who: Who | None = None, **fields: object) -> None:
        self._take(logging.DEBUG, name, text, who, fields)

    def info(self, name: str, text: str, /, *, who: Who | None = None, **fields: object) -> None:
        self._take(logging.INFO, name, text, who, fields)

    def warning(self, name: str, text: str, /, *, who: Who | None = None, **fields: object) -> None:
        self._take(logging.WARNING, name, text, who, fields)

    def error(
        self,
        name: str,
        text: str,
        /,
        *,
        who: Who | None = None,
        error: BaseException | None = None,
        **fields: object,
    ) -> None:
        self._take(logging.ERROR, name, text, who, fields, error)

    def log(
        self, level: int, name: str, text: str, /, *, who: Who | None = None, **fields: object
    ) -> None:
        self._take(level, name, text, who, fields)

    def _take(
        self,
        level: int,
        name: str,
        text: str,
        who: Who | None,
        fields: dict[str, object],
        error: BaseException | None = None,
    ) -> None:
        if not self._logger.isEnabledFor(level):
            return
        kind = trace = ""
        if error is not None:
            # Now, as the exception can change before the event is written.
            kind = type(error).__name__
            trace = "".join(traceback.format_exception(error)).rstrip("\n")
        event = Event(name, text, who, _kept(who, fields), kind, trace)
        # The record names the caller of `info` and the like.
        self._logger.log(level, event, stacklevel=3)


def _kept(who: Who | None, fields: dict[str, object]) -> Mapping[str, Value]:
    """A copy of the fields that nothing can change."""
    for name in fields:
        if name in _RESERVED or (name == "principal" and who is not None):
            raise ValueError(f"a field may not be named {name!r}")
    return MappingProxyType({name: _plain(name, value) for name, value in fields.items()})


def _plain(name: str, value: object) -> Value:
    # A subclass can hold anything and write itself in any way, so only its plain value is kept.
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, str):
        return str.__str__(value)
    if isinstance(value, int):
        return int.__int__(value)
    if isinstance(value, float):
        return float.__float__(value)
    if isinstance(value, list | tuple):
        return tuple(_plain(name, item) for item in value)
    raise TypeError(f"the field {name!r} cannot be logged: {type(value).__name__}")
