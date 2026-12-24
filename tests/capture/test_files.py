"""Reading .acbcap files."""

import struct
from pathlib import Path

from acb.capture import Datagram, Direction, read_capture


def record(time_ns: int, direction: int, peer: bytes, data: bytes) -> bytes:
    head = struct.pack("<QBI", time_ns, direction, len(peer))
    return head + peer + struct.pack("<I", len(data)) + data


FIRST = record(5, 0, b"peer:1", b"abc")
SECOND = record(9, 1, b"peer:1", b"defg")


def write(tmp_path: Path, data: bytes) -> Path:
    path = tmp_path / "test.acbcap"
    path.write_bytes(data)
    return path


def test_records_are_read_in_order(tmp_path: Path) -> None:
    capture = read_capture(write(tmp_path, b"ACBCAP01" + FIRST + SECOND))
    assert capture.problem is None
    assert capture.records == [
        Datagram(5, Direction.INBOUND, "peer:1", b"abc"),
        Datagram(9, Direction.OUTBOUND, "peer:1", b"defg"),
    ]


def test_a_cut_file_keeps_its_complete_records(tmp_path: Path) -> None:
    offset = 8 + len(FIRST)
    for cut in (1, 12, 15, len(SECOND) - 1):
        capture = read_capture(write(tmp_path, b"ACBCAP01" + FIRST + SECOND[:cut]))
        assert [r.data for r in capture.records] == [b"abc"]
        assert capture.problem == f"test.acbcap: record cut off at offset {offset}"


def test_a_file_without_the_magic_has_a_problem(tmp_path: Path) -> None:
    for data in (b"", b"ACB", FIRST):
        capture = read_capture(write(tmp_path, data))
        assert capture.records == []
        assert capture.problem == "test.acbcap: no ACBCAP01 header"


def test_an_unknown_direction_ends_the_reading(tmp_path: Path) -> None:
    bad = record(9, 7, b"peer:1", b"x")
    capture = read_capture(write(tmp_path, b"ACBCAP01" + FIRST + bad + SECOND))
    assert [r.data for r in capture.records] == [b"abc"]
    assert capture.problem == f"test.acbcap: unknown direction 7 at offset {8 + len(FIRST)}"
