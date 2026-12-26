"""Packet decoding, checksum and unsealing, ported from the Go server's prudp_test.go."""

import struct
import zlib

import pytest

from acb.prudp import MAX_INFLATED, Flag, Packet, PacketType, VPort, checksum, split, unseal
from acb.wire import DecodeError

SECURE = 3
NAT = 5
CLIENT = 0x3F  # secure stream, port 15
SERVER = 0x31


def rc4(data: bytes) -> bytes:
    """A second, textbook RC4, so the one under test is not checking itself."""
    key = b"CD&ML"
    box = list(range(256))
    j = 0
    for i in range(256):
        j = (j + box[i] + key[i % len(key)]) % 256
        box[i], box[j] = box[j], box[i]
    out = bytearray()
    i = j = 0
    for byte in data:
        i = (i + 1) % 256
        j = (j + box[i]) % 256
        box[i], box[j] = box[j], box[i]
        out.append(byte ^ box[(box[i] + box[j]) % 256])
    return bytes(out)


def build(
    kind: PacketType,
    payload: bytes = b"",
    *,
    flags: Flag = Flag.HAS_SIZE,
    source: int = CLIENT,
    dest: int = SERVER,
    session_id: int = 0,
    signature: int = 0,
    sequence: int = 0,
    connection_signature: int = 0,
    part: int = 0,
) -> bytes:
    """One datagram holding one packet, with `payload` exactly as it travels."""
    data = struct.pack("<BBBBIH", source, dest, kind | flags << 3, session_id, signature, sequence)
    if kind in (PacketType.SYN, PacketType.CONNECT):
        data += struct.pack("<I", connection_signature)
    if kind == PacketType.DATA:
        data += bytes([part])
    if flags & Flag.HAS_SIZE:
        data += struct.pack("<H", len(payload))
    data += payload
    return data + bytes([checksum(data)])


def one(datagram: bytes) -> Packet:
    packets = list(split(datagram))
    assert len(packets) == 1
    assert packets[0][1] == datagram
    return packets[0][0]


def test_checksum_base() -> None:
    assert sum(b"HgBfd54p") & 0xFF == 0x94
    assert checksum(bytes([CLIENT])) == (CLIENT + 0x94) & 0xFF
    for stream in (1, 2, NAT, 8):
        assert checksum(bytes([stream << 4])) == stream << 4


@pytest.mark.parametrize(
    "packet", ["3f3120000000000000000000000024", "3e3120000000000000000000000023"]
)
def test_checksum_of_what_the_console_sent(packet: str) -> None:
    """realSyn and realSynTracking of the Go server's handshake_test.go: captured packets."""
    raw = bytes.fromhex(packet)
    assert checksum(raw[:-1]) == raw[-1]


def test_checksum_sums_words_then_the_bytes_left_over() -> None:
    for tail in (b"", b"\x05", b"\x05\x06", b"\x05\x06\x07"):
        words = struct.pack("<II", 0x04030211, 0xFFFFFFFF)
        total = (0x04030211 + 0xFFFFFFFF) % 2**32
        folded = sum(total.to_bytes(4, "little"))
        assert checksum(words + tail) == (folded + sum(tail)) & 0xFF
    assert checksum(b"") == 0


def test_checksum_detects_corruption() -> None:
    raw = build(PacketType.DATA, b"\x01\x02\x03\x04\x05")
    corrupt = bytearray(raw)
    corrupt[5] += 1
    packet = one(bytes(corrupt))
    assert packet.checksum != checksum(bytes(corrupt[:-1]))


def test_checksum_is_blind_to_a_zero_ff_swap() -> None:
    """Quazal's design, kept because the client computes the same value."""
    raw = build(PacketType.DATA, b"\x01\x02\x03\x04\x05")
    assert raw[5] == 0
    swapped = raw[:5] + b"\xff" + raw[6:]
    assert checksum(swapped[:-1]) == checksum(raw[:-1])


def test_vport() -> None:
    assert VPort.from_byte(0x3F) == VPort(SECURE, 15)
    assert VPort.from_byte(0x3E) == VPort(SECURE, 14)
    assert VPort.from_byte(0x51) == VPort(NAT, 1)
    assert VPort.from_byte(0x60) == VPort(6, 0)


def test_flags() -> None:
    flags = Flag.ACK | Flag.HAS_SIZE
    assert Flag.ACK in flags
    assert Flag.HAS_SIZE in flags
    assert Flag.RELIABLE not in flags
    assert [int(f) for f in (Flag.ACK, Flag.RELIABLE, Flag.NEED_ACK, Flag.HAS_SIZE, Flag.V)] == [
        1,
        2,
        4,
        8,
        16,
    ]


def test_packet_types() -> None:
    names = ["SYN", "CONNECT", "DATA", "DISCONNECT", "PING", "USER", "ROUTE", "RAW"]
    assert [(t.name, int(t)) for t in PacketType] == [(n, i) for i, n in enumerate(names)]


def test_a_syn_is_read_whole() -> None:
    raw = build(PacketType.SYN, flags=Flag.NEED_ACK, connection_signature=0x12345678)
    packet = one(raw)
    assert packet == Packet(
        source=VPort(SECURE, 15),
        dest=VPort(SECURE, 1),
        type=PacketType.SYN,
        flags=Flag.NEED_ACK,
        session_id=0,
        signature=0,
        sequence=0,
        connection_signature=0x12345678,
        part=0,
        raw_payload=b"",
        checksum=raw[-1],
    )
    assert packet.checksum == checksum(raw[:-1])
    assert unseal(packet) == b""


