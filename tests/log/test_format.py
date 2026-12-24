"""An event as JSON and as a line of the console."""

import json
import logging
import sys
from datetime import UTC, datetime
from typing import Any

import pytest

from acb.log import EventLog, Who, area_of, as_json, as_line

EVENTS = EventLog("matchmaking")
WHO = Who(4, "192.0.2.7:3658", "testplayer1", 65536)
CREATED = "session {session} created: mode {mode}, type {type}"
#: In local time, as the console shows it.
WHEN = datetime(2026, 12, 24, 17, 23, 1, 722_000)


@pytest.fixture(autouse=True)
def _on(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG, "acb")


def written(caplog: pytest.LogCaptureFixture) -> dict[str, Any]:
    """The entry of the only record, as it is read back from the file."""
    [record] = caplog.records
    record.created = WHEN.timestamp()
    line = as_json(record)
    assert line.isascii()
    assert line.isprintable()
    entry = json.loads(line)
    assert isinstance(entry, dict)
    return entry


def test_an_event_as_json(caplog: pytest.LogCaptureFixture) -> None:
    EVENTS.info("session.created", CREATED, who=WHO, session=1, mode=5, type=2)
    utc = WHEN.astimezone(UTC)
    assert list(written(caplog).items()) == [
        ("time", utc.strftime("%Y-%m-%dT%H:%M:%S.722Z")),
        ("level", "INFO"),
        ("area", "matchmaking"),
        ("event", "session.created"),
        ("text", "session 1 created: mode 5, type 2"),
        ("connection", 4),
        ("address", "192.0.2.7:3658"),
        ("player", "testplayer1"),
        ("principal", 65536),
        ("session", 1),
        ("mode", 5),
        ("type", 2),
    ]


def test_only_what_is_known_of_who_is_written(caplog: pytest.LogCaptureFixture) -> None:
    EVENTS.info("session.ended", "", who=Who(connection=4), players=[1, 2])
    assert list(written(caplog))[5:] == ["connection", "players"]


def test_a_principal_without_who_stands_in_its_place(caplog: pytest.LogCaptureFixture) -> None:
    EVENTS.info("session.left", "", session=1, principal=65536)
    entry = written(caplog)
    assert list(entry)[5:] == ["principal", "session"]
    assert entry["principal"] == 65536


def test_an_event_as_a_line(caplog: pytest.LogCaptureFixture) -> None:
    EVENTS.info("session.created", CREATED, who=WHO, session=1, mode=5, type=2)
    assert as_line(written(caplog)) == (
        "17:23:01.722 INFO    matchmaking  #4 testplayer1  session 1 created: mode 5, type 2"
    )


@pytest.mark.parametrize(
    ("who", "shown"),
    [
        (None, "matchmaking  text"),
        (Who(), "matchmaking  text"),
        (Who(connection=4), "matchmaking  #4  text"),
        (Who(player="testplayer1"), "matchmaking  testplayer1  text"),
    ],
)
def test_a_line_has_what_is_known_of_who(
    who: Who | None, shown: str, caplog: pytest.LogCaptureFixture
) -> None:
    EVENTS.warning("a.b", "text", who=who)
    assert as_line(written(caplog)) == f"17:23:01.722 WARNING {shown}"


def test_the_text_of_every_area_starts_in_the_same_column(caplog: pytest.LogCaptureFixture) -> None:
    EventLog("web").info("web.request", "text")
    assert as_line(written(caplog)) == "17:23:01.722 INFO    web          text"


def test_text_from_outside_cannot_fake_a_line(caplog: pytest.LogCaptureFixture) -> None:
    name = "test\r\nplayer\x1b[2J\u202e\x7f\u2028"
    EVENTS.info("player.online", "{title} is online", who=Who(player=name), title=name)
    entry = written(caplog)
    assert entry["player"] == entry["title"] == name  # nothing is lost in the file
    escaped = r"test\r\nplayer\x1b[2J" + "\\u202e\\x7f\\u2028"
    assert as_line(entry) == (f"17:23:01.722 INFO    matchmaking  {escaped}  {escaped} is online")


def test_a_plain_record_becomes_a_message(caplog: pytest.LogCaptureFixture) -> None:
    logging.getLogger("asyncio").warning("slow: %d ms", 200)
    entry = written(caplog)
    assert list(entry)[1:] == ["level", "area", "event", "text"]
    assert (entry["area"], entry["event"], entry["text"]) == (
        "server",
        "log.message",
        "slow: 200 ms",
    )


@pytest.mark.parametrize(
    ("logger", "area"),
    [("acb.call", "call"), ("asyncio", "server"), ("acb", "server"), ("acbx.call", "server")],
)
def test_the_area_of_a_record(logger: str, area: str) -> None:
    assert area_of(logging.makeLogRecord({"name": logger})) == area


@pytest.mark.parametrize("plain", [False, True])
def test_a_trace_is_in_the_json_only(plain: bool, caplog: pytest.LogCaptureFixture) -> None:
    try:
        raise ValueError("first\nsecond")
    except ValueError as error:
        if plain:
            logging.getLogger("asyncio").exception("failed")
        else:
            EVENTS.error("a.b", "failed", error=error)
    entry = written(caplog)
    assert entry["trace"].startswith("Traceback (most recent call last):\n")
    assert entry["trace"].endswith("ValueError: first\nsecond")
    line = as_line(entry)
    assert line.endswith("  failed: ValueError")
    assert "Traceback" not in line


def test_a_record_without_an_error_has_no_trace(caplog: pytest.LogCaptureFixture) -> None:
    assert sys.exception() is None
    logging.getLogger("asyncio").exception("failed")  # exc_info is three times None
    entry = written(caplog)
    assert "trace" not in entry
    assert entry["text"] == "failed"
