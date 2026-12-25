"""How much of the event loop's time each address may use.

All players share one event loop, so a single address that keeps it busy would stop the game for
everybody. What an address sends beyond its budget is dropped before it is acknowledged: an
honest client sends it again, and by then has time again.
"""

from acb.log import EventLog, Limit, Who

# The highest that one address used in our 122 captures, sent to this server again on the owner's
# PC on 2026-12-25: 0.24 s in 10 seconds, nearly all of it in one call. Eight consoles behind one
# router would need 2 s in 10 seconds, and have at least 5.
_SHARE = 0.2  # seconds in each second
_RESERVE = 5.0  # seconds at once, after a rest

# An address is remembered until its reserve is full again, which takes 5 s for each second it
# used. The loop has only one second in each, so about 5 are remembered at a time, whatever comes.
# This is for the case that nobody calls `tick`.
_MOST_ADDRESSES = 10_000

_TOLD_SECONDS = 60.0  # before an address is told again
_MOST_EVENTS = 5  # in 10 s, of all addresses together

_log = EventLog("connection")


class Budget:
    """An address starts with the `reserve`, and gets `share` seconds back in each second, up to
    the reserve. It is allowed to go on while something is left, so one long call may take more
    than that. The caller says what time it is. All of it runs on the event loop's thread.
    """

    def __init__(self, share: float = _SHARE, reserve: float = _RESERVE) -> None:
        self._share = share
        self._longest = reserve / share  # the seconds that an empty reserve needs to be full
        self._full_at: dict[str, float] = {}  # when each address has its whole reserve again
        #: All refusals since the start.
        self.refused = 0
        self._refused_before = 0  # at the last `tick`
        self._told: dict[str, float] = {}  # until when nothing more is told of an address
        self._events = Limit(_MOST_EVENTS, _log_left_out)

    def __len__(self) -> int:
        """The addresses that are remembered: those without a full reserve."""
        return len(self._full_at)

    def allows(self, host: str, now: float) -> bool:
        """Whether something from this address may be looked at. To be asked before it is."""
        full_at = self._full_at.get(host)
        if full_at is None or full_at - now < self._longest:
            return True
        self.refused += 1
        self._tell(host, now)
        return False

    def spend(self, host: str, seconds: float, now: float) -> None:
        """Charge the address for the time that it took, which began at `now`."""
        self._full_at[host] = max(self._full_at.get(host, now), now) + seconds / self._share
        if len(self._full_at) > _MOST_ADDRESSES:
            del self._full_at[min(self._full_at, key=self._full_at.__getitem__)]

    def tick(self, now: float) -> int:
        """Forgets who is rested. Returns how many were refused since the last call."""
        for host in [host for host, full_at in self._full_at.items() if full_at <= now]:
            del self._full_at[host]
        for host in [host for host, until in self._told.items() if until <= now]:
            del self._told[host]
        self._events.tick(now)
        refused, self._refused_before = self.refused - self._refused_before, self.refused
        return refused

    def close(self) -> None:
        """Tells what was left out of the log, for a server that stops."""
        self._events.close()

    def _tell(self, host: str, now: float) -> None:
        """An address that finds no room in the log waits a minute too, so that the number of
        those left out is one of addresses and not of datagrams."""
        if now < self._told.get(host, now):
            return
        self._told[host] = now + _TOLD_SECONDS
        if self._events.allows(now):
            _log.warning(
                "port.address_over_budget",
                "keeps the server busier than one address may, so some of what it sends is "
                "dropped. A game sends it again by itself",
                who=Who(address=host),
            )


def _log_left_out(count: int) -> None:
    _log.warning(
        "port.budget_events_left_out",
        "{count} more addresses kept the server too busy",
        count=count,
    )
