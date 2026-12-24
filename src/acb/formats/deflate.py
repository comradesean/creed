"""Byte-exact stock zlib compression, at the default window, memory level and strategy.

This is a port to Python of the deflate algorithm of zlib, by Jean-loup Gailly and Mark Adler
(https://zlib.net/). It is an altered version and not the original software. The reference for it
was `zlibexact`, the Go translation of zlib in `internal/zlibexact`. zlib's licence is in
`deflate.LICENSE`, next to this file.

The point is not a valid stream but the very bytes that stock zlib writes, so that a rebuilt
archive matches an original one. Every choice that shows in the output follows zlib, including
those that compress worse than they could. Python's `zlib` module may be another implementation
(`zlib-ng`), so it cannot be used for this.
"""

import struct
import zlib
from bisect import bisect_right
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from typing import NamedTuple

_WINDOW_SIZE = 32768
_WINDOW_MASK = _WINDOW_SIZE - 1
_HASH_MASK = 0x7FFF
_MIN_MATCH = 3
_MAX_MATCH = 258
_MIN_LOOKAHEAD = _MAX_MATCH + _MIN_MATCH + 1
_MAX_DISTANCE = _WINDOW_SIZE - _MIN_LOOKAHEAD
_TOO_FAR = 4096  # a match of the minimum length from further back than this is not used
_BLOCK_SYMBOLS = 16383


class _Config(NamedTuple):
    """How hard one compression level searches."""

    good_length: int  # a previous match this long shortens the next search
    max_lazy: int  # lazy levels: no search after a match this long; fast ones: no inserts
    nice_length: int  # a match this long ends the search
    max_chain: int  # most candidates tried


_CONFIGS = {
    1: _Config(4, 4, 8, 4),
    2: _Config(4, 5, 16, 8),
    3: _Config(4, 6, 32, 32),
    4: _Config(4, 4, 16, 16),
    5: _Config(8, 16, 32, 32),
    6: _Config(8, 16, 128, 128),
    7: _Config(8, 32, 128, 256),
    8: _Config(32, 128, 258, 1024),
    9: _Config(32, 258, 258, 4096),
}
_FIRST_LAZY_LEVEL = 4
_STREAM_HEADERS = {
    1: b"\x78\x01",
    2: b"\x78\x5e",
    3: b"\x78\x5e",
    4: b"\x78\x5e",
    5: b"\x78\x5e",
    6: b"\x78\x9c",
    7: b"\x78\xda",
    8: b"\x78\xda",
    9: b"\x78\xda",
}

# The alphabets of the deflate format (RFC 1951).
_END_OF_BLOCK = 256
_FIRST_LENGTH_CODE = 257
_LITERAL_CODES = 286
_DISTANCE_CODES = 30
_LENGTH_CODES = 19
_MAX_CODE_BITS = 15
_MAX_LENGTH_CODE_BITS = 7
_REPEAT_PREVIOUS = 16
_REPEAT_ZERO_SHORT = 17
_REPEAT_ZERO_LONG = 18

_LENGTH_EXTRA_BITS = [0] * 8 + [bits for bits in range(1, 6) for _ in range(4)] + [0]
_DISTANCE_EXTRA_BITS = [0] * 4 + [bits for bits in range(1, 14) for _ in range(2)]
_REPEAT_EXTRA_BITS = [0] * 16 + [2, 3, 7]
_LENGTH_CODE_ORDER = [16, 17, 18, 0, 8, 7, 9, 6, 10, 5, 11, 4, 12, 3, 13, 2, 14, 1, 15]


def _length_tables() -> tuple[list[int], list[int]]:
    """The first length of each length code, and the code of each length (both less 3)."""
    bases = []
    codes = [0] * 256
    length = 0
    for code in range(28):
        bases.append(length)
        for _ in range(1 << _LENGTH_EXTRA_BITS[code]):
            codes[length] = code
            length += 1
    codes[255] = 28  # the longest match has its own code, with no extra bits
    bases.append(0)
    return bases, codes


