"""Replies that need work on another thread first, such as the hash of a password.

Only the event loop's thread touches connections, services and the database. The other thread gets
plain values and gives plain values back.
"""

import threading
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from acb.rmc import Reply

# Besides the one that runs. A hash took 0.9 seconds on the PC this was made on, so the last of
# them waits for 15. No limit of the game's own is known, but its player looks at a spinner.
_MOST_WAITING = 16

type _Work = Callable[[], Any]
type _Outcome = Callable[[], Any]
type _Done = Callable[[_Outcome], None]
type _IsWanted = Callable[[], bool]

#: Takes the work, what to do with its outcome, and whether the work is still wanted. The last two
#: are called on the event loop. The outcome is to be called: it returns what the work did, or
#: raises what the work raised. The last is asked once, just before the work begins; after a False
#: the work is not done and nothing more is told. The whole returns False if there is no room.
type RunLater = Callable[[_Work, _Done, _IsWanted], bool]


@dataclass(frozen=True)
class Later[T]:
    """What a handler returns in the place of its reply if that needs work first.

    Much can happen before `then` is called: it must read again what it relies on. It is not called
    if the connection is closed by then or belongs to another player. It returns the reply or
    raises, as a handler does. The repr has nothing of what the two hold.
    """

    #: Runs on another thread, and touches neither the database nor the caller.
    work: Callable[[], T] = field(repr=False)
    #: Runs on the event loop, with what `work` returned.
    then: Callable[[T], Reply] = field(repr=False)


class WorkThread:
    """Runs one work after the other beside the event loop. `WorkThread.run` is a `RunLater`.

    Each work has a thread that ends with it, and the event loop starts the next. So all of this
    but the work itself runs on the event loop, and nothing here needs a lock.
    """

    def __init__(self, call_soon: Callable[[Callable[[], None]], object]) -> None:
        """`call_soon` has something called on the event loop, from any thread, and never at
        once: `call_soon_threadsafe` of the loop."""
        self._call_soon = call_soon
        self._waiting: deque[tuple[_Work, _Done, _IsWanted]] = deque()
        self._thread: threading.Thread | None = None  # of the work that runs
        self._closed = False

    def run(self, work: _Work, done: _Done, is_wanted: _IsWanted) -> bool:
        if self._closed or len(self._waiting) >= _MOST_WAITING:
            return False
        self._waiting.append((work, done, is_wanted))
        if self._thread is None:
            self._start_next()
        return True

    def close(self) -> None:
        """Waits for the work that runs, and forgets the others. No outcome is told any more."""
        self._closed = True
        self._waiting.clear()
        if self._thread:
            self._thread.join()
            self._thread = None

    def _start_next(self) -> None:
        while self._waiting and self._thread is None:
            work, done, is_wanted = self._waiting.popleft()
            if not is_wanted():
                continue

            # Without arguments, as asyncio shows those of a callback in its messages.
            def run(work: _Work = work, done: _Done = done) -> None:
                outcome = _outcome_of(work)
                self._call_soon(lambda: self._finished(done, outcome))

            thread = threading.Thread(target=run, name="work beside the event loop")
            try:
                thread.start()
            except Exception as error:  # noqa: BLE001 - the system gives no more threads
                self._refuse(done, error)
            else:
                self._thread = thread

    def _finished(self, done: _Done, outcome: _Outcome) -> None:
        if self._closed or self._thread is None:
            return
        self._thread.join()  # it has nothing left to do
        self._thread = None
        self._start_next()
        done(outcome)

    def _refuse(self, done: _Done, error: Exception) -> None:
        """A thread that cannot be started is the outcome of its own work, and told like any."""

        def tell() -> None:
            if not self._closed:
                done(_raising(error))

        self._call_soon(tell)


def _outcome_of(work: _Work) -> _Outcome:
    try:
        result = work()
    except BaseException as error:  # noqa: BLE001 - whatever it raises, the next must go on
        return _raising(error)
    return lambda: result


def _raising(error: BaseException) -> _Outcome:
    def outcome() -> Any:
        raise error

    return outcome
