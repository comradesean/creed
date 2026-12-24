"""Packet encoding and sealing, the other direction of test_packet.py."""

from typing import TYPE_CHECKING

import pytest

from acb.prudp import (
    FRAGMENT_SIZE,
    Flag,
    PacketType,
    VPort,
    checksum_matches,
    encode_packet,
    rc4,
    split,
    unseal,
)
from acb.wire import EncodeError

if TYPE_CHECKING:
    from conftest import Replayed

SECURE = 3
NAT = 5
PAYLOAD = b"a plain payload"
KINDS = [
    PacketType.SYN,
    PacketType.CONNECT,
    PacketType.DATA,
    PacketType.PING,
    PacketType.DISCONNECT,
]


def stored(source: VPort, raw_payload: bytes) -> bool:
    """Whether a DATA payload travelled uncompressed."""
    if not raw_payload or source.stream == NAT:
        return True
    body = rc4(b"CD&ML", raw_payload) if source.stream == SECURE else raw_payload
    return body[0] == 0


def test_captured_stored_packets_encode_to_the_same_bytes(
    captured_files: list["Replayed"],
) -> None:
    """Every DATA packet, both directions, whose payload is stored."""
    checked = 0
    different = []  # places only: the packets themselves are private
    for replayed in captured_files:
        for index, record in enumerate(replayed.file.records):
            for packet, raw in split(record.data):
                if packet.type != PacketType.DATA:
                    continue
                if not stored(packet.source, packet.raw_payload):
                    continue
                encoded = encode_packet(
                    packet.source,
                    packet.dest,
                    packet.type,
                    packet.flags,
                    session_id=packet.session_id,
                    signature=packet.signature,
                    sequence=packet.sequence,
                    part=packet.part,
                    payload=unseal(packet),
                )
                checked += 1
                if encoded != raw:
                    different.append((replayed.path.name, index, record.direction.name))
    assert checked
    assert len(different) == 0, different[:10]


@pytest.mark.parametrize("stream", [SECURE, NAT])
@pytest.mark.parametrize("kind", KINDS)
def test_round_trip(kind: PacketType, stream: int) -> None:
    handshake = kind in (PacketType.SYN, PacketType.CONNECT)
    source, dest = VPort(stream, 15), VPort(stream, 1)
    flags = Flag.RELIABLE | Flag.NEED_ACK | Flag.HAS_SIZE
    raw = encode_packet(
        source,
        dest,
        kind,
        flags,
        session_id=0x42,
        signature=0xDEADBEEF,
        sequence=0xFFFF,
        connection_signature=0x12345678 if handshake else 0,
        part=255 if kind == PacketType.DATA else 0,
        payload=PAYLOAD,
    )
    [(packet, own)] = split(raw)
    assert own == raw
    assert (packet.source, packet.dest, packet.type, packet.flags) == (source, dest, kind, flags)
    assert (packet.session_id, packet.signature, packet.sequence) == (0x42, 0xDEADBEEF, 0xFFFF)
    assert packet.connection_signature == (0x12345678 if handshake else 0)
    assert packet.part == (255 if kind == PacketType.DATA else 0)
    assert unseal(packet) == PAYLOAD
    assert checksum_matches(raw)
    if kind == PacketType.SYN or stream == NAT:
        assert packet.raw_payload == PAYLOAD
    else:
        assert packet.raw_payload == rc4(b"CD&ML", b"\x00" + PAYLOAD)


def test_an_unencrypted_stream_is_sealed_but_not_encrypted() -> None:
    raw = encode_packet(VPort(1, 1), VPort(1, 1), PacketType.DATA, Flag.HAS_SIZE, payload=PAYLOAD)
    [(packet, _)] = split(raw)
    assert packet.raw_payload == b"\x00" + PAYLOAD


def test_an_empty_payload_stays_empty() -> None:
    raw = encode_packet(VPort(SECURE, 1), VPort(SECURE, 15), PacketType.DATA, Flag.ACK)
    [(packet, _)] = split(raw)
    assert packet.raw_payload == b""


def test_a_changed_byte_does_not_match_the_checksum() -> None:
    raw = encode_packet(VPort(SECURE, 1), VPort(SECURE, 15), PacketType.PING, Flag.HAS_SIZE)
    assert checksum_matches(raw)
    assert not checksum_matches(raw[:-1] + bytes([raw[-1] ^ 1]))
    assert not checksum_matches(b"")


def test_two_packets_in_one_datagram_need_a_size() -> None:
    def data(flags: Flag, sequence: int) -> bytes:
        return encode_packet(
            VPort(SECURE, 15),
            VPort(SECURE, 1),
            PacketType.DATA,
            flags,
            sequence=sequence,
            payload=PAYLOAD,
        )

    parts = [data(Flag.HAS_SIZE, 1), data(Flag(0), 2)]  # the last may do without
    found = list(split(b"".join(parts)))
    assert [raw for _, raw in found] == parts
    assert [(packet.sequence, unseal(packet)) for packet, _ in found] == [
        (1, PAYLOAD),
        (2, PAYLOAD),
    ]


@pytest.mark.parametrize(
    "bad",
    [
        {"sequence": 0x10000},
        {"part": 256},
        {"signature": -1},
        {"session_id": 256},
        {"connection_signature": 1 << 32},
    ],
)
def test_a_number_that_does_not_fit_is_an_encode_error(bad: dict[str, int]) -> None:
    with pytest.raises(EncodeError):
        encode_packet(VPort(SECURE, 1), VPort(SECURE, 15), PacketType.DATA, Flag.ACK, **bad)


@pytest.mark.parametrize("vport", [VPort(16, 0), VPort(0, 16), VPort(-1, 0)])
def test_a_virtual_port_that_does_not_fit_is_an_encode_error(vport: VPort) -> None:
    with pytest.raises(EncodeError):
        vport.to_byte()


def test_vport_to_byte() -> None:
    assert VPort(SECURE, 15).to_byte() == 0x3F
    assert VPort(NAT, 1).to_byte() == 0x51


def test_a_payload_above_the_games_fragment_size_is_an_encode_error() -> None:
    def data(length: int) -> bytes:
        return encode_packet(
            VPort(SECURE, 1),
            VPort(SECURE, 15),
            PacketType.DATA,
            Flag.HAS_SIZE,
            payload=bytes(length),
        )

    assert FRAGMENT_SIZE == 963
    [(packet, _)] = split(data(FRAGMENT_SIZE))
    assert unseal(packet) == bytes(FRAGMENT_SIZE)
    with pytest.raises(EncodeError, match="964 bytes"):
        data(FRAGMENT_SIZE + 1)


def test_rc4() -> None:
    """A published test vector, and the cipher is its own inverse."""
    sealed = rc4(b"Key", b"Plaintext")
    assert sealed == bytes.fromhex("bbf316e8d940af0ad3")
    assert rc4(b"Key", sealed) == b"Plaintext"
    assert rc4(b"Key", b"") == b""