def _distance_bases() -> list[int]:
    """The first distance (less 1) of each distance code."""
    bases = []
    distance = 0
    for bits in _DISTANCE_EXTRA_BITS:
        bases.append(distance)
        distance += 1 << bits
    return bases


_LENGTH_BASES, _LENGTH_CODE_OF = _length_tables()
_DISTANCE_BASES = _distance_bases()
_DISTANCE_CODE_OF = [bisect_right(_DISTANCE_BASES, d) - 1 for d in range(_WINDOW_SIZE)]

# A literal is (0, byte); a match is (distance, length - 3).
_Symbol = tuple[int, int]


@dataclass(frozen=True)
class _Block:
    """The symbols that go into one deflate block, and the input they stand for."""

    start: int
    end: int
    symbols: list[_Symbol]
    can_store: bool  # the input is still in the window, so it may be written uncompressed
    last: bool


class _Matcher:
    """Turns the input into blocks of literals and matches, as zlib's window does.

    Positions count from the start of the input. `_base` is where zlib's window begins and
    `_filled` is how much of the input has been read into it. Both decide which matches can be
    found, so they are followed even though the whole input is in memory.
    """

    def __init__(self, data: bytes, level: int) -> None:
        self._data = data
        self._config = _CONFIGS[level]
        self._lazy = level >= _FIRST_LAZY_LEVEL
        self._heads: dict[int, int] = {}  # hash of three bytes -> last position with it
        self._previous = [-1] * _WINDOW_SIZE  # position -> the one before with the same hash
        self._base = 0
        self._filled = 0
        self._position = 0
        self._block_start = 0
        self._symbols: list[_Symbol] = []

    def blocks(self) -> Iterator[_Block]:
        return self._match_lazily() if self._lazy else self._match_greedily()

    def _match_greedily(self) -> Iterator[_Block]:
        """Levels 1 to 3: take each match as soon as it is found."""
        data, config = self._data, self._config
        while self._refill():
            candidate = self._insert_current()
            position = self._position
            length, start = _MIN_MATCH - 1, -1
            if self._reachable(candidate):
                length, start = self._longest_match(candidate, length, config.max_chain)
            if length >= _MIN_MATCH:
                self._symbols.append((position - start, length - _MIN_MATCH))
                if length <= config.max_lazy and self._filled - position - length >= _MIN_MATCH:
                    for inside in range(position + 1, position + length):
                        self._insert(inside)
                self._position += length
            else:
                self._symbols.append((0, data[position]))
                self._position += 1
            if len(self._symbols) == _BLOCK_SYMBOLS:
                yield self._end_block(last=False)
        yield self._end_block(last=True)

    def _match_lazily(self) -> Iterator[_Block]:
        """Levels 4 to 9: hold each match back, in case the next byte starts a longer one."""
        data, config = self._data, self._config
        length, start = _MIN_MATCH - 1, 0
        literal_pending = False  # the byte before the current one has not been written
        while self._refill():
            candidate = self._insert_current()
            position = self._position
            previous_length, previous_start = length, start
            length = _MIN_MATCH - 1
            if self._reachable(candidate) and previous_length < config.max_lazy:
                chain = config.max_chain
                if previous_length >= config.good_length:
                    chain >>= 2
                length, found = self._longest_match(candidate, previous_length, chain)
                if found >= 0:
                    start = found
                if length == _MIN_MATCH and position - start > _TOO_FAR:
                    length = _MIN_MATCH - 1
            if previous_length >= _MIN_MATCH and length <= previous_length:
                # The match found one byte ago wins.
                last_insert = self._filled - _MIN_MATCH
                distance = position - 1 - previous_start
                self._symbols.append((distance, previous_length - _MIN_MATCH))
                for inside in range(position + 1, position + previous_length - 1):
                    if inside <= last_insert:
                        self._insert(inside)
                self._position += previous_length - 1
                literal_pending = False
                length = _MIN_MATCH - 1
                if len(self._symbols) == _BLOCK_SYMBOLS:
                    yield self._end_block(last=False)
            elif literal_pending:
                self._symbols.append((0, data[position - 1]))
                if len(self._symbols) == _BLOCK_SYMBOLS:
                    yield self._end_block(last=False)  # before the current byte is counted
                self._position += 1
            else:
                literal_pending = True
                self._position += 1
        if literal_pending:
            self._symbols.append((0, data[self._position - 1]))
        yield self._end_block(last=True)

    def _end_block(self, *, last: bool) -> _Block:
        block = _Block(
            start=self._block_start,
            end=self._position,
            symbols=self._symbols,
            can_store=self._block_start >= self._base,
            last=last,
        )
        self._block_start = self._position
        self._symbols = []
        return block

    def _refill(self) -> bool:
        """Reads ahead when the lookahead runs low. False when the input is used up."""
        if self._filled - self._position >= _MIN_LOOKAHEAD:
            return True
        self._fill()
        return self._position != len(self._data)

    def _fill(self) -> None:
        end = len(self._data)
        while True:
            room = 2 * _WINDOW_SIZE - (self._filled - self._base)
            if self._position - self._base >= _WINDOW_SIZE + _MAX_DISTANCE:
                self._base += _WINDOW_SIZE
                room += _WINDOW_SIZE
            if self._filled == end:
                return
            self._filled = min(end, self._filled + room)
            if self._filled - self._position >= _MIN_LOOKAHEAD:
                return

    def _insert(self, position: int) -> int:
        """Adds a position to its hash chain and returns the one that headed it, or -1."""
        data = self._data
        key = (data[position] << 10 ^ data[position + 1] << 5 ^ data[position + 2]) & _HASH_MASK
        head = self._heads.get(key, -1)
        self._previous[position & _WINDOW_MASK] = head
        self._heads[key] = position
        return head

    def _insert_current(self) -> int:
        if self._filled - self._position < _MIN_MATCH:
            return -1
        return self._insert(self._position)

    def _reachable(self, candidate: int) -> bool:
        # zlib uses window index 0 for "none", so the first byte of the window never matches.
        return candidate > self._base and self._position - candidate <= _MAX_DISTANCE

    def _longest_match(self, candidate: int, best_length: int, chain: int) -> tuple[int, int]:
        """Walks a hash chain for a match longer than `best_length`.

        Returns the best length and where that match starts, or -1 if none was longer.
        """
        data, previous = self._data, self._previous
        position = self._position
        lookahead = self._filled - position
        best_start = -1
        if best_length >= lookahead:
            return best_length, best_start
        nice_length = min(self._config.nice_length, lookahead)
        longest_possible = min(_MAX_MATCH, lookahead)
        limit = max(self._base, position - _MAX_DISTANCE)
        wanted = data[position : position + best_length + 1]
        while True:
            # The last byte is tested first: it is the one most likely to differ.
            if (
                data[candidate + best_length] == wanted[best_length]
                and data[candidate : candidate + best_length + 1] == wanted
            ):
                length = best_length + 1
                while (
                    length < longest_possible
                    and data[candidate + length] == data[position + length]
                ):
                    length += 1
                best_length, best_start = length, candidate
                if length >= nice_length:
                    break
                wanted = data[position : position + best_length + 1]
            candidate = previous[candidate & _WINDOW_MASK]
            if candidate <= limit:
                break
            chain -= 1
            if not chain:
                break
        return best_length, best_start


