"""From recorded datagrams back to calls.

Packets are told apart as the two ends tell them apart. A resent packet has identical bytes
and counts once. A SYN restarts a pair of virtual ports and everything about it is forgotten.

A long message travels as fragments, numbered from 1, with 0 on the last. The number is one
byte, so it is also 0 on fragment 256 of a message that goes on, and only the length in
front of the message shows where it ends. Some of our captured servers sent two long
messages at once to one port, their fragments interleaved and their sequence numbers drawn
from one counter; each message's own fragment numbers are what separate them. Where two
messages expect the same number nothing tells their fragments apart, and both are given up.

Only reliable packets carry fragments. Small messages travel unreliably in between, so the
two are kept apart.

A wrong call must never come out, so the sequence numbers of reliable packets are followed.
The rest of a message that was given up could be taken for part of the next one. So after a
lost packet, two messages that expect one number, a fragment of no message, or records that
do not have the stream from its start, no long message is rebuilt on that port pair and
direction until its next SYN; messages that fit one packet still are. Two things in our
captures look like a loss and are not, both only from the server:

  * two packets sent in the wrong order, when two long messages are on their way at once,
    so one packet that is early by one waits for the one before it;
  * numbers used by unreliable packets: the earliest servers drew both from one counter.

A stream starts at sequence number 1, or, on the earliest servers, where it was before the
SYN. The Go server also goes from 65535 to 1.

Two limits remain. A lost server packet is not noticed if an unreliable one carries its
number. At fragments 256 and 257 only the look of a header tells a new message from the
next fragment.
"""

import struct
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from enum import StrEnum

from acb.capture.files import Datagram, Direction
from acb.prudp import Flag, Packet, PacketType, VPort, checksum, split, unseal
from acb.rmc import ErrorEnvelope, ReplyEnvelope, RequestEnvelope, decode_envelope
from acb.wire import DecodeError

_MAX_MESSAGE = 1 << 20  # as internal/gateway/reassemble.go; our longest is half of it

Envelope = RequestEnvelope | ReplyEnvelope | ErrorEnvelope


@dataclass(frozen=True)
class Call:
    """One request, reply or error."""

    direction: Direction
    peer: str = field(repr=False)  # an address
    envelope: Envelope
    request: RequestEnvelope | None  # what a reply or error answers, if it was recorded


class Cause(StrEnum):
    CUT_BY_SYN = "cut off by a SYN"
    UNFINISHED = "unfinished at the end of the records"
    ORPHAN = "fragment of no message"
    LOST = "given up after a lost packet"
    AMBIGUOUS = "given up: two messages expect the same fragment"
    TOO_LONG = "message too long to rebuild"
    NOT_REBUILT = "not rebuilt: the stream had lost its place"
    BAD_CHECKSUM = "bad checksum, used anyway"
    BAD_PACKET = "unreadable packet"
    BAD_CALL = "unreadable call"


@dataclass(frozen=True)
class Problem:
    """Traffic that did not become a call, or not a clean one."""

    cause: Cause
    direction: Direction
    peer: str = field(repr=False)  # an address
    size: int  # bytes concerned
    expected: int | None = None  # length of the whole message, where it is known


@dataclass
class _Message:
    """A long message part way through. One that is too long is counted and not kept."""

    length: int
    part: int = 0
    size: int = 0
    data: bytearray = field(default_factory=bytearray, repr=False)

    def takes(self, part: int, payload: bytes) -> bool:
        size = self.size + len(payload)
        if part == 0 and size == self.length:
            return True
        return part == (self.part + 1) & 0xFF and size < self.length

    def add(self, part: int, payload: bytes) -> None:
        self.part = part
        self.size += len(payload)
        if self.length <= _MAX_MESSAGE:
            self.data += payload


def _length(payload: bytes) -> int:
    """What the length prefix says the whole message is, or 0 without one."""
    return struct.unpack_from("<I", payload)[0] + 4 if len(payload) >= 4 else 0


def _opens_like_a_call(payload: bytes) -> bool:
    """Whether a payload has the header of a request, a reply or an error.

    Whatever the protocol: it looks at the method, which is small, or at an error's size.
    """
    if len(payload) < 5:
        return False
    at = 7 if payload[4] & 0x7F == 0x7F else 5  # past the protocol
    if payload[4] & 0x80:
        method_at = at + 4
    elif len(payload) > at and payload[at] == 1:
        method_at = at + 5
    else:
        return len(payload) == at + 9 and payload[at] == 0
    return len(payload) >= method_at + 4 and payload[method_at + 2 : method_at + 4] == bytes(2)


