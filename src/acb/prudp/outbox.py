"""What we send on one connection, kept until the client acknowledges it.

The client never repeats a request that we acknowledged. So a reply that is lost has to be
sent again from here, or the game waits for it forever. A call of the server's own is kept in the
same way, but nothing in the game waits for it: it is optional.

One `Outbox` belongs to one connection since its last SYN.
"""

from dataclasses import dataclass, field

from acb.prudp.packet import FRAGMENT_SIZE

# Seconds; the client's own first wait is 0.25 (0x1422d7c). Each later one is longer by as much,
# like the client's (0x146b3c0). So a packet is given up after 20 s: a console acknowledges
# nothing while it loads, which took one 3.8 s.
_RESEND_AFTER = 0.3
_MAX_ATTEMPTS = 10
_LAST_SEQUENCE = 0xFFFF
# What a packet that waits takes in memory beside its bytes. Measured: 351 to 382 bytes, and about
# 100 more while it is also on its way to the socket.
_PACKET_COST = 512


@dataclass(eq=False)
class Outgoing:
    """One packet of a message. The same object for as long as it waits."""

    reliable: bool
    part: int
    sequence: int  # the newest number of a small message
    body: bytes = field(repr=False)
    optional: bool = False  # the connection can go on if it is given up
    attempts: int = 0  # how often it was sent again
    sent_at: float | None = None  # set when it really leaves


