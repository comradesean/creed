"""The one way from a request's thread to what only the event loop's thread may touch."""

import asyncio
import threading
from collections.abc import Callable
from concurrent.futures import CancelledError, Future
from typing import Any


class LoopBusy(Exception):
    """The event loop did not take the work in time, or takes none any more. It was not done, and
    never will be."""


class OnLoop:
    """Runs work of other threads on the thread of `loop`."""

    def __init__(self, loop: asyncio.AbstractEventLoop, wait: float = 5.0) -> None:
        self._loop = loop
        self._wait = wait  # seconds until the work must have begun
        self._lock = threading.Lock()
        self._waiting: set[Future[Any]] = set()
        self._closed = False

    def call[T](self, work: Callable[[], T]) -> T:
        """What `work` returns or raises. Raises `LoopBusy` if `work` was never begun.

        Work that has begun is waited for, however long it takes. All that a request changes
        belongs into one call: its 503 promises that nothing was done, which `LoopBusy` can say
        only for its own call, not for one before it.

        Not to be called on the loop's own thread, which would wait for itself.
        """
        future: Future[T] = Future()

        # Without arguments, as asyncio shows those of a callback in its messages.
        def run() -> None:
            if not future.set_running_or_notify_cancel():
                return
            try:
                result = work()
            except BaseException as error:
                future.set_exception(error)
                if not isinstance(error, Exception):  # such as Ctrl-C, which is for the loop
                    raise
            else:
                future.set_result(result)

        with self._lock:
            if self._closed:
                raise LoopBusy
            try:
                self._loop.call_soon_threadsafe(run)
            except RuntimeError:  # the loop is closed
                raise LoopBusy from None
            self._waiting.add(future)
        try:
            return future.result(self._wait)
        except (CancelledError, TimeoutError):
            # Either we waited long enough or `close` came. Only `cancel` can tell whether the work
            # was begun all the same. The work itself may have raised one of these, too.
            if future.cancel():
                raise LoopBusy from None
            return future.result()
        finally:
            with self._lock:
                self._waiting.discard(future)

    def close(self) -> None:
        """Ends the wait of everybody, and refuses all that comes later. To be called on the
        loop's thread, before that waits for a thread that may be in `call`."""
        with self._lock:
            self._closed = True
            for future in self._waiting:
                future.cancel()
