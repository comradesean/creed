"""The compressed container that wraps each block of the settings archive.

The format is the engine's: other compiled assets and the game's save data use it too. Little
endian, a header and then chunks until the total is reached:

    u32  total uncompressed size
    u64  magic 0x1004FA9957FBAA33
    u16  version, 1
    u8   codec
    u32  largest uncompressed chunk size, 0x8000, which the client allocates to decode into

A chunk starts with a flag byte, and ReadChunkHeader at 0x1074cf4 branches on it:

    flag != 0:  u32 compressed size, u32 uncompressed size, u32 checksum, data
    flag == 0:  u32 size, data

A stored chunk (flag 0) has no checksum on the wire; the client makes up a zero and copies the
bytes through (0x1078e48). The checksum of a compressed one is Adler-32 over the compressed bytes,
started from 0 and not from the usual 1 (0x1075728 calls 0x10c6e9c with r3 = 0). The client's
normal path does not check it. A branch behind a thread-local at 0x1078d78 passes it to a job
descriptor; the variable is in .tbss, and when it is 2 and what the job does are not known.

The codec byte indexes a table of four at 0x2351280, built at 0x107e4f8, with no bounds check.
0 and 1 are LZO1X (both decompress at 0x10c4b70) and 3 is a stub that writes nothing. The archive
uses 2, which the engine's own table calls LZO2A. It is no LZO: the routine at 0x10c6b48 is an
LZSS, and the only codec here.

The LZSS stream is flag bits, read from the lowest, mixed with data bytes. The next flag byte is
taken from wherever the reader is when the current one runs out.

    0       a literal byte
    1 0     two bits of length - 2 (2 to 5), then a byte D: copy from D + 1 back
    1 1     two bytes b0 b1: the distance is (b0 & 0x1f) | b1 << 5, and L is b0 >> 5.
            L != 0: the length is L + 2 (3 to 9).
            L == 0: the length is 9, plus 255 for each following 0x00, plus the first other byte.
            A distance of 0 ends the stream: the bytes 20 00.

Which of the valid streams `pack` writes follows the game's own compressor choice for choice, as
ported in the Go server's `lzss_compress.go`, so that a rebuilt archive matches byte for byte. That
code comes from an earlier project of this server's author, for the game's save data.
"""

import struct
import zlib

from acb.formats import BadArchive

_MAGIC = 0x1004FA9957FBAA33
_HEADER = struct.Struct("<IQHBI")
_VERSION = 1
_LZSS = 2
_CHUNK_SIZE = 0x8000
_STORED = struct.Struct("<I")
_COMPRESSED = struct.Struct("<III")
#: A block of the archive is under 1 MiB. This bounds what a damaged one can make us allocate.
_MAX_TOTAL = 1 << 26

# The compressor's limits.
_PREFIX = 2  # zero bytes put before the data; no match may start in them
_MIN_MATCH = 2
_MAX_MATCH = 2048
#: 8191 and not 8192, which would be written as the distance 0 that ends the stream.
_MAX_DISTANCE = 8191
_CHAIN_DEPTH = 2048  # most positions with one hash that are looked at
_SHORT_DISTANCE = 256
_SHORT_LENGTH = 5


