"""The recorded traffic, for tests that replay it.

Captures are private and not in git. They are read from the folder ACB_CAPTURES names, else
ref/captures; without any, the tests that need them are skipped.
"""

import os
from dataclasses import dataclass
from pathlib import Path

import pytest

from acb.capture import Call, CaptureFile, Problem, Replay, read_capture


@dataclass(frozen=True)
class Replayed:
    path: Path
    file: CaptureFile
    calls: list[Call]
    problems: list[Problem]  # the messages that could not be rebuilt


def _replay(path: Path) -> Replayed:
    file = read_capture(path)
    replay = Replay(file.records)
    calls = list(replay)
    return Replayed(path, file, calls, replay.problems)


@pytest.fixture(scope="session")
def captured_files() -> list[Replayed]:
    folder = os.environ.get("ACB_CAPTURES") or Path(__file__).parents[1] / "ref" / "captures"
    paths = sorted(Path(folder).glob("*.acbcap"))
    if not paths:
        pytest.skip("no captures: set ACB_CAPTURES")
    return [_replay(path) for path in paths]


@pytest.fixture(scope="session")
def captured_calls(captured_files: list[Replayed]) -> list[Call]:
    return [call for replayed in captured_files for call in replayed.calls]
