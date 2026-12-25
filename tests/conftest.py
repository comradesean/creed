"""The recorded traffic, for tests that replay it.

Captures are private and not in git. They are read from the folder ACB_CAPTURES names, else
ref/captures; without any, the tests that need them are skipped.
"""

import logging
import os
import socket
from collections.abc import Callable, Iterator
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


@pytest.fixture(autouse=True)
def _every_level_on(caplog: pytest.LogCaptureFixture) -> None:
    """Has every event made and turned into its text, so that a test that reaches a wrong call
    fails, whatever its level. A test that wants another level sets it."""
    caplog.set_level(logging.DEBUG, "acb")
    # `caplog` shows warnings and above, as usual, until a test asks for more.
    caplog.handler.setLevel(logging.WARNING)


type HoldPort = Callable[..., socket.socket]


@pytest.fixture
def hold_port() -> Iterator[HoldPort]:
    """Lets another program have a port, as far as the server can tell.

    On "::" it holds it for IPv4 too, as the Go servers do.
    """
    held: list[socket.socket] = []

    def hold(kind: socket.SocketKind, address: str, port: int = 0) -> socket.socket:
        family = socket.AF_INET6 if ":" in address else socket.AF_INET
        try:
            other = socket.socket(family, kind)
            held.append(other)
            if family == socket.AF_INET6:
                other.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
            other.bind((address, port))
        except OSError:
            if family == socket.AF_INET6 and not port:
                pytest.skip("this machine has no IPv6")
            raise
        if kind == socket.SOCK_STREAM:
            other.listen()
        return other

    yield hold
    for other in held:
        other.close()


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
