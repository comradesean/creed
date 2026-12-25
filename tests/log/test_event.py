"""Events: what is kept of them, and when."""

import logging
from dataclasses import FrozenInstanceError
from enum import IntEnum

import pytest

from acb.log import AREAS, Event, EventLog, Who, label

EVENTS = EventLog("matchmaking")
CREATED = "session {session} created: mode {mode}, type {type}"


class Mode(IntEnum):
    WANTED = 5


class Untouchable:
    def __str__(self) -> str:
        raise AssertionError("turned into text")

    __repr__ = __str__

    def __format__(self, spec: str) -> str:
        raise AssertionError("formatted")


@pytest.fixture(autouse=True)
def _on(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG, "acb.matchmaking")


def logged(caplog: pytest.LogCaptureFixture) -> Event:
    [record] = caplog.records
    assert isinstance(record.msg, Event)
    return record.msg


def test_an_event_that_is_off_is_not_touched(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.WARNING, "acb.matchmaking")
    assert not EVENTS.enabled(logging.INFO)
    assert EVENTS.enabled(logging.WARNING)
    EVENTS.debug("session.created", "{session}", session=Untouchable())
    EVENTS.info("session.created", "{session}", session=Untouchable())
    EVENTS.log(logging.INFO, "session.created", "{session}", session=Untouchable())
    assert caplog.records == []


def test_the_text_is_filled_in_from_the_fields(caplog: pytest.LogCaptureFixture) -> None:
    who = Who(4, "192.0.2.7:3658", "testplayer1", 65536)
    EVENTS.info("session.created", CREATED, who=who, session=1, mode=5, type=2)
    event = logged(caplog)
    assert (event.name, event.who) == ("session.created", who)
    assert dict(event.fields) == {"session": 1, "mode": 5, "type": 2}
    assert str(event) == "session 1 created: mode 5, type 2"
    assert caplog.records[0].getMessage() == str(event)


def test_braces_in_a_value_are_not_filled_in(caplog: pytest.LogCaptureFixture) -> None:
    EVENTS.info("session.created", "{title}", title="{session} %s", session=1)
    assert str(logged(caplog)) == "{session} %s"


def test_each_method_has_its_level(caplog: pytest.LogCaptureFixture) -> None:
    EVENTS.debug("a.b", "")
    EVENTS.info("a.b", "")
    EVENTS.warning("a.b", "")
    EVENTS.error("a.b", "")
    EVENTS.log(logging.WARNING, "a.b", "")
    assert [record.levelname for record in caplog.records] == [
        "DEBUG",
        "INFO",
        "WARNING",
        "ERROR",
        "WARNING",
    ]
    assert {record.name for record in caplog.records} == {"acb.matchmaking"}
    assert {record.funcName for record in caplog.records} == {"test_each_method_has_its_level"}


def test_a_list_that_changes_later_is_kept_as_it_was(caplog: pytest.LogCaptureFixture) -> None:
    inner = [2, 3]
    players = [1, inner]
    EVENTS.info("session.left", "{principals} left", principals=players)
    inner.append(4)
    players.clear()
    event = logged(caplog)
    assert event.fields["principals"] == (1, (2, 3))
    assert str(event) == "1, (2, 3) left"


@pytest.mark.parametrize(
    ("principals", "shown"),
    [([], "none"), ([65536], "65536"), ([65536, 65537], "65536, 65537"), (["a", None], "a, None")],
)
def test_a_list_reads_as_a_list(
    principals: list[object], shown: str, caplog: pytest.LogCaptureFixture
) -> None:
    EVENTS.info("session.left", "left by {principals}", principals=principals)
    event = logged(caplog)
    assert str(event) == f"left by {shown}"
    assert event.fields["principals"] == tuple(principals)


def test_an_event_cannot_be_changed(caplog: pytest.LogCaptureFixture) -> None:
    EVENTS.info("session.ended", "", session=1)
    event = logged(caplog)
    with pytest.raises(FrozenInstanceError):
        event.name = "session.created"  # type: ignore[misc]
    with pytest.raises(TypeError):
        event.fields["session"] = 2  # type: ignore[index]


def test_subclasses_of_plain_types_become_plain(caplog: pytest.LogCaptureFixture) -> None:
    class Name(str):
        def __str__(self) -> str:
            return "changed"

    class Seconds(float):
        pass

    EVENTS.info(
        "a.b", "", mode=Mode.WANTED, name=Name("kept"), seconds=Seconds(1.5), on=True, no=None
    )
    fields = logged(caplog).fields
    assert dict(fields) == {"mode": 5, "name": "kept", "seconds": 1.5, "on": True, "no": None}
    assert [type(value) for value in fields.values()] == [int, str, float, bool, type(None)]


