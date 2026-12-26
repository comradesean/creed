"""How much of the event loop's time each address may use.

All players share one event loop, so a single address that keeps it busy would stop the game for
everybody. What an address sends beyond its budget is dropped before it is acknowledged: an
honest client sends it again, and by then has time again.
"""

import math
import threading

from acb.log import EventLog, Limit, Who

# The highest that one address used in our 122 captures, sent to this server again on the owner's
# PC on 2026-12-25: 0.24 s in 10 seconds, nearly all of it in one call. Eight consoles behind one
# router would need 2 s in 10 seconds, and have at least 5.
_SHARE = 0.2  # seconds in each second
_RESERVE = 5.0  # seconds at once, after a rest

# An address is remembered until its reserve is full again, which takes 5 s for each second it
# used. The loop has only one second in each, so about 5 of those that used much are remembered at
# a time. But the rested ones go only at a `tick`, so in a flood from invented addresses all that
# came since the last one are there too: 3,038 were seen.
_MOST_ADDRESSES = 10_000
# How many go at once when that is reached. To find them all are sorted, which takes about 3 ms and
# is charged to nobody, so it must not happen for each new address.
_FORGOTTEN_AT_ONCE = 1_000

# What an address used counts for its turn, less with each second: after 42 s it is half as much.
# This is longer than a sign-in, so that even among 60 busy addresses, of which none can use more
# than a sixtieth of the loop, a newcomer is before them the whole way to the menu.
_REMEMBERED = 60.0  # seconds
_LITTLE = 0.001  # seconds of use; who used less and is rested is forgotten

_TOLD_SECONDS = 60.0  # before the same is told of an address again
_MOST_TOLD = 1024  # that are remembered as told
_MOST_EVENTS = 5  # in 10 s, of all addresses together

_log = EventLog("connection")


class Budget:
    """An address starts with the `reserve`, and gets `share` seconds back in each second, up to
    the reserve. It is allowed to go on while something is left, so one long call may take more
    than that. The caller says what time it is.

    Any thread may call `allows`, `used` and `tell_share`. The rest is for the event loop's thread,
    which alone changes what an address has left; to read one number of a dictionary needs no lock.
    """

    def __init__(self, share: float = _SHARE, reserve: float = _RESERVE) -> None:
        self._share = share
        self._longest = reserve / share  # the seconds that an empty reserve needs to be full
        self._full_at: dict[str, float] = {}  # when each address has its whole reserve again
        # What each address used, see `used`. The logarithm of the seconds, plus the time divided by
        # `_REMEMBERED`: so it changes only when the address uses more, though all of it fades.
        self._used: dict[str, float] = {}
        self._lock = threading.Lock()  # guards the next three, and is not held to log
        #: All refusals since the start.
        self.refused = 0
        # Until when something is not told of an address again, by both. The oldest first.
        self._told: dict[tuple[str, str], float] = {}
        self._refused_before = 0  # at the last `tick`
        self._events = Limit(_MOST_EVENTS, _log_left_out)

    def __len__(self) -> int:
        """The addresses without a full reserve."""
        return len(self._full_at)

    def allows(self, host: str, now: float) -> bool:
        """Whether something from this address may be looked at. To be asked before it is."""
        full_at = self._full_at.get(host)
        if full_at is None or full_at - now < self._longest:
            return True
        with self._lock:
            self.refused += 1
        if self._may_tell("budget", host, now):
            _log.warning(
                "port.address_over_budget",
                "keeps the server busier than one address may, so some of what it sends is "
                "dropped. A game sends it again by itself",
                who=Who(address=host),
            )
        return False

    def used(self, host: str) -> float:
        """How much of the loop's time this address used lately. Only to compare: the lower used
        less. It stays right for an address that uses nothing meanwhile."""
        return self._used.get(host, -math.inf)

    def tell_share(self, host: str, now: float) -> None:
        """Log that this address has all the places that one may have now, of the datagrams that
        wait for the event loop. The events have one limit, so that is here and not at the queue."""
        if self._may_tell("share", host, now):
            _log.warning(
                "port.address_over_share",
                "sends faster than the server can take it, so some of it is dropped. "
                "A game sends it again by itself",
                who=Who(address=host),
            )

    def spend(self, host: str, seconds: float, now: float) -> None:
        """Charge the address for the time that it took, which began at `now`."""
        self._full_at[host] = max(self._full_at.get(host, now), now) + seconds / self._share
        faded = now / _REMEMBERED
        used = math.exp(self.used(host) - faded) + seconds
        if used > 0:  # a clock can stand still
            self._used[host] = math.log(used) + faded
        for each in (self._full_at, self._used):
            _forget_the_least(each)

    def tick(self, now: float) -> int:
        """Forgets who is rested. Returns how many were refused since the last call."""
        for host in [host for host, full_at in self._full_at.items() if full_at <= now]:
            del self._full_at[host]
        little = math.log(_LITTLE) + now / _REMEMBERED
        for host in [host for host, used in self._used.items() if used <= little]:
            del self._used[host]
        self._events.tick(now)
        with self._lock:
            while self._told and self._told[first := next(iter(self._told))] <= now:
                del self._told[first]
            refused, self._refused_before = self.refused - self._refused_before, self.refused
        return refused

    def close(self) -> None:
        """Tells what was left out of the log, for a server that stops."""
        self._events.close()

    def _may_tell(self, what: str, host: str, now: float) -> bool:
        """Whether this may be logged. An address that finds no room in the log waits a minute
        too, so that the number of those left out is one of addresses and not of datagrams."""
        key = what, host
        with self._lock:
            if now < self._told.get(key, now):
                return False
            self._told.pop(key, None)  # so that it goes to the end
            self._told[key] = now + _TOLD_SECONDS
            if len(self._told) > _MOST_TOLD:
                del self._told[next(iter(self._told))]
        return self._events.allows(now)


def _forget_the_least(remembered: dict[str, float]) -> None:
    """If there are too many. Those who used least lose nothing by it, or next to nothing."""
    if len(remembered) > _MOST_ADDRESSES:
        for host in sorted(remembered, key=remembered.__getitem__)[:_FORGOTTEN_AT_ONCE]:
            del remembered[host]


def _log_left_out(count: int) -> None:
    _log.warning(
        "port.budget_events_left_out",
        "{count} more warnings about addresses that keep the server too busy left out",
        count=count,
    )
