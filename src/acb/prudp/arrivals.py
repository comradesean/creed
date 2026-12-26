"""The datagrams that wait for the event loop at one UDP port, and whose turn is next.

All players share one event loop. When it has less time than all want, whoever used least of it
goes first, so that a few addresses with costly calls hold up themselves and not the others. Of one
address the first to come is the first to be taken. docs/transport.md has the rules for whom runs
the server.
"""

import heapq
from collections import deque
from collections.abc import Callable
from itertools import count

from acb.prudp.places import Address, Standing

# Datagrams that wait, of those who have a connection and received something from us. More are
# dropped, as a full socket would do, and the client sends them again. With at most 4 KB each
# (`Transport.too_long`) they took 20 MB.
_MOST_WAITING = 4096
# Of them, those of one IP address. A console sent 323 datagrams in its busiest second and 217 in
# each of its busiest ten (122 captures). So this has room for half a second of eight at one
# address, while the event loop takes none. It gets smaller as the places are taken: an address with
# as many as are free gets no more, so that some stay free for whoever has few.
_MOST_OF_ONE = 1024
# The same for who has no connection, and for who has one but may have invented the address. So a
# flood of them costs the event loop little, and what players send still finds the receiver's thread
# ready. A newcomer sends its first packets again until they are taken: every quarter of a second at
# first. The loop needs about 5 ms for so many first packets.
_MOST_OF_STRANGERS = 256

# What each kind gets of the loop's time while all of them wait. Nobody can take the part of
# newcomers by being busy, nor that of players by a flood. What one kind does not use is for the
# others. A newcomer needs under 1 ms for its first two packets, at each of the two ports.
_PARTS = {Standing.KNOWN: 0.7, Standing.NEWCOMER: 0.2, Standing.UNPROVEN: 0.1}


class Arrivals:
    """`used` says how much of the loop's time an address used, as a number to compare. It has no
    lock: whoever uses it from two threads brings one."""

    def __init__(self, used: Callable[[str], float]) -> None:
        self._lanes = {
            Standing.KNOWN: _Lane(_MOST_WAITING, used),
            Standing.NEWCOMER: _Lane(_MOST_OF_STRANGERS, None),
            Standing.UNPROVEN: _Lane(_MOST_OF_STRANGERS, None),
        }
        # Where what an address sent waits, and how much of it. With what comes next it goes there
        # too, whatever it is by then: a SYN that came after older packets, or before them, would
        # end the wrong connection. Nothing in it is 0.
        self._waits_in: dict[Address, tuple[Standing, int]] = {}
        self._now = 0.0  # the clock of the lane that was served last, when it was

    def __len__(self) -> int:
        return sum(len(lane) for lane in self._lanes.values())

    def held(self, host: str) -> int:
        """How many of them are of this IP address."""
        return sum(lane.held.get(host, 0) for lane in self._lanes.values())

    def add(self, data: bytes, address: Address, standing: Standing) -> int | None:
        """`None` if it found a place. If not, how many of its kind wait already, or 0 if only its
        own address has too many."""
        standing, own = self._waits_in.get(address, (standing, 0))
        lane = self._lanes[standing]
        held, free = lane.held.get(address[0], 0), lane.places - len(lane)
        if not free:
            return len(lane)
        if held >= min(free, _MOST_OF_ONE):
            return 0
        if not len(lane):
            # What it did not use while nobody of its kind waited is gone.
            lane.clock = max(lane.clock, self._now)
        lane.put(data, address)
        self._waits_in[address] = standing, own + 1
        return None

    def take(self) -> tuple[bytes, Address, Standing] | None:
        """The next one, or `None`. `spend` says afterwards how long it took."""
        waiting = [standing for standing, lane in self._lanes.items() if len(lane)]
        if not waiting:
            return None
        # Of equal ones the known go first.
        standing = min(waiting, key=lambda each: self._lanes[each].clock)
        lane = self._lanes[standing]
        self._now = lane.clock
        data, address = lane.take()
        _, own = self._waits_in.pop(address)
        if own > 1:
            self._waits_in[address] = standing, own - 1
        return data, address, standing

    def spend(self, standing: Standing, seconds: float) -> None:
        self._lanes[standing].clock += seconds / _PARTS[standing]

    def clear(self) -> None:
        self._waits_in.clear()
        for lane in self._lanes.values():
            lane.clear()


class _Lane:
    """What waits of one kind: by the address that used least, or without `used` as it came."""

    def __init__(self, places: int, used: Callable[[str], float] | None) -> None:
        self.places = places
        self.clock = 0.0  # the time that its datagrams took, divided by its part of the loop
        self.held: dict[str, int] = {}  # how many each IP address has, never 0
        self._used = used
        self._length = 0
        # By IP address, or all under one name if they are taken as they came. Never an empty one.
        self._queues: dict[str, deque[tuple[bytes, Address]]] = {}
        # One entry for each queue: what its address had used, and a number, so that of equal ones
        # the one that waits longest is first.
        self._turns: list[tuple[float, int, str]] = []
        self._numbers = count()

    def __len__(self) -> int:
        return self._length

    def put(self, data: bytes, address: Address) -> None:
        host = address[0]
        name = host if self._used else ""
        if name not in self._queues:
            self._queues[name] = deque()
            self._line_up(name)
        self._queues[name].append((data, address))
        self.held[host] = self.held.get(host, 0) + 1
        self._length += 1

    def take(self) -> tuple[bytes, Address]:
        """Not to be called on an empty one."""
        while True:
            then, _, name = heapq.heappop(self._turns)
            if self._used is None or self._used(name) <= then:
                break
            self._line_up(name)  # it used more since
        queue = self._queues[name]
        data, address = queue.popleft()
        if queue:
            self._line_up(name)
        else:
            del self._queues[name]
        left = self.held.pop(address[0]) - 1
        if left:
            self.held[address[0]] = left
        self._length -= 1
        return data, address

    def clear(self) -> None:
        self.held.clear()
        self._queues.clear()
        self._turns.clear()
        self._length = 0

    def _line_up(self, name: str) -> None:
        used = self._used(name) if self._used else 0.0
        heapq.heappush(self._turns, (used, next(self._numbers), name))
