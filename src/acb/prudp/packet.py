"""One PRUDP packet: header, checksum, sealing and unsealing.

A datagram holds one or more packets end to end, each little endian:

    0  u8   source virtual port, (stream << 4) | port      0x1443170
    1  u8   destination virtual port
    2  u8   type in bits 0-2, flags in bits 3-7            type names 0x14569e8
    3  u8   session id                                     0x146c3ac
    4  u32  signature                                      0x146ca9c
    8  u16  sequence                                       0x146c408, 0x146c664
       u32  connection signature, SYN and CONNECT only     0x1422410
       u8   fragment number, DATA only; 0 on the last      capture
       u16  payload size, with HAS_SIZE only               0x1455d00
       ...  payload; without a size it runs to the checksum
       u8   checksum                                       0x1424d54

The fragment number is one byte and wraps: in our captures of long messages it is also 0
partway through, so 0 alone does not show that a message is complete.

Addresses are in the 1.0 multiplayer program; docs/transport.md has what they show.
"""

import zlib
from collections.abc import Iterator
from dataclasses import dataclass
from enum import IntEnum, IntFlag
from typing import Self

from acb.wire import DecodeError, EncodeError, Reader, pack_int

_SECURE_STREAM = 3  # RVSec, which carries the calls and alone is encrypted
_NAT_STREAM = 5
_CHECKSUM_BASE = sum(b"HgBfd54p") & 0xFF  # the title's access key

#: Our limit on an inflated payload: `unseal` refuses more, so a sender must not compress more
#: into one packet. The largest in our captures has 963 bytes, where long messages are cut.
MAX_INFLATED = 8192

#: The most plain payload one packet carries: longer messages are cut there, as in our captures.
FRAGMENT_SIZE = 963


class PacketType(IntEnum):
    SYN = 0
    CONNECT = 1
    DATA = 2
    DISCONNECT = 3
    PING = 4
    USER = 5
    ROUTE = 6
    RAW = 7


class Flag(IntFlag):
    ACK = 1
    RELIABLE = 2
    NEED_ACK = 4
    HAS_SIZE = 8
    V = 16  # the game's own letter for it, 0x1456800; no effect on the layout


@dataclass(frozen=True)
class VPort:
    """A stream and a port number. The number is not a role."""

    stream: int
    port: int

    @classmethod
    def from_byte(cls, byte: int) -> Self:
        return cls(byte >> 4, byte & 0x0F)

    def to_byte(self) -> int:
        if not (0 <= self.stream <= 0x0F and 0 <= self.port <= 0x0F):
            raise EncodeError(f"{self} does not fit in one byte")
        return self.stream << 4 | self.port


@dataclass(frozen=True)
class Packet:
    """A packet as received. A conditional field that is absent is 0."""

    source: VPort
    dest: VPort
    type: PacketType
    flags: Flag
    session_id: int
    signature: int
    sequence: int
    connection_signature: int
    part: int
    raw_payload: bytes  # as it travelled; see `unseal`
    checksum: int  # as received, not verified

    def __repr__(self) -> str:
        # The payload is only sized: a failing test prints this.
        shown = ", ".join(
            f"{name}={value!r}" for name, value in vars(self).items() if name != "raw_payload"
        )
        return f"Packet({shown}, raw_payload=<{len(self.raw_payload)} bytes>)"


def split(datagram: bytes) -> Iterator[tuple[Packet, bytes]]:
    """Each packet in a datagram, with its own bytes.

    A packet that cannot be read raises `DecodeError` when its turn comes, after the good ones
    before it: use those, as the Go server does. What follows the bad one cannot be found.
    """
    reader = Reader(datagram)
    while reader.remaining:
        start = len(datagram) - reader.remaining
        packet = _read_packet(reader)
        yield packet, datagram[start : len(datagram) - reader.remaining]


def _read_packet(reader: Reader) -> Packet:
    source = VPort.from_byte(reader.take_int(1))
    dest = VPort.from_byte(reader.take_int(1))
    type_and_flags = reader.take_int(1)
    kind = PacketType(type_and_flags & 0x07)
    flags = Flag(type_and_flags >> 3)
    session_id = reader.take_int(1)
    signature = reader.take_int(4)
    sequence = reader.take_int(2)
    handshake = kind in (PacketType.SYN, PacketType.CONNECT)
    connection_signature = reader.take_int(4) if handshake else 0
    part = reader.take_int(1) if kind == PacketType.DATA else 0
    size = reader.take_int(2) if Flag.HAS_SIZE in flags else reader.remaining - 1
    return Packet(
        source,
        dest,
        kind,
        flags,
        session_id,
        signature,
        sequence,
        connection_signature,
        part,
        raw_payload=reader.take(size),
        checksum=reader.take_int(1),
    )


