"""From the bytes of a call to the method that handles it, and back to the bytes of its reply."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from enum import Enum, auto
from typing import Any, ClassVar

from acb.builds.all import UNIDENTIFIED
from acb.formats.npticket import Trust
from acb.log import EventLog, Limit, LimitByAddress, Who
from acb.messages.secure import Register
from acb.rmc import (
    DecodeError,
    ErrorEnvelope,
    Protocol,
    Reply,
    ReplyEnvelope,
    Request,
    RequestEnvelope,
    ServerRequest,
    decode_envelope,
    is_error,
)
from acb.services.caller import Caller
from acb.services.later import Later, RunLater
from acb.storage import StorageError

_log = EventLog("call")
_server_log = EventLog("server")
_player_log = EventLog("player")

#: The `result` of the replies that have one.
SUCCESS = 0x00010001

#: Core::AccessDenied, the answer to a call that cannot be answered. The client waits for a
#: reply forever, so there always is one.
ACCESS_DENIED = 0x80010009

#: Their calls hold passwords, tickets or codes to redeem: of these only sizes are logged.
#: tests/services/test_secrets.py finds a message class that needs its protocol here.
_SECRET = frozenset(
    {
        Protocol.AUTHENTICATION,
        Protocol.SECURE,
        Protocol.ACCOUNT_MANAGEMENT,
        Protocol.UBI_ACCOUNT_MANAGEMENT,
        Protocol.PRIVILEGES,
    }
)

#: What leads to a registration, and so is open to a connection that nothing vouches for yet.
_ALWAYS_OPEN = frozenset({Protocol.AUTHENTICATION, Protocol.SECURE})
_MOST_NOT_VOUCHED = 10  # events in 10 seconds, of all connections together

# Events of the area "call" in 10 seconds for each IP address, without those of the level DEBUG. A
# console made at most 45 calls in that time (122 captures), and nearly all of them leave none.
_MOST_EVENTS = 200

# Calls of one IP address whose work runs or waits. As many consoles can be behind one router, and
# the thread has 17 places, so one address cannot take all of them.
_MOST_PENDING = 8

_MARK = "_acb_handles"
_MOST_BODY = 512  # bytes of a body that the log gets


class Outcome(Enum):
    """How a call ended, for who counts them. A reply that stands in for a handler's counts as what
    led to it."""

    ANSWERED = auto()  # by its handler, whose reply may still say no
    REFUSED = auto()  # not allowed, not known, not readable, or no room for its work
    FAILED = auto()  # the handler or the database


type _Handler[T] = Callable[[Any, T, Caller], Reply | Later[Any]]


class CallRefused(Exception):
    """Raised by a handler to answer with an error. Without `logged` the refusal leaves no event,
    for a handler that limits them. The `reason` is for the log, where the code does not tell it. It
    must not quote what was sent."""

    def __init__(self, code: int, *, logged: bool = True, reason: str = "") -> None:
        if not is_error(code) or not 0 < code <= 0xFFFFFFFF:
            raise ValueError(f"{code:#x} is not an error code")
        super().__init__(f"{code:#010x}")
        self.code = code
        self.logged = logged
        self.reason = reason


class CallUnreadable(Exception):
    """Raised by a handler that finds something that cannot be read only when it looks closer. The
    call is answered as one that cannot be decoded. The message must not quote it."""


def handles[T: Request](kind: type[T]) -> Callable[[_Handler[T]], _Handler[T]]:
    """Marks a method of a `Service` as the one for `kind` and its subclasses."""

    def mark(method: _Handler[T]) -> _Handler[T]:
        setattr(method, _MARK, (*getattr(method, _MARK, ()), kind))
        return method

    return mark


class Service:
    """A class whose methods marked with `handles` each answer one call.

    A handler gets the request and the caller. It returns the reply class of that very
    request, or raises `CallRefused`. What takes long it returns as a `Later`.
    """

    #: What a call is answered with that cannot be read, where an error would do harm. It is
    #: logged all the same. Every other such call is refused, also one of a subclass, which has a
    #: reply of its own. A `CallRefused` stands for another error than the usual one. The
    #: `Dispatcher` checks the entries.
    if_unreadable: ClassVar[Mapping[type[Request], Reply | CallRefused]] = {}

    #: The same for a call whose handler raises `StorageError`, as the database cannot be used, or
    #: returns a `Later` when there is no room for more work.
    if_storage_fails: ClassVar[Mapping[type[Request], Reply | CallRefused]] = {}

    #: The same for a call whose handler fails in a way that nobody expected.
    if_handler_fails: ClassVar[Mapping[type[Request], Reply | CallRefused]] = {}

    #: The same for a call that is not looked at, as no PSN ticket has proved yet who sends it.
    #: Such a reply must say nothing about a player.
    if_not_vouched: ClassVar[Mapping[type[Request], Reply | CallRefused]] = {}

    #: Names, not functions, so that a subclass can override a handler as usual.
    _handlers: ClassVar[dict[type[Request], str]] = {}

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        handlers: dict[type[Request], str] = {}
        for klass in reversed(cls.__mro__):
            handlers |= _own_handlers(klass)
        cls._handlers = handlers

    def tick(self, now: float) -> None:
        """Called again and again, for a service that limits its events."""

    def close(self) -> None:
        """Called once, when the server stops."""


def _own_handlers(klass: type) -> dict[type[Request], str]:
    found: dict[type[Request], str] = {}
    for name, value in vars(klass).items():
        for kind in getattr(value, _MARK, ()):
            other = found.setdefault(kind, name)
            if other != name:
                raise TypeError(f"{klass.__name__}: {other} and {name} both handle {kind.__name__}")
    return found


def _bodies(
    service: Service, replies: Mapping[type[Request], Reply | CallRefused]
) -> dict[type[Request], bytes | CallRefused]:
    """The bodies of `Service.if_unreadable` or one of the others like it, or the errors. A wrong
    entry would otherwise show only when such a call comes."""
    name = type(service).__name__
    bodies: dict[type[Request], bytes | CallRefused] = {}
    for kind, reply in replies.items():
        if not any(base in service._handlers for base in kind.__mro__):
            raise TypeError(f"{name} does not handle {kind.__name__}")
        if isinstance(reply, CallRefused):
            bodies[kind] = reply
            continue
        if type(reply).request is not kind:
            raise TypeError(f"{name}: {type(reply).__name__} is not the reply to {kind.__name__}")
        bodies[kind] = reply.encode()
    return bodies


# For each call by its name, as one that fails must not hide that another does too.
_storage_failures: dict[str, Limit] = {}


def may_log_storage_failure(call: str, tell: Callable[[int], None]) -> bool:
    """Whether one more failure of this call may be logged, which is one in 10 seconds.

    `tell` logs how many were left out; the first one given for a call is kept.
    """
    limit = _storage_failures.get(call)
    if limit is None:
        limit = _storage_failures[call] = Limit(1, tell)
    return limit.allows(time.monotonic())


def log_storage_failed(call: str, caller: Caller, error: StorageError) -> None:
    """Logs that `call` could not use the database, once in 10 seconds for each call.

    For whoever catches a `StorageError`. The `Dispatcher` does it for the others. `call` is the
    name of a message class, never what a client sent.
    """

    def tell(count: int) -> None:
        _server_log.warning(
            "server.storage_failures_left_out",
            "{call}: the database could not be used {count} more times",
            call=call,
            count=count,
        )

    if not may_log_storage_failure(call, tell):
        return
    _server_log.error(
        "server.storage_failed",
        "{call}: the database cannot be used ({reason})",
        who=caller.who,
        error=error,
        call=call,
        reason=str(error),
    )


def tick_storage_failures(now: float) -> None:
    """Tells how many failures were not logged, when their time is over."""
    for limit in _storage_failures.values():
        limit.tick(now)


def close_storage_failures() -> None:
    """Tells it at once, for a server that stops. The next one begins anew."""
    for limit in _storage_failures.values():
        limit.close()
    _storage_failures.clear()


class Dispatcher:
    """Gives each call to the service that handles its class or, failing that, its nearest
    base class: a later version of the game may replace a call by a subclass.

    With `Trust.ENFORCE`, that is so only for a `Caller.vouched`. Before that no handler runs but
    those of the sign-in and the registration. With `Trust.LOG` the log tells whom that would stop.

    `run_later` takes the work of a `Later`. Without it, as in tests, that runs at once. `charge` is
    told how long the event loop was busy with a reply that came later: the IP address, the seconds
    and when that began, by `time.monotonic`. `count` is told of each call that gets a reply, once
    and whether or not it is logged: its class or "unknown", the seconds from its arrival to its
    reply, and the outcome. One that nobody waits for any more is not counted.
    """

    def __init__(
        self,
        services: Sequence[Service],
        *,
        trust: Trust = Trust.OFF,
        run_later: RunLater | None = None,
        charge: Callable[[str, float, float], object] | None = None,
        count: Callable[[str, float, Outcome], object] | None = None,
    ) -> None:
        self._services = tuple(services)
        self._run_later = run_later
        self._charge = charge
        self._count = count
        #: The calls since the start whose work found no room.
        self.without_room = 0
        self._pending: dict[_Call, None] = {}  # those whose reply comes later, the oldest first
        self._handlers: dict[type, Callable[[Request, Caller], Reply | Later[Any]]] = {}
        self._if_unreadable: dict[type, bytes | CallRefused] = {}
        self._if_storage_fails: dict[type, bytes | CallRefused] = {}
        self._if_handler_fails: dict[type, bytes | CallRefused] = {}
        self._if_not_vouched: dict[type, bytes | CallRefused] = {}
        self._trust = trust
        self._not_vouched_events = Limit(_MOST_NOT_VOUCHED, _log_not_vouched_left_out)
        self._events = LimitByAddress(_MOST_EVENTS, _log_left_out)
        for service in services:
            self._if_unreadable |= _bodies(service, service.if_unreadable)
            self._if_storage_fails |= _bodies(service, service.if_storage_fails)
            self._if_handler_fails |= _bodies(service, service.if_handler_fails)
            self._if_not_vouched |= _bodies(service, service.if_not_vouched)
            for kind, name in service._handlers.items():
                if kind in self._handlers:
                    raise TypeError(f"two services handle {kind.__name__}")
                self._handlers[kind] = getattr(service, name)

    def handles(self, request: type[Request]) -> bool:
        """Whether a call of this class has a handler."""
        return self._handler_for(request) is not None

    def tick(self, now: float) -> None:
        """Tells how many warnings were not logged, when their time is over."""
        self._not_vouched_events.tick(now)
        self._events.tick(now)
        for service in self._services:
            service.tick(now)

    def close(self) -> None:
        """Tells it at once, for a server that stops. The calls that still wait for their work get
        no reply."""
        for call in self._pending:
            self._log_dropped(call, "the server stopped")
        self._pending.clear()
        self._not_vouched_events.close()
        self._events.close()
        for service in self._services:
            service.close()

    def _may_log(self, caller: Caller, level: int = logging.WARNING) -> bool:
        """Whether one more event about a call from this address may be logged. To be asked before
        it is made, as that takes most of the time that an unknown call costs."""
        return _log.enabled(level) and self._events.allows(caller.address[0], time.monotonic())

    def _handler_for(
        self, request: type[Request]
    ) -> Callable[[Request, Caller], Reply | Later[Any]] | None:
        return next((self._handlers[b] for b in request.__mro__ if b in self._handlers), None)

    def answer(
        self,
        data: bytes,
        caller: Caller,
        send_later: Callable[[bytes], object] | None = None,
    ) -> bytes | None:
        """The reply to one message, or None if there is nothing to say, or not yet: then
        `send_later` gets it, unless the caller is gone by then. Without `send_later` nothing comes
        later.

        It never raises, as that would close the player's connection. Each message leaves
        exactly one event of the area "call", but for those that `enforce` refuses and those of an
        address that causes too many: `player.not_vouched_for` and the events of a refused
        registration are limited too.
        """
        started = time.perf_counter()
        try:
            envelope = decode_envelope(data)
        except DecodeError as error:
            if self._may_log(caller):
                _log.warning(
                    "call.malformed",
                    "sent {size} bytes that are no call: {reason}",
                    who=caller.who,
                    size=len(data),
                    reason=str(error),
                )
            return None
        if isinstance(envelope, ErrorEnvelope):
            if self._may_log(caller):
                _log.warning(
                    "call.error_received",
                    "answered call {call_id} of {service} with error {code:#010x}",
                    who=caller.who,
                    call_id=envelope.call_id,
                    service=_service(envelope.protocol),
                    protocol=envelope.protocol,
                    code=envelope.code,
                )
            return None
        if isinstance(envelope, ReplyEnvelope):
            if self._may_log(caller, logging.INFO):
                _log.info(
                    "call.reply_received",
                    "answered call {call_id}, {call}, with {size} bytes",
                    who=caller.who,
                    call_id=envelope.call_id,
                    call=_name(UNIDENTIFIED.find(envelope.protocol, envelope.method), envelope),
                    protocol=envelope.protocol,
                    method=envelope.method,
                    size=len(envelope.body),
                )
            return None
        call = _Call(envelope, caller, started, caller.who, caller.principal)
        reply = self._guarded(call, lambda: self._run(call, send_later))
        if reply is not None:
            self._count_call(call)
        return reply

    def _count_call(self, call: _Call) -> None:
        if self._count:
            kind = call.kind.__name__ if call.kind else "unknown"
            try:
                self._count(kind, time.perf_counter() - call.started, call.outcome)
            except Exception as error:  # noqa: BLE001 - the player gets the reply all the same
                if self._may_log(call.caller, logging.ERROR):
                    _server_log.error(
                        "server.step_failed", "{step} failed", error=error, step="counting a call"
                    )

    def _guarded(self, call: _Call, answer: Callable[[], bytes | None]) -> bytes | None:
        """What `answer` returns, or the answer to what it raises."""
        try:
            return answer()
        except CallRefused as refusal:
            if refusal.logged and self._may_log(call.caller):
                _log_refusal(call, refusal.code, refusal.reason)
            return _error(call.envelope, refusal.code)
        except Exception as error:  # noqa: BLE001 - whatever a handler raises
            call.outcome = Outcome.FAILED
            if self._may_log(call.caller, logging.ERROR):
                _log_error(call, error)
            if call.kind in self._if_handler_fails:
                return _instead(call.envelope, self._if_handler_fails[call.kind])
            return _error(call.envelope, ACCESS_DENIED)

    def _run(self, call: _Call, send_later: Callable[[bytes], object] | None) -> bytes | None:
        envelope, caller = call.envelope, call.caller
        build = caller.session.build
        calls = UNIDENTIFIED if build is None else build.calls
        kind = call.kind = calls.find(envelope.protocol, envelope.method)
        if not caller.vouched and envelope.protocol not in _ALWAYS_OPEN:
            if self._trust is Trust.ENFORCE:
                return self._not_vouched(call)
            if self._trust is Trust.LOG and not caller.told_not_vouched:
                caller.told_not_vouched = True
                self._log_not_vouched(call, refused=False)
        if kind is None:
            if self._may_log(caller):
                body, body_cut = _body(envelope, logging.WARNING)
                _log.warning(
                    "call.unknown",
                    "sent an unknown call: {call}, {size} bytes [{body}]",
                    who=caller.who,
                    call=_name(kind, envelope),
                    protocol=envelope.protocol,
                    method=envelope.method,
                    size=len(envelope.body),
                    body=body,
                    body_cut=body_cut,
                )
            return _error(envelope, ACCESS_DENIED)
        if issubclass(kind, ServerRequest):
            if self._may_log(caller):
                body, body_cut = _body(envelope, logging.WARNING)
                _log.warning(
                    "call.server_only",
                    "sent {call}, which only a server sends: {size} bytes [{body}]",
                    who=caller.who,
                    call=kind.__name__,
                    protocol=envelope.protocol,
                    method=envelope.method,
                    size=len(envelope.body),
                    body=body,
                    body_cut=body_cut,
                )
            return _error(envelope, ACCESS_DENIED)
        handler = self._handler_for(kind)
        if handler is None:
            if self._may_log(caller):
                body, body_cut = _body(envelope, logging.WARNING)
                _log.warning(
                    "call.no_handler",
                    "sent {call}, which has no handler: {size} bytes [{body}]",
                    who=caller.who,
                    call=kind.__name__,
                    protocol=envelope.protocol,
                    method=envelope.method,
                    size=len(envelope.body),
                    body=body,
                    body_cut=body_cut,
                )
            return _error(envelope, ACCESS_DENIED)
        if issubclass(kind, Register):
            # It has to prove anew who this is, also if it cannot be read or its handler fails.
            caller.end_vouching()
        try:
            request, rest = kind.decode_partial(envelope.body)
        except DecodeError as error:
            return self._unreadable(call, kind, error)
        call.left_over = len(rest)
        call.reply = calls.reply_to(kind)
        return self._settle(call, kind, lambda: handler(request, caller), send_later)

    def _settle(
        self,
        call: _Call,
        kind: type[Request],
        handle: Callable[[], Reply | Later[Any]],
        send_later: Callable[[bytes], object] | None = None,
    ) -> bytes | None:
        """From what `handle` returns or raises to the reply. `None` if that comes later."""
        try:
            reply = handle()
            if isinstance(reply, Later) and (self._run_later is None or send_later is None):
                reply = reply.then(reply.work())
        except CallUnreadable as error:
            return self._unreadable(call, kind, error)
        except StorageError as error:
            call.outcome = Outcome.FAILED
            log_storage_failed(kind.__name__, call.caller, error)
            default = self._if_storage_fails.get(kind, CallRefused(ACCESS_DENIED))
            if isinstance(default, CallRefused):
                raise CallRefused(default.code) from None
            self._log_answer(call, len(default))
            return _reply(call.envelope, default)
        if isinstance(reply, Later):
            assert self._run_later and send_later
            return self._begin(call, kind, reply, self._run_later, send_later)
        if type(reply) is not call.reply:
            raise TypeError(
                f"{type(reply).__name__} is not the {call.reply.__name__} the client reads"
            )
        answer = reply.encode()
        call.outcome = Outcome.ANSWERED
        self._log_answer(call, len(answer))
        return _reply(call.envelope, answer)

    def _begin(
        self,
        call: _Call,
        kind: type[Request],
        later: Later[Any],
        run_later: RunLater,
        send_later: Callable[[bytes], object],
    ) -> bytes | None:
        """Has the work done. Without room for it, the call is answered at once, as if the database
        had failed."""
        left = time.perf_counter()

        def done(outcome: Callable[[], Any]) -> None:
            if call not in self._pending:  # the server stops
                return
            del self._pending[call]
            began, back = time.monotonic(), time.perf_counter()
            call.waited = back - left
            try:
                answer = self._answer_later(call, kind, lambda: later.then(outcome()))
                if answer is not None:
                    self._count_call(call)
                    send_later(answer)
            finally:
                if self._charge:
                    self._charge(call.caller.address[0], time.perf_counter() - back, began)

        def is_wanted() -> bool:
            if call not in self._pending:
                return False
            if self._is_gone(call):
                del self._pending[call]
                return False
            return True

        host = call.caller.address[0]
        if sum(each.caller.address[0] == host for each in self._pending) < _MOST_PENDING:
            self._pending[call] = None
            if run_later(later.work, done, is_wanted):
                return None
            del self._pending[call]
        self.without_room += 1
        if self._may_log(call.caller):
            _log.warning(
                "call.no_room",
                "{call} is not answered as it should be, as too many wait for their work already",
                who=call.who,
                call=kind.__name__,
                protocol=call.envelope.protocol,
                method=call.envelope.method,
                size=len(call.envelope.body),
            )
        default = self._if_storage_fails.get(kind, CallRefused(ACCESS_DENIED))
        return _instead(call.envelope, default)

    def _answer_later(
        self, call: _Call, kind: type[Request], handle: Callable[[], Reply]
    ) -> bytes | None:
        """The reply after the work, or `None` if there is nobody any more to get it."""
        if self._is_gone(call):
            return None
        # A registration that failed meanwhile has ended it.
        is_open = call.caller.vouched or call.envelope.protocol in _ALWAYS_OPEN
        if self._trust is Trust.ENFORCE and not is_open:
            return self._not_vouched(call)
        return self._guarded(call, lambda: self._settle(call, kind, handle))

    def _is_gone(self, call: _Call) -> bool:
        """Whether there is nobody any more to get the reply, which is logged."""
        if call.caller.closed:
            self._log_dropped(call, "the connection is closed")
        elif call.caller.principal != call.principal:
            self._log_dropped(call, "signed in as another player since")
        else:
            return False
        return True

    def _log_dropped(self, call: _Call, reason: str) -> None:
        if not self._may_log(call.caller, logging.INFO):
            return
        envelope = call.envelope
        _log.info(
            "call.dropped",
            "{call} of {size} bytes gets no reply: {reason}",
            who=call.who,
            call=_name(call.kind, envelope),
            protocol=envelope.protocol,
            method=envelope.method,
            size=len(envelope.body),
            reason=reason,
        )

    def _log_answer(self, call: _Call, reply_size: int) -> None:
        if not call.left_over:
            _log_answered(call, reply_size)
        elif self._may_log(call.caller):
            _log_left_over(call, reply_size)

    def _not_vouched(self, call: _Call) -> bytes:
        """The answer to a call whose body nobody looks at."""
        envelope = call.envelope
        default: bytes | CallRefused = CallRefused(ACCESS_DENIED)
        if call.kind is not None:
            default = self._if_not_vouched.get(call.kind, default)
        self._log_not_vouched(call, refused=isinstance(default, CallRefused))
        return _instead(envelope, default)

    def _log_not_vouched(self, call: _Call, *, refused: bool) -> None:
        envelope = call.envelope
        if _player_log.enabled(logging.WARNING) and self._not_vouched_events.allows(
            time.monotonic()
        ):
            _player_log.warning(
                "player.not_vouched_for",
                "sent {call} of {size} bytes, but no PSN ticket has proved who it is. "
                "Refused: {refused}",
                who=call.caller.who,
                call=_name(call.kind, envelope),
                protocol=envelope.protocol,
                method=envelope.method,
                size=len(envelope.body),
                refused=refused,
            )

    def _unreadable(self, call: _Call, kind: type[Request], error: Exception) -> bytes:
        if self._may_log(call.caller):
            _log_unreadable(call, error)
        default = self._if_unreadable.get(kind, CallRefused(ACCESS_DENIED))
        return _instead(call.envelope, default)


@dataclass(eq=False)
class _Call:
    """A call while it is answered, with what its event will tell."""

    envelope: RequestEnvelope
    caller: Caller
    started: float  # by `time.perf_counter`
    who: Who  # who made it, and the principal of that player
    principal: int
    kind: type[Request] | None = None  # until it is known
    reply: type[Reply] = Reply  # the class that the client reads, once `kind` is known
    left_over: int = 0  # bytes that its class does not read
    waited: float = 0.0  # seconds that its work took beside the event loop, or waited for it
    outcome: Outcome = Outcome.REFUSED  # until its handler replied or failed


def _log_not_vouched_left_out(count: int) -> None:
    _player_log.warning(
        "player.not_vouched_for_left_out",
        "{count} more calls came from connections that no PSN ticket vouches for",
        count=count,
    )


def _log_left_out(address: str, count: int) -> None:
    _log.warning(
        "call.events_left_out",
        "{count} more events about calls left out",
        who=Who(address=address),
        count=count,
    )


def encode_call(request: ServerRequest, call_id: int) -> bytes:
    """The bytes of a call that the server makes."""
    return RequestEnvelope(request.protocol, call_id, request.method, request.encode()).encode()


def _reply(envelope: RequestEnvelope, body: bytes) -> bytes:
    return ReplyEnvelope(envelope.protocol, envelope.call_id, envelope.method, body).encode()


def _error(envelope: RequestEnvelope, code: int) -> bytes:
    return ErrorEnvelope(envelope.protocol, envelope.call_id, code).encode()


def _instead(envelope: RequestEnvelope, default: bytes | CallRefused) -> bytes:
    """What stands in the place of a handler's reply."""
    if isinstance(default, CallRefused):
        return _error(envelope, default.code)
    return _reply(envelope, default)


