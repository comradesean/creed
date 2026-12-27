"""The events of a database that cannot be used, and how many of them are logged."""

import time

from acb.log import EventLog, Limit
from acb.services.caller import Caller
from acb.storage import StorageError

_log = EventLog("server")


class StorageFailures:
    """Logs the calls of one server that could not use the database, once in 10 seconds for each
    call, and counts the rest. For the thread of the event loop only.

    For whoever catches a `StorageError`. The `Dispatcher` does it for the others.
    """

    def __init__(self) -> None:
        # For each call by its name, as one that fails must not hide that another does too.
        self._limits: dict[str, Limit] = {}

    def log(self, call: str, caller: Caller, error: StorageError) -> None:
        """`call` is the name of a message class, never what a client sent."""

        def tell(count: int) -> None:
            _log.warning(
                "server.storage_failures_left_out",
                "{call}: the database could not be used {count} more times",
                call=call,
                count=count,
            )

        limit = self._limits.get(call)
        if limit is None:
            limit = self._limits[call] = Limit(1, tell)
        if not limit.allows(time.monotonic()):
            return
        _log.error(
            "server.storage_failed",
            "{call}: the database cannot be used ({reason})",
            who=caller.who,
            error=error,
            call=call,
            reason=str(error),
        )

    def tick(self, now: float) -> None:
        """Tells how many failures were not logged, when their time is over."""
        for limit in self._limits.values():
            limit.tick(now)

    def close(self) -> None:
        """Tells it at once, for a server that stops."""
        for limit in self._limits.values():
            limit.close()
        self._limits.clear()
