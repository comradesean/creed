"""Replies that need work on another thread first."""

import asyncio
import logging
import threading
import time
from collections.abc import Callable, Mapping
from typing import Any, ClassVar

import pytest
from server_log import caught

from acb.formats.npticket import Trust
from acb.messages.localization import SetLocaleCode, SetLocaleCodeReply
from acb.messages.ubi_account import LinkAccount, LinkAccountReply
from acb.rmc import ErrorEnvelope, Reply, ReplyEnvelope, Request, RequestEnvelope, decode_envelope
from acb.services import (
    Caller,
    Dispatcher,
    Later,
    Outcome,
    Service,
    Session,
    StorageFailures,
    WorkThread,
    handles,
)
from acb.services.dispatcher import CallRefused
from acb.services.later import _outcome_of
from acb.storage import StorageError

DENIED = 0x80010009
NO_DATABASE = 0x80090004
SECRET = "secretword1"
WHO = ("192.0.2.7", 3074)

type Result = Callable[[], Any]


class Desk:
    """In the place of the thread: the test says when a work begins and when it is done."""

    def __init__(self, room: int = 100) -> None:
        self.room = room
        self.waiting: list[
            tuple[Callable[[], Any], Callable[[Result], None], Callable[[], bool]]
        ] = []
        self.outcome: Result | None = None  # of what runs
        self.done: Callable[[Result], None] = lambda _: None

    def take(
        self,
        work: Callable[[], Any],
        done: Callable[[Result], None],
        is_wanted: Callable[[], bool],
    ) -> bool:
        if len(self.waiting) >= self.room:
            return False
        self.waiting.append((work, done, is_wanted))
        return True

    def begin(self) -> None:
        """The oldest, if that is still wanted."""
        work, self.done, is_wanted = self.waiting.pop(0)
        self.outcome = _outcome_of(work) if is_wanted() else None

    def finish(self) -> None:
        """What runs, or else the oldest."""
        if self.outcome is None:
            self.begin()
        outcome, self.outcome = self.outcome, None
        if outcome:
            self.done(outcome)


class Slow(Service):
    """Its handlers note what they did."""

    if_storage_fails: ClassVar[Mapping[type[Request], Reply | CallRefused]] = {
        LinkAccount: CallRefused(NO_DATABASE),
        SetLocaleCode: SetLocaleCodeReply(),
    }
    if_handler_fails: ClassVar[Mapping[type[Request], Reply | CallRefused]] = {
        SetLocaleCode: SetLocaleCodeReply()
    }

    def __init__(self) -> None:
        self.did: list[str] = []

    @handles(LinkAccount)
    def link(self, request: LinkAccount, caller: Caller) -> Later[str]:
        def work() -> str:
            self.did.append("work")
            if request.login == "work fails":
                raise RuntimeError(f"cannot use {request.password}")
            return request.login

        def then(result: str) -> Reply:
            self.did.append(f"then {result}")
            if result == "then fails":
                raise RuntimeError(f"cannot use {request.password}")
            if result == "refused":
                raise CallRefused(0x80010001)
            if result == "storage":
                raise StorageError("database is locked")
            return SetLocaleCodeReply() if result == "wrong class" else LinkAccountReply()

        return Later(work, then)

    @handles(SetLocaleCode)
    def locale(self, request: SetLocaleCode, caller: Caller) -> Later[None]:
        def work() -> None:
            raise MemoryError

        return Later(work, lambda _: SetLocaleCodeReply())


