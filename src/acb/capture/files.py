"""The .acbcap format, which the Go server's capture.go wrote too.

The magic `ACBCAP01`, then one record per datagram, little endian:

    u64  time, in nanoseconds since 1970
    u8   direction: 0 from the client, 1 to it
    u32  length of the peer's address, then the address
    u32  length of the datagram, then the datagram
"""

import struct
from dataclasses import dataclass
from enum import IntEnum
from pathlib import Path

MAGIC = b"ACBCAP01"


class Direction(IntEnum):
    INBOUND = 0
    OUTBOUND = 1


@dataclass(frozen=True)
class Datagram:
    time_ns: int
    direction: Direction
    peer: str
    data: bytes

    def __repr__(self) -> str:
        # Neither the peer's address nor the contents: a failing test prints this.
        return (
            f"Datagram(time_ns={self.time_ns}, direction={self.direction!r}, "
            f"data=<{len(self.data)} bytes>)"
        )


@dataclass(frozen=True)
class CaptureFile:
    records: list[Datagram]
    problem: str | None  # why the file could not be read to its end, with its name


def read_capture(path: Path) -> CaptureFile:
    """Every complete record. A damaged file gives the records before the damage."""
    data = path.read_bytes()
    records: list[Datagram] = []
    if not data.startswith(MAGIC):
        return CaptureFile(records, f"{path.name}: no {MAGIC.decode()} header")
    offset = len(MAGIC)
    while offset < len(data):
        start = offset
        try:
            time_ns, direction, peer_length = struct.unpack_from("<QBI", data, offset)
            offset += 13
            peer = data[offset : offset + peer_length]
            offset += peer_length
            (length,) = struct.unpack_from("<I", data, offset)
            offset += 4 + length
        except struct.error:
            offset = len(data) + 1
        if offset > len(data):
            return CaptureFile(records, f"{path.name}: record cut off at offset {start}")
        if direction not in Direction:
            problem = f"{path.name}: unknown direction {direction} at offset {start}"
            return CaptureFile(records, problem)
        payload = data[offset - length : offset]
        records.append(Datagram(time_ns, Direction(direction), peer.decode("latin-1"), payload))
    return CaptureFile(records, None)