class _Matcher:
    """Finds the match that the game's compressor would find.

    It walks a chain of earlier positions with the same hash of three bytes, nearest first, and
    keeps each one that is longer than the best so far. So its result is the longest match among
    the last `_CHAIN_DEPTH` of them, and the nearest of that length. `bytes.rfind` finds the same
    one without the walk: a match of three bytes or more has the same hash by definition.
    """

    def __init__(self, data: bytes) -> None:
        self._data = data
        self._chains: dict[int, list[int]] = {}  # hash -> the positions with it, ascending
        self._inserted = 0

    def _hash(self, at: int) -> int:
        data = self._data
        if at + 2 >= len(data):
            return 0
        key = data[at] << 10 ^ data[at + 1] << 5 ^ data[at + 2]
        return (key * 0x9F5F >> 5) & 0x3FFF

    def _extend(self, earlier: int, at: int, length: int, limit: int) -> int:
        data = self._data
        while length < limit and data[earlier + length] == data[at + length]:
            length += 1
        return length

    def find(self, at: int) -> tuple[int, int]:
        """The length and distance of the match at `at`, or (0, 0). `at` must not go back."""
        data = self._data
        size = len(data)
        for position in range(self._inserted, min(at, size - 2)):
            self._chains.setdefault(self._hash(position), []).append(position)
        self._inserted = max(self._inserted, at)
        limit = min(_MAX_MATCH, size - at)
        if limit < _MIN_MATCH:
            return 0, 0

        key = self._hash(at)
        chain = self._chains.get(key, [])
        oldest = max(_PREFIX, at - _MAX_DISTANCE)
        if len(chain) >= _CHAIN_DEPTH:
            oldest = max(oldest, chain[-_CHAIN_DEPTH])

        length, distance = 0, 0
        wanted = 3
        while wanted <= limit:
            earlier = data.rfind(data[at : at + wanted], oldest, at + wanted - 1)
            if earlier < 0:
                break
            length = self._extend(earlier, at, wanted, limit)
            distance = at - earlier
            wanted = length + 1
        if length:
            return length, distance

        pair = data[at : at + 2]
        if at + 2 == size:
            # The last two bytes of a chunk hash to 0, so their chain holds the positions that
            # hash to 0, however far back. Anywhere else it cannot hold a match of only two
            # bytes: no two triples that start with the same two bytes have the same hash.
            end = at + 1
            while (earlier := data.rfind(pair, oldest, end)) >= 0:
                if self._hash(earlier) == 0:
                    return 2, at - earlier
                end = earlier + 1

        # The chain has nothing: take the nearest repeat of two bytes a short match can reach.
        earlier = data.rfind(pair, max(_PREFIX, at - _SHORT_DISTANCE), at + 1)
        if earlier < 0:
            return 0, 0
        return self._extend(earlier, at, 2, limit), at - earlier


class _Writer:
    """Writes flag bits, from the lowest, between the data bytes."""

    def __init__(self) -> None:
        self.out = bytearray()
        self._flags_at = 0
        self._count = 0

    def bit(self, value: int) -> None:
        # The flag byte takes its place when its first bit comes: the reader fetches it then.
        if not self._count:
            self._flags_at = len(self.out)
            self.out.append(0)
        self.out[self._flags_at] |= value << self._count
        self._count = (self._count + 1) % 8


def _is_short(length: int, distance: int) -> bool:
    return _MIN_MATCH <= length <= _SHORT_LENGTH and distance <= _SHORT_DISTANCE


def _cost(length: int, distance: int) -> int:
    """The bits a match takes; a literal takes nine."""
    if _is_short(length, distance):
        return 12
    if length < 10:
        return 18
    return 18 + (length - 9 + 254) // 255 * 8


def _compress(piece: bytes) -> bytes:
    data = bytes(_PREFIX) + piece
    matcher = _Matcher(data)
    writer = _Writer()
    out = writer.out
    at = _PREFIX
    while at < len(data):
        length, distance = matcher.find(at)
        if at == _PREFIX:
            length = 0  # there is nothing behind the first byte

        # Lazy matching: write a literal if the next byte starts a longer match. How much longer
        # it must be depends on which of the two needs the longer token.
        if length >= _MIN_MATCH and at + 1 < len(data):
            next_length, next_distance = matcher.find(at + 1)
            short = _is_short(length, distance)
            next_short = _is_short(next_length, next_distance)
            margin = 2 if short else 1
            if short and not next_short and next_length >= _MIN_MATCH:
                margin += 2
            if next_short and not short:
                margin -= 1
            margin = max(margin, 1)
            if short and next_short:
                margin = 1
            if next_length >= length + margin:
                length = 0

        # And literals if the match does not pay.
        if length >= _MIN_MATCH and _cost(length, distance) >= 9 * length:
            length = 0

        if length < _MIN_MATCH:
            writer.bit(0)
            out.append(data[at])
            at += 1
            continue

        writer.bit(1)
        if _is_short(length, distance):
            writer.bit(0)
            writer.bit((length - 2) & 1)
            writer.bit((length - 2) >> 1)
            out.append(distance - 1)
        else:
            writer.bit(1)
            if length < 10:
                out.append((length - 2) << 5 | distance & 0x1F)
                out.append(distance >> 5)
            else:
                out.append(distance & 0x1F)
                out.append(distance >> 5)
                # The last byte must not be 0, which the reader takes for another 255.
                zeros, last = divmod(length - 10, 255)
                out += bytes(zeros)
                out.append(last + 1)
        at += length

    # The end: a long match with the distance 0.
    writer.bit(1)
    writer.bit(1)
    out += b"\x20\x00"
    return bytes(out)