def _milliseconds(call: _Call) -> float:
    return round((time.perf_counter() - call.started) * 1000, 3)


def _waited_ms(call: _Call) -> float:
    return round(call.waited * 1000, 3)


def _log_left_over(call: _Call, reply_size: int) -> None:
    envelope = call.envelope
    milliseconds = _milliseconds(call)
    body, body_cut = _body(envelope, logging.WARNING)
    _log.warning(
        "call.left_over",
        "{call} of {size} bytes had {left_over} bytes left over, answered with {reply_size} "
        "in {milliseconds} ms [{body}]",
        who=call.caller.who,
        call=_name(call.kind, envelope),
        protocol=envelope.protocol,
        method=envelope.method,
        size=len(envelope.body),
        left_over=call.left_over,
        reply_size=reply_size,
        milliseconds=milliseconds,
        waited_ms=_waited_ms(call),
        body=body,
        body_cut=body_cut,
    )


def _log_answered(call: _Call, reply_size: int) -> None:
    envelope = call.envelope
    _log.debug(
        "call.answered",
        "{call} of {size} bytes answered with {reply_size} in {milliseconds} ms",
        who=call.caller.who,
        call=_name(call.kind, envelope),
        protocol=envelope.protocol,
        method=envelope.method,
        size=len(envelope.body),
        reply_size=reply_size,
        milliseconds=_milliseconds(call),
        waited_ms=_waited_ms(call),
    )


