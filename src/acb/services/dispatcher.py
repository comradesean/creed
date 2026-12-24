"""From the bytes of a call to the method that handles it, and back to the bytes of its reply."""

from __future__ import annotations

import logging
import traceback
from collections.abc import Callable, Mapping, Sequence
from typing import Any, ClassVar

from acb.builds.all import UNIDENTIFIED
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

_log = logging.getLogger("acb.services")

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

_MARK = "_acb_handles"
_MOST_FRAMES = 20

type _Handler[T] = Callable[[Any, T, Caller], Reply]


class CallRefused(Exception):
    """Raised by a handler to answer with an error."""

    def __init__(self, code: int) -> None:
        if not is_error(code) or not 0 < code <= 0xFFFFFFFF:
            raise ValueError(f"{code:#x} is not an error code")
        super().__init__(f"{code:#010x}")
        self.code = code


def handles[T: Request](kind: type[T]) -> Callable[[_Handler[T]], _Handler[T]]:
    """Marks a method of a `Service` as the one for `kind` and its subclasses."""

    def mark(method: _Handler[T]) -> _Handler[T]:
        setattr(method, _MARK, (*getattr(method, _MARK, ()), kind))
        return method

    return mark


class Service:
    """A class whose methods marked with `handles` each answer one call.

    A handler gets the request and the caller. It returns the reply class of that very
    request, or raises `CallRefused`.
    """

    #: What a call is answered with that cannot be read, where an error would do harm. It is
    #: logged all the same. Every other such call is refused, also one of a subclass, which has a
    #: reply of its own. The `Dispatcher` checks the entries.
    if_unreadable: ClassVar[Mapping[type[Request], Reply]] = {}

    #: Names, not functions, so that a subclass can override a handler as usual.
    _handlers: ClassVar[dict[type[Request], str]] = {}

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        handlers: dict[type[Request], str] = {}
        for klass in reversed(cls.__mro__):
            handlers |= _own_handlers(klass)
        cls._handlers = handlers


def _own_handlers(klass: type) -> dict[type[Request], str]:
    found: dict[type[Request], str] = {}
    for name, value in vars(klass).items():
        for kind in getattr(value, _MARK, ()):
            other = found.setdefault(kind, name)
            if other != name:
                raise TypeError(f"{klass.__name__}: {other} and {name} both handle {kind.__name__}")
    return found


def _unreadable_replies(service: Service) -> dict[type[Request], bytes]:
    """The bodies of `Service.if_unreadable`. A wrong entry would otherwise show only when a
    client sends such a call."""
    name = type(service).__name__
    bodies = {}
    for kind, reply in service.if_unreadable.items():
        if not any(base in service._handlers for base in kind.__mro__):
            raise TypeError(f"{name} does not handle {kind.__name__}")
        if type(reply).request is not kind:
            raise TypeError(f"{name}: {type(reply).__name__} is not the reply to {kind.__name__}")
        bodies[kind] = reply.encode()
    return bodies


