"""Work that a request's thread hands to the event loop."""

import asyncio
import logging
import threading
import time
from concurrent.futures import CancelledError

import pytest
from http_client import ask
from server_log import caught

from acb.web import HttpListener, OnLoop, Response, WebRequest
from acb.web.on_loop import LoopBusy


def test_call_runs_on_the_loop_and_returns() -> None:
    async def test() -> None:
        on_loop = OnLoop(asyncio.get_running_loop())
        assert await asyncio.to_thread(on_loop.call, threading.get_ident) == threading.get_ident()

    asyncio.run(test())


# The last two are also what `OnLoop` itself meets when it has waited long enough.
@pytest.mark.parametrize("kind", [ValueError, TimeoutError, CancelledError])
def test_call_raises_what_the_work_raised(kind: type[Exception]) -> None:
    def fail() -> None:
        raise error

    def call(on_loop: OnLoop) -> None:
        # Here, as asyncio makes errors of its own from the last two.
        with pytest.raises(kind) as raised:
            on_loop.call(fail)
        assert raised.value is error

    async def test() -> None:
        await asyncio.to_thread(call, OnLoop(asyncio.get_running_loop()))

    error = kind("invented")
    asyncio.run(test())


def test_late_work_never_runs() -> None:
    async def test() -> None:
        on_loop = OnLoop(asyncio.get_running_loop(), wait=0.05)
        task = asyncio.create_task(asyncio.to_thread(on_loop.call, lambda: done.append(True)))
        await asyncio.sleep(0)  # the thread starts
        time.sleep(0.5)  # noqa: ASYNC251 - the loop is busy
        with pytest.raises(LoopBusy):
            await task
        await asyncio.sleep(0.05)
        assert not done

    done: list[bool] = []
    asyncio.run(test())


def test_work_that_has_begun_is_waited_for() -> None:
    """Otherwise a purchase could be made and refused."""

    def slow() -> str:
        time.sleep(0.3)
        return "done"

    async def test() -> None:
        on_loop = OnLoop(asyncio.get_running_loop(), wait=0.1)
        assert await asyncio.to_thread(on_loop.call, slow) == "done"

    asyncio.run(test())


def test_close_ends_every_wait_and_nothing_runs_after_it() -> None:
    def call() -> None:
        with pytest.raises(LoopBusy):
            on_loop.call(lambda: done.append(True))
        refused.append(True)

    done: list[bool] = []
    refused: list[bool] = []
    loop = asyncio.new_event_loop()  # which does not run yet
    on_loop = OnLoop(loop, wait=60)
    threads = [threading.Thread(target=call) for _ in range(5)]
    for thread in threads:
        thread.start()
    limit = time.monotonic() + 5
    while len(on_loop._waiting) < 5 and time.monotonic() < limit:
        time.sleep(0.001)
    start = time.perf_counter()
    on_loop.close()
    for thread in threads:
        thread.join(30)
    call()
    assert time.perf_counter() - start < 30  # none waited for its time to end
    loop.run_until_complete(asyncio.sleep(0.01))
    loop.close()
    assert (done, len(refused)) == ([], 6)


def test_a_loop_that_is_gone_is_busy() -> None:
    loop = asyncio.new_event_loop()
    loop.close()
    with pytest.raises(LoopBusy):
        OnLoop(loop).call(lambda: None)


def test_a_busy_loop_is_503_without_a_body(caplog: pytest.LogCaptureFixture) -> None:
    def busy(request: WebRequest) -> Response:
        return on_loop.call(lambda: Response(200))

    caplog.set_level(logging.DEBUG)
    loop = asyncio.new_event_loop()
    on_loop = OnLoop(loop, wait=0.05)
    server = HttpListener("127.0.0.1", 0, {"/": busy})
    server.start()
    try:
        assert ask(server, "/") == (503, None, b"")
    finally:
        server.stop()
        loop.close()
    [event] = caught(caplog)
    assert (event.name, event.fields["status"]) == ("web.request", 503)
