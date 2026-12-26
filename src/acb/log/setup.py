"""The settings of the log, and its start and stop."""

import logging
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType

from acb.log.event import AREAS
from acb.log.format import area_of
from acb.log.writer import ConsoleSink, Counts, FileSink, Output, Writer

#: Above every level that is logged with.
OFF = logging.CRITICAL + 10

LEVELS: Mapping[str, int] = MappingProxyType(
    {
        "DEBUG": logging.DEBUG,
        "INFO": logging.INFO,
        "WARNING": logging.WARNING,
        "ERROR": logging.ERROR,
        "OFF": OFF,
    }
)

#: Each logger and the area whose level it has. asyncio reports what goes wrong in callbacks
#: and tasks on its own.
_LOGGERS = {f"acb.{area}": area for area in AREAS} | {"asyncio": "server"}

#: Those that get the writer. Those of the areas pass their records on to "acb".
_TOP = ("acb", "asyncio")

#: How many seconds the writer has to finish.
_FINISH = 2.0


@dataclass(frozen=True)
class Levels:
    """From which level up an output takes events: for everything, and for areas that differ."""

    default: int = logging.INFO
    areas: Mapping[str, int] = MappingProxyType({})

    def of(self, area: str) -> int:
        return self.areas.get(area, self.default)

    def __str__(self) -> str:
        """As in "INFO, matchmaking DEBUG"."""
        names = {level: name for name, level in LEVELS.items()}
        parts = [names.get(self.default, str(self.default))]
        parts += [f"{area} {names.get(level, str(level))}" for area, level in self.areas.items()]
        return ", ".join(parts)


@dataclass(frozen=True)
class LogSettings:
    console: Levels = Levels()
    file: Levels = Levels()
    #: How many runs keep their event logs, see `clean_up`.
    keep_runs: int = 30
    #: How large the event log of one run may get.
    run_megabytes: int = 100


@dataclass
class _Started:
    writer: Writer
    #: Each logger with the level and `propagate` it had before.
    loggers: list[tuple[logging.Logger, int, bool]]


_started: _Started | None = None


def start_logging(folder: Path, settings: LogSettings) -> None:
    """Sends events to the console and to `events.jsonl` in `folder`, each from its levels up.

    Takes the place of an earlier start. Raises `OSError` if the file cannot be made, and
    `RuntimeError` if the system gives no thread; then nothing is changed.
    """
    global _started
    stop_logging()
    file = FileSink(folder, settings.run_megabytes * 1_000_000)
    file.open()
    console = ConsoleSink()
    try:
        writer = Writer(
            Output(file, _wants(settings.file)), Output(console, _wants(settings.console))
        )
    except RuntimeError:
        file.close()
        console.close()
        raise
    loggers = []
    for name in dict.fromkeys((*_LOGGERS, *_TOP)):
        logger = logging.getLogger(name)
        loggers.append((logger, logger.level, logger.propagate))
        if area := _LOGGERS.get(name):
            # What neither output wants ends at the first check.
            logger.setLevel(min(settings.console.of(area), settings.file.of(area)))
        if name in _TOP:
            # The root logger's handlers would print the text unescaped.
            logger.propagate = False
            logger.addHandler(writer)
    _started = _Started(writer, loggers)


def _wants(levels: Levels) -> Callable[[logging.LogRecord], bool]:
    return lambda record: record.levelno >= levels.of(area_of(record))


def log_counts() -> Counts:
    """What was logged since `start_logging`, or nothing without it."""
    return _started.writer.counts() if _started else Counts(0, 0, 0)


def stop_logging() -> None:
    """Writes what is waiting, for a few seconds at most, and leaves the loggers as they were.

    Safe to call twice.
    """
    global _started
    if _started is None:
        return
    started, _started = _started, None
    try:
        # A console that did not get all is stuck or gone, and the file has the rest.
        started.writer.stop(time.monotonic() + _FINISH)
    finally:
        for logger, level, propagate in started.loggers:
            logger.removeHandler(started.writer)
            logger.setLevel(level)
            logger.propagate = propagate