_Report = Callable[[Cause, int, int | None], None]


@dataclass
class _Stream:
    """The fragments on one port pair and one way, since its last SYN."""

    open: list[_Message] = field(default_factory=list)
    broken: bool = False  # something was given up, so no long message can be trusted
    unreported: bool = False  # broken from the start, with no problem to show for it yet

    def give_up(self, cause: Cause, report: _Report) -> bool:
        """Drop every message part way through. Whether there was one."""
        dropped, self.open = self.open, []
        for message in dropped:
            if message.length <= _MAX_MESSAGE:  # a longer one is reported already
                report(cause, message.size, message.length)
        return bool(dropped)

    def add(self, part: int, payload: bytes, report: _Report) -> bytes | None:
        """Take one reliable payload, and return the message that it completes."""
        length = _length(payload)
        waiting = [m for m in self.open if m.takes(part, payload)]
        opens = _opens_like_a_call(payload)
        # Fragments 256 and 257 of a message are numbered 0 and 1 again, so while one of
        # those is expected, only a payload that opens like a call is something new.
        if part == 0 and (
            opens and length == len(payload) if waiting else opens or length == len(payload)
        ):
            return payload  # whole; a wrong length is for the decoder to report
        starts = part == 1 and opens and length > len(payload)
        if self.broken:
            if starts:
                report(Cause.NOT_REBUILT, len(payload), length)
            elif self.unreported:
                report(Cause.ORPHAN, len(payload), None)
            self.unreported = False
            return None
        if starts:
            if length > _MAX_MESSAGE:
                report(Cause.TOO_LONG, len(payload), length)
            message = _Message(length)
            message.add(part, payload)
            self.open.append(message)
            return None
        if len(waiting) != 1:
            if not waiting:
                report(Cause.ORPHAN, len(payload), None)
            for message in waiting:
                report(Cause.AMBIGUOUS, message.size, message.length)
                self.open.remove(message)
            self.give_up(Cause.NOT_REBUILT, report)
            self.broken = True
            return None
        [message] = waiting
        message.add(part, payload)
        if message.size < message.length:
            return None
        self.open.remove(message)
        return bytes(message.data) if message.length <= _MAX_MESSAGE else None


# direction, peer, source, destination
_Ports = tuple[Direction, str, VPort, VPort]
_Item = tuple[Datagram, Packet, bytes]  # a packet, its bytes and its datagram


@dataclass
class _Order:
    """Where the reliable sequence numbers of one port pair have got to."""

    next: int | None = None  # None until a reliable packet is seen
    # a server's packet, waiting for the one before it
    early: _Item | None = field(default=None, repr=False)
    unreliable: set[int] = field(default_factory=set)  # the server's, until then
    before_syn: int | None = None  # `next` as the last SYN found it


def _after(sequence: int) -> int:
    return (sequence + 1) & 0xFFFF


