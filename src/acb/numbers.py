"""The live numbers: how many are here, how fast the server answers and what went wrong.

They hold counts and times only: no name, no address, no path. `acb.status_file` writes them.
"""

import json
import threading
from bisect import bisect_left
from collections import deque
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from heapq import nlargest
from math import ceil

from acb.services import Outcome
from acb.storage import Database, StorageError

__all__ = ["VERSION", "Known", "Numbers", "Outcome", "Seen", "SlowCall", "Summary"]

VERSION = 1  # of the file: a reader refuses a higher one

# The upper borders of the buckets that times are counted in, in milliseconds. One more has all
# that is longer. So any number of calls takes the same memory.
_BORDERS = (0.5, 1.0, 2.0, 5.0, 10.0, 20.0, 50.0, 100.0, 200.0, 500.0, 1000.0, 2000.0)
# Times are kept for 5 minutes, in slices that are forgotten as a whole. The file is written as
# often as a new one begins.
_SLICE = 5.0  # seconds
_SLICES = 60
_SLICES_OF_A_MINUTE = 12
_MOST_SLOWEST = 5
# In one slice. A kind is the name of a message class, and there are 98 of them. Any more are
# counted as unknown, so that a mistake there cannot fill the memory.
_MOST_KINDS = 150
_UNKNOWN = "unknown"
_NOT_ASKED = 60.0  # seconds, after the database failed: each try can hold the loop for a second


@dataclass(frozen=True)
class SlowCall:
    kind: str  # the name of a message class, or "unknown"
    count: int
    longest_ms: float


@dataclass(frozen=True)
class Summary:
    """What the file holds. docs/logging.md has the meaning of each field."""

    version: int
    started: str
    written: str
    stopped: bool
    players_online: int
    most_players_online: int
    sessions: int
    players_in_sessions: int
    connections: int
    calls: int
    calls_last_minute: int
    calls_refused: int
    calls_refused_last_minute: int
    calls_failed: int
    calls_failed_last_minute: int
    call_ms_half: float
    call_ms_95: float
    call_ms_longest: float
    slowest_calls: tuple[SlowCall, ...]
    web_requests: int
    web_failed: int
    loop_late_ms: float
    warnings: int
    warnings_last_minute: int
    errors: int
    errors_last_minute: int
    datagrams_dropped: int
    requests_refused_busy: int
    players_known: int
    accounts_known: int
    log_events_lost: int

    def encode(self) -> bytes:
        return json.dumps(asdict(self), indent=1, allow_nan=False).encode("ascii") + b"\n"


@dataclass(frozen=True)
class Seen:
    """The fields of the `Summary` that the parts of the server know themselves."""

    players_online: int = 0
    most_players_online: int = 0
    sessions: int = 0
    players_in_sessions: int = 0
    connections: int = 0
    warnings: int = 0
    errors: int = 0
    datagrams_dropped: int = 0
    requests_refused_busy: int = 0
    players_known: int = 0
    accounts_known: int = 0
    log_events_lost: int = 0


class _Kind:
    """The calls of one kind in one slice."""

    __slots__ = ("count", "longest")

    def __init__(self) -> None:
        self.count = 0
        self.longest = 0.0


@dataclass(slots=True)
class _Slice:
    """What was measured in one stretch of `_SLICE` seconds. Times are in milliseconds."""

    number: int  # since the clock's zero
    calls: int = 0
    refused: int = 0
    failed: int = 0
    warnings: int = 0
    errors: int = 0
    longest: float = 0.0
    loop_late: float = 0.0
    buckets: list[int] = field(default_factory=lambda: [0] * (len(_BORDERS) + 1))
    kinds: dict[str, _Kind] = field(default_factory=dict)


