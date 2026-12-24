"""From recorded datagrams back to calls.

Packets are told apart as the two ends tell them apart. A resent packet has identical bytes
and counts once. A SYN restarts a pair of virtual ports and everything about it is forgotten.

A long message travels as fragments, numbered from 1, with 0 on the last. The number is one
byte, so it is also 0 on fragment 256 of a message that goes on, and only the length in
front of the message shows where it ends. Some of our captured servers sent two long
messages at once to one port, their fragments interleaved and their sequence numbers drawn
from one counter; each message's own fragment numbers are what separate them. A fragment
that arrives before its turn is held until it fits.

Only reliable packets carry fragments. Small messages travel unreliably in between, so the
two are kept apart.
"""

import struct
from collections.abc import Iterator
from dataclasses import dataclass, field
from enum import StrEnum

from acb.capture.files import Datagram, Direction
from acb.prudp import Flag, Packet, PacketType, VPort, checksum, split, unseal
from acb.rmc import (
    ErrorEnvelope,
    Protocol,
    ReplyEnvelope,
    RequestEnvelope,
    decode_envelope,
)
from acb.wire import DecodeError

_MAX_MESSAGE = 1 << 20  # as internal/gateway/reassemble.go; our longest is half of it

Envelope = RequestEnvelope | ReplyEnvelope | ErrorEnvelope


@dataclass(frozen=True)
class Call:
    """One request, reply or error."""

    direction: Direction
    peer: str
    envelope: Envelope
    request: RequestEnvelope | None  # what a reply or error answers, if it was recorded


class Cause(StrEnum):
    CUT_BY_SYN = "cut off by a SYN"
    UNFINISHED = "unfinished at the end of the records"
    ORPHAN = "fragment of no message"
    BAD_CHECKSUM = "bad checksum, used anyway"
    BAD_PACKET = "unreadable packet"
    BAD_CALL = "unreadable call"


@dataclass(frozen=True)
class Problem:
    """Traffic that did not become a call, or not a clean one."""

    cause: Cause
    direction: Direction
    peer: str
    size: int  # bytes concerned
    expected: int | None = None  # length of the whole message, where it is known


@dataclass
class _Message:
    """A long message part way through."""

    data: bytearray
    length: int
    part: int

    def takes(self, part: int, payload: bytes) -> bool:
        size = len(self.data) + len(payload)
        if part == 0 and size == self.length:
            return True
        return part == (self.part + 1) & 0xFF and size < self.length

    def add(self, part: int, payload: bytes) -> None:
        self.data += payload
        self.part = part


def _length(payload: bytes) -> int:
    """What the length prefix says the whole message is, or 0 without one."""
    return struct.unpack_from("<I", payload)[0] + 4 if len(payload) >= 4 else 0


def _opens_like_a_call(payload: bytes) -> bool:
    """A known protocol, then a request bit or a success byte."""
    if len(payload) < 6 or payload[4] & 0x7F not in Protocol:
        return False
    return bool(payload[4] & 0x80) or payload[5] <= 1


@dataclass
class _Stream:
    """The fragments on one port pair, one way, reliable or not."""

    open: list[_Message] = field(default_factory=list)
    held: list[tuple[int, bytes]] = field(default_factory=list)

    def add(self, part: int, payload: bytes) -> list[bytes]:
        """Take one payload, and return the messages that it completes."""
        length = _length(payload)
        waiting = [m for m in self.open if m.takes(part, payload)]
        # Fragments 256 and 257 of a message are numbered 0 and 1 again, so while one of
        # those is expected, only a payload that opens like a call is something new.
        new = not waiting or _opens_like_a_call(payload)
        if new and part == 0 and length == len(payload):
            return [payload]
        if new and part == 1 and len(payload) < length <= _MAX_MESSAGE:
            self.open.append(_Message(bytearray(payload), length, part))
        elif waiting:
            waiting[0].add(part, payload)  # the older message, if two expect this number
        else:
            self.held.append((part, payload))
            return []
        self._take_held()
        done = [m for m in self.open if len(m.data) >= m.length]
        self.open = [m for m in self.open if len(m.data) < m.length]
        return [bytes(m.data) for m in done]

    def _take_held(self) -> None:
        index = 0
        while index < len(self.held):
            part, payload = self.held[index]
            waiting = [m for m in self.open if m.takes(part, payload)]
            if not waiting:
                index += 1
                continue
            waiting[0].add(part, payload)
            del self.held[index]
            index = 0


