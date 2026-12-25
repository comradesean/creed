"""Reads what a server of a test has logged, also while it runs."""

import json
import logging
import time
from itertools import count
from pathlib import Path
from typing import Any

import pytest

from acb.log import Event, EventLog, Levels, LogSettings, as_line

#: For a server whose log a test reads: the file gets everything.
ALL_IN_FILE = LogSettings(file=Levels(logging.DEBUG))

_marks = count(1)


def caught(caplog: pytest.LogCaptureFixture, name: str = "") -> list[Event]:
    """The events that `caplog` holds, all or those of one name. Without a server."""
    found = [record.msg for record in caplog.records if isinstance(record.msg, Event)]
    return [event for event in found if name in ("", event.name)]


def entries(folder: Path) -> list[dict[str, Any]]:
    """The entries of a run's log, after the last of them is written."""
    mark = 0
    if logging.getLogger("acb").handlers:  # the server runs
        mark = next(_marks)
        EventLog("server").error("test.mark", "mark {mark}", mark=mark)
    limit = time.monotonic() + 10
    while True:
        # What comes after the last line end is still being written.
        lines = (folder / "events.jsonl").read_bytes().split(b"\n")[:-1]
        found = [json.loads(line) for line in lines]
        marks = [entry["mark"] for entry in found if entry["event"] == "test.mark"]
        if not mark or mark in marks:
            return [entry for entry in found if entry["event"] != "test.mark"]
        assert time.monotonic() < limit, "the log is not written"
        time.sleep(0.005)


def log_text(folder: Path) -> str:
    """The same as the console shows it."""
    return "".join(f"{as_line(entry)}\n" for entry in entries(folder))