def _reverse_bits(value: int, width: int) -> int:
    reversed_value = 0
    for _ in range(width):
        reversed_value = reversed_value << 1 | value & 1
        value >>= 1
    return reversed_value


def _canonical_codes(lengths: Sequence[int]) -> list[int]:
    """The Huffman codes that deflate assigns to these code lengths, ready to write."""
    count = [0] * (_MAX_CODE_BITS + 1)
    for length in lengths:
        count[length] += 1
    count[0] = 0
    next_code = [0] * (_MAX_CODE_BITS + 1)
    code = 0
    for bits in range(1, _MAX_CODE_BITS + 1):
        code = (code + count[bits - 1]) << 1
        next_code[bits] = code
    codes = []
    for length in lengths:
        if length:
            codes.append(_reverse_bits(next_code[length], length))
            next_code[length] += 1
        else:
            codes.append(0)
    return codes


@dataclass(frozen=True)
class _Tree:
    """A Huffman code: the length and code of every symbol of an alphabet."""

    lengths: list[int]
    codes: list[int]
    max_code: int  # the last symbol that has a code
    forced: list[int]  # unused symbols given a code, because a tree needs two

    @classmethod
    def fixed(cls, lengths: list[int]) -> "_Tree":
        return cls(lengths, _canonical_codes(lengths), len(lengths) - 1, [])

    @classmethod
    def from_frequencies(cls, frequencies: Sequence[int], max_bits: int) -> "_Tree":
        """zlib's `build_tree`. Ties are broken as zlib breaks them, which shows in the output."""
        symbols = len(frequencies)
        size = 2 * symbols + 1
        # Nodes below `symbols` are leaves; the rest are made as pairs are joined.
        weight = list(frequencies) + [0] * (symbols + 1)
        parent = [0] * size
        length = [0] * size
        depth = [0] * size
        # heap[1 : heap_size + 1] is a min-heap. From `ordered` up, the same list keeps the
        # nodes taken out of it, the root first.
        heap = [0] * size
        heap_size = 0
        ordered = size
        max_code = -1
        forced = []

        for symbol in range(symbols):
            if weight[symbol]:
                heap_size += 1
                heap[heap_size] = max_code = symbol
        while heap_size < 2:
            if max_code < 2:
                max_code += 1
                node = max_code
            else:
                node = 0
            heap_size += 1
            heap[heap_size] = node
            weight[node] = 1
            forced.append(node)

        def precedes(first: int, second: int) -> bool:
            return weight[first] < weight[second] or (
                weight[first] == weight[second] and depth[first] <= depth[second]
            )

        def sift_down(index: int) -> None:
            node = heap[index]
            child = index << 1
            while child <= heap_size:
                if child < heap_size and precedes(heap[child + 1], heap[child]):
                    child += 1
                if precedes(node, heap[child]):
                    break
                heap[index] = heap[child]
                index = child
                child <<= 1
            heap[index] = node

        for index in range(heap_size // 2, 0, -1):
            sift_down(index)

        node = symbols
        while True:
            first = heap[1]
            heap[1] = heap[heap_size]
            heap_size -= 1
            sift_down(1)
            second = heap[1]
            ordered -= 1
            heap[ordered] = first
            ordered -= 1
            heap[ordered] = second
            weight[node] = weight[first] + weight[second]
            depth[node] = max(depth[first], depth[second]) + 1
            parent[first] = parent[second] = node
            heap[1] = node
            node += 1
            sift_down(1)
            if heap_size < 2:
                break
        ordered -= 1
        heap[ordered] = heap[1]

        # A node is one bit longer than its parent, up to the limit.
        count = [0] * (_MAX_CODE_BITS + 1)
        length[heap[ordered]] = 0
        overflow = 0
        for index in range(ordered + 1, size):
            node = heap[index]
            bits = length[parent[node]] + 1
            if bits > max_bits:
                bits = max_bits
                overflow += 1
            length[node] = bits
            if node <= max_code:
                count[bits] += 1

        if overflow:
            # Move leaves down until the code is complete again, then deal the lengths out
            # anew, the longest to the rarest.
            while overflow > 0:
                bits = max_bits - 1
                while not count[bits]:
                    bits -= 1
                count[bits] -= 1
                count[bits + 1] += 2
                count[max_bits] -= 1
                overflow -= 2
            index = size
            for bits in range(max_bits, 0, -1):
                remaining = count[bits]
                while remaining:
                    index -= 1
                    node = heap[index]
                    if node > max_code:
                        continue
                    length[node] = bits
                    remaining -= 1

        lengths = [length[s] if weight[s] else 0 for s in range(symbols)]
        return cls(lengths, _canonical_codes(lengths), max_code, forced)

    def cost(self, frequencies: Sequence[int]) -> int:
        """The bits that zlib expects these symbols to take, without their extra bits."""
        used = sum(count * length for count, length in zip(frequencies, self.lengths, strict=False))
        # zlib takes one bit off for each forced symbol and then adds that symbol's length.
        return used + sum(self.lengths[symbol] - 1 for symbol in self.forced)


_FIXED_LITERALS = _Tree.fixed([8] * 144 + [9] * 112 + [7] * 24 + [8] * 8)
_FIXED_DISTANCES = _Tree.fixed([5] * _DISTANCE_CODES)


class _BitWriter:
    """Collects the stream, filling each byte from its lowest bit."""

    def __init__(self, prefix: bytes) -> None:
        self._out = bytearray(prefix)
        self._pending = 0
        self._count = 0

    def put(self, value: int, bits: int) -> None:
        self._pending |= value << self._count
        self._count += bits
        if self._count >= 512:
            whole = self._count >> 3
            self._out += (self._pending & ((1 << whole * 8) - 1)).to_bytes(whole, "little")
            self._pending >>= whole * 8
            self._count &= 7

    def align(self) -> None:
        """Pads with zero bits to the next byte."""
        self._out += self._pending.to_bytes((self._count + 7) >> 3, "little")
        self._pending = 0
        self._count = 0

    def put_bytes(self, data: bytes) -> None:
        """Appends whole bytes. The stream must be aligned."""
        self._out += data

    def getvalue(self) -> bytes:
        return bytes(self._out)


def _run_lengths(lengths: Sequence[int]) -> list[tuple[int, int]]:
    """Packs code lengths as (length-alphabet symbol, value of its extra bits), as zlib does."""
    runs: list[tuple[int, int]] = []
    previous = -1
    following = lengths[0]
    count = 0
    longest, shortest = (138, 3) if following == 0 else (7, 4)
    for index in range(len(lengths)):
        current = following
        following = lengths[index + 1] if index + 1 < len(lengths) else -1
        count += 1
        if count < longest and current == following:
            continue
        if count < shortest:
            runs += [(current, 0)] * count
        elif current:
            if current != previous:
                runs.append((current, 0))
                count -= 1
            runs.append((_REPEAT_PREVIOUS, count - 3))
        elif count <= 10:
            runs.append((_REPEAT_ZERO_SHORT, count - 3))
        else:
            runs.append((_REPEAT_ZERO_LONG, count - 11))
        count = 0
        previous = current
        if following == 0:
            longest, shortest = 138, 3
        elif current == following:
            longest, shortest = 6, 3
        else:
            longest, shortest = 7, 4
    return runs


class _TreeHeader:
    """The description of the two trees at the start of a dynamic block."""

    def __init__(self, literals: _Tree, distances: _Tree) -> None:
        self._literals = literals
        self._distances = distances
        self._runs = _run_lengths(literals.lengths[: literals.max_code + 1]) + _run_lengths(
            distances.lengths[: distances.max_code + 1]
        )
        frequencies = [0] * _LENGTH_CODES
        for symbol, _ in self._runs:
            frequencies[symbol] += 1
        self._tree = _Tree.from_frequencies(frequencies, _MAX_LENGTH_CODE_BITS)
        last = _LENGTH_CODES - 1
        while last >= 3 and not self._tree.lengths[_LENGTH_CODE_ORDER[last]]:
            last -= 1
        self._last_sent = last  # index in _LENGTH_CODE_ORDER
        # Unlike `_Tree.cost`, zlib's count here comes out the same with no forced symbols.
        self.bits = (
            sum(
                count * (length + extra)
                for count, length, extra in zip(
                    frequencies, self._tree.lengths, _REPEAT_EXTRA_BITS, strict=True
                )
            )
            + 3 * (last + 1)
            + 14
        )

    def write(self, writer: _BitWriter) -> None:
        writer.put(self._literals.max_code + 1 - _FIRST_LENGTH_CODE, 5)
        writer.put(self._distances.max_code, 5)
        writer.put(self._last_sent - 3, 4)
        for symbol in _LENGTH_CODE_ORDER[: self._last_sent + 1]:
            writer.put(self._tree.lengths[symbol], 3)
        for symbol, extra in self._runs:
            writer.put(self._tree.codes[symbol], self._tree.lengths[symbol])
            if symbol >= _REPEAT_PREVIOUS:
                writer.put(extra, _REPEAT_EXTRA_BITS[symbol])


def _write_symbols(
    writer: _BitWriter, symbols: list[_Symbol], literals: _Tree, distances: _Tree
) -> None:
    put = writer.put
    literal_codes, literal_lengths = literals.codes, literals.lengths
    distance_codes, distance_lengths = distances.codes, distances.lengths
    for distance, value in symbols:
        if not distance:
            put(literal_codes[value], literal_lengths[value])
            continue
        code = _LENGTH_CODE_OF[value]
        symbol = _FIRST_LENGTH_CODE + code
        put(literal_codes[symbol], literal_lengths[symbol])
        if _LENGTH_EXTRA_BITS[code]:
            put(value - _LENGTH_BASES[code], _LENGTH_EXTRA_BITS[code])
        code = _DISTANCE_CODE_OF[distance - 1]
        put(distance_codes[code], distance_lengths[code])
        if _DISTANCE_EXTRA_BITS[code]:
            put(distance - 1 - _DISTANCE_BASES[code], _DISTANCE_EXTRA_BITS[code])
    put(literal_codes[_END_OF_BLOCK], literal_lengths[_END_OF_BLOCK])


def _write_block(writer: _BitWriter, data: bytes, block: _Block) -> None:
    """Writes a block stored, with the fixed trees or with its own, whichever zlib would."""
    literal_counts = [0] * _LITERAL_CODES
    distance_counts = [0] * _DISTANCE_CODES
    literal_counts[_END_OF_BLOCK] = 1
    for distance, value in block.symbols:
        if distance:
            literal_counts[_FIRST_LENGTH_CODE + _LENGTH_CODE_OF[value]] += 1
            distance_counts[_DISTANCE_CODE_OF[distance - 1]] += 1
        else:
            literal_counts[value] += 1

    literals = _Tree.from_frequencies(literal_counts, _MAX_CODE_BITS)
    distances = _Tree.from_frequencies(distance_counts, _MAX_CODE_BITS)
    header = _TreeHeader(literals, distances)
    extra_bits = sum(
        count * bits
        for count, bits in zip(literal_counts[_FIRST_LENGTH_CODE:], _LENGTH_EXTRA_BITS, strict=True)
    ) + sum(count * bits for count, bits in zip(distance_counts, _DISTANCE_EXTRA_BITS, strict=True))
    own_bits = (
        header.bits + literals.cost(literal_counts) + distances.cost(distance_counts) + extra_bits
    )
    fixed_bits = (
        _FIXED_LITERALS.cost(literal_counts) + _FIXED_DISTANCES.cost(distance_counts) + extra_bits
    )
    # Sizes in bytes, with the three bits of the block header.
    fixed_size = (fixed_bits + 10) >> 3
    best_size = min((own_bits + 10) >> 3, fixed_size)

    last = int(block.last)
    size = block.end - block.start
    if size + 4 <= best_size and block.can_store:
        writer.put(last, 3)  # type 0: stored
        writer.align()
        writer.put_bytes(struct.pack("<HH", size, size ^ 0xFFFF))
        writer.put_bytes(data[block.start : block.end])
    elif fixed_size == best_size:
        writer.put(2 | last, 3)  # type 1: fixed trees
        _write_symbols(writer, block.symbols, _FIXED_LITERALS, _FIXED_DISTANCES)
    else:
        writer.put(4 | last, 3)  # type 2: its own trees
        header.write(writer)
        _write_symbols(writer, block.symbols, literals, distances)


def compress(data: bytes, level: int = 6) -> bytes:
    """Compresses `data` into the zlib stream that stock zlib makes at `level`, 1 to 9."""
    if level not in _CONFIGS:
        raise ValueError(f"compression level must be 1 to 9, not {level}")
    writer = _BitWriter(_STREAM_HEADERS[level])
    for block in _Matcher(data, level).blocks():
        _write_block(writer, data, block)
    writer.align()
    writer.put_bytes(struct.pack(">I", zlib.adler32(data)))
    return writer.getvalue()
