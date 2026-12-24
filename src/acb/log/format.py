"""An event as one line of JSON, and that as a line of the console.

No line holds a control character, whoever supplied its text.
"""

import json
import logging
import re
import traceback
from collections.abc import Mapping
from datetime import UTC, datetime

from acb.log.event import Event

_UNPRINTABLE = re.compile(r"[^ -~]")


def area_of(record: logging.LogRecord) -> str:
    """The area a record belongs to. Loggers of others, such as asyncio's, are the server's."""
    package, _, area = record.name.partition(".")
    return area if package == "acb" and area else "server"


def as_json(record: logging.LogRecord) -> str:
    """The entry of a record for the file: one line of ASCII, without its end.

    A record that is not from an `EventLog` becomes the event `log.message`.
    """
    when = datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds")
    event = record.msg if isinstance(record.msg, Event) else None
    text = record.getMessage()
    error, trace = (event.error, event.trace) if event else _error_of(record)
    entry: dict[str, object] = {
        "time": when.replace("+00:00", "Z"),
        "level": record.levelname,
        "area": area_of(record),
        "event": event.name if event else "log.message",
        "text": f"{text}: {error}" if error else text,
    }
    if event:
        entry |= _known(event)
        entry |= {name: value for name, value in event.fields.items() if name != "principal"}
    if trace:
        entry["trace"] = trace
    return json.dumps(entry)


def as_line(entry: Mapping[str, object]) -> str:
    """An entry, read back from `as_json`, as the console shows it: in local time, without trace."""
    when = datetime.fromisoformat(str(entry["time"])).astimezone()
    who = []
    if connection := entry.get("connection"):
        who.append(f"#{connection}")
    if player := entry.get("player"):
        who.append(str(player))
    line = f"{when:%H:%M:%S}.{when.microsecond // 1000:03d} {entry['level']!s:7} "
    line += "  ".join([f"{entry['area']!s:11}", *([" ".join(who)] if who else []), ""])
    return _one_line(line + str(entry["text"]))


def _known(event: Event) -> dict[str, object]:
    """What is known of whom the event is about. Without `who`, a field can tell the principal."""
    who = event.who
    known: dict[str, object] = (
        {
            "connection": who.connection,
            "address": who.address,
            "player": who.player,
            "principal": who.principal,
        }
        if who
        else {"principal": event.fields.get("principal")}
    )
    return {name: value for name, value in known.items() if value}


def _error_of(record: logging.LogRecord) -> tuple[str, str]:
    """The type and the trace of the exception of a plain record, or two empty texts."""
    if not record.exc_info or record.exc_info[0] is None:
        return "", ""
    trace = "".join(traceback.format_exception(*record.exc_info)).rstrip("\n")
    return record.exc_info[0].__name__, trace


def _one_line(text: str) -> str:
    """`text` with everything but printable ASCII escaped."""
    return _UNPRINTABLE.sub(lambda found: ascii(found[0])[1:-1], text)
