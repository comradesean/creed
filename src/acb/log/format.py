"""An event as one line of JSON, and that as a line of the console.

No line holds a control character, whoever supplied its text.
"""

import json
import logging
import math
import re
from collections.abc import Mapping
from datetime import UTC, datetime

from acb.log.event import AREAS, Event, Value, trace_of

_UNPRINTABLE = re.compile(r"[^ -~]")
_SIMPLE_NAME = re.compile(r"[A-Za-z0-9_-]+")


def area_of(record: logging.LogRecord) -> str:
    """The area a record belongs to. Loggers of no area, such as asyncio's, are the server's."""
    package, _, area = record.name.partition(".")
    return area if package == "acb" and area in AREAS else "server"


def as_json(record: logging.LogRecord) -> str:
    """The entry of a record for the file: one line of ASCII, without its end.

    A record that is not from an `EventLog` becomes the event `log.message`.
    """
    when = datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds")
    event = record.msg if isinstance(record.msg, Event) else None
    text = record.getMessage()
    error, trace = (event.error, event.trace) if event else error_of(record)
    entry: dict[str, object] = {
        "time": when.replace("+00:00", "Z"),
        "level": record.levelname,
        "area": area_of(record),
        "event": event.name if event else "log.message",
        "text": f"{text}: {error}" if error else text,
    }
    if event:
        entry |= _known(event)
        entry |= {name: _valid(value) for name, value in event.fields.items()}
    if trace:
        entry["trace"] = trace
    return json.dumps(entry, allow_nan=False)


def as_line(entry: Mapping[str, object]) -> str:
    """An entry, read back from `as_json`, as the console shows it: in local time, without trace."""
    when = datetime.fromisoformat(str(entry["time"])).astimezone()
    who = []
    if connection := entry.get("connection"):
        who.append(f"#{connection}")
    # The first that is known is enough here. The file has all of them.
    if player := entry.get("player"):
        who.append(_name(str(player)))
    elif known := entry.get("principal") or entry.get("address"):
        who.append(str(known))
    line = f"{when:%H:%M:%S}.{when.microsecond // 1000:03d} {entry['level']!s:7} "
    line += "  ".join([f"{entry['area']!s:11}", *([" ".join(who)] if who else []), ""])
    return _one_line(line + str(entry["text"]))


def _known(event: Event) -> dict[str, object]:
    """What is known of whom the event is about. Without `who`, a field can tell the principal."""
    who = event.who
    if who is None:
        return {name: event.fields[name] for name in ("principal",) if name in event.fields}
    known = {
        "connection": who.connection,
        "address": who.address,
        "player": who.player,
        "principal": who.principal,
    }
    return {name: value for name, value in known.items() if value}


def _valid(value: Value) -> object:
    """`value` as JSON can hold it, which has no number for NaN and the infinite."""
    if isinstance(value, tuple):
        return [_valid(item) for item in value]
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    return value


def error_of(record: logging.LogRecord) -> tuple[str, str]:
    """The type and the trace of the exception of a plain record, or two empty texts."""
    error = record.exc_info[1] if record.exc_info else None
    if error is None:
        return "", ""
    # Whoever reports it, such as asyncio, cannot know what its message holds.
    return type(error).__name__, trace_of(error, messages=False)


def _name(player: str) -> str:
    """A player's name, in quotes if it could look like another part of the line."""
    # A number would pass for a principal.
    if _SIMPLE_NAME.fullmatch(player) and not player.isdecimal():
        return player
    escaped = player.replace("\\", r"\\").replace('"', r"\"")
    return f'"{_one_line(escaped)}"'


def _one_line(text: str) -> str:
    """`text` with everything but printable ASCII escaped."""
    return _UNPRINTABLE.sub(lambda found: ascii(found[0])[1:-1], text)
