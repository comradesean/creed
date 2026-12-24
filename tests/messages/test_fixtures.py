"""The invented requests in tests/fixtures/calls.json, which anybody can test with.

tools/make_fixtures.py makes them from the private captures. What fails here names a call and a
field, never a value.
"""

import importlib.util
import json
import sys
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from acb.builds import v1_00
from acb.capture import Call
from acb.messages.common import Gathering
from acb.messages.news import GetNewsMessages, NewsHeader, NewsRecipient
from acb.rmc import Protocol, ReplyEnvelope, RequestEnvelope
from acb.wire import (
    U32,
    AnyData,
    Buffer,
    Bytes,
    List,
    Map,
    Nested,
    QBuffer,
    Record,
    StationUrl,
    String,
    Url,
)
from acb.wire.fields import Field

_ROOT = Path(__file__).parents[2]
_FIXTURES = json.loads((_ROOT / "tests" / "fixtures" / "calls.json").read_text(encoding="utf-8"))

#: The calls whose request we captured, as (protocol, method).
CAPTURED = [
    *((Protocol.AUTHENTICATION, method) for method in (1, 3)),
    (Protocol.SECURE, 4),
    (Protocol.PERSISTENT_STORE, 4),
    (Protocol.UBI_ACCOUNT_MANAGEMENT, 3),
    (Protocol.PRIVILEGES, 1),
    (Protocol.LOCALIZATION, 2),
    (Protocol.TRACKING_EXT, 1),
    (Protocol.GAME_INFO, 5),
    *((Protocol.NAT_TRAVERSAL_RELAY, method) for method in (1, 2)),
    *((Protocol.GAME_SESSION, method) for method in (1, 2, 4, 5, 7, 8, 9, 21, 23)),
    (Protocol.CONTACTS_EXTENSIONS, 3),
    (Protocol.SONY_NP, 1),
    *((Protocol.NEWS, method) for method in (2, 8, 9, 10)),
    (Protocol.UBI_NEWS, 1),
    (Protocol.SINGLE_PLAYER_STATS, 1),
    *((Protocol.HERMES_PLAYER_STATS, method) for method in (2, 3, 4, 5)),
    (Protocol.UPLAY_WIN, 5),
]

#: Strings of the captures that a fixture may hold, because every console sends them.
ALLOWED = {
    "Code": "the game's only sort expression, in all 58 captured GetRewards requests",
    "Maintenance": "the news type the client asks for; a name of the protocol",
    "SonyNPTicket": "the class name of the PSN ticket in RegisterEx",
    "Player": "the name our Go server gives in GetAccount when it has none (uplayprobe expects it)",
}

#: Fields that hold a principal or the number of a session, gathering or news item.
_IDENTITY_NAMES = {
    "pid",
    "pids",
    "principal",
    "source_principal",
    "target_principal",
    "owner_principal",
    "host_principal",
    "sender_principal",
    "participants",
    "public_participants",
    "private_participants",
    "player_id",
    "player_ids",
    "friend_ids",
    "session_id",
    "connection_id",
}
_IDENTITY_FIELDS = {
    (Gathering, "id"),
    (NewsRecipient, "id"),
    (NewsHeader, "id"),
    (NewsHeader, "recipient_id"),
    (GetNewsMessages, "ids"),
}
#: Shorter runs of a captured buffer, or ones with fewer different bytes, say nothing.
_WINDOW, _DISTINCT = 8, 5

Value = tuple[str, str, Any]  # "text", "blob" or "identity"; the field's path; the value


def _values(record: Record, path: str = "") -> Iterator[Value]:
    """Everything in `record` that could come from a player or a session, by field type."""
    for field in record.fields():
        identity = field.name in _IDENTITY_NAMES or (type(record), field.name) in _IDENTITY_FIELDS
        yield from _value(field, getattr(record, field.name), path + field.name, identity)


def _value(field: Field[Any], value: Any, path: str, identity: bool) -> Iterator[Value]:
    match field:
        case Nested():
            yield from _values(value, f"{path}.")
        case List():
            for item in value:
                yield from _value(field.item, item, f"{path}[]", identity)
        case Map():
            for key, item in value.items():
                yield from _value(field.key, key, f"{path}{{key}}", identity)
                yield from _value(field.value, item, f"{path}{{value}}", identity)
        case String():
            yield "text", path, value
        case StationUrl():
            assert isinstance(value, Url)
            for key, text in value.params.items():
                yield "text", f"{path}.{key}", text
        case AnyData():
            yield "text", f"{path}.class_name", value.class_name
            yield "blob", f"{path}.contents", value.contents
        case Buffer() | QBuffer() | Bytes():
            yield "blob", path, value
        case U32() if identity:
            yield "identity", path, value