class Outbox:
    """What was queued and is not acknowledged.

    A long reply is numbered after the one before it and never replaces it: the client keeps
    a reliable packet that is ahead of a gap and never delivers it (0x146c408), so a fragment
    that is dropped once it has a number would stop the connection.
    """

    def __init__(self) -> None:
        self._waiting: list[Outgoing] = []
        #: What all that waits takes in memory, about.
        self.size = 0
        # Every number that a waiting small reply has used.
        self._small: dict[int, Outgoing] = {}
        # For part 0 only: how often a fragment was sent with each number, and how many
        # acknowledgements came for the number. A small reply uses one once, so of these the last
        # number tells which were sent.
        self._fragments_sent = _Counts()
        self._answers = _Counts()
        self._last = {False: 0, True: 0}  # the last number used, by `reliable`
        self._came_round = {False: False, True: False}  # whether every number was used, too

    @property
    def waiting(self) -> int:
        return len(self._waiting)

    @property
    def optional_waiting(self) -> int:
        return sum(packet.optional for packet in self._waiting)

    @property
    def reply_waiting(self) -> bool:
        """Whether something waits that the connection cannot go on without."""
        return any(not packet.optional for packet in self._waiting)

    def queue(self, message: bytes, *, optional: bool = False) -> list[Outgoing]:
        """The packets that carry a message, in the order to send them.

        Only a small message can be optional: a fragment that is given up leaves a gap.
        """
        if len(message) < FRAGMENT_SIZE:
            packet = Outgoing(False, 0, 0, message, optional)
            self._number_small(packet)
            packets = [packet]
        elif optional:
            raise ValueError(f"an optional message of {len(message)} bytes is too long")
        else:
            pieces = [
                message[at : at + FRAGMENT_SIZE] for at in range(0, len(message), FRAGMENT_SIZE)
            ]
            packets = [
                # One byte: fragment 256 has part 0 as well, and the message goes on.
                Outgoing(True, 0 if i == len(pieces) else i & 0xFF, self._next(True), piece)
                for i, piece in enumerate(pieces, 1)
            ]
            for packet in packets:
                self._count_new(packet)
        self._waiting += packets
        self.size += len(message) + _PACKET_COST * len(packets)
        return packets

    def acknowledge(self, sequence: int, part: int) -> bool:
        """Retire what an acknowledgement means. Whether there was such a packet.

        It does not say which of the two counters its number is from. With part 0 it may mean
        a fragment or a small reply, and one of them may be lost. So a packet is retired only
        when more acknowledgements came than the other kind can have caused: one for a small
        reply, which uses a number once, and one for each time a fragment was sent. Too few
        cost a resend, but a packet that is retired and was lost hangs the game.
        """
        fragment = next(
            (p for p in self._waiting if p.reliable and (p.sequence, p.part) == (sequence, part)),
            None,
        )
        if part != 0:
            retired = [fragment]
        else:
            small_sent = self._was_used(False, sequence)
            if not small_sent and not self._was_used(True, sequence):
                return False  # nobody can have received it, so it is not counted either
            self._answers[sequence] += 1
            answers = self._answers[sequence]
            retired = [
                fragment if answers > small_sent else None,
                self._small.get(sequence) if answers > self._fragments_sent[sequence] else None,
            ]
        found = [packet for packet in retired if packet]
        for packet in found:
            self._forget(packet)
        return bool(found)

    def due(self, now: float, limit: int = 8) -> tuple[list[Outgoing], list[Outgoing]]:
        """What to send again, and what is given up after 10 attempts, optional or not. Replies
        go first, as the game waits for them.

        A packet to send again counts as not sent until its `sent_at` is set anew. Its number
        may have changed, so it has to be encoded again.
        """
        late = [
            (packet.sent_at, packet)
            for packet in self._waiting
            if packet.sent_at is not None
            and now >= packet.sent_at + _RESEND_AFTER * (packet.attempts + 1)
        ]
        # The longest wait first, or the start of a long reply would take every pass.
        late.sort(key=lambda item: (item[1].optional, item[0]))
        given_up = [packet for _, packet in late if packet.attempts >= _MAX_ATTEMPTS]
        again = [packet for _, packet in late if packet.attempts < _MAX_ATTEMPTS][:limit]
        for packet in given_up:
            self._forget(packet)
        for packet in again:
            packet.attempts += 1
            packet.sent_at = None
            if packet.reliable:
                if packet.part == 0:
                    self._fragments_sent[packet.sequence] += 1
            else:
                # The client drops an unreliable number that is behind (0x146c664).
                self._number_small(packet)
        return again, given_up

    def _number_small(self, packet: Outgoing) -> None:
        packet.sequence = self._next(False)
        self._small[packet.sequence] = packet
        self._count_new(packet)

    def _count_new(self, packet: Outgoing) -> None:
        """Start the count again for a packet that takes its number for the first time."""
        number = packet.sequence
        sent = self._fragments_sent[number] if packet.reliable else self._came_round[False]
        # What the last packet of this kind can have caused goes with it.
        self._answers[number] = max(0, self._answers[number] - sent)
        if packet.reliable:
            self._fragments_sent[number] = 1 if packet.part == 0 else 0

    def _next(self, reliable: bool) -> int:
        if self._last[reliable] == _LAST_SEQUENCE:
            self._last[reliable] = 0
            self._came_round[reliable] = True
        self._last[reliable] += 1
        return self._last[reliable]

    def _was_used(self, reliable: bool, sequence: int) -> bool:
        return self._came_round[reliable] or 0 < sequence <= self._last[reliable]

    def _forget(self, packet: Outgoing) -> None:
        self._waiting.remove(packet)
        self.size -= len(packet.body) + _PACKET_COST
        self._small = {number: p for number, p in self._small.items() if p is not packet}


class _Counts:
    """A count for each number, up to 255. One byte each, as anybody can cause a count for every
    number that there is, and it has to stay for as long as the connection."""

    def __init__(self) -> None:
        self._of = bytearray()  # up to the highest number that was counted

    def __getitem__(self, number: int) -> int:
        return self._of[number] if number < len(self._of) else 0

    def __setitem__(self, number: int, count: int) -> None:
        if number >= len(self._of):
            if not count:
                return
            self._of.extend(bytes(number + 1 - len(self._of)))
        self._of[number] = min(count, 255)