class Desktop:
    """One caller of a dispatcher whose work is done when the test says so."""

    def __init__(self, room: int = 100, trust: Trust = Trust.OFF) -> None:
        self.service = Slow()
        self.desk = Desk(room)
        self.charged: list[tuple[str, float, float]] = []
        self.counted: list[tuple[str, float, Outcome]] = []
        self.dispatcher = Dispatcher(
            [self.service],
            StorageFailures(),
            trust=trust,
            run_later=self.desk.take,
            charge=lambda *values: self.charged.append(values),
            count=lambda *values: self.counted.append(values),
        )
        self.caller = Caller(WHO, Session(), 65536, "testplayer1", connection=4)
        self.sent: list[bytes] = []
        self._calls = 0

    def ask(self, login: str = "right", request: Request | None = None) -> bytes | None:
        self._calls += 1
        request = request or LinkAccount(login=login, password=SECRET)
        call = RequestEnvelope(request.protocol, self._calls, request.method, request.encode())
        return self.dispatcher.answer(call.encode(), self.caller, self.sent.append)

    def answers(self) -> list[tuple[int, int]]:
        """The call and the code of the error, or 0, of each that came later."""
        found = []
        for each in map(decode_envelope, self.sent):
            assert isinstance(each, ReplyEnvelope | ErrorEnvelope)
            found.append((each.call_id, each.code if isinstance(each, ErrorEnvelope) else 0))
        return found


