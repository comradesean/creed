"""One PRUDP packet: header, checksum and unsealing.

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
from dataclasses import dataclass
from enum import IntEnum, IntFlag
from typing import Self

from acb.wire import DecodeError, Reader

_SECURE_STREAM = 3  # RVSec, which carries the calls and alone is encrypted
_NAT_STREAM = 5
_CHECKSUM_BASE = sum(b"HgBfd54p") & 0xFF  # the title's access key
_RC4_KEY = b"CD&ML"
_MAX_PAYLOAD = 1 << 20  # our limit on decompressed output, so a small packet stays small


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


def split(datagram: bytes) -> list[tuple[Packet, bytes]]:
    """Every packet in a datagram, each with its own bytes."""
    reader = Reader(datagram)
    packets = []
    while reader.remaining:
        start = len(datagram) - reader.remaining
        packet = _read_packet(reader)
        packets.append((packet, datagram[start : len(datagram) - reader.remaining]))
    return packets


def _read_int(reader: Reader, size: int) -> int:
    return int.from_bytes(reader.take(size), "little")


def _read_packet(reader: Reader) -> Packet:
    source = VPort.from_byte(_read_int(reader, 1))
    dest = VPort.from_byte(_read_int(reader, 1))
    type_and_flags = _read_int(reader, 1)
    kind = PacketType(type_and_flags & 0x07)
    flags = Flag(type_and_flags >> 3)
    session_id = _read_int(reader, 1)
    signature = _read_int(reader, 4)
    sequence = _read_int(reader, 2)
    handshake = kind in (PacketType.SYN, PacketType.CONNECT)
    connection_signature = _read_int(reader, 4) if handshake else 0
    part = _read_int(reader, 1) if kind == PacketType.DATA else 0
    size = _read_int(reader, 2) if Flag.HAS_SIZE in flags else reader.remaining - 1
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
        checksum=_read_int(reader, 1),
    )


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


class _KeyStream:
    """The RC4 key stream. Every packet starts it again, so it is kept and only extended."""

    def __init__(self, key: bytes, length: int) -> None:
        self._box = list(range(256))
        j = 0
        for i in range(256):
            j = (j + self._box[i] + key[i % len(key)]) & 0xFF
            self._box[i], self._box[j] = self._box[j], self._box[i]
        self._i = self._j = 0
        self._stream = bytearray()
        self._extend(length)

    def _extend(self, length: int) -> None:
        box, i, j = self._box, self._i, self._j
        while len(self._stream) < length:
            i = (i + 1) & 0xFF
            j = (j + box[i]) & 0xFF
            box[i], box[j] = box[j], box[i]
            self._stream.append(box[(box[i] + box[j]) & 0xFF])
        self._i, self._j = i, j

    def xor(self, data: bytes) -> bytes:
        self._extend(len(data))
        mixed = int.from_bytes(data, "little") ^ int.from_bytes(self._stream[: len(data)], "little")
        return mixed.to_bytes(len(data), "little")


_KEY_STREAM = _KeyStream(_RC4_KEY, 1024)


def unseal(packet: Packet) -> bytes:
    """The payload, decrypted and decompressed."""
    body = packet.raw_payload
    # No key exists yet at SYN, and NAT probes are the transport's own.
    if not body or packet.type == PacketType.SYN or packet.source.stream == _NAT_STREAM:
        return body
    if packet.source.stream == _SECURE_STREAM:
        body = _KEY_STREAM.xor(body)
    # The first byte is 0 for a stored body, anything else for one zlib stream.
    return _inflate(body[1:]) if body[0] else body[1:]


def _inflate(data: bytes) -> bytes:
    stream = zlib.decompressobj()
    try:
        plain = stream.decompress(data, _MAX_PAYLOAD + 1)
    except zlib.error as error:
        raise DecodeError(f"bad zlib data: {error}") from error
    if len(plain) > _MAX_PAYLOAD:
        raise DecodeError(f"payload decompresses to more than {_MAX_PAYLOAD} bytes")
    # Anything after the end of the stream is ignored, as the Go server does.
    if not stream.eof:
        raise DecodeError("unfinished zlib stream")
    return plain