# direction, peer, source, destination
_Ports = tuple[Direction, str, VPort, VPort]


class Replay:
    """The calls in one capture's records, in the order they were completed.

    Iterate once; `problems` is complete when the iteration is.
    """

    def __init__(self, records: list[Datagram]) -> None:
        self.problems: list[Problem] = []
        self._records = records
        self._seen: dict[_Ports, set[bytes]] = {}
        self._streams: dict[tuple[_Ports, bool], _Stream] = {}
        # by the request's direction, peer, the client's port, protocol and call id
        self._pending: dict[tuple[Direction, str, VPort, int, int], RequestEnvelope] = {}

    def __iter__(self) -> Iterator[Call]:
        for record in self._records:
            try:
                packets = split(record.data)
            except DecodeError:
                self._report(Cause.BAD_PACKET, record, len(record.data))
                continue
            for packet, raw in packets:
                yield from self._packet(record, packet, raw)
        for key in list(self._streams):
            self._close(key, Cause.UNFINISHED)

    def _report(self, cause: Cause, record: Datagram, size: int) -> None:
        self.problems.append(Problem(cause, record.direction, record.peer, size))

    def _close(self, key: tuple[_Ports, bool], cause: Cause) -> None:
        (direction, peer, _, _), _ = key
        stream = self._streams.pop(key)
        for message in stream.open:
            problem = Problem(cause, direction, peer, len(message.data), message.length)
            self.problems.append(problem)
        for _, payload in stream.held:
            self.problems.append(Problem(Cause.ORPHAN, direction, peer, len(payload)))

    def _restart(self, ports: _Ports) -> None:
        self._seen.pop(ports, None)
        for key in [k for k in self._streams if k[0] == ports]:
            self._close(key, Cause.CUT_BY_SYN)
        direction, peer, source, dest = ports
        client = source if direction == Direction.INBOUND else dest
        for pending in [k for k in self._pending if k[1:3] == (peer, client)]:
            del self._pending[pending]

    def _packet(self, record: Datagram, packet: Packet, raw: bytes) -> Iterator[Call]:
        if checksum(raw[:-1]) != packet.checksum:
            self._report(Cause.BAD_CHECKSUM, record, len(raw))
        ports = (record.direction, record.peer, packet.source, packet.dest)
        if packet.type == PacketType.SYN:
            self._restart(ports)
        if packet.type != PacketType.DATA or Flag.ACK in packet.flags or not packet.raw_payload:
            return
        seen = self._seen.setdefault(ports, set())
        if raw in seen:
            return
        seen.add(raw)
        try:
            payload = unseal(packet)
        except DecodeError:
            self._report(Cause.BAD_PACKET, record, len(raw))
            return
        key = (ports, Flag.RELIABLE in packet.flags)
        stream = self._streams.setdefault(key, _Stream())
        for message in stream.add(packet.part, payload):
            try:
                envelope = decode_envelope(message)
            except DecodeError:
                self._report(Cause.BAD_CALL, record, len(message))
                continue
            yield self._call(record, packet, envelope)

    def _call(self, record: Datagram, packet: Packet, envelope: Envelope) -> Call:
        direction, peer = record.direction, record.peer
        client = packet.source if direction == Direction.INBOUND else packet.dest
        asked = direction
        if not isinstance(envelope, RequestEnvelope):
            asked = Direction(1 - direction)
        key = (asked, peer, client, envelope.protocol, envelope.call_id)
        if isinstance(envelope, RequestEnvelope):
            self._pending[key] = envelope
            return Call(direction, peer, envelope, None)
        return Call(direction, peer, envelope, self._pending.get(key))


def calls(records: list[Datagram]) -> Iterator[Call]:
    """The calls in the records. Use `Replay` to also learn what could not be rebuilt."""
    return iter(Replay(records))