def _windows(data: bytes) -> Iterator[bytes]:
    size = min(_WINDOW, len(data))
    for start in range(len(data) - size + 1):
        window = data[start : start + size]
        if len(set(window)) >= min(_DISTINCT, size // 2 + 1):
            yield window


def _leaks(
    captured: list[Value], fixtures: list[tuple[str, bytes, Record]]
) -> tuple[list[str], int]:
    """What of `captured` shows up in `fixtures`, as call and field, and how much was compared."""
    texts = {
        value.lower().encode("latin-1")
        for kind, path, value in captured
        if kind == "text"
        and value not in ALLOWED
        and (len(value) >= 4 or (path.endswith(".address") and value))
    }
    identities = {value for kind, _, value in captured if kind == "identity" and value}
    blobs = {value for kind, _, value in captured if kind == "blob" and len(value) >= 4}
    windows = {
        body[start : start + size]
        for _, body, _ in fixtures
        for size in range(4, _WINDOW + 1)
        for start in range(len(body) - size + 1)
    }
    from_blobs = {window for blob in blobs for window in _windows(blob)} & windows

    found = set()
    for where, body, record in fixtures:
        lower = body.lower()
        values = list(_values(record))
        for text in texts:
            if text in lower:
                holding = text.decode("latin-1")
                fields = [p for k, p, v in values if k == "text" and holding in v.lower()]
                found.update(f"{where} {path}: a captured string" for path in fields or ["body"])
        for kind, path, value in values:
            if kind == "identity" and value in identities:
                found.add(f"{where} {path}: a captured identity")
        if any(window in body for window in from_blobs):
            found.add(f"{where} body: bytes of a captured buffer")
    return sorted(found), len(texts) + len(identities) + len(blobs)


def _decoded() -> list[tuple[str, bytes, Record]]:
    fixtures = []
    for entry in _FIXTURES:
        request = v1_00.BUILD.calls.find(entry["protocol"], entry["method"])
        assert request is not None, entry["call"]
        body = bytes.fromhex(entry["body"])
        fixtures.append((f"{entry['call']} ({entry['size']} bytes)", body, request.decode(body)))
    return fixtures


def test_every_captured_call_has_a_fixture() -> None:
    assert len(set(CAPTURED)) == 33
    assert {(entry["protocol"], entry["method"]) for entry in _FIXTURES} == set(CAPTURED)
    assert {(call.protocol, call.method) for call in v1_00.BUILD.captured} == set(CAPTURED)


def test_fixtures_replay() -> None:
    for entry, (where, body, record) in zip(_FIXTURES, _decoded(), strict=True):
        assert type(record).__name__ == entry["call"], where
        assert len(body) == entry["size"], where
        assert record.encode() == body, where


def _make_fixtures() -> ModuleType:
    path = _ROOT / "tools" / "make_fixtures.py"
    spec = importlib.util.spec_from_file_location("make_fixtures", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_every_value_of_a_fixture_is_the_invented_one() -> None:
    """Replacing the values of a fixture again changes nothing, so none of them is left over."""
    tool = _make_fixtures()
    changed = [where for where, _, record in _decoded() if tool.invent(record) != record]
    assert not changed


def test_a_field_without_a_rule_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    tool = _make_fixtures()
    _, _, login = next(f for f in _decoded() if f[0].startswith("Login "))
    monkeypatch.setitem(tool.RULES, type(login), {})
    with pytest.raises(tool.NoRule, match="Login.username"):
        tool.invent(login)
    monkeypatch.delitem(tool.RULES, type(login))
    with pytest.raises(tool.NoRule, match="Login"):
        tool.invent(login)


def test_an_attribute_without_a_rule_is_refused() -> None:
    tool = _make_fixtures()
    _, _, search = next(f for f in _decoded() if f[0].startswith("SearchSessions "))
    search.parameters[0].id = 0x72
    with pytest.raises(tool.NoRule, match="SessionProperty"):
        tool.invent(search)


def test_a_planted_value_is_found_and_not_shown() -> None:
    fixtures = [f for f in _decoded() if f[0].startswith(("Login ", "RequestTicket "))]
    where, body, login = fixtures[0]
    ticket = next(f for f in fixtures if f[0].startswith("RequestTicket "))
    captured: list[Value] = [
        ("text", "username", login.username.upper()),
        ("identity", "source_principal", ticket[2].source_principal),
        ("blob", "ticket", b"-" * 3 + body),
    ]
    found, _ = _leaks(captured, fixtures)
    assert f"{where} username: a captured string" in found
    assert f"{ticket[0]} source_principal: a captured identity" in found
    assert f"{where} body: bytes of a captured buffer" in found
    assert not [line for line in found if login.username in line]


def test_no_fixture_holds_a_captured_value(captured_calls: list[Call]) -> None:
    captured: list[Value] = []
    for call in captured_calls:
        envelope = call.envelope
        if not isinstance(envelope, RequestEnvelope | ReplyEnvelope):
            continue
        request = v1_00.BUILD.calls.find(envelope.protocol, envelope.method)
        assert request is not None
        record: type[Record] = request
        if isinstance(envelope, ReplyEnvelope):
            record = v1_00.BUILD.calls.reply_to(request)
        try:
            captured += _values(record.decode(envelope.body))
        except Exception:  # noqa: BLE001, S112 - test_replay reports these; the text may quote them
            continue
    found, compared = _leaks(captured, _decoded())
    print(f"compared {compared} captured values with {len(_FIXTURES)} fixtures")
    assert compared > 100
    assert not found, "\n".join(found)