def encode_packet(
    source: VPort,
    dest: VPort,
    type: PacketType,
    flags: Flag,
    *,
    session_id: int = 0,
    signature: int = 0,
    sequence: int = 0,
    connection_signature: int = 0,
    part: int = 0,
    payload: bytes = b"",
) -> bytes:
    """One packet, with its checksum. `payload` is plain: it is sealed here.

    The connection signature is written only for SYN and CONNECT, and the fragment number only
    for DATA. Without HAS_SIZE the packet must be the last of its datagram.
    """
    if len(payload) > FRAGMENT_SIZE:
        raise EncodeError(f"a payload of {len(payload)} bytes, above {FRAGMENT_SIZE}")
    body = _seal(source, type, payload)
    head = bytes((source.to_byte(), dest.to_byte(), type | flags << 3))
    head += pack_int(session_id, 1) + pack_int(signature, 4) + pack_int(sequence, 2)
    # Both are checked even where they are not written.
    connection = pack_int(connection_signature, 4)
    fragment = pack_int(part, 1)
    if type in (PacketType.SYN, PacketType.CONNECT):
        head += connection
    if type == PacketType.DATA:
        head += fragment
    if Flag.HAS_SIZE in flags:
        head += pack_int(len(body), 2)
    data = head + body
    return data + bytes((checksum(data),))


def checksum_matches(raw: bytes) -> bool:
    """Whether one packet's own bytes end in the checksum of those before it."""
    return bool(raw) and checksum(raw[:-1]) == raw[-1]


def checksum(data: bytes) -> int:
    """The checksum of a packet's bytes, all of them up to but not including the checksum.

    The whole 32-bit words are summed, the four bytes of that sum are added together, and
    then the bytes left over and, on the secure stream only, the base from the access key.
    """
    if not data:
        return 0
    whole = len(data) - len(data) % 4
    words = sum(int.from_bytes(data[i : i + 4], "little") for i in range(0, whole, 4))
    folded = sum((words & 0xFFFFFFFF).to_bytes(4, "little"))
    base = _CHECKSUM_BASE if data[0] >> 4 == _SECURE_STREAM else 0
    return (folded + sum(data[whole:]) + base) & 0xFF


def _rc4_stream(key: bytes, length: int) -> bytes:
    box = list(range(256))
    j = 0
    for i in range(256):
        j = (j + box[i] + key[i % len(key)]) & 0xFF
        box[i], box[j] = box[j], box[i]
    stream = bytearray()
    i = j = 0
    for _ in range(length):
        i = (i + 1) & 0xFF
        j = (j + box[i]) & 0xFF
        box[i], box[j] = box[j], box[i]
        stream.append(box[(box[i] + box[j]) & 0xFF])
    return bytes(stream)


def _xor(data: bytes, stream: bytes) -> bytes:
    """`data` mixed with the start of a key stream at least as long."""
    mixed = int.from_bytes(data, "little") ^ int.from_bytes(stream[: len(data)], "little")
    return mixed.to_bytes(len(data), "little")


def rc4(key: bytes, data: bytes) -> bytes:
    """RC4, which encrypts and decrypts alike."""
    return _xor(data, _rc4_stream(key, len(data)))


# Every packet starts the RC4 key stream again, so it is made once, for the largest payload
# that a size field can name.
_KEY_STREAM = _rc4_stream(b"CD&ML", 0xFFFF)


def _packet_cipher(data: bytes) -> bytes:
    if len(data) > len(_KEY_STREAM):
        raise DecodeError(f"an encrypted payload of {len(data)} bytes")
    return _xor(data, _KEY_STREAM)


def _is_sealed(source: VPort, type: PacketType) -> bool:
    # No key exists yet at SYN, and NAT probes are the transport's own.
    return type != PacketType.SYN and source.stream != _NAT_STREAM


def _seal(source: VPort, type: PacketType, payload: bytes) -> bytes:
    if not payload or not _is_sealed(source, type):
        return payload
    # Stored, never compressed: the settings archive, our largest reply, does not shrink.
    body = b"\x00" + payload
    return _packet_cipher(body) if source.stream == _SECURE_STREAM else body


def unseal(packet: Packet) -> bytes:
    """The payload, decrypted and decompressed."""
    body = packet.raw_payload
    if not body or not _is_sealed(packet.source, packet.type):
        return body
    if packet.source.stream == _SECURE_STREAM:
        body = _packet_cipher(body)
    # The first byte is 0 for a stored body, anything else for one zlib stream.
    return _inflate(body[1:]) if body[0] else body[1:]


def _inflate(data: bytes) -> bytes:
    stream = zlib.decompressobj()
    try:
        plain = stream.decompress(data, MAX_INFLATED + 1)
    except zlib.error as error:
        raise DecodeError(f"bad zlib data: {error}") from error
    if len(plain) > MAX_INFLATED:
        raise DecodeError(f"payload decompresses to more than {MAX_INFLATED} bytes")
    # Anything after the end of the stream is ignored, as the Go server does.
    if not stream.eof:
        raise DecodeError("unfinished zlib stream")
    return plain
