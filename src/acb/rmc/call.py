"""The calls of a game version: a class per request and per reply.

The fields of a class are the parameters, in wire order; the envelope around them is
`acb.rmc.envelope`. The numbers are class arguments:

    class Login(Request, protocol=Protocol.AUTHENTICATION, method=1): ...
    class LoginReply(Reply, to=Login): ...

A request has one reply class. A version that changes only a reply therefore declares the
request again too, as a subclass of the old one.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any, ClassVar

from acb.rmc.protocols import Protocol
from acb.wire import Record, SchemaError

#: Methods start at 1, and the top bit of the 16 is the reply bit of the envelope.
_METHODS = range(1, 0x8000)


def _refuse_hidden_fields(cls: type[Record], *taken: str) -> None:
    # The class attribute would replace the field without a word.
    for field in cls.fields():
        if field.name in taken:
            raise SchemaError(f"{cls.__name__}.{field.name}: the name is taken by the call")


class Request(Record):
    """The parameters of a call. The client makes it, unless it is a `ServerRequest`."""

    protocol: ClassVar[Protocol]
    method: ClassVar[int]
    _reply: ClassVar[type[Reply]]  # set by the reply class; only on the class it names

    def __init_subclass__(
        cls,
        *,
        protocol: Protocol | None = None,
        method: int | None = None,
        abstract: bool = False,
        **kwargs: Any,
    ) -> None:
        super().__init_subclass__(**kwargs)
        _refuse_hidden_fields(cls, "protocol", "method")
        if abstract:  # a base for other calls, which has no number of its own
            if protocol is not None or method is not None:
                raise SchemaError(f"{cls.__name__}: an abstract request has no numbers")
            return
        if not isinstance(protocol, Protocol):
            raise SchemaError(f"{cls.__name__}: protocol={protocol!r} is not a Protocol")
        if type(method) is not int or method not in _METHODS:
            raise SchemaError(f"{cls.__name__}: method={method!r} is not a method number")
        cls.protocol = protocol
        cls.method = method


class ServerRequest(Request, abstract=True):
    """A call that the server makes and the client answers."""


def _is_call(value: object) -> bool:
    """Whether `value` is a request class with numbers of its own."""
    return isinstance(value, type) and issubclass(value, Request) and "method" in vars(value)


class Reply(Record):
    """The results of a call. One without results has no fields."""

    request: ClassVar[type[Request]]

    def __init_subclass__(cls, *, to: type[Request] | None = None, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        _refuse_hidden_fields(cls, "request")
        if to is None or not _is_call(to):
            raise SchemaError(f"{cls.__name__}: to={to!r} is not a request with numbers")
        # The reply is kept on its request, so classes of a test are forgotten with it.
        other: type[Reply] | None = vars(to).get("_reply")
        if other is not None:
            raise SchemaError(
                f"{cls.__name__}: {to.__name__} already has the reply {other.__name__}"
            )
        cls.request = to
        to._reply = cls


class CallSet:
    """The calls of one game version, looked up by their numbers."""

    def __init__(self, *requests: type[Request]) -> None:
        found: dict[tuple[int, int], type[Request]] = {}
        for request in requests:
            if not _is_call(request):
                raise SchemaError(f"{request!r} is not a request with numbers")
            key = (request.protocol, request.method)
            if key in found:
                raise SchemaError(
                    f"{found[key].__name__} and {request.__name__} are both "
                    f"{request.protocol.name} method {request.method}"
                )
            found[key] = request
        self._requests = dict(sorted(found.items()))

    def __iter__(self) -> Iterator[type[Request]]:
        """The request classes, by protocol and then method."""
        return iter(self._requests.values())

    def find(self, protocol: int, method: int) -> type[Request] | None:
        """The class with these numbers, whichever side makes the call.

        So this finds a `ServerRequest` too. A dispatcher of what clients send must refuse one:
        no client makes such a call.
        """
        return self._requests.get((protocol, method))

    def reply_to(self, request: type[Request]) -> type[Reply]:
        """The reply class that was declared with `to=request`."""
        if self.find(request.protocol, request.method) is not request:
            raise SchemaError(f"{request.__name__} is not in this call set")
        reply: type[Reply] | None = vars(request).get("_reply")
        if reply is None:
            raise SchemaError(f"{request.__name__} has no reply class")
        return reply

    def with_calls(self, *requests: type[Request]) -> CallSet:
        """A new set in which `requests` take over their numbers, or add new ones."""
        changes = CallSet(*requests)._requests
        return CallSet(*(self._requests | changes).values())
