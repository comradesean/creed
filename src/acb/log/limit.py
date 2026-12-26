"""Limits on how many events of a group are logged, for those that anybody can cause.

Without it, a stranger could push everything else out of the log of a run.
"""

import math
import threading
from collections.abc import Callable
from functools import partial

# How many addresses a `LimitByAddress` knows at a time. More than ever play here at once, and few
# enough that a flood from invented addresses, each with a limit of its own, stays small.
_MOST_ADDRESSES = 1_000


class Limit:
    """Lets the first `most` events of a group through in `seconds`, and counts the rest.

    The time begins with the first event. `tell` gets the number of those left out when it is
    over, if there are any. It needs `tick` for that, or it waits for the next event. The
    caller says what time it is. Any thread may use it.
    """

    def __init__(self, most: int, tell: Callable[[int], None], seconds: float = 10.0) -> None:
        self._most = most
        self._tell = tell
        self._seconds = seconds
        self._lock = threading.Lock()  # not held while `tell` runs
        self._end = 0.0
        self._passed = 0  # 0: no time has begun
        self._left_out = 0

    def allows(self, now: float) -> bool:
        """Whether one more event may be logged. To be asked before it is made."""
        with self._lock:
            left_out = self._ended() if now >= self._end else 0
            if not self._passed:
                self._end = now + self._seconds
            allowed = self._passed < self._most
            if allowed:
                self._passed += 1
            else:
                self._left_out += 1
        if left_out:
            self._tell(left_out)
        return allowed

    def tick(self, now: float) -> None:
        """Tells the number if the time is over. To be called again and again."""
        with self._lock:
            left_out = self._ended() if self._left_out and now >= self._end else 0
        if left_out:
            self._tell(left_out)

    def give_back(self) -> None:
        """What was allowed last did not happen, so it does not count."""
        with self._lock:
            self._passed = max(self._passed - 1, 0)

    def close(self) -> None:
        """Tells the number at once, for a server that stops."""
        with self._lock:
            left_out = self._ended()
        if left_out:
            self._tell(left_out)

    def _ended(self) -> int:
        """Begins anew, and returns how many were left out."""
        left_out, self._left_out, self._passed = self._left_out, 0, 0
        return left_out


class LimitByAddress:
    """A `Limit` for each IP address, so that a flood from one hides nothing about another.

    An address is forgotten when its time is over, and `tell` then gets it with the number of those
    left out. While as many as possible are known, all others share one limit, which goes by the
    address "": who invents addresses gets no further with ever new ones. For one thread only.
    """

    def __init__(self, most: int, tell: Callable[[str, int], None], seconds: float = 10.0) -> None:
        self._most = most
        self._tell = tell
        self._seconds = seconds
        # With the end of its time. As each lasts equally long, the first to end comes first.
        self._limits: dict[str, tuple[float, Limit]] = {}

    def __len__(self) -> int:
        """The addresses that are known."""
        return len(self._limits)

    def allows(self, address: str, now: float) -> bool:
        """Whether one more may go through for this address."""
        self.tick(now)
        if address not in self._limits and len(self._limits) >= _MOST_ADDRESSES - 1:
            address = ""
        if address not in self._limits:
            limit = Limit(self._most, partial(self._tell, address), self._seconds)
            self._limits[address] = now + self._seconds, limit
        return self._limits[address][1].allows(now)

    def __contains__(self, address: str) -> bool:
        """Whether this address has a limit of its own now."""
        return address in self._limits

    def give_back(self, address: str) -> None:
        """What was allowed last for this address, which has to be known, did not happen."""
        self._limits[address][1].give_back()

    def tick(self, now: float) -> None:
        """Tells the numbers of those whose time is over. To be called again and again."""
        while self._limits:
            address, (end, limit) = next(iter(self._limits.items()))
            if now < end:
                break
            del self._limits[address]
            limit.close()

    def close(self) -> None:
        """Tells all numbers at once, for a server that stops."""
        self.tick(math.inf)
