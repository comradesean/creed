"""What a failing test prints holds no captured contents: captures hold names and tickets.

Everything here is made up.
"""

import subprocess
import sys
from pathlib import Path

import pytest

from acb.capture import Call, Cause, Datagram, Direction, Problem
from acb.prudp import split
from acb.rmc import ErrorEnvelope, ReplyEnvelope, RequestEnvelope

PEER = "192.0.2.7:3074"
TEXT = b"testplayer1"
# source, destination, DATA, session, signature, sequence, part, payload, checksum
PACKET = bytes.fromhex("31 3f 02 00 00000000 0100 00") + TEXT + b"\0"

REQUEST = RequestEnvelope(protocol=10, call_id=1, method=1, body=TEXT)
REPLY = ReplyEnvelope(protocol=10, call_id=1, method=1, body=TEXT)


@pytest.mark.parametrize(
    "value",
    [
        REQUEST,
        REPLY,
        Datagram(1, Direction.INBOUND, PEER, TEXT),
        Call(Direction.OUTBOUND, PEER, REPLY, REQUEST),
        Problem(Cause.BAD_CALL, Direction.INBOUND, PEER, 11),
        split(PACKET)[0][0],
    ],
    ids=lambda value: type(value).__name__,
)
def test_a_repr_holds_no_contents_and_no_peer(value: object) -> None:
    assert "testplayer1" not in repr(value)
    assert "192.0.2.7" not in repr(value)


def test_a_repr_still_says_how_much_there_was() -> None:
    assert repr(REQUEST) == "RequestEnvelope(protocol=10, call_id=1, method=1, body=<11 bytes>)"
    assert "data=<11 bytes>" in repr(Datagram(1, Direction.INBOUND, PEER, TEXT))
    assert "raw_payload=<11 bytes>" in repr(split(PACKET)[0][0])
    assert "code=5" in repr(ErrorEnvelope(protocol=10, call_id=1, code=5))


def test_equality_still_sees_what_the_repr_leaves_out() -> None:
    assert REQUEST != RequestEnvelope(protocol=10, call_id=1, method=1, body=b"testplayer2")
    record = Datagram(1, Direction.INBOUND, PEER, TEXT)
    assert record != Datagram(1, Direction.INBOUND, "peer:2", TEXT)
    assert record != Datagram(1, Direction.INBOUND, PEER, b"testplayer2")


_CONFTEST = """
import pytest

from acb.capture import Call, Datagram, Direction
from acb.rmc import ReplyEnvelope, RequestEnvelope


@pytest.fixture
def traffic():
    peer, body = "192.0.2.7:3074", b"testplayer1"
    request = RequestEnvelope(10, 1, 1, body)
    calls = [Call(Direction.OUTBOUND, peer, ReplyEnvelope(10, 1, 1, body), request)]
    return [("a.acbcap", calls)], [Datagram(1, Direction.INBOUND, peer, body)]
"""

_FAILING = """
def test_fails(traffic):
    assert not traffic
"""


# The options of the project, and the longest output someone could ask for by hand.
@pytest.mark.parametrize("options", [[], ["--tb=long", "-vv"]], ids=["project", "long"])
def test_a_failing_test_prints_no_contents(tmp_path: Path, options: list[str]) -> None:
    (tmp_path / "conftest.py").write_text(_CONFTEST, encoding="utf-8")
    (tmp_path / "test_fails.py").write_text(_FAILING, encoding="utf-8")
    project = Path(__file__).parents[1] / "pyproject.toml"
    command = [sys.executable, "-m", "pytest", "-c", str(project), f"--rootdir={tmp_path}"]
    command += [f"--confcutdir={tmp_path}", "-p", "no:cacheprovider", *options]
    command.append(str(tmp_path / "test_fails.py"))
    run = subprocess.run(command, capture_output=True, text=True, cwd=tmp_path, check=False)
    output = run.stdout + run.stderr
    assert run.returncode == 1, output  # it ran, and failed
    assert "testplayer1" not in output
    assert "192.0.2.7" not in output
