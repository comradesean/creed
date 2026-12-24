"""research/calls-1.00.json against the classes and the list of open questions.

The file is written by research/tools/list_calls.py, which needs the game's programs. These
tests need neither them nor the tool.
"""

import json
from pathlib import Path
from typing import Any

import pytest

from acb.builds import v1_00

_RESEARCH = Path(__file__).parents[2] / "research"
_STATUSES = {"described", "open", "never sent"}


@pytest.fixture(scope="module")
def rows() -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = json.loads(
        (_RESEARCH / "calls-1.00.json").read_text(encoding="utf-8")
    )
    return found


def _numbers(row: dict[str, Any]) -> tuple[int, int]:
    return int(row["protocol"], 16), row["method"]


def test_each_row_is_one_call_of_one_program(rows: list[dict[str, Any]]) -> None:
    assert rows
    assert {row["status"] for row in rows} <= _STATUSES
    keys = [(row["program"], *_numbers(row)) for row in rows]
    assert len(set(keys)) == len(keys)


def test_described_calls_have_a_class(rows: list[dict[str, Any]]) -> None:
    described = [row for row in rows if row["status"] == "described"]
    assert not [row for row in described if v1_00.BUILD.calls.find(*_numbers(row)) is None]


def test_a_name_is_the_name_of_the_class(rows: list[dict[str, Any]]) -> None:
    """A renamed class needs a new run of the tool."""
    for row in rows:
        call = v1_00.BUILD.calls.find(*_numbers(row))
        assert call is None or row["name"] == call.__name__


def test_each_class_has_a_row(rows: list[dict[str, Any]]) -> None:
    listed = {_numbers(row) for row in rows}
    assert not [call for call in v1_00.BUILD.calls if (call.protocol, call.method) not in listed]


def test_nothing_sent_is_called_never_sent(rows: list[dict[str, Any]]) -> None:
    assert not [row for row in rows if row["sent_at"] and row["status"] == "never sent"]


def test_open_calls_are_open_questions(rows: list[dict[str, Any]]) -> None:
    """A question names its call as `0x2A` method 18."""
    questions = (_RESEARCH / "notes" / "open-questions.md").read_text(encoding="utf-8").lower()
    for row in rows:
        if row["status"] == "open":
            assert f"`{row['protocol'].lower()}` method {row['method']}" in questions
