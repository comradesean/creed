"""The event log: what the `acb` loggers say, on the console and in `events.log`.

No line holds a control character, whoever supplied its text. What is logged is the
business of who logs it: never a ticket, a key or a password.
"""

import logging
import re
import sys
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path

# asyncio reports what goes wrong in callbacks and tasks on its own logger.
_LOGGERS = ("acb", "asyncio")
_UNPRINTABLE = re.compile(r"[^ -~]")


def _one_line(text: str) -> str:
    """`text` with everything but printable ASCII escaped."""
    return _UNPRINTABLE.sub(lambda found: ascii(found[0])[1:-1], text)


class _Formatter(logging.Formatter):
    def __init__(self, *, tracebacks: bool) -> None:
        super().__init__()
        self._tracebacks = tracebacks

    def format(self, record: logging.LogRecord) -> str:
        when = self.formatTime(record, "%Y-%m-%d %H:%M:%S")
        message = _one_line(record.getMessage())
        line = f"{when}.{int(record.msecs):03d} {record.levelname} {record.name}: {message}"
        if self._tracebacks and record.exc_info:
            # Indented, so that text inside an error cannot pass for an event.
            trace = self.formatException(record.exc_info)
            line += "".join(f"\n    {_one_line(part)}" for part in trace.split("\n"))
        return line


@dataclass
class _Notice:
    """Tells the console, once, that the log has failed.

    What `logging` does itself would print the arguments of the record, unescaped.
    """

    told: bool = False

    def report(self) -> None:
        if self.told:
            return
        self.told = True
        error = sys.exception()
        # There may be no console, and there is nowhere else to say so.
        with suppress(Exception):
            print(f"acb: the event log failed: {type(error).__name__}", file=sys.stderr)


class _Console(logging.StreamHandler):  # type: ignore[type-arg]
    def __init__(self, notice: _Notice) -> None:
        super().__init__()
        self._notice = notice
        self.setFormatter(_Formatter(tracebacks=False))

    def handleError(self, record: logging.LogRecord) -> None:
        self._notice.report()


class _File(logging.FileHandler):
    def __init__(self, path: Path, notice: _Notice) -> None:
        super().__init__(path, encoding="utf-8")
        self._notice = notice
        self.setFormatter(_Formatter(tracebacks=True))

    def handleError(self, record: logging.LogRecord) -> None:
        self._notice.report()


@dataclass
class _Started:
    handlers: tuple[logging.Handler, ...]
    #: Each logger with the level and `propagate` it had before.
    loggers: list[tuple[logging.Logger, int, bool]]


_started: _Started | None = None


def start_event_log(folder: Path, level: str) -> None:
    """Sends events to the console from `level` up, and all of them to `events.log`."""
    global _started
    stop_event_log()
    notice = _Notice()
    console = _Console(notice)
    console.setLevel(level)
    handlers = (console, _File(folder / "events.log", notice))
    loggers = []
    for name in _LOGGERS:
        logger = logging.getLogger(name)
        loggers.append((logger, logger.level, logger.propagate))
        # The root logger's handlers would print the text unescaped.
        logger.propagate = False
        for handler in handlers:
            logger.addHandler(handler)
    logging.getLogger("acb").setLevel(logging.DEBUG)
    _started = _Started(handlers, loggers)


def stop_event_log() -> None:
    """Closes the file and leaves the loggers as they were. Safe to call twice."""
    global _started
    if _started is None:
        return
    started, _started = _started, None
    for logger, level, propagate in started.loggers:
        for handler in started.handlers:
            logger.removeHandler(handler)
        logger.setLevel(level)
        logger.propagate = propagate
    for handler in started.handlers:
        handler.close()
