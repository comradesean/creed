"""The requests of one connection, whole again from what arrives.

The client sends a reliable packet again until we acknowledge it, and never after that. So
everything acknowledged is kept here until its message is complete: a lost fragment comes
later, and two may be swapped. The Go server gave up a message whose fragments were not in
order, and the client, told that they had arrived, waited for its reply forever.

One `Inbox` belongs to one connection since its last SYN. It is for the numbers of reliable
packets, which are counted apart from the unreliable ones.
"""

from acb.wire import DecodeError

#: Our limit on one request, its length prefix included. The largest captured has 1033 bytes.
MAX_REQUEST = 16 * 1024

# The client has at most 8 packets on the way (0x14544cc), and no message has more than 18
# fragments. In memory a number takes 60 bytes and a fragment 150 beside its payload: with 1,024
# numbers, tiny fragments took 220 KB on each connection.
_REMEMBERED = 128  # sequence numbers
_MOST_HELD = 32  # fragments
_LAST_SEQUENCE = 0xFFFF


def _length(data: bytes) -> int | None:
    """How long the message that starts here is by its prefix, once that is there."""
    return int.from_bytes(data[:4], "little") + 4 if len(data) >= 4 else None


def _before(sequence: int) -> int:
    return sequence - 1 or _LAST_SEQUENCE


class Inbox:
    def __init__(self) -> None:
        self._seen: dict[int, None] = {}  # in the order of arrival
        self._held: dict[int, tuple[int, bytes]] = {}  # part and payload, by sequence number

    def is_repeat(self, sequence: int) -> bool:
        """Whether `receive` was given this number lately. Asking does not record it."""
        return sequence in self._seen

    def receive(self, sequence: int, part: int, payload: bytes) -> bytes | None:
        """A complete message, or None. Raises DecodeError for one it gives up.

        A repeat gives None: what it brings is held, or came out already.
        """
        if self.is_repeat(sequence):
            return None
        self._remember(sequence)
        if part == 0 and self._is_whole(sequence, payload):
            return payload
        self._held[sequence] = part, payload
        held = sum(len(piece) for _, piece in self._held.values())
        if held > MAX_REQUEST:
            raise self._give_up(f"{held} bytes of unfinished messages, above {MAX_REQUEST}")
        if len(self._held) > _MOST_HELD:
            raise self._give_up(f"more than {_MOST_HELD} fragments of unfinished messages")
        return self._complete(sequence)

    def _is_whole(self, sequence: int, payload: bytes) -> bool:
        """Whether a payload with part 0 is a message of its own and not a last fragment.

        No request is nothing but its prefix. After a fragment that is not the last, the next
        number is always part of the same message, whatever it looks like. One risk remains
        and is accepted: a last fragment that overtakes the one before it, and whose first
        bytes happen to be its own length, comes out as a message.
        """
        before = self._held.get(_before(sequence))
        if before is not None and before[0] != 0:
            return False
        return len(payload) > 4 and _length(payload) == len(payload)

    def _remember(self, sequence: int) -> None:
        self._seen[sequence] = None
        if len(self._seen) > _REMEMBERED:
            oldest = next(iter(self._seen))
            del self._seen[oldest]
            # Its number may now come again, for another message.
            self._held.pop(oldest, None)

    def _complete(self, sequence: int) -> bytes | None:
        """The message that the fragment `sequence` is part of, if nothing is missing."""
        # Back to part 1. A message within MAX_REQUEST has 18 fragments at most, so its part
        # numbers do not start again.
        while self._held[sequence][0] != 1:
            sequence = _before(sequence)
            if sequence not in self._held:
                return None
        used: list[int] = []
        data = b""
        while sequence in self._held:
            part, payload = self._held[sequence]
            used.append(sequence)
            data += payload
            length = _length(data)
            if length is not None and length > MAX_REQUEST:
                raise self._give_up(f"a message of {length} bytes, above {MAX_REQUEST}")
            if length is not None and len(data) >= length:
                if len(data) > length or part != 0:
                    raise self._give_up(f"{len(data)} bytes up to part {part}, not {length}")
                for number in used:
                    del self._held[number]
                return data
            sequence = sequence % _LAST_SEQUENCE + 1
        return None

    def _give_up(self, reason: str) -> DecodeError:
        self._held.clear()
        return DecodeError(reason)