def _log_refusal(call: _Call, code: int, reason: str) -> None:
    envelope = call.envelope
    if reason:
        _log.warning(
            "call.refused",
            "{call} refused with {code:#010x}: {reason}",
            who=call.caller.who,
            call=_name(call.kind, envelope),
            protocol=envelope.protocol,
            method=envelope.method,
            code=code,
            size=len(envelope.body),
            reason=reason,
        )
        return
    if call.left_over:
        body, body_cut = _body(envelope, logging.WARNING)
        _log.warning(
            "call.refused",
            "{call} of {size} bytes had {left_over} bytes left over, refused with {code:#010x} "
            "[{body}]",
            who=call.caller.who,
            call=_name(call.kind, envelope),
            protocol=envelope.protocol,
            method=envelope.method,
            code=code,
            size=len(envelope.body),
            left_over=call.left_over,
            body=body,
            body_cut=body_cut,
        )
        return
    _log.warning(
        "call.refused",
        "{call} refused with {code:#010x}",
        who=call.caller.who,
        call=_name(call.kind, envelope),
        protocol=envelope.protocol,
        method=envelope.method,
        code=code,
        size=len(envelope.body),
    )


def _log_unreadable(call: _Call, error: Exception) -> None:
    envelope = call.envelope
    if envelope.protocol in _SECRET:
        # The error names fields and sizes, but the rule for these protocols has no exception.
        _log.warning(
            "call.unreadable",
            "sent {call} that cannot be read: {size} bytes",
            who=call.caller.who,
            call=_name(call.kind, envelope),
            protocol=envelope.protocol,
            method=envelope.method,
            size=len(envelope.body),
        )
        return
    body, body_cut = _body(envelope, logging.WARNING)
    _log.warning(
        "call.unreadable",
        "sent {call} that cannot be read ({reason}): {size} bytes [{body}]",
        who=call.caller.who,
        call=_name(call.kind, envelope),
        protocol=envelope.protocol,
        method=envelope.method,
        reason=str(error),
        size=len(envelope.body),
        body=body,
        body_cut=body_cut,
    )


