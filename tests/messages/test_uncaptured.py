"""Calls that no capture holds, each written and read back with every field set.

A round trip shows that a layout can be coded, not that the game sends it that way.
"""

from typing import Any

import pytest

from acb.builds import v1_00
from acb.capture import Call
from acb.rmc import RequestEnvelope
from acb.wire import (
    AnyData,
    AnyValue,
    Bool,
    Buffer,
    Bytes,
    DateTime,
    List,
    Map,
    Moment,
    Nested,
    QBuffer,
    Record,
    StationUrl,
    String,
    Url,
)
from acb.wire.fields import Field

#: (protocol, method) -> where the layout comes from.
UNCAPTURED: dict[tuple[int, int], str] = {
    (0x0A, 2): "protos/rmc_bodies.ksy login_ex_request; the reply of Login",
    (0x0B, 1): "internal/services/secure.go; the reply decoder UPlayBrowser.ppu.elf 1.0 0x2eddf0",
    (0x2A, 6): "request encoder 0x14a2a60; search result decoder 0x14a3608",
    (0x53, 2): "the DDL embedded in the program, docs/ddl/mp_scimitar_fin.ddl.md",
    (0x6C, 6): "marshaller 0x14b1da0 and element writer 0x14a2a60, docs/leaderboards.md",
    (0x78, 7): "UPlayBrowser.ppu.elf 1.0 stub 0x13fb84 and list reader 0x3f898c",
    (0x78, 8): "a logged body, docs/uplay.md; UPlayBrowser.ppu.elf 1.0 reader 0x170710",
    (0x78, 9): "a logged body, docs/uplay.md; UPlayBrowser.ppu.elf 1.0 list reader 0x3f898c",
    (0x78, 11): "UPlayBrowser.ppu.elf 1.0 reply decoder arm 0x13f660",
}


def _value(field: Field[Any]) -> Any:
    """A value that is not the default of `field`."""
    match field:
        case Nested():
            return _filled(field.record)
        case List():
            return [_value(field.item)]
        case Map():
            return {_value(field.key): _value(field.value)}
        case Bool():
            return True
        case String():
            return "testplayer1"
        case Buffer() | QBuffer():
            return b"\x01"
        case Bytes():
            return b"\x01" * field.min_size
        case DateTime():
            return Moment(1)
        case StationUrl():
            return Url("prudps", {"address": "192.0.2.1", "port": "1"})
        case AnyData():
            return AnyValue("name", b"\x01")
        case _:  # the numbers
            return type(field.new_default())(1)


def _filled(record: type[Record]) -> Record:
    return record(**{field.name: _value(field) for field in record.fields()})


def _classes(call: tuple[int, int]) -> tuple[type[Record], type[Record]]:
    request = v1_00.BUILD.calls.find(*call)
    assert request is not None
    return request, v1_00.BUILD.calls.reply_to(request)


@pytest.mark.parametrize("call", sorted(UNCAPTURED))
def test_uncaptured_messages_survive_a_round_trip(call: tuple[int, int]) -> None:
    for record in _classes(call):
        filled = _filled(record)
        for field in record.fields():
            assert getattr(filled, field.name) != field.new_default(), field.name
        assert record.decode(filled.encode()) == filled


def test_uncaptured_calls_are_not_in_the_captures(captured_calls: list[Call]) -> None:
    """One that is belongs in EXPECTED_CALLS of test_replay, where its bytes are checked."""
    seen = {
        (call.envelope.protocol, call.envelope.method)
        for call in captured_calls
        if isinstance(call.envelope, RequestEnvelope)
    }
    assert not sorted(seen & UNCAPTURED.keys())
