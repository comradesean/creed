"""The replies of one connection, kept until the client acknowledges them.

The client never repeats a request that we acknowledged. So a reply that is lost has to be
sent again from here, or the game waits for it forever.

One `Outbox` belongs to one connection since its last SYN.
"""

from dataclasses import dataclass, field

from acb.prudp.packet import FRAGMENT_SIZE

_RESEND_AFTER = 0.3  # seconds; the client's own first wait is 0.25 (0x1422d7c)
_MAX_ATTEMPTS = 10
_LAST_SEQUENCE = 0xFFFF


@dataclass(eq=False)
class Outgoing:
    """One packet of a reply. The same object for as long as it waits."""

    reliable: bool
    part: int
    sequence: int  # the newest number of a small reply
    body: bytes = field(repr=False)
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
        # Every number that a waiting small reply has used.
        self._small: dict[int, Outgoing] = {}
        # Every number that a small reply used, waiting or not, until it is acknowledged or
        # another small reply takes it over. So there are never more than there are numbers.
        self._unanswered: set[int] = set()
        self._last = {False: 0, True: 0}  # the last number used, by `reliable`

    @property
    def waiting(self) -> int:
        return len(self._waiting)

    def queue(self, message: bytes) -> list[Outgoing]:
        """The packets that carry a message, in the order to send them."""
        if len(message) < FRAGMENT_SIZE:
            packet = Outgoing(False, 0, 0, message)
            self._number_small(packet)
            packets = [packet]
        else:
            pieces = [
                message[at : at + FRAGMENT_SIZE] for at in range(0, len(message), FRAGMENT_SIZE)
            ]
            packets = [
                # One byte: fragment 256 has part 0 as well, and the message goes on.
                Outgoing(True, 0 if i == len(pieces) else i & 0xFF, self._next(True), piece)
                for i, piece in enumerate(pieces, 1)
            ]
        self._waiting += packets
        return packets

    def acknowledge(self, sequence: int, part: int) -> bool:
        """Retire what an acknowledgement means. Whether there was such a packet.

        It does not say which of the two counters its number is from. If it fits both a
        fragment and a small reply, neither is retired, because the other one may be lost.
        Both are sent again, and the small reply's new number tells them apart.

        The acknowledgement of its old number may come after that, late. A small reply uses a
        number once, so the first acknowledgement of one that it left unanswered is taken as
        its own and retires no fragment. That costs a resend, but a fragment that is retired
        and was lost stops the connection.
        """
        fragment = next(
            (p for p in self._waiting if p.reliable and (p.sequence, p.part) == (sequence, part)),
            None,
        )
        small = self._small.get(sequence) if part == 0 else None
        unanswered = part == 0 and sequence in self._unanswered
        if unanswered:
            self._unanswered.remove(sequence)
        packet = fragment or small
        if packet is None or (fragment and (small or unanswered)):
            return False
        self._forget(packet)
        return True

    def due(self, now: float, limit: int = 8) -> tuple[list[Outgoing], list[Outgoing]]:
        """What to send again, and what is given up after 10 attempts.

        A packet to send again counts as not sent until its `sent_at` is set anew. Its number
        may have changed, so it has to be encoded again.
        """
        late = [
            (packet.sent_at, packet)
            for packet in self._waiting
            if packet.sent_at is not None and now >= packet.sent_at + _RESEND_AFTER
        ]
        # The longest wait first, or the start of a long reply would take every pass.
        late.sort(key=lambda item: item[0])
        given_up = [packet for _, packet in late if packet.attempts >= _MAX_ATTEMPTS]
        again = [packet for _, packet in late if packet.attempts < _MAX_ATTEMPTS][:limit]
        for packet in given_up:
            self._forget(packet)
        for packet in again:
            packet.attempts += 1
            packet.sent_at = None
            if not packet.reliable:
                # The client drops an unreliable number that is behind (0x146c664).
                self._number_small(packet)
        return again, given_up

    def _number_small(self, packet: Outgoing) -> None:
        packet.sequence = self._next(False)
        self._small[packet.sequence] = packet
        self._unanswered.add(packet.sequence)

    def _next(self, reliable: bool) -> int:
        self._last[reliable] = self._last[reliable] % _LAST_SEQUENCE + 1
        return self._last[reliable]

    def _forget(self, packet: Outgoing) -> None:
        self._waiting.remove(packet)
        self._small = {number: p for number, p in self._small.items() if p is not packet}
