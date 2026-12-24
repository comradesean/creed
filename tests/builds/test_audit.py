"""research/calls-1.00.json against the classes and the list of open questions.

The file is written by research/tools/list_calls.py, which needs the game's programs. These
tests need neither them nor the tool.

A row with the method null stands for a protocol that a program registers and whose calls nobody
has listed. So far that is the overlay's, UPlayBrowser.ppu.elf.
"""

import json
from pathlib import Path
from typing import Any

import pytest

from acb.builds import v1_00
from acb.capture import Call, Direction
from acb.rmc import RequestEnvelope

_RESEARCH = Path(__file__).parents[2] / "research"
_GAME = {"EBOOT.elf 1.0", "mp_scimitar_fin.elf 1.0"}
_OVERLAY = "UPlayBrowser.ppu.elf 1.0"
_SERVER = "the server"
_STATUSES = {"described", "open", "never sent"}


@pytest.fixture(scope="module")
def rows() -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = json.loads(
        (_RESEARCH / "calls-1.00.json").read_text(encoding="utf-8")
    )
    return found


def _numbers(row: dict[str, Any]) -> tuple[int, int | None]:
    return int(row["protocol"], 16), row["method"]


def test_each_row_is_one_call_of_one_program(rows: list[dict[str, Any]]) -> None:
    assert rows
    assert {row["status"] for row in rows} <= _STATUSES
    keys = [(row["program"], *_numbers(row)) for row in rows]
    assert len(set(keys)) == len(keys)


def test_described_calls_have_a_class(rows: list[dict[str, Any]]) -> None:
    for row in rows:
        if row["status"] == "described":
            assert v1_00.BUILD.calls.find(int(row["protocol"], 16), row["method"]), row


def test_a_name_is_the_name_of_the_class(rows: list[dict[str, Any]]) -> None:
    """A renamed class needs a new run of the tool."""
    for row in rows:
        if row["method"] is not None:
            call = v1_00.BUILD.calls.find(int(row["protocol"], 16), row["method"])
            assert call is None or row["name"] == call.__name__


def test_each_class_has_a_row(rows: list[dict[str, Any]]) -> None:
    listed = {_numbers(row) for row in rows}
    assert not [call for call in v1_00.BUILD.calls if (call.protocol, call.method) not in listed]


def test_nothing_sent_is_called_never_sent(rows: list[dict[str, Any]]) -> None:
    assert not [row for row in rows if row["sent_at"] and row["status"] == "never sent"]


def test_captured_calls_are_sent(rows: list[dict[str, Any]], captured_calls: list[Call]) -> None:
    """What was seen on the wire overrides any reading of a program. The game's calls need the
    writer that a scan found: a row of the overlay does not stand in for it."""
    found = {(row["program"] in _GAME, *_numbers(row)) for row in rows if row["sent_at"]}
    found |= {(False, *_numbers(row)) for row in rows if row["program"] == _SERVER}
    captured = {
        (call.direction == Direction.INBOUND, call.envelope.protocol, call.envelope.method)
        for call in captured_calls
        if isinstance(call.envelope, RequestEnvelope)
    }
    assert (False, 0x03, 2) in captured  # InitiateProbe, the server's
    assert not sorted(captured - found)
    never = {(row["program"], *_numbers(row)) for row in rows if row["status"] == "never sent"}
    sent = {(row["program"], *_numbers(row)) for row in rows if row["sent_at"]}
    assert not never & sent


def test_calls_of_the_overlay_that_nobody_listed_are_marked(rows: list[dict[str, Any]]) -> None:
    """Replace the null row by rows with numbers once the program was read."""
    unlisted = [row for row in rows if row["method"] is None]
    assert {row["program"] for row in unlisted} == {_OVERLAY}
    assert {row["status"] for row in unlisted} == {"open"}
    listed = {row["protocol"] for row in rows if row["program"] == _OVERLAY}
    assert {"0x19", "0x24"} <= listed


def test_open_calls_are_open_questions(rows: list[dict[str, Any]]) -> None:
    """A question names its call as `0x2A` method 18, or for an unlisted protocol the program
    and the protocol."""
    questions = (_RESEARCH / "notes" / "open-questions.md").read_text(encoding="utf-8").lower()
    for row in rows:
        if row["status"] != "open":
            continue
        protocol = f"`{row['protocol'].lower()}`"
        if row["method"] is None:
            program = row["program"].split()[0].lower()
            assert any(program in line and protocol in line for line in questions.splitlines())
        else:
            assert f"{protocol} method {row['method']}" in questions
