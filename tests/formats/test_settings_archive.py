import struct
import zlib
from hashlib import sha1
from pathlib import Path

import pytest

from acb.formats import BadArchive, cxb, scimitar
from acb.formats.settings_archive import build_settings_archive

SETTINGS = Path(__file__).parents[2] / "runtime" / "assets" / "gamesettings"
TREE_1_00 = "gamesettings_C50049_D50041_S6155"
TREE_1_05 = "gamesettings_C60257_D50041_S6155"


def stored(payload: bytes, pieces: int = 1) -> bytes:
    """A container of stored chunks, which nothing here writes but the client reads."""
    out = struct.pack("<IQHBI", len(payload), 0x1004FA9957FBAA33, 1, 2, 0x8000)
    step = max(1, (len(payload) + pieces - 1) // pieces)
    for start in range(0, len(payload), step):
        piece = payload[start : start + step]
        out += struct.pack("<BI", 0, len(piece)) + piece
    return out


def lcg(size: int) -> bytes:
    state = 12345
    out = bytearray()
    for _ in range(size):
        state = (state * 1103515245 + 12345) & 0x7FFFFFFF
        out.append((state >> 16) & 0xFF)
    return bytes(out)


def colliding_triples() -> bytes:
    """Strings of three bytes that the compressor's hash does not all tell apart."""
    groups: dict[int, list[bytes]] = {}
    for last in range(256):
        for first, second in ((65, 66), (65, 67), (1, 2)):
            key = first << 10 ^ second << 5 ^ last
            groups.setdefault((key * 0x9F5F >> 5) & 0x3FFF, []).append(bytes((first, second, last)))
    return b"".join(triple for group in groups.values() if len(group) > 1 for triple in group)


# `tail` starts with bytes that hash to 0, as the last two bytes of a chunk do.
_TAIL = bytes((74, 28, 7))

# Inputs that reach the compressor's limits, with the SHA-1 of what the Go server's `scimitar` made.
EDGES = {
    # The only long match lies behind more than 2048 positions with its hash.
    "chain": (
        b"xxxxABCDEFGH" + b"x" * 2100 + b"\nxxxxABCDEFGH",
        "d7332aeb9d0a116cc332848edea1ed38c7535376",
    ),
    # A repeat 8192 bytes back, one more than a distance can say.
    "far": (
        bytes(range(200, 240)) + bytes(byte & 127 for byte in lcg(8152)) + bytes(range(200, 240)),
        "1ffb8793343483f7e0a0e84e53ebb1b3deea3608",
    ),
    # Lengths on both sides of each extra length byte, and past the longest match.
    "lengths": (
        b"".join(b"z" * n + b"!" for n in (10, 11, 264, 265, 266, 520, 2100)),
        "195e48b4381f14b086efc22396837066992a42bd",
    ),
    "collisions": (
        b"".join(colliding_triples()[i * 7 % 1500 :][:5] for i in range(1200)),
        "e40790a3088bd67a7c34fe06d43a2607cbf5f4b4",
    ),
    # Two chunks of what does not compress.
    "noise": (lcg(40000), "c2a8f959f0308384b6f3fa5ef19b48a5c57152b4"),
    # The last two bytes repeat from far off, through the chain, and from near by.
    "tail": (
        _TAIL
        + bytes(range(128, 256)) * 2
        + bytes(range(100))
        + _TAIL[:2]
        + b"Z0123456789"
        + _TAIL[:2],
        "f98ae8bcf7ae9c1730c916819b2972bfccf5f269",
    ),
    # Two bytes that repeat at the farthest distance a short match can say.
    "reach": (
        b"\xfe\xff\x00"
        + bytes(range(253))
        + b"\xfe\xff\x01"
        + bytes(range(254, 0, -1))
        + b"\xfe\xff\x02",
        "6b597bbb8fcc67d2583b36161c88218f80451ff6",
    ),
}


@pytest.mark.parametrize(
    ("name", "size", "digest"),
    [
        (TREE_1_00, 33499, "aae1a90c17b767f47fb05fd3329c754fc001ee9f"),
        (TREE_1_05, 55360, "c728e5398b2736a54698d76b3b881afb90aa795b"),
    ],
)
def test_same_bytes_as_the_go_server(name: str, size: int, digest: str) -> None:
    data = build_settings_archive(SETTINGS / name)
    assert (len(data), sha1(data).hexdigest()) == (size, digest)


@pytest.mark.parametrize(("payload", "digest"), EDGES.values(), ids=EDGES.keys())
def test_the_compressor_chooses_as_the_go_one_does(payload: bytes, digest: str) -> None:
    packed = scimitar.pack(payload)
    assert sha1(packed).hexdigest() == digest
    assert scimitar.unpack(packed) == payload


def test_every_block_unpacks_to_its_document() -> None:
    folder = SETTINGS / TREE_1_00
    blocks = cxb.parse(build_settings_archive(folder))
    assert sorted(name for name, _ in blocks) == sorted(p.stem for p in folder.glob("*.xml"))
    for name, block in blocks:
        assert scimitar.unpack(block) == (folder / f"{name}.xml").read_bytes(), name


def test_blocks_the_reference_does_not_name_come_last_in_alphabetical_order(
    tmp_path: Path,
) -> None:
    for name in ("zebra", "globalparams", "apple", "communityinfo"):
        (tmp_path / f"{name}.xml").write_bytes(name.encode())
    (tmp_path / "notes.txt").write_bytes(b"not a block")
    (tmp_path / "folder.xml").mkdir()
    blocks = cxb.parse(build_settings_archive(tmp_path))
    assert [name for name, _ in blocks] == ["communityinfo", "globalparams", "apple", "zebra"]


def test_a_folder_without_documents_is_refused(tmp_path: Path) -> None:
    with pytest.raises(BadArchive):
        build_settings_archive(tmp_path)


@pytest.mark.parametrize(
    "payload",
    [
        b"",
        b"a",
        b"ab",
        b"abab",
        bytes(100_000),
        b'<Value value="1"/>\r\n' * 4000,
    ],
    ids=["empty", "one", "two", "repeat", "zeros", "text"],
)
def test_packed_data_unpacks_to_itself(payload: bytes) -> None:
    assert scimitar.unpack(scimitar.pack(payload)) == payload


def test_stored_chunks_unpack() -> None:
    payload = bytes(range(256)) * 20
    container = stored(payload, pieces=3)
    assert len(container) == 19 + 3 * 5 + len(payload)
    assert scimitar.unpack(container) == payload


def test_a_built_archive_parses_to_its_blocks() -> None:
    blocks = [("first", b"\x01\x02\x03"), ("second", b""), ("third", b"x" * 100)]
    assert cxb.parse(cxb.build(blocks)) == blocks
    assert cxb.parse(cxb.build([])) == []


@pytest.mark.parametrize(("name", "block"), [("x" * 32, b""), ("name", bytes(10_000_000))])
def test_a_block_that_does_not_fit_the_directory_is_not_built(name: str, block: bytes) -> None:
    with pytest.raises(ValueError, match="does not fit"):
        cxb.build([(name, block)])


def test_a_wrong_trailer_or_a_cut_archive_is_refused() -> None:
    data = cxb.build([("first", b"abc"), ("second", b"defgh")])
    for at in (0, 40, 2 * 40, 2 * 40 + 32, len(data) - 1):  # name, size, id, rest, block
        changed = bytearray(data)
        changed[at] ^= 1
        with pytest.raises(BadArchive):
            cxb.parse(bytes(changed))
    for length in range(len(data)):
        with pytest.raises(BadArchive):
            cxb.parse(data[:length])
    with pytest.raises(BadArchive):
        cxb.parse(data + b"\0")


@pytest.mark.parametrize("size", [b"-5", b"+5", b"abc", b"9999999", b" 5", b"\xb2"])
def test_a_size_that_is_not_a_length_is_refused(size: bytes) -> None:
    data = bytearray(cxb.build([("first", b"abcde")]))
    data[32:40] = size.ljust(8, b"\0")
    data[40:72] = bytes(32)
    data[40:72] = str(zlib.crc32(data)).encode().ljust(32, b"\0")
    with pytest.raises(BadArchive):
        cxb.parse(bytes(data))


def test_a_cut_container_is_refused() -> None:
    for container in (scimitar.pack(b"abcabcabc" * 50), stored(b"abcdef", pieces=2)):
        for length in range(len(container)):
            with pytest.raises(BadArchive):
                scimitar.unpack(container[:length])
        with pytest.raises(BadArchive):
            scimitar.unpack(container + b"\0")


def packed_chunk(stream: bytes, size: int, total: int | None = None, codec: int = 2) -> bytes:
    """A container of one compressed chunk that holds `stream`, with a correct checksum."""
    head = struct.pack(
        "<IQHBI", size if total is None else total, 0x1004FA9957FBAA33, 1, codec, 0x8000
    )
    return head + struct.pack("<BIII", 1, len(stream), size, zlib.adler32(stream, 0)) + stream


# Streams are a flag byte, read from its lowest bit, and then the bytes its tokens take.
@pytest.mark.parametrize(
    "container",
    [
        packed_chunk(b"", 4),  # no tokens
        packed_chunk(b"\x00", 4),  # a literal with no byte
        packed_chunk(b"\x03\x20\x00", 4),  # ends before the declared length
        packed_chunk(b"\x00ab", 1),  # a literal past the declared length
        packed_chunk(b"\x01\x00", 4),  # a short match before the start
        packed_chunk(b"\x06a\x21\x00", 2),  # a long match past the declared length
        packed_chunk(b"\x06a\x01\x00" + bytes(1000), 0x8000),  # a length that never ends
        packed_chunk(b"\x06a\x20\x00", 1, codec=0),  # a codec that is not the LZSS
        packed_chunk(b"\x06a\x20\x00", 1, total=2),  # less than the total
        packed_chunk(b"\x06a\x20\x00", 1, total=0xFFFFFFFF),
        packed_chunk(b"\x06a\x20\x00", 0xFFFFFFFF),  # a chunk larger than any
    ],
)
def test_a_damaged_compressed_chunk_is_refused(container: bytes) -> None:
    with pytest.raises(BadArchive):
        scimitar.unpack(container)


def test_the_hand_written_stream_is_a_good_one() -> None:
    assert scimitar.unpack(packed_chunk(b"\x06a\x20\x00", 1)) == b"a"


def test_a_wrong_checksum_or_magic_is_refused() -> None:
    good = scimitar.pack(b"abcdef")
    for at in (4, 28, len(good) - 3):  # magic, checksum, payload
        changed = bytearray(good)
        changed[at] ^= 1
        with pytest.raises(BadArchive):
            scimitar.unpack(bytes(changed))
