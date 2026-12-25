"""Calls that no capture holds, each written and read back with every field set.

A round trip shows that a layout can be coded, not that the game sends it that way.
"""

import importlib.util
import os
import sys
from collections.abc import Iterable
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from acb import evidence
from acb.builds import v1_00
from acb.capture import Call
from acb.messages import virgin
from acb.rmc import Protocol, RequestEnvelope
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

_ROOT = Path(__file__).parents[2]
_DDL = "the DDL embedded in EBOOT.elf, docs/ddl/EBOOT.ddl.md"
_STUB = "UPlayBrowser.ppu.elf 1.0 stub"
_INVITATION = "internal/services/gamesession.go and ref/acb-rdv only"
_HANDLER = "the client's handler for calls of the server"
_CHALLENGES = "the reply decoders, research/notes/2026-12-25-challenge-replies.md"
_READ = "read from the 1.0 programs, research/notes/2026-12-24-call-audit.md"

#: (protocol, method) -> where the layout comes from.
UNCAPTURED: dict[tuple[int, int], str] = {
    (0x01, 1): _HANDLER,
    (0x03, 3): _READ,
    (0x0A, 2): "LoginEx marshaller 0x141f8e8; the reply of Login",
    (0x0B, 1): "writer 0x141f49c; the reply decoder UPlayBrowser.ppu.elf 1.0 0x2eddf0",
    (0x0B, 2): _READ,
    (0x0E, 1): _HANDLER,
    (0x18, 2): _READ,
    **{(0x19, method): _READ for method in (1, 4, 21, 23, 24, 26)},
    (0x1D, 1): f"{_STUB} 0x2fe3e0; two logged bodies, docs/auth-model.md",
    (0x1D, 4): f"{_STUB} 0x2fdb04; logged bodies",
    (0x1D, 5): f"{_STUB} 0x2fd5c0; logged bodies",
    (0x1D, 6): f"{_STUB} 0x2fe814; a logged body",
    (0x1D, 7): f"{_STUB} 0x2fd0a4, docs/auth-model.md",
    (0x1D, 8): f"{_STUB} 0x2fcc20, docs/auth-model.md",
    (0x1D, 9): f"{_STUB} 0x2fc79c, docs/auth-model.md",
    (0x23, 2): _READ,
    (0x23, 3): _READ,
    **{(0x24, method): _READ for method in range(1, 5)},
    (0x2A, 6): "writer 0x14a6320; search result decoder 0x14a3608",
    (0x2A, 12): _INVITATION,
    (0x2A, 14): _INVITATION,
    (0x2A, 17): _INVITATION,
    (0x53, 2): "EBOOT 1.0 writer 0x740440; the DDL, docs/ddl/mp_scimitar_fin.ddl.md",
    (0x6C, 6): "marshaller 0x14b1da0 and element writer 0x14a2a60, docs/leaderboards.md",
    **{(0x70, method): _READ for method in (1, 2, 5, 6, 7, *range(9, 16))},
    (0x73, 1): f"{_DDL}; logged bodies",
    **{(0x73, method): f"{_DDL}; {_CHALLENGES}" for method in range(2, 7)},
    (0x78, 7): "UPlayBrowser.ppu.elf 1.0 stub 0x13fb84 and list reader 0x3f898c",
    (0x78, 8): "a logged body, docs/uplay.md; UPlayBrowser.ppu.elf 1.0 reader 0x170710",
    (0x78, 9): "a logged body, docs/uplay.md; UPlayBrowser.ppu.elf 1.0 list reader 0x3f898c",
    (0x78, 11): "UPlayBrowser.ppu.elf 1.0 reply decoder arm 0x13f660",
    (0x79, 1): f"{_DDL}; a logged body",
    **{(0x79, method): f"{_DDL}; docs/facebook.md" for method in range(2, 10)},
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


def test_uncaptured_calls_have_a_class() -> None:
    assert not [call for call in sorted(UNCAPTURED) if v1_00.BUILD.calls.find(*call) is None]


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


# Virgin, 0x76: only title update 01.05 has it, so it is no call of the 1.0 build.


def test_send_information_is_not_a_call_of_1_0() -> None:
    assert v1_00.BUILD.calls.find(Protocol.VIRGIN, 1) is None


def test_logged_virgin_reports_replay() -> None:
    """The bodies of internal/services/testdata, which hold numbers only."""
    lines = (_ROOT / "tests" / "fixtures" / "virgin_bodies.hex").read_text().split()
    assert len(lines) == 19
    reports = [virgin.SendInformation.decode(bytes.fromhex(line)) for line in lines]
    assert [report.encode().hex() for report in reports] == lines
    # What identifies the fields: our server's two principals, and opening and closing reports.
    assert {report.pid for report in reports} == {65536, 65537}
    assert all(report.begin.to_datetime() for report in reports)
    assert {report.end.packed == 0 for report in reports} == {False, True}


def test_virgin_messages_survive_a_round_trip() -> None:
    for record in virgin.SendInformation, virgin.SendInformationReply:
        filled = _filled(record)
        for field in record.fields():
            assert getattr(filled, field.name) != field.new_default(), field.name
        assert record.decode(filled.encode()) == filled


# What the Go server logged.


def test_the_evidence_marks_as_logged_only_calls_that_no_capture_holds() -> None:
    assert {(call.protocol, call.method) for call in evidence.V1_00.logged} <= UNCAPTURED.keys()


def _bodies_from_logs() -> ModuleType:
    path = _ROOT / "research" / "tools" / "bodies_from_logs.py"
    spec = importlib.util.spec_from_file_location("bodies_from_logs", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # the dataclass looks its module up
    spec.loader.exec_module(module)
    return module


def _check_logged(logged: Iterable[Any]) -> list[str]:
    """The bodies with a class that do not replay: the call and the size, never the body."""
    calls = v1_00.BUILD.calls.with_calls(virgin.SendInformation)
    failures: set[str] = set()
    for entry in logged:
        request = calls.find(entry.protocol, entry.method)
        if request is None or entry.body is None:
            continue
        try:
            replayed = request.decode(entry.body).encode() == entry.body
        except Exception:  # noqa: BLE001 - its text may quote the body
            replayed = False
        if not replayed:
            failures.add(f"{request.__name__}: {len(entry.body)} bytes do not replay")
    return sorted(failures)


def test_logged_bodies_replay() -> None:
    """Every whole body in the logs of a call with a class. The logs are private, as captures
    are: they are read from the folder ACB_LOGS names, else runtime/logs."""
    logged = _bodies_from_logs().read_logs(
        Path(os.environ.get("ACB_LOGS") or _ROOT / "runtime" / "logs")
    )
    if not logged:
        pytest.skip("no logged bodies: set ACB_LOGS")
    failures = _check_logged(logged)
    assert not failures, "\n".join(failures)
    # `acb.evidence` says which calls a log backs: a new one has to be added there.
    whole = {(entry.protocol, entry.method) for entry in logged if entry.body is not None}
    marked = {
        (call.protocol, call.method) for call in evidence.V1_00.captured | evidence.V1_00.logged
    }
    assert not sorted((whole & {(c.protocol, c.method) for c in v1_00.BUILD.calls}) - marked)


_LINE = "time=t level=WARN msg=UNIMPLEMENTED protocol={} method={} body={}\n"


def test_a_logged_body_that_does_not_replay_is_reported_without_it() -> None:
    logged = _bodies_from_logs().Logged
    bad, cut = logged(0x6C, 6, b"testplayer1"), logged(0x6C, 6, None)
    unknown = logged(0x6C, 7, b"testplayer1")
    assert _check_logged([bad, bad, cut, unknown]) == [
        "ReadLeaderboardByNames: 11 bytes do not replay"
    ]


_OLD_LINE = 'time=t msg="made up" call=UbiAccountManagement.UbiSignin callID=1 body={} note=n\n'


def test_the_log_reader_reads_both_line_shapes_and_prints_no_body(tmp_path: Path) -> None:
    secret = "0c007465737470"  # made up
    (tmp_path / "a.log").write_text(
        _LINE.format("HermesPlayerStats", 6, secret)
        + _LINE.format("Protocol(0x73)", 1, '""')
        + _OLD_LINE.format(secret)
        + _LINE.format("News", 9, "0c0074...")  # shortened by the log
        + 'time=t msg=other body="name=testplayer1"\n'
        + _LINE.format("News", 9, "0c00").rstrip("\n"),  # the file stops mid-line
        encoding="utf-8",
    )
    tool = _bodies_from_logs()
    logged = tool.read_logs(tmp_path)
    assert [(entry.protocol, entry.method, entry.body) for entry in logged] == [
        (0x6C, 6, bytes.fromhex(secret)),
        (0x73, 1, b""),
        (0x1D, 4, bytes.fromhex(secret)),
        (0x1F, 9, None),
        (0x1F, 9, None),
    ]
    printed = "\n".join(tool.summary(logged))
    assert "NEWS/9: 2 calls, 2 truncated" in printed
    assert "UBI_ACCOUNT_MANAGEMENT/4: 1 calls, 7 bytes x1" in printed
    shown = printed + repr(logged)
    for leak in (secret, "testp", repr(bytes.fromhex(secret))):
        assert leak not in shown