def pack(document: bytes) -> bytes:
    """The container of `document`, compressed as the game compresses its own."""
    out = bytearray(_HEADER.pack(len(document), _MAGIC, _VERSION, _LZSS, _CHUNK_SIZE))
    for start in range(0, len(document), _CHUNK_SIZE):
        piece = document[start : start + _CHUNK_SIZE]
        packed = _compress(piece)
        out.append(1)
        out += _COMPRESSED.pack(len(packed), len(piece), zlib.adler32(packed, 0))
        out += packed
    return bytes(out)


def _decompress(stream: bytes, size: int) -> bytes:
    """Expands one chunk, which must come to `size` bytes."""
    out = bytearray()
    at = 0
    flags = 0
    left = 0

    def byte() -> int:
        nonlocal at
        if at >= len(stream):
            raise BadArchive("a compressed chunk ends too early")
        at += 1
        return stream[at - 1]

    def bit() -> int:
        nonlocal flags, left
        if not left:
            flags, left = byte(), 8
        value = flags & 1
        flags >>= 1
        left -= 1
        return value

    while True:
        if not bit():
            if len(out) >= size:
                raise BadArchive("a literal passes the size of the chunk")
            out.append(byte())
            continue
        if not bit():
            length = 2 + (bit() | bit() << 1)
            distance = byte() + 1
        else:
            first, second = byte(), byte()
            distance = first & 0x1F | second << 5
            if not distance:
                break
            if first >> 5:
                length = 2 + (first >> 5)
            else:
                length = 9
                while not (more := byte()) and length <= size:
                    length += 255
                length += more
        if distance > len(out):
            raise BadArchive("a match starts before the chunk")
        if len(out) + length > size:
            raise BadArchive("a match passes the size of the chunk")
        # A length over the distance repeats what the match itself writes.
        repeated = out[-distance:]
        out += (repeated * (length // distance + 1))[:length]

    if len(out) != size:
        raise BadArchive("a compressed chunk does not have its declared size")
    return bytes(out)


def unpack(data: bytes) -> bytes:
    """The document in a container, with stored or compressed chunks."""
    if len(data) < _HEADER.size:
        raise BadArchive("too short for a container")
    total, magic, _version, codec, _chunk_size = _HEADER.unpack_from(data)
    if magic != _MAGIC:
        raise BadArchive("not a container")
    if total > _MAX_TOTAL:
        raise BadArchive(f"a container of {total} bytes is larger than any block")

    out = bytearray()
    at = _HEADER.size
    while len(out) < total:
        if at >= len(data):
            raise BadArchive("the container ends before its last chunk")
        flag = data[at]
        head = _COMPRESSED if flag else _STORED
        if at + 1 + head.size > len(data):
            raise BadArchive("a chunk header is cut off")
        fields = head.unpack_from(data, at + 1)
        length = fields[0]
        at += 1 + head.size
        piece = data[at : at + length]
        if len(piece) != length:
            raise BadArchive("a chunk is cut off")
        at += length

        if not flag:
            out += piece
            continue
        _, size, checksum = fields
        if codec != _LZSS:
            raise BadArchive(f"codec {codec} is not supported")
        if size > _CHUNK_SIZE:
            raise BadArchive(f"a chunk of {size} bytes is larger than the game makes")
        if zlib.adler32(piece, 0) != checksum:
            raise BadArchive("the checksum of a chunk is wrong")
        out += _decompress(piece, size)

    if len(out) != total or at != len(data):
        raise BadArchive("the chunks do not add up to the container")
    return bytes(out)