def _log_error(call: _Call, error: Exception) -> None:
    envelope = call.envelope
    body, body_cut = _body(envelope, logging.ERROR)
    _log.error(
        "call.unhandled",
        "{call} failed, {size} bytes with {left_over} left over [{body}]",
        who=call.caller.who,
        error=error,
        # The message of an error can quote the call.
        messages=envelope.protocol not in _SECRET,
        call=_name(call.kind, envelope),
        protocol=envelope.protocol,
        method=envelope.method,
        size=len(envelope.body),
        left_over=call.left_over,
        body=body,
        body_cut=body_cut,
    )


def _name(kind: type[Request] | None, envelope: RequestEnvelope | ReplyEnvelope) -> str:
    """What a call is named, as far as it has a name."""
    return kind.__name__ if kind else f"{_service(envelope.protocol)} method {envelope.method}"


def _service(protocol: int) -> str:
    try:
        return Protocol(protocol).name
    except ValueError:
        return f"protocol {protocol:#04x}"


def _body(envelope: RequestEnvelope, level: int) -> tuple[str, bool]:
    """The start of the body as hex, and whether there is more. Empty for a protocol with secrets,
    and where nobody takes an event of this level."""
    if envelope.protocol in _SECRET or not _log.enabled(level):
        return "", False
    return envelope.body[:_MOST_BODY].hex(), len(envelope.body) > _MOST_BODY
