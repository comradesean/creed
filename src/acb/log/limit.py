"""A limit on how many events of a group are logged, for those that anybody can cause.

Without it, a stranger could push everything else out of the log of a run.
"""

import threading
from collections.abc import Callable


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
        if self._left_out and now >= self._end:
            self.close()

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
