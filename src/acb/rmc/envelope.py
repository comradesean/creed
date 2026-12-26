"""The envelope around one call, reply or error.

    u32  length of everything that follows
    u8   bit 7 set on a request; low 7 bits the protocol, or 0x7F
    u16  protocol, only after 0x7F

then one of

    request   u32 call id, u32 method, parameters
    reply     u8 1, u32 call id, u32 method | 0x8000, results
    error     u8 0, u32 code, u32 call id

Everything is little endian. The reply bit shows in
the game's dispatchers, which compare the method with 0x8001 for method 1 (0x78aec0 in
title update 01.05).

These also read live traffic, so decoding accepts what the Go server's message.go accepts:
any success byte but 1 is an error, the reply bit need not be set, bytes after an error
are ignored and a small protocol may use the 16-bit form. `encode` writes the usual form.

A body can hold a login, so the reprs give only its size: a failing test prints them.
"""

from dataclasses import dataclass

from acb.wire import DecodeError, EncodeError, Reader, pack_int, sized

_REQUEST = 0x80
_LONG_PROTOCOL = 0x7F
_REPLY_METHOD = 0x8000


@dataclass(frozen=True)
class RequestEnvelope:
    protocol: int
    call_id: int
    method: int
    body: bytes

    def __repr__(self) -> str:
        return (
            f"RequestEnvelope(protocol={self.protocol}, call_id={self.call_id}, "
            f"method={self.method}, body=<{len(self.body)} bytes>)"
        )

    def encode(self) -> bytes:
        header = _pack(self, "call_id", 4) + _pack(self, "method", 4)
        return _frame(self, _REQUEST, header, self.body)


@dataclass(frozen=True)
class ReplyEnvelope:
    protocol: int
    call_id: int
    method: int  # without the reply bit
    body: bytes

    def __repr__(self) -> str:
        return (
            f"ReplyEnvelope(protocol={self.protocol}, call_id={self.call_id}, "
            f"method={self.method}, body=<{len(self.body)} bytes>)"
        )

    def encode(self) -> bytes:
        header = _pack(self, "call_id", 4) + _pack(self, "method", 4, _REPLY_METHOD)
        return _frame(self, 0, b"\1" + header, self.body)


@dataclass(frozen=True)
class ErrorEnvelope:
    protocol: int
    call_id: int
    code: int

    def encode(self) -> bytes:
        header = _pack(self, "code", 4) + _pack(self, "call_id", 4)
        return _frame(self, 0, b"\0" + header, b"")


def is_error(code: int) -> bool:
    """Whether a result code reports a failure."""
    return bool(code & 0x80000000)


def _pack(message: object, name: str, size: int, bits: int = 0) -> bytes:
    """A number of the message, with `bits` set, or an `EncodeError` that names it."""
    value = getattr(message, name)
    try:
        pack_int(value, size)  # before the bits, which could hide a wrong value
    except EncodeError as error:
        raise error.under(name).under(type(message).__name__) from None
    return pack_int(value | bits, size)


def _frame(
    message: RequestEnvelope | ReplyEnvelope | ErrorEnvelope,
    request: int,
    header: bytes,
    body: bytes,
) -> bytes:
    head = _pack(message, "protocol", 2)
    if message.protocol < _LONG_PROTOCOL:
        head = bytes([message.protocol | request])
    else:
        head = bytes([_LONG_PROTOCOL | request]) + head
    if not isinstance(body, bytes):
        raise EncodeError(f"{sized(body)} is not bytes", (type(message).__name__, "body"))
    return pack_int(len(head) + len(header) + len(body), 4) + head + header + body


def decode_envelope(data: bytes) -> RequestEnvelope | ReplyEnvelope | ErrorEnvelope:
    """One whole message, its length prefix included."""
    reader = Reader(data)
    length = reader.take_int(4)
    if length != reader.remaining:
        raise DecodeError(f"length prefix says {length}, {reader.remaining} bytes follow")
    first = reader.take_int(1)
    protocol = first & 0x7F
    if protocol == _LONG_PROTOCOL:
        protocol = reader.take_int(2)
    if first & _REQUEST:
        call_id = reader.take_int(4)
        method = reader.take_int(4)
        return RequestEnvelope(protocol, call_id, method, reader.take(reader.remaining))
    success = reader.take_int(1)
    if success == 1:
        call_id = reader.take_int(4)
        method = reader.take_int(4)
        body = reader.take(reader.remaining)
        return ReplyEnvelope(protocol, call_id, method & ~_REPLY_METHOD, body)
    code = reader.take_int(4)
    call_id = reader.take_int(4)
    return ErrorEnvelope(protocol, call_id, code)
