"""PSN tickets of invented players, signed with keys that are made here."""

import base64
import hashlib
import secrets
import struct
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from acb.capture import TrafficLog
from acb.formats.ecdsa import SECP192R1, SECP224K1, Curve, write_public_key
from acb.messages.secure import RegisterEx
from acb.prudp import Flag, PacketType, VPort, encode_packet
from acb.rmc import RequestEnvelope
from acb.wire import AnyValue

EXPIRES_MS = 1_900_000_000_500  # in 2030

#: The identifier of an invented signing key. Those of Sony have four bytes that are no text.
PSN_ISSUER = bytes.fromhex("90a1b2c3")

#: The service ID of the game, and one of no game.
TITLE = "UP0001-BLUS30537_00"
OTHER_TITLE = "XX0000-TEST00000_00"


@dataclass(frozen=True)
class Key:
    curve: Curve
    digest: Callable[..., Any]
    private: int
    public: tuple[int, int]

    @classmethod
    def make(cls, curve: Curve, digest: Callable[..., Any]) -> "Key":
        private = secrets.randbelow(curve.n - 1) + 1
        public = curve.multiply(private, curve.g)
        assert public is not None
        return cls(curve, digest, private, public)

    def sign(self, message: bytes) -> tuple[int, int]:
        n = self.curve.n
        e = int.from_bytes(self.digest(message).digest())
        k = secrets.randbelow(n - 1) + 1
        point = self.curve.multiply(k, self.curve.g)
        assert point is not None
        r = point[0] % n
        return r, pow(k, -1, n) * (e + r * self.private) % n

    @property
    def pem(self) -> bytes:
        return write_public_key(self.curve, self.public)


def rpcn_key() -> Key:
    return Key.make(SECP224K1, hashlib.sha224)


def psn_key() -> Key:
    return Key.make(SECP192R1, hashlib.sha1)


def pem(der: bytes, label: str = "PUBLIC KEY") -> bytes:
    body = base64.encodebytes(der).decode()
    return f"-----BEGIN {label}-----\n{body}-----END {label}-----\n".encode()


def integer(value: int) -> bytes:
    content = value.to_bytes(value.bit_length() // 8 + 1)
    return bytes([2, len(content)]) + content


def der(r: int, s: int) -> bytes:
    content = integer(r) + integer(s)
    return bytes([0x30, len(content)]) + content


def tlv(kind: int, data: bytes) -> bytes:
    return struct.pack(">HH", kind, len(data)) + data


def body_fields(
    online_id: bytes = b"testplayer1",
    account: int = 1234,
    expires_ms: int = EXPIRES_MS,
    title: str = TITLE,
    serial: int = 1,
) -> list[bytes]:
    return [
        tlv(8, str(serial).encode().ljust(20, b"\0")),
        tlv(1, struct.pack(">I", 0x100)),  # issuer identifier
        tlv(7, struct.pack(">Q", max(0, expires_ms - 900_000))),
        tlv(7, struct.pack(">Q", expires_ms)),
        tlv(2, struct.pack(">Q", account)),
        tlv(4, online_id.ljust(32, b"\0")),
        tlv(8, b"zz\0\0"),  # region
        tlv(4, b"un\0\0"),  # domain
        tlv(8, title.encode().ljust(24, b"\0")),
        tlv(1, bytes(4)),  # status
    ]


def body_section(fields: list[bytes] | None = None) -> bytes:
    return tlv(0x3000, b"".join(body_fields() if fields is None else fields))


def footer_section(issuer: bytes, signature: bytes) -> bytes:
    return tlv(0x3002, tlv(8, issuer) + tlv(8, signature))


def ticket_of(*sections: bytes) -> bytes:
    content = b"".join(sections)
    return struct.pack(">II", 0x21010000, len(content)) + content


def wrap(ticket: bytes) -> bytes:
    """As Quazal's `SonyNPTicket` carries it."""
    return struct.pack("<IIH", len(ticket) + 6, len(ticket), len(ticket)) + ticket


def rpcn_ticket(
    key: Key,
    name: str = "testplayer1",
    account: int = 1234,
    *,
    expires: datetime | None = None,
    issuer: bytes = b"RPCN",
    title: str = TITLE,
) -> bytes:
    """A ticket as RPCN signs it, over its body."""
    expires_ms = EXPIRES_MS if expires is None else int(expires.timestamp() * 1000)
    body = body_section(body_fields(name.encode(), account, expires_ms, title))
    return wrap(ticket_of(body, footer_section(issuer, der(*key.sign(body)))))


def psn_ticket(
    key: Key,
    name: str = "testplayer1",
    account: int = 1234,
    *,
    issuer: bytes = PSN_ISSUER,
    serial: int = 1,
) -> bytes:
    """A ticket as Sony signs it: over all that is before the signature, whose field always has
    56 bytes."""
    body = body_section(body_fields(name.encode(), account, serial=serial))
    while True:
        unsigned = ticket_of(body, footer_section(issuer, bytes(56)))[:-56]
        signature = der(*key.sign(unsigned))
        if len(signature) >= 54:  # a shorter one would need more than two bytes behind it
            return wrap(unsigned + signature.ljust(56, b"\0"))


def write_keys(folder: Path, issuer: str, key: Key) -> Path:
    """`folder` as `psn_keys`, with one key."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{issuer}.pem").write_bytes(key.pem)
    return folder


def record(path: Path, *logins: bytes, class_name: str = "SonyNPTicket") -> Path:
    """A recording in which each of `logins` registers, on a connection of its own."""
    bodies = [RegisterEx(urls=[], login_data=AnyValue(class_name, login)) for login in logins]
    return record_bodies(path, *(body.encode() for body in bodies))


def record_bodies(path: Path, *bodies: bytes) -> Path:
    """The same, with the whole body of each registration."""
    source, dest = VPort(3, 15), VPort(3, 1)
    recording = TrafficLog(path)
    for number, body in enumerate(bodies):
        call = RequestEnvelope(RegisterEx.protocol, 1, RegisterEx.method, body).encode()
        syn = encode_packet(source, dest, PacketType.SYN, Flag.NEED_ACK | Flag.HAS_SIZE)
        flags = Flag.RELIABLE | Flag.NEED_ACK | Flag.HAS_SIZE
        data = encode_packet(source, dest, PacketType.DATA, flags, sequence=1, payload=call)
        for packet in syn, data:
            recording.record(True, ("192.0.2.7", 3074 + number), packet)
    recording.close()
    return path