class Numbers:
    """Collects the numbers of one run. `clock` never goes back, such as `time.monotonic`.

    Any thread may call `web`. The rest is for the event loop's thread.
    """

    #: Asks the parts of the server. They are made with methods of this, so it is set after them.
    look: Callable[[], Seen]

    def __init__(self, clock: Callable[[], float]) -> None:
        self.look = Seen
        self._clock = clock
        self._started = _now()
        self._slices: deque[_Slice] = deque()  # the oldest first
        self._calls = 0
        self._refused = 0
        self._failed = 0
        self._warnings = 0  # at the last summary
        self._errors = 0
        self._web_lock = threading.Lock()  # guards the next two
        self._web_requests = 0
        self._web_failed = 0

    def call(self, kind: str, seconds: float, outcome: Outcome) -> None:
        """A call was answered. `kind` is the name of its class or "unknown", never anything that
        a client sent."""
        milliseconds = seconds * 1000
        current = self._current()
        self._calls += 1
        current.calls += 1
        if outcome is Outcome.REFUSED:
            self._refused += 1
            current.refused += 1
        elif outcome is Outcome.FAILED:
            self._failed += 1
            current.failed += 1
        current.buckets[bisect_left(_BORDERS, milliseconds)] += 1
        current.longest = max(current.longest, milliseconds)
        known = current.kinds.get(kind)
        if known is None:
            if len(current.kinds) >= _MOST_KINDS:
                kind = _UNKNOWN
            known = current.kinds.setdefault(kind, _Kind())
        known.count += 1
        known.longest = max(known.longest, milliseconds)

    def web(self, failed: bool) -> None:
        """A web request was answered. `failed` is for what went wrong in the server itself. The
        status does not tell: strangers get a 501 or 505 at will."""
        with self._web_lock:
            self._web_requests += 1
            if failed:
                self._web_failed += 1

    def loop_late(self, seconds: float) -> None:
        """The event loop woke up so much later than it was planned."""
        current = self._current()
        current.loop_late = max(current.loop_late, seconds * 1000)

    def summary(self, now: float) -> Summary:
        """`now` is a time of the clock. The warnings and errors since the last summary count as
        those of this moment, so it is to be called in every slice."""
        seen = self.look()
        self._take_logged(seen)
        newest = int(now // _SLICE)
        slices = [each for each in self._slices if each.number > newest - _SLICES]
        minute = [each for each in slices if each.number > newest - _SLICES_OF_A_MINUTE]
        buckets = [sum(column) for column in zip(*(each.buckets for each in slices), strict=True)]
        longest = max((each.longest for each in slices), default=0.0)
        with self._web_lock:
            web_requests, web_failed = self._web_requests, self._web_failed
        return Summary(
            version=VERSION,
            started=self._started,
            written=_now(),
            stopped=False,
            players_online=seen.players_online,
            most_players_online=seen.most_players_online,
            sessions=seen.sessions,
            players_in_sessions=seen.players_in_sessions,
            connections=seen.connections,
            calls=self._calls,
            calls_last_minute=sum(each.calls for each in minute),
            calls_refused=self._refused,
            calls_refused_last_minute=sum(each.refused for each in minute),
            calls_failed=self._failed,
            calls_failed_last_minute=sum(each.failed for each in minute),
            call_ms_half=_percentile(buckets, 0.5, longest),
            call_ms_95=_percentile(buckets, 0.95, longest),
            call_ms_longest=round(longest, 3),
            slowest_calls=_slowest(slices),
            web_requests=web_requests,
            web_failed=web_failed,
            loop_late_ms=round(max((each.loop_late for each in slices), default=0.0), 3),
            warnings=seen.warnings,
            warnings_last_minute=sum(each.warnings for each in minute),
            errors=seen.errors,
            errors_last_minute=sum(each.errors for each in minute),
            datagrams_dropped=seen.datagrams_dropped,
            requests_refused_busy=seen.requests_refused_busy,
            players_known=seen.players_known,
            accounts_known=seen.accounts_known,
            log_events_lost=seen.log_events_lost,
        )

    def _take_logged(self, seen: Seen) -> None:
        if (seen.warnings, seen.errors) == (self._warnings, self._errors):
            return
        current = self._current()
        current.warnings += seen.warnings - self._warnings
        current.errors += seen.errors - self._errors
        self._warnings, self._errors = seen.warnings, seen.errors

    def _current(self) -> _Slice:
        number = int(self._clock() // _SLICE)
        slices = self._slices
        if slices and slices[-1].number == number:
            return slices[-1]
        while slices and slices[0].number <= number - _SLICES:
            slices.popleft()
        slices.append(_Slice(number))
        return slices[-1]


def _percentile(buckets: list[int], share: float, longest: float) -> float:
    """The upper border of the bucket in which this share of the times is reached, or `longest`
    for the last one, which has no border. 0 without any times."""
    wanted = ceil(sum(buckets) * share)
    if not wanted:
        return 0.0
    reached = 0
    for border, count in zip(_BORDERS, buckets, strict=False):
        reached += count
        if reached >= wanted:
            return border
    return round(longest, 3)


def _slowest(slices: list[_Slice]) -> tuple[SlowCall, ...]:
    kinds: dict[str, _Kind] = {}
    for each in slices:
        for name, part in each.kinds.items():
            whole = kinds.get(name)
            if whole is None:
                whole = kinds[name] = _Kind()
            whole.count += part.count
            whole.longest = max(whole.longest, part.longest)
    first = nlargest(_MOST_SLOWEST, kinds.items(), key=lambda item: item[1].longest)
    return tuple(SlowCall(name, kind.count, round(kind.longest, 3)) for name, kind in first)


def _now() -> str:
    """As the log writes a time."""
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


class Known:
    """How many players and Ubisoft accounts the database has, or had when it last answered."""

    def __init__(self, database: Database, clock: Callable[[], float]) -> None:
        self._database = database
        self._clock = clock
        self._last = (0, 0)
        self._next = clock()

    def read(self) -> tuple[int, int]:
        if self._clock() >= self._next:
            try:
                self._last = self._database.players.count(), self._database.accounts.count()
            except StorageError:  # which the next call that needs the database logs
                self._next = self._clock() + _NOT_ASKED
        return self._last