def test_data_encrypted_and_compressed() -> None:
    payload = b"RMC payload that compresses well. " * 8
    sealed = rc4(b"\x02" + zlib.compress(payload))
    flags = Flag.RELIABLE | Flag.NEED_ACK | Flag.HAS_SIZE
    packet = one(
        build(
            PacketType.DATA,
            sealed,
            flags=flags,
            session_id=0x42,
            signature=0xDEADBEEF,
            sequence=7,
            part=3,
        )
    )
    assert (packet.session_id, packet.signature, packet.sequence) == (0x42, 0xDEADBEEF, 7)
    assert (packet.flags, packet.part, packet.connection_signature) == (flags, 3, 0)
    assert packet.raw_payload == sealed
    assert unseal(packet) == payload


def test_data_uncompressed() -> None:
    packet = one(build(PacketType.DATA, rc4(b"\x00\x01\x02\x03\x04")))
    assert unseal(packet) == b"\x01\x02\x03\x04"


def test_payloads_of_any_size_are_decrypted() -> None:
    payload = bytes(range(256)) * 256
    for length in (0xFFFF - 1, 10, 5000):  # the first is all that a size field can say
        packet = one(build(PacketType.DATA, rc4(b"\x00" + payload[:length])))
        assert unseal(packet) == payload[:length]


def test_a_payload_too_long_to_decrypt_is_a_decode_error() -> None:
    """No datagram is as long, but a capture file could claim one."""
    packet = one(build(PacketType.DATA, bytes(0x10000), flags=Flag(0)))
    with pytest.raises(DecodeError, match="65536 bytes"):
        unseal(packet)


def test_an_unencrypted_stream_is_still_decompressed() -> None:
    sealed = b"\x01" + zlib.compress(b"hello")
    packet = one(build(PacketType.DATA, sealed, source=0x11, dest=0x11))
    assert unseal(packet) == b"hello"


def test_connect_payload_is_unsealed() -> None:
    packet = one(build(PacketType.CONNECT, rc4(b"\x00ticket")))
    assert unseal(packet) == b"ticket"


def test_syn_payload_is_not_transformed() -> None:
    assert unseal(one(build(PacketType.SYN, b"plaintext"))) == b"plaintext"


def test_nat_stream_is_not_transformed() -> None:
    packet = one(build(PacketType.DATA, b"probe", source=0x51, dest=0x51))
    assert unseal(packet) == b"probe"


def test_two_packets_in_one_datagram() -> None:
    parts = [build(PacketType.DATA, rc4(bytes([0, i])), sequence=i) for i in range(3)]
    found = list(split(b"".join(parts)))
    assert [raw for _, raw in found] == parts
    assert [packet.sequence for packet, _ in found] == [0, 1, 2]
    assert [unseal(packet) for packet, _ in found] == [b"\x00", b"\x01", b"\x02"]
    assert list(split(b"")) == []


def test_payload_without_a_size_runs_to_the_checksum() -> None:
    packet = one(build(PacketType.DATA, rc4(b"\x00\xaa\xbb\xcc"), flags=Flag(0)))
    assert unseal(packet) == b"\xaa\xbb\xcc"


@pytest.mark.parametrize("kind", [PacketType.SYN, PacketType.DATA])
def test_a_cut_packet_is_a_decode_error(kind: PacketType) -> None:
    raw = build(kind, b"abc")
    for length in range(1, len(raw)):
        with pytest.raises(DecodeError):
            list(split(raw[:length]))


def test_the_packets_before_a_bad_one_are_kept() -> None:
    """As the Go server keeps them."""
    raw = build(PacketType.PING)
    packets = split(raw + raw + raw[:-1])
    assert [next(packets)[1], next(packets)[1]] == [raw, raw]
    with pytest.raises(DecodeError):
        next(packets)


@pytest.mark.parametrize(
    "body",
    [
        b"\x01",
        b"\x01not zlib",
        b"\x01" + zlib.compress(b"cut short" * 20)[:-5],
    ],
)
def test_bad_compressed_data_is_a_decode_error(body: bytes) -> None:
    packet = one(build(PacketType.DATA, rc4(body)))
    with pytest.raises(DecodeError):
        unseal(packet)


def test_data_after_the_zlib_stream_is_ignored() -> None:
    packet = one(build(PacketType.DATA, rc4(b"\x01" + zlib.compress(b"whole") + b"extra")))
    assert unseal(packet) == b"whole"


def test_decompressed_output_is_limited() -> None:
    assert MAX_INFLATED == 8192
    fits = one(build(PacketType.DATA, rc4(b"\x01" + zlib.compress(bytes(MAX_INFLATED)))))
    assert unseal(fits) == bytes(MAX_INFLATED)
    over = one(build(PacketType.DATA, rc4(b"\x01" + zlib.compress(bytes(MAX_INFLATED + 1)))))
    with pytest.raises(DecodeError, match="more than 8192 bytes"):
        unseal(over)


def test_a_bomb_is_not_inflated(monkeypatch: pytest.MonkeyPatch) -> None:
    bomb = one(build(PacketType.DATA, rc4(b"\x01" + zlib.compress(bytes(1 << 20), 9))))
    assert len(bomb.raw_payload) < 1100
    inflated = []

    class Watched:
        def __init__(self) -> None:
            self._stream = zlib_decompressobj()

        def decompress(self, data: bytes, limit: int = 0) -> bytes:
            plain = self._stream.decompress(data, limit)
            inflated.append(len(plain))
            return plain

    zlib_decompressobj = zlib.decompressobj
    monkeypatch.setattr(zlib, "decompressobj", Watched)
    with pytest.raises(DecodeError, match="more than 8192 bytes"):
        unseal(bomb)
    assert inflated == [MAX_INFLATED + 1]