def calls(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [each.name for each in caught(caplog) if each.name.startswith("call.")]


@pytest.fixture
def everything(caplog: pytest.LogCaptureFixture) -> pytest.LogCaptureFixture:
    caplog.set_level(logging.DEBUG, "acb")
    caplog.clear()
    return caplog


# What the dispatcher does with it


def test_the_reply_comes_with_the_number_of_its_call(
    everything: pytest.LogCaptureFixture,
) -> None:
    desktop = Desktop()
    assert desktop.ask() is None
    assert desktop.ask("refused") is None
    assert (desktop.service.did, desktop.sent, calls(everything)) == ([], [], [])
    desktop.desk.finish()
    assert desktop.service.did == ["work", "then right"]
    assert desktop.answers() == [(1, 0)]
    desktop.desk.finish()
    assert desktop.answers() == [(1, 0), (2, 0x80010001)]
    assert calls(everything) == ["call.answered", "call.refused"]
    assert {each.who for each in caught(everything)} == {desktop.caller.who}


def test_without_a_thread_the_work_runs_at_once(everything: pytest.LogCaptureFixture) -> None:
    service = Slow()
    request = LinkAccount(login="right")
    call = RequestEnvelope(request.protocol, 9, request.method, request.encode()).encode()
    answer = Dispatcher([service], StorageFailures()).answer(call, Caller(WHO, Session()))
    assert answer is not None
    reply = decode_envelope(answer)
    assert isinstance(reply, ReplyEnvelope)
    assert reply.call_id == 9
    assert service.did == ["work", "then right"]
    assert calls(everything) == ["call.answered"]


def test_the_event_tells_the_time_beside_the_loop(everything: pytest.LogCaptureFixture) -> None:
    desktop = Desktop()
    desktop.ask()
    time.sleep(0.05)
    desktop.desk.finish()
    [event] = caught(everything, "call.answered")
    whole, waited = event.fields["milliseconds"], event.fields["waited_ms"]
    assert isinstance(whole, float) and isinstance(waited, float)
    assert 40 <= waited <= whole


def test_only_the_time_on_the_loop_is_charged() -> None:
    desktop = Desktop()
    desktop.ask()
    assert desktop.charged == []  # that is for whoever asked
    time.sleep(0.05)
    before, start = time.monotonic(), time.perf_counter()
    desktop.desk.waiting[0][1](lambda: "right")
    taken = time.perf_counter() - start
    [(host, seconds, began)] = desktop.charged
    assert host == WHO[0]
    assert before <= began <= time.monotonic()
    assert 0 < seconds <= taken  # without what it waited before


def test_who_left_gets_nothing_and_nothing_is_done(everything: pytest.LogCaptureFixture) -> None:
    desktop = Desktop()
    desktop.ask()
    desktop.desk.begin()
    desktop.caller.closed = True
    desktop.desk.finish()
    assert (desktop.service.did, desktop.sent) == (["work"], [])
    [event] = caught(everything)
    assert event.name == "call.dropped"
    assert event.fields["reason"] == "the connection is closed"
    assert event.who == desktop.caller.who


def test_who_became_somebody_else_gets_nothing(everything: pytest.LogCaptureFixture) -> None:
    desktop = Desktop()
    desktop.ask()
    before = desktop.caller.who
    desktop.desk.begin()
    desktop.caller.principal, desktop.caller.name = 65537, "testplayer2"
    desktop.desk.finish()
    assert (desktop.service.did, desktop.sent) == (["work"], [])
    [event] = caught(everything)
    assert event.fields["reason"] == "signed in as another player since"
    assert event.who == before


@pytest.mark.parametrize("left", [True, False])
def test_the_work_of_who_is_gone_is_not_begun(
    everything: pytest.LogCaptureFixture, left: bool
) -> None:
    desktop = Desktop()
    desktop.ask()
    before = desktop.caller.who
    if left:
        desktop.caller.closed = True
    else:
        desktop.caller.principal = 65537
    desktop.desk.finish()
    assert (desktop.service.did, desktop.sent) == ([], [])
    [event] = caught(everything)
    assert (event.name, event.who) == ("call.dropped", before)
    assert event.fields["reason"] == (
        "the connection is closed" if left else "signed in as another player since"
    )
    # Its place is free, and nothing more is told of it.
    desktop.dispatcher.close()
    assert len(caught(everything)) == 1


def test_one_address_has_at_most_eight_at_once(everything: pytest.LogCaptureFixture) -> None:
    desktop = Desktop()
    first = desktop.caller
    for port in range(8):  # as many consoles behind one router
        desktop.caller = Caller((WHO[0], port + 1), Session(), 65536 + port, "testplayer1")
        assert desktop.ask() is None
    desktop.desk.begin()  # what runs counts too
    desktop.caller = first
    refused = desktop.ask()
    assert refused is not None
    assert decode_envelope(refused) == ErrorEnvelope(LinkAccount.protocol, 9, NO_DATABASE)
    assert calls(everything) == ["call.no_room"]
    desktop.caller = Caller(("192.0.2.8", 3074), Session(), 65536, "testplayer1")
    assert desktop.ask() is None  # another address
    desktop.caller = first
    desktop.desk.finish()
    assert desktop.ask() is None
    assert desktop.ask() is not None


def test_who_is_no_longer_vouched_for_is_refused(everything: pytest.LogCaptureFixture) -> None:
    desktop = Desktop(trust=Trust.ENFORCE)
    desktop.caller.vouch()
    desktop.ask()
    desktop.caller.end_vouching()
    desktop.desk.finish()
    assert desktop.service.did == ["work"]
    assert desktop.answers() == [(1, DENIED)]
    assert [each.name for each in caught(everything)] == ["player.not_vouched_for"]


@pytest.mark.parametrize("login", ["work fails", "then fails", "wrong class"])
def test_a_failing_work_is_logged_without_its_text(
    caplog: pytest.LogCaptureFixture, login: str
) -> None:
    desktop = Desktop()
    desktop.ask(login)
    desktop.desk.finish()
    assert desktop.answers() == [(1, DENIED)]
    [event] = caught(caplog)
    assert event.name == "call.unhandled"
    assert event.trace
    assert SECRET not in event.trace + str(event) + repr(dict(event.fields))
    desktop.ask()
    desktop.desk.finish()
    assert desktop.answers()[1:] == [(2, 0)]


def test_a_failing_work_gets_the_reply_for_failing_handlers(
    caplog: pytest.LogCaptureFixture,
) -> None:
    desktop = Desktop()
    desktop.ask(request=SetLocaleCode(locale_code="en"))
    desktop.desk.finish()
    assert desktop.answers() == [(1, 0)]
    assert calls(caplog) == ["call.unhandled"]


def test_a_database_that_fails_afterwards(caplog: pytest.LogCaptureFixture) -> None:
    desktop = Desktop()
    desktop.ask("storage")
    desktop.desk.finish()
    assert desktop.answers() == [(1, NO_DATABASE)]
    assert [each.name for each in caught(caplog)] == ["server.storage_failed", "call.refused"]


def test_without_room_the_answer_is_that_of_a_failing_database(
    everything: pytest.LogCaptureFixture,
) -> None:
    desktop = Desktop(room=0)
    refused = desktop.ask()
    assert refused is not None
    assert decode_envelope(refused) == ErrorEnvelope(LinkAccount.protocol, 1, NO_DATABASE)
    answered = desktop.ask(request=SetLocaleCode(locale_code="en"))
    assert answered is not None
    assert isinstance(decode_envelope(answered), ReplyEnvelope)
    assert desktop.service.did == []
    assert [each.name for each in caught(everything)] == ["call.no_room"] * 2


def test_a_stop_names_each_call_that_gets_no_reply(everything: pytest.LogCaptureFixture) -> None:
    desktop = Desktop()
    desktop.ask()
    desktop.ask()
    desktop.desk.begin()
    desktop.dispatcher.close()
    assert [each.fields["reason"] for each in caught(everything)] == ["the server stopped"] * 2
    desktop.desk.finish()
    desktop.desk.finish()
    assert desktop.service.did == ["work"]
    assert desktop.sent == []
    assert calls(everything) == ["call.dropped"] * 2


@pytest.mark.parametrize("room", [0, 1000])
def test_the_later_events_have_the_limit_of_the_others(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch, room: int
) -> None:
    monkeypatch.setattr("acb.services.dispatcher._MOST_PENDING", 1000)
    caplog.set_level(logging.INFO, "acb")
    desktop = Desktop(room)
    for _ in range(250):
        desktop.ask()
    desktop.caller.closed = True
    while desktop.desk.waiting:
        desktop.desk.finish()
    assert calls(caplog) == ["call.dropped" if room else "call.no_room"] * 200
    desktop.dispatcher.close()
    [event] = caught(caplog, "call.events_left_out")
    assert event.fields["count"] == 50


def test_a_later_reply_is_counted_once_with_its_whole_time() -> None:
    desktop = Desktop()
    desktop.ask()
    time.sleep(0.05)
    assert desktop.counted == []
    desktop.desk.finish()
    [(kind, seconds, outcome)] = desktop.counted
    assert (kind, outcome) == ("LinkAccount", Outcome.ANSWERED)
    assert seconds >= 0.04
    for login in "refused", "storage", "work fails", "then fails":
        desktop.ask(login)
        desktop.desk.finish()
    assert [each[2] for each in desktop.counted[1:]] == [Outcome.REFUSED, *[Outcome.FAILED] * 3]


def test_a_count_that_fails_costs_nobody_a_later_reply(caplog: pytest.LogCaptureFixture) -> None:
    def fail(*_: object) -> None:
        raise RuntimeError("invented")

    desktop = Desktop()
    desktop.dispatcher._count = fail
    desktop.ask()
    desktop.desk.finish()
    assert desktop.answers() == [(1, 0)]
    assert [each.name for each in caught(caplog)] == ["server.step_failed"]


def test_a_call_that_nobody_waits_for_is_not_counted() -> None:
    desktop = Desktop()
    for begun in True, False:
        desktop.ask()
        if begun:
            desktop.desk.begin()
        desktop.caller.closed = True
        desktop.desk.finish()
        desktop.caller.closed = False
    desktop.ask()
    desktop.dispatcher.close()
    assert desktop.counted == []


def test_a_call_without_room_is_refused_and_counted_apart() -> None:
    desktop = Desktop(room=0)
    desktop.ask()
    desktop.ask(request=SetLocaleCode(locale_code="en"))  # which gets a reply all the same
    assert [each[2] for each in desktop.counted] == [Outcome.REFUSED] * 2
    assert desktop.dispatcher.without_room == 2


# The thread


def on_loop(test: Callable[[WorkThread], Any]) -> None:
    async def run() -> None:
        thread = WorkThread(asyncio.get_running_loop().call_soon_threadsafe)
        try:
            await asyncio.wait_for(test(thread), 20)
        finally:
            thread.close()

    asyncio.run(run())


def always() -> bool:
    return True


async def until(condition: Callable[[], bool]) -> None:
    while not condition():
        await asyncio.sleep(0.01)


def test_the_work_runs_beside_the_loop_and_its_outcome_on_it() -> None:
    threads: list[threading.Thread] = []
    results: list[Any] = []

    def work() -> str:
        threads.append(threading.current_thread())
        return "result"

    def done(outcome: Outcome) -> None:
        threads.append(threading.current_thread())
        results.append(outcome())

    async def test(thread: WorkThread) -> None:
        assert thread.run(work, done, always)
        assert results == []
        await until(lambda: bool(results))

    on_loop(test)
    assert results == ["result"]
    assert threads[0] is not threads[1] is threading.current_thread()


def test_one_works_at_a_time_and_sixteen_wait() -> None:
    release = threading.Event()
    order: list[int] = []
    results: list[int] = []
    busy: list[int] = []

    def work(number: int) -> int:
        busy.append(number)
        assert release.wait(10)
        assert busy == [number]
        order.append(number)
        busy.remove(number)
        return number

    async def test(thread: WorkThread) -> None:
        def ask(number: int) -> bool:
            return thread.run(
                lambda: work(number), lambda outcome: results.append(outcome()), always
            )

        assert [ask(number) for number in range(19)] == [True] * 17 + [False] * 2
        release.set()
        await until(lambda: len(results) == 17)
        assert ask(17)
        await until(lambda: len(results) == 18)

    on_loop(test)
    assert order == results == list(range(18))


def test_the_next_goes_on_after_a_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    results: list[object] = []
    starts = iter([False, True, True])
    start = threading.Thread.start

    def failing(self: threading.Thread) -> None:
        if not next(starts):
            raise RuntimeError("can't start new thread")
        start(self)

    def no_memory() -> None:
        raise MemoryError

    def done(outcome: Outcome) -> None:
        try:
            results.append(outcome())
        except (MemoryError, RuntimeError) as error:
            results.append(type(error))

    async def test(thread: WorkThread) -> None:
        with monkeypatch.context() as patch:
            patch.setattr(threading.Thread, "start", failing)
            assert thread.run(lambda: 1, done, always)
            assert results == []  # it is told like any other outcome
            assert thread.run(no_memory, done, always)
            assert thread.run(lambda: 3, done, always)
            await until(lambda: len(results) == 3)

    on_loop(test)
    assert results == [RuntimeError, MemoryError, 3]


def test_what_is_no_longer_wanted_is_passed_over() -> None:
    """It is asked on the loop when its turn comes, and not before."""
    release = threading.Event()
    asked: list[tuple[int, threading.Thread]] = []
    did: list[int] = []
    results: list[int] = []
    wanted = {0, 1, 2, 3, 4}

    def is_wanted(number: int) -> bool:
        asked.append((number, threading.current_thread()))
        return number in wanted

    def work(number: int) -> int:
        assert release.wait(10)
        did.append(number)
        return number

    async def test(thread: WorkThread) -> None:
        for number in range(5):
            assert thread.run(
                lambda number=number: work(number),
                lambda outcome: results.append(outcome()),
                lambda number=number: is_wanted(number),
            )
        assert [number for number, _ in asked] == [0]
        wanted.difference_update({1, 2, 4})
        release.set()
        await until(lambda: len(asked) == 5 and len(results) == 2)
        assert thread.run(lambda: 5, lambda outcome: results.append(outcome()), always)
        await until(lambda: len(results) == 3)

    on_loop(test)
    assert did == [0, 3]
    assert results == [0, 3, 5]
    assert asked == [(number, threading.current_thread()) for number in range(5)]


def test_a_close_waits_only_for_what_runs() -> None:
    did: list[int] = []
    running = threading.Event()

    def work(number: int) -> None:
        running.set()
        time.sleep(0.3)
        did.append(number)

    async def test(thread: WorkThread) -> None:
        for number in range(5):
            thread.run(lambda number=number: work(number), lambda _: did.append(-1), always)
        await asyncio.to_thread(running.wait, 10)
        thread.close()
        assert did == [0]
        assert not thread.run(lambda: work(9), lambda _: did.append(-1), always)
        await asyncio.sleep(0.05)

    before = set(threading.enumerate())
    on_loop(test)
    assert did == [0]
    assert {each for each in threading.enumerate() if "asyncio" not in each.name} <= before
