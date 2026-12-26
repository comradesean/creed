"""The call envelope, ported from the Go server's message_test.go."""

import dataclasses
import struct
from typing import Any

import pytest

from acb.rmc import (
    ErrorEnvelope,
    Protocol,
    ReplyEnvelope,
    RequestEnvelope,
    decode_envelope,
    is_error,
)
from acb.wire import DecodeError, EncodeError


def framed(inner: bytes) -> bytes:
    return struct.pack("<I", len(inner)) + inner


def test_request_round_trip() -> None:
    message = RequestEnvelope(Protocol.AUTHENTICATION, 42, 3, b"\xde\xad\xbe\xef")
    raw = message.encode()
    assert raw == framed(bytes([0x8A]) + struct.pack("<II", 42, 3) + b"\xde\xad\xbe\xef")
    assert decode_envelope(raw) == message


def test_reply_round_trip() -> None:
    message = ReplyEnvelope(Protocol.GAME_SESSION, 7, 1, b"\x01\x02\x03")
    raw = message.encode()
    assert raw == framed(b"\x2a\x01" + struct.pack("<II", 7, 0x8001) + b"\x01\x02\x03")
    assert decode_envelope(raw) == message


def test_reply_method_bit() -> None:
    raw = ReplyEnvelope(Protocol.SECURE, 1, 7, b"").encode()
    assert raw[10:14] == struct.pack("<I", 0x8007)
    decoded = decode_envelope(raw)
    assert isinstance(decoded, ReplyEnvelope)
    assert decoded.method == 7


def test_an_error_carries_its_call_id() -> None:
    message = ErrorEnvelope(Protocol.AUTHENTICATION, 99, 0x80030065)
    raw = message.encode()
    assert raw == framed(b"\x0a\x00" + struct.pack("<II", 0x80030065, 99))
    assert decode_envelope(raw) == message


@pytest.mark.parametrize("protocol", [0x78, 0x79, 0x7A, 0x7E])
def test_a_protocol_below_0x7f_uses_one_byte(protocol: int) -> None:
    raw = RequestEnvelope(protocol, 1, 1, b"").encode()
    assert raw[4] == protocol | 0x80
    assert len(raw) == 4 + 1 + 8
    assert decode_envelope(raw) == RequestEnvelope(protocol, 1, 1, b"")


@pytest.mark.parametrize("protocol", [0x7F, 0x80, 0x1234])
def test_a_protocol_of_0x7f_or_more_uses_the_16_bit_form(protocol: int) -> None:
    for message in (
        RequestEnvelope(protocol, 1, 2, b"x"),
        ReplyEnvelope(protocol, 1, 2, b"x"),
        ErrorEnvelope(protocol, 1, 0x80010009),
    ):
        raw = message.encode()
        assert raw[4] & 0x7F == 0x7F
        assert raw[5:7] == struct.pack("<H", protocol)
        assert decode_envelope(raw) == message


def test_a_wrong_length_prefix_is_a_decode_error() -> None:
    raw = RequestEnvelope(Protocol.AUTHENTICATION, 1, 1, b"\x01\x02\x03").encode()
    with pytest.raises(DecodeError):
        decode_envelope(raw[:-1])
    with pytest.raises(DecodeError):
        decode_envelope(raw + b"\xff")


@pytest.mark.parametrize(
    "message",
    [
        RequestEnvelope(0x0A, 1, 1, b""),
        ReplyEnvelope(0x0A, 1, 1, b""),
        ErrorEnvelope(0x1234, 1, 0x80010009),
    ],
)
def test_a_cut_envelope_is_a_decode_error(
    message: RequestEnvelope | ReplyEnvelope | ErrorEnvelope,
) -> None:
    raw = message.encode()
    for length in range(len(raw)):
        with pytest.raises(DecodeError):
            decode_envelope(raw[:length])
    # Cut inside the header, with a length prefix that agrees with the cut.
    for length in range(len(raw) - 4):
        with pytest.raises(DecodeError):
            decode_envelope(framed(raw[4 : 4 + length]))


@pytest.mark.parametrize(
    ("inner", "expected"),
    [
        # Only a success byte of 1 means success.
        (b"\x0a\x02" + struct.pack("<II", 0x80010009, 5), ErrorEnvelope(0x0A, 5, 0x80010009)),
        # The reply bit is cleared if present, not required.
        (b"\x0a\x01" + struct.pack("<II", 5, 7) + b"x", ReplyEnvelope(0x0A, 5, 7, b"x")),
        # Bytes after an error are ignored.
        (
            b"\x0a\x00" + struct.pack("<II", 0x80010009, 5) + b"x",
            ErrorEnvelope(0x0A, 5, 0x80010009),
        ),
        # The 16-bit form is read for a small protocol too.
        (b"\xff" + struct.pack("<HII", 0x0A, 5, 7), RequestEnvelope(0x0A, 5, 7, b"")),
    ],
)
def test_what_the_go_server_accepts(
    inner: bytes, expected: RequestEnvelope | ReplyEnvelope | ErrorEnvelope
) -> None:
    assert decode_envelope(framed(inner)) == expected


def test_a_small_protocol_is_written_back_in_the_short_form() -> None:
    long_form = framed(b"\xff" + struct.pack("<HII", 0x0A, 5, 7))
    assert decode_envelope(long_form).encode() == framed(b"\x8a" + struct.pack("<II", 5, 7))


Envelope = type[RequestEnvelope] | type[ReplyEnvelope] | type[ErrorEnvelope]
GOOD: dict[str, object] = {"protocol": 10, "call_id": 1, "method": 1, "code": 1, "body": b""}
WRONG: dict[str, list[object]] = {
    "protocol": [70000, -1, "10", None],
    "call_id": [2**33, -1, 1.0],
    "method": [2**32, -1, "1"],
    "code": [2**32, -1, None],
    "body": ["testplayer1", None, 5],
}


@pytest.mark.parametrize(
    ("kind", "field", "value"),
    [
        (kind, field.name, value)
        for kind in (RequestEnvelope, ReplyEnvelope, ErrorEnvelope)
        for field in dataclasses.fields(kind)
        for value in WRONG[field.name]
    ],
)
def test_a_wrong_value_is_an_encode_error(kind: Envelope, field: str, value: object) -> None:
    values: dict[str, Any] = {f.name: GOOD[f.name] for f in dataclasses.fields(kind)}
    kind(**values).encode()
    with pytest.raises(EncodeError) as caught:
        kind(**values | {field: value}).encode()
    assert caught.value.path == (kind.__name__, field)
    assert "testplayer1" not in str(caught.value)


def test_is_error() -> None:
    assert not is_error(0x00010001)
    assert is_error(0x80120006)


def test_protocol_names_and_numbers() -> None:
    assert Protocol(0x79).name == "ACB_PROXY_GAME_PROFILE"
    assert [int(p) for p in Protocol] == [
        0x01, 0x03, 0x0A, 0x0B, 0x0E, 0x12, 0x13, 0x14, 0x15, 0x17, 0x18, 0x19, 0x1B, 0x1D,
        0x1F, 0x20, 0x21, 0x23, 0x24, 0x27, 0x28, 0x2A, 0x2B, 0x53, 0x65, 0x6C, 0x6D, 0x6E,
        0x6F, 0x70, 0x71, 0x72, 0x73, 0x74, 0x75, 0x76, 0x78, 0x79,
    ]  # fmt: skip
    with pytest.raises(ValueError):
        Protocol(0x99)