@pytest.mark.parametrize("value", [b"secret", {"a": 1}, {1}, object(), [1, b"secret"]])
def test_a_value_of_another_type_is_refused(value: object) -> None:
    with pytest.raises(TypeError, match="'value'") as caught:
        EVENTS.info("a.b", "", value=value)
    assert "secret" not in str(caught.value)


@pytest.mark.parametrize(
    "name",
    ["time", "level", "area", "event", "text", "connection", "address", "player", "trace"]
    + ["error", "messages"],
)
def test_a_field_may_not_have_a_name_of_the_entry(name: str) -> None:
    fields: dict[str, object] = {name: 1}
    with pytest.raises(ValueError, match=name):
        EVENTS.info("a.b", "", **fields)  # type: ignore[arg-type]


def test_a_long_text_is_cut_and_says_how_long_it_was(caplog: pytest.LogCaptureFixture) -> None:
    whole, long = "x" * 2000, "y" * 60_000
    EVENTS.info("a.b", "{long}", whole=whole, long=long, names=["short", [long]])
    event = logged(caplog)
    cut = "y" * 2000 + "... (60000 characters)"
    assert dict(event.fields) == {"whole": whole, "long": cut, "names": ("short", (cut,))}
    assert str(event) == cut


def test_a_trace_is_not_cut(caplog: pytest.LogCaptureFixture) -> None:
    EVENTS.error("a.b", "", error=ValueError("x" * 3000), messages=True)
    assert "x" * 3000 in logged(caplog).trace


def test_principal_is_a_field_only_without_who(caplog: pytest.LogCaptureFixture) -> None:
    EVENTS.info("player.online", "{principal} is online", principal=65536)
    assert str(logged(caplog)) == "65536 is online"
    with pytest.raises(ValueError, match="principal"):
        EVENTS.info("player.online", "", who=Who(4), principal=65536)


def test_the_trace_is_taken_at_the_call(caplog: pytest.LogCaptureFixture) -> None:
    error = ValueError(["before"])
    EVENTS.error("a.b", "failed", error=error, messages=True)
    error.args = ("after",)
    event = logged(caplog)
    assert "before" in event.trace
    assert "after" not in event.trace
    assert str(event) == "failed"


def test_every_method_takes_an_error(caplog: pytest.LogCaptureFixture) -> None:
    error = ValueError("the message")
    for method in (EVENTS.debug, EVENTS.info, EVENTS.warning, EVENTS.error):
        method("a.b", "", error=error)
        method("a.b", "", error=error, messages=True)
    EVENTS.log(logging.INFO, "a.b", "", error=error)
    EVENTS.log(logging.INFO, "a.b", "", error=error, messages=True)
    events = [record.msg for record in caplog.records]
    assert [event.trace for event in events] == ["ValueError", "ValueError: the message"] * 5
    assert {event.error for event in events} == {"ValueError"}


def test_who_is_kept_as_plain_values(caplog: pytest.LogCaptureFixture) -> None:
    class Name(str):
        pass

    EVENTS.info("a.b", "", who=Who(connection=Mode.WANTED, player=Name("testplayer1")))
    who = logged(caplog).who
    assert who == Who(connection=5, player="testplayer1")
    assert (type(who.connection), type(who.player)) == (int, str)


@pytest.mark.parametrize(
    "who",
    [
        Who(connection="4"),  # type: ignore[arg-type]
        Who(address=("192.0.2.7", 3658)),  # type: ignore[arg-type]
        Who(player=b"secret"),  # type: ignore[arg-type]
        Who(principal=None),  # type: ignore[arg-type]
        "testplayer1",
    ],
)
def test_a_wrong_who_is_refused(who: Who) -> None:
    with pytest.raises(TypeError) as caught:
        EVENTS.info("a.b", "", who=who)
    assert "secret" not in str(caught.value)


def test_an_unknown_area_is_refused() -> None:
    expected = "server web connection call matchmaking player account overlay statistics"
    assert expected.split() == list(AREAS)
    for area in AREAS:
        EventLog(area)
    with pytest.raises(ValueError, match="matchmakng"):
        EventLog("matchmakng")


def test_a_label_does_not_show_its_token() -> None:
    assert label("abc") == "ba7816bf"  # the SHA-256 of "abc" is the example of FIPS 180-2
    assert label("") == "-"
