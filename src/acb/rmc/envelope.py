"""The envelope around one call, reply or error.

    u32  length of everything that follows
    u8   bit 7 set on a request; low 7 bits the protocol, or 0x7F
    u16  protocol, only after 0x7F

then one of

    request   u32 call id, u32 method, parameters
    reply     u8 1, u32 call id, u32 method | 0x8000, results
    error     u8 0, u32 code, u32 call id

Everything is little endian, as protos/rmc_message.ksy describes. The reply bit shows in
the game's dispatchers, which compare the method with 0x8001 for method 1 (0x78aec0 in
title update 01.05).

These also read live traffic, so decoding accepts what internal/rmc/message.go accepts:
any success byte but 1 is an error, the reply bit need not be set, bytes after an error
are ignored and a small protocol may use the 16-bit form. `encode` writes the usual form.

A body can hold a login, so the reprs give only its size: a failing test prints them.
"""

import struct
from dataclasses import dataclass

from acb.wire import DecodeError, Reader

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
        header = struct.pack("<II", self.call_id, self.method)
        return _frame(self.protocol, _REQUEST, header + self.body)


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
        header = struct.pack("<BII", 1, self.call_id, self.method | _REPLY_METHOD)
        return _frame(self.protocol, 0, header + self.body)


@dataclass(frozen=True)
class ErrorEnvelope:
    protocol: int
    call_id: int
    code: int

    def encode(self) -> bytes:
        return _frame(self.protocol, 0, struct.pack("<BII", 0, self.code, self.call_id))


def is_error(code: int) -> bool:
    """Whether a result code reports a failure."""
    return bool(code & 0x80000000)


def _frame(protocol: int, request: int, rest: bytes) -> bytes:
    if protocol < _LONG_PROTOCOL:
        head = bytes([protocol | request])
    else:
        head = struct.pack("<BH", _LONG_PROTOCOL | request, protocol)
    return struct.pack("<I", len(head) + len(rest)) + head + rest


def _read_int(reader: Reader, size: int) -> int:
    return int.from_bytes(reader.take(size), "little")


def decode_envelope(data: bytes) -> RequestEnvelope | ReplyEnvelope | ErrorEnvelope:
    """One whole message, its length prefix included."""
    reader = Reader(data)
    length = _read_int(reader, 4)
    if length != reader.remaining:
        raise DecodeError(f"length prefix says {length}, {reader.remaining} bytes follow")
    first = _read_int(reader, 1)
    protocol = first & 0x7F
    if protocol == _LONG_PROTOCOL:
        protocol = _read_int(reader, 2)
    if first & _REQUEST:
        call_id = _read_int(reader, 4)
        method = _read_int(reader, 4)
        return RequestEnvelope(protocol, call_id, method, reader.take(reader.remaining))
    success = _read_int(reader, 1)
    if success == 1:
        call_id = _read_int(reader, 4)
        method = _read_int(reader, 4)
        body = reader.take(reader.remaining)
        return ReplyEnvelope(protocol, call_id, method & ~_REPLY_METHOD, body)
    code = _read_int(reader, 4)
    call_id = _read_int(reader, 4)
    return ErrorEnvelope(protocol, call_id, code)