class Replay:
    """The calls in one capture's records, in the order they were completed.

    Iterate once; `problems` is complete when the iteration is.
    """

    def __init__(self, records: list[Datagram]) -> None:
        self.problems: list[Problem] = []
        self._records = records
        self._seen: dict[_Ports, set[bytes]] = {}
        self._streams: dict[_Ports, _Stream] = {}
        self._orders: dict[_Ports, _Order] = {}
        # by the request's direction, peer, the client's port, protocol and call id
        self._pending: dict[tuple[Direction, str, VPort, int, int], RequestEnvelope] = {}

    def __iter__(self) -> Iterator[Call]:
        for record in self._records:
            for packet, raw in self._split(record):
                yield from self._packet(record, packet, raw)
        for ports in list(self._orders):
            yield from self._give_up(ports)
        for ports in list(self._streams):
            self._close(ports, Cause.UNFINISHED)

    def _split(self, record: Datagram) -> Iterator[tuple[Packet, bytes]]:
        """The packets of a datagram. What cannot be read at its end is reported."""
        used = 0
        try:
            for packet, raw in split(record.data):
                used += len(raw)
                yield packet, raw
        except DecodeError:
            self._report(Cause.BAD_PACKET, record, len(record.data) - used)

    def _report(self, cause: Cause, record: Datagram, size: int) -> None:
        self.problems.append(Problem(cause, record.direction, record.peer, size))

    def _reporter(self, ports: _Ports) -> _Report:
        direction, peer, _, _ = ports

        def report(cause: Cause, size: int, expected: int | None) -> None:
            self.problems.append(Problem(cause, direction, peer, size, expected))

        return report

    def _close(self, ports: _Ports, cause: Cause) -> None:
        """Forget a stream, reporting every message part way through."""
        stream = self._streams.pop(ports, None)
        if stream:
            stream.give_up(cause, self._reporter(ports))

    def _lose(self, ports: _Ports) -> None:
        """A reliable packet is missing: give up what it may have been part of."""
        stream = self._streams.setdefault(ports, _Stream())
        report = self._reporter(ports)
        if not stream.give_up(Cause.LOST, report):
            report(Cause.LOST, 0, None)
        stream.broken = True

    def _restart(self, ports: _Ports) -> None:
        self._seen.pop(ports, None)
        order = self._orders.pop(ports, None)
        reached = order and (order.next or order.before_syn)
        if reached:
            self._orders[ports] = _Order(before_syn=reached)
        self._close(ports, Cause.CUT_BY_SYN)
        direction, peer, source, dest = ports
        client = source if direction == Direction.INBOUND else dest
        for pending in [k for k in self._pending if k[1:3] == (peer, client)]:
            del self._pending[pending]

    def _packet(self, record: Datagram, packet: Packet, raw: bytes) -> Iterator[Call]:
        if checksum(raw[:-1]) != packet.checksum:
            self._report(Cause.BAD_CHECKSUM, record, len(raw))
        ports = (record.direction, record.peer, packet.source, packet.dest)
        if packet.type == PacketType.SYN:
            yield from self._give_up(ports)
            self._restart(ports)
            return
        if Flag.ACK in packet.flags:
            return
        seen = self._seen.setdefault(ports, set())
        if raw in seen:
            return
        seen.add(raw)
        item = (record, packet, raw)
        if Flag.RELIABLE in packet.flags:
            yield from self._in_order(ports, item)
            return
        if record.direction == Direction.OUTBOUND:
            order = self._orders.setdefault(ports, _Order())
            if order.next is None:
                order.unreliable.add(packet.sequence)
            elif order.next == packet.sequence:
                order.next = _after(packet.sequence)
                yield from self._release(ports, order)
        yield from self._deliver(ports, item)

    def _in_order(self, ports: _Ports, item: _Item) -> Iterator[Call]:
        """Deliver a reliable packet, after noticing what is missing before it."""
        sequence = item[1].sequence
        order = self._orders.setdefault(ports, _Order())
        if order.early and sequence != order.next:
            yield from self._give_up(ports)
        server = ports[0] == Direction.OUTBOUND
        first = order.next is None
        expected = 1 if order.next is None else order.next
        if first and server and sequence == order.before_syn:
            expected = sequence
        elif first:
            while expected in order.unreliable and expected != sequence:
                expected += 1
        elif server and expected == 0 and sequence == 1:
            expected = 1
        if server and (sequence - expected) & 0xFFFF == 1:
            order.early = item
            order.next = expected
            return
        if sequence != expected:
            if first:  # the records join the stream part way; nothing is known to be lost
                stream = self._streams.setdefault(ports, _Stream())
                stream.broken = stream.unreported = True
            else:
                self._lose(ports)
        order.next = _after(sequence)
        yield from self._deliver(ports, item)
        yield from self._release(ports, order)

    def _release(self, ports: _Ports, order: _Order) -> Iterator[Call]:
        """Deliver the early packet, if its turn has come."""
        if order.early and order.early[1].sequence == order.next:
            item, order.early = order.early, None
            order.next = _after(item[1].sequence)
            yield from self._deliver(ports, item)

    def _give_up(self, ports: _Ports) -> Iterator[Call]:
        """Stop waiting for the packet before an early one: it is lost."""
        order = self._orders.get(ports)
        if order and order.early:
            item, order.early = order.early, None
            order.next = _after(item[1].sequence)
            self._lose(ports)
            yield from self._deliver(ports, item)

    def _deliver(self, ports: _Ports, item: _Item) -> Iterator[Call]:
        record, packet, raw = item
        if packet.type != PacketType.DATA or not packet.raw_payload:
            return
        try:
            payload = unseal(packet)
        except DecodeError:
            self._report(Cause.BAD_PACKET, record, len(raw))
            if Flag.RELIABLE in packet.flags:
                self._lose(ports)
            return
        message: bytes | None = payload  # an unreliable one is whole
        if Flag.RELIABLE in packet.flags:
            stream = self._streams.setdefault(ports, _Stream())
            message = stream.add(packet.part, payload, self._reporter(ports))
        elif packet.part:
            self._report(Cause.ORPHAN, record, len(payload))
            return
        if message is None:
            return
        try:
            envelope = decode_envelope(message)
        except DecodeError:
            self._report(Cause.BAD_CALL, record, len(message))
            return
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