class Dispatcher:
    """Gives each call to the service that handles its class or, failing that, its nearest
    base class: a later version of the game may replace a call by a subclass."""

    def __init__(self, services: Sequence[Service]) -> None:
        self._handlers: dict[type, Callable[[Request, Caller], Reply]] = {}
        self._if_unreadable: dict[type, bytes] = {}
        for service in services:
            self._if_unreadable |= _unreadable_replies(service)
            for kind, name in service._handlers.items():
                if kind in self._handlers:
                    raise TypeError(f"two services handle {kind.__name__}")
                self._handlers[kind] = getattr(service, name)

    def handles(self, request: type[Request]) -> bool:
        """Whether a call of this class has a handler."""
        return self._handler_for(request) is not None

    def _handler_for(self, request: type[Request]) -> Callable[[Request, Caller], Reply] | None:
        return next((self._handlers[b] for b in request.__mro__ if b in self._handlers), None)

    def answer(self, data: bytes, caller: Caller) -> bytes | None:
        """The reply to one message, or None if there is nothing to say.

        It never raises, as that would close the player's connection.
        """
        try:
            envelope = decode_envelope(data)
        except DecodeError as error:
            _log.warning("%s sent %d bytes that are no call: %s", caller, len(data), error)
            return None
        if isinstance(envelope, ErrorEnvelope):
            _log.warning(
                "%s answered call %d of protocol %#04x with error %#010x",
                caller,
                envelope.call_id,
                envelope.protocol,
                envelope.code,
            )
            return None
        if isinstance(envelope, ReplyEnvelope):
            _log.info(
                "%s answered call %d, protocol %#04x method %d, with %d bytes",
                caller,
                envelope.call_id,
                envelope.protocol,
                envelope.method,
                len(envelope.body),
            )
            return None
        try:
            return self._run(envelope, caller)
        except CallRefused as refusal:
            _log.warning("%s: %s refused with %s", caller, _numbers(envelope), refusal)
            code = refusal.code
        except Exception as error:  # noqa: BLE001 - whatever a handler raises
            _log_error(envelope, caller, error)
            code = ACCESS_DENIED
        return _error(envelope, code)

    def _run(self, envelope: RequestEnvelope, caller: Caller) -> bytes:
        build = caller.session.build
        calls = UNIDENTIFIED if build is None else build.calls
        kind = calls.find(envelope.protocol, envelope.method)
        if kind is None:
            return _unanswered("an unknown call", envelope, caller)
        if issubclass(kind, ServerRequest):
            return _unanswered(f"{kind.__name__}, which only a server sends", envelope, caller)
        handler = self._handler_for(kind)
        if handler is None:
            return _unanswered(f"{kind.__name__}, which has no handler", envelope, caller)
        try:
            request, rest = kind.decode_partial(envelope.body)
        except DecodeError as error:
            # The error names fields and sizes, but the rule for these protocols has no exception.
            why = "" if envelope.protocol in _SECRET else f" ({error})"
            refusal = _unanswered(f"{kind.__name__} that cannot be read{why}", envelope, caller)
            body = self._if_unreadable.get(kind)
            return refusal if body is None else _reply(envelope, body)
        if rest:
            _log.warning(
                "%s sent %s with %d bytes left over: %s",
                caller,
                kind.__name__,
                len(rest),
                _body(envelope),
            )
        reply = handler(request, caller)
        expected = calls.reply_to(kind)
        if type(reply) is not expected:
            raise TypeError(
                f"{type(reply).__name__} is not the {expected.__name__} the client reads"
            )
        body = reply.encode()
        _log.debug(
            "%s: %s of %d bytes answered with %d",
            caller,
            kind.__name__,
            len(envelope.body),
            len(body),
        )
        return _reply(envelope, body)


def encode_call(request: ServerRequest, call_id: int) -> bytes:
    """The bytes of a call that the server makes."""
    return RequestEnvelope(request.protocol, call_id, request.method, request.encode()).encode()


def _reply(envelope: RequestEnvelope, body: bytes) -> bytes:
    return ReplyEnvelope(envelope.protocol, envelope.call_id, envelope.method, body).encode()


def _error(envelope: RequestEnvelope, code: int) -> bytes:
    return ErrorEnvelope(envelope.protocol, envelope.call_id, code).encode()


def _unanswered(what: str, envelope: RequestEnvelope, caller: Caller) -> bytes:
    """Logs a call that no handler gets. The bytes that refuse it."""
    _log.warning("%s sent %s: %s, %s", caller, what, _numbers(envelope), _body(envelope))
    return _error(envelope, ACCESS_DENIED)


def _numbers(envelope: RequestEnvelope) -> str:
    return f"protocol {envelope.protocol:#04x} method {envelope.method}"


def _body(envelope: RequestEnvelope) -> str:
    size = f"{len(envelope.body)} bytes"
    if envelope.protocol in _SECRET or not envelope.body:
        return size
    return f"{size}: {envelope.body.hex()}"


def _log_error(envelope: RequestEnvelope, caller: Caller, error: Exception) -> None:
    what = f"{_numbers(envelope)} failed, {_body(envelope)}"
    if envelope.protocol in _SECRET:
        _log.error("%s: %s: %s", caller, what, _without_messages(error))
    else:
        _log.error("%s: %s", caller, what, exc_info=error)


def _without_messages(error: BaseException) -> str:
    """The classes of an exception and of those behind it, and where each was raised.

    Neither their messages nor the lines of source, which could both hold what a client sent.
    """
    parts: list[str] = []
    seen: set[int] = set()
    current: BaseException | None = error
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        frames = traceback.extract_tb(current.__traceback__, limit=-_MOST_FRAMES)
        places = ", ".join(f"{f.filename}:{f.lineno} in {f.name}" for f in frames)
        parts.append(f"{type(current).__name__} at {places}")
        current = current.__cause__ or current.__context__
    return "; after ".join(parts)
