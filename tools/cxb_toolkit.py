#!/usr/bin/env python3
"""cxb_toolkit -- pure-Python unpack/pack/repack for Assassin's Creed Brotherhood
settings archives (.cxb).

This is an independent Python port of two packages of the Go server. That was
removed, so the paths under `internal` here are those of the tag `go-final`:
internal/cxb (the archive directory/trailer format) and internal/scimitar (the
block container and its LZSS codec, mislabelled "LZO2A" by the game's own
engine). It does not call the Go code or any compression library -- the LZSS
codec here is a byte-for-byte reimplementation of the game's own compressor,
because the whole point of a *round-trip* check is that two independent
implementations agree, not that one calls the other.

Unlike DEFLATE/zlib (see internal/zlibexact, and why it exists), this LZSS
variant has no encoder ambiguity once the match-finder's exact constants and
tie-break rules are reproduced: the same input always compresses to the same
output. Every constant below is taken directly from internal/scimitar/lzss.go
and internal/scimitar/lzss_compress.go, and is load-bearing -- changing any of
them still decodes correctly and no longer produces the same bytes.

Commands:
    unpack  <archive.cxb> <out_dir>          decompress every block to <out_dir>/<name>.xml
    pack    <src_dir> <out.cxb> [--stored]   build an archive from *.xml documents in <src_dir>
    repack  <archive.cxb>                    unpack then rebuild an archive and report whether
                                              the trailer CRC-32 and the whole file match the original

repack is the round-trip proof: it never skips a mismatch quietly. A checksum
or byte difference is reported and the process exits non-zero.
"""
from __future__ import annotations

import argparse
import os
import sys
import zlib

MASK32 = 0xFFFFFFFF

# --- internal/scimitar/container.go -----------------------------------------

MAGIC = 0x1004FA9957FBAA33
DEFAULT_CHUNK_SIZE = 0x8000
HEADER_SIZE = 4 + 8 + 2 + 1 + 4
CHUNK_HEADER_SIZE = 1 + 4 + 4 + 4
STORED_CHUNK_HEADER_SIZE = 1 + 4

COMPRESSION_LZO1X1 = 0
COMPRESSION_LZO1X999 = 1
COMPRESSION_LZO2A = 2
COMPRESSION_LZX = 3


class ErrMalformed(ValueError):
    pass


class ErrCorrupt(ValueError):
    pass


# --- internal/scimitar/adler.go ---------------------------------------------


def adler32(data: bytes) -> int:
    """Adler-32 seeded with zero, over the COMPRESSED bytes -- not the usual
    seed of one. See internal/scimitar/adler.go for why that took a long time
    to find."""
    mod = 65521
    s1 = s2 = 0
    for b in data:
        s1 = (s1 + b) % mod
        s2 = (s2 + s1) % mod
    return (s2 << 16) | s1


# --- internal/scimitar/lzss.go (decompressor) -------------------------------

_EOS = bytes([0x20, 0x00])


class _BitReader:
    __slots__ = ("src", "pos", "flags", "left")

    def __init__(self, src: bytes) -> None:
        self.src = src
        self.pos = 0
        self.flags = 0
        self.left = 0

    def bit(self) -> int:
        if self.left == 0:
            if self.pos >= len(self.src):
                raise ErrCorrupt("ran out of input while reading a flag byte")
            self.flags = self.src[self.pos]
            self.pos += 1
            self.left = 8
        v = self.flags & 1
        self.flags >>= 1
        self.left -= 1
        return v

    def bits(self, n: int) -> int:
        out = 0
        for i in range(n):
            out |= self.bit() << i
        return out

    def byte_at(self) -> int:
        if self.pos >= len(self.src):
            raise ErrCorrupt("ran out of input while reading a byte")
        v = self.src[self.pos]
        self.pos += 1
        return v


def decompress(src: bytes, expected: int) -> bytes:
    """Expands one compressed chunk. expected is the decompressed length the
    container declares -- it bounds the output, it does not terminate it; the
    stream itself says where it ends."""
    if expected < 0:
        raise ErrCorrupt("negative expected length")

    r = _BitReader(src)
    out = bytearray()

    while True:
        first = r.bit()
        if first == 0:
            v = r.byte_at()
            if len(out) >= expected:
                raise ErrCorrupt("literal past the declared length")
            out.append(v)
            continue

        second = r.bit()
        if second == 0:
            n = r.bits(2)
            d = r.byte_at()
            length = n + 2
            distance = d + 1
        else:
            b0 = r.byte_at()
            b1 = r.byte_at()
            distance = (b0 & 0x1F) | (b1 << 5)
            if distance == 0:
                return bytes(out)
            l = b0 >> 5
            if l != 0:
                length = l + 2
            else:
                length = 9
                while True:
                    v = r.byte_at()
                    if v != 0:
                        length += v
                        break
                    length += 255
                    if length > expected:
                        raise ErrCorrupt("extended length runs past the declared length")

        if distance > len(out):
            raise ErrCorrupt(f"match reaches {distance} bytes back with only {len(out)} written")
        if len(out) + length > expected:
            raise ErrCorrupt(f"match of {length} would pass the declared length {expected}")

        start = len(out) - distance
        for i in range(length):
            out.append(out[start + i])


# --- internal/scimitar/lzss_compress.go (compressor) ------------------------

HASH_SIZE = 16384
CHAIN_DEPTH = 2048
GOOD_ENOUGH = 2048
MAX_MATCH = 2048
MIN_MATCH = 2
MAX_DISTANCE = 8191
SHORT_DISTANCE = 256
SHORT_MAX_LEN = 5
PREFIX_LEN = 2


class _MatchFinder:
    def __init__(self, data: bytes) -> None:
        self.data = data
        self.head = [-1] * HASH_SIZE
        self.next = [-1] * len(data)
        self.at = 0

    def _hash(self, pos: int) -> int:
        d = self.data
        if pos + 2 >= len(d):
            return 0
        h = (d[pos] << 5) & MASK32
        h = (h ^ d[pos + 1]) & MASK32
        h = (h << 5) & MASK32
        h = (h ^ d[pos + 2]) & MASK32
        h = ((h * 0x9F5F) & MASK32) >> 5
        return h & 0x3FFF

    def advance_to(self, pos: int) -> None:
        d = self.data
        while self.at < pos:
            if self.at + 2 < len(d):
                h = self._hash(self.at)
                self.next[self.at] = self.head[h]
                self.head[h] = self.at
            self.at += 1

    def find(self, pos: int) -> tuple[int, int]:
        self.advance_to(pos)
        if pos < PREFIX_LEN:
            return 0, 0

        d = self.data
        n = len(d)
        max_len = MAX_MATCH
        if n - pos < max_len:
            max_len = n - pos

        length = 0
        offset = 0
        candidate = self.head[self._hash(pos)]
        depth = 0
        while candidate >= 0 and depth < CHAIN_DEPTH:
            off = pos - candidate
            # 8191, not 8192 -- see internal/scimitar/lzss_compress.go for why
            # 8192 is silently misread by the decoder as end-of-stream.
            if off <= 0 or off > MAX_DISTANCE or candidate < PREFIX_LEN:
                candidate = self.next[candidate]
                depth += 1
                continue

            ok = True
            if length >= MIN_MATCH:
                if d[candidate + length - 1] != d[pos + length - 1]:
                    ok = False
                elif candidate + length < n and pos + length < n:
                    if d[candidate + length] != d[pos + length]:
                        ok = False
            if ok:
                if pos + 1 >= n or candidate + 1 >= n:
                    ok = False
                elif d[candidate] != d[pos] or d[candidate + 1] != d[pos + 1]:
                    ok = False

            if ok:
                l = 2
                while l < max_len and pos + l < n and candidate + l < n and d[candidate + l] == d[pos + l]:
                    l += 1
                if l > length:
                    length, offset = l, off
                    if length >= max_len or length >= GOOD_ENOUGH:
                        break
            candidate = self.next[candidate]
            depth += 1

        if length < MIN_MATCH and pos + 1 < n:
            b0, b1 = d[pos], d[pos + 1]
            max_scan = pos - PREFIX_LEN
            if max_scan > SHORT_DISTANCE:
                max_scan = SHORT_DISTANCE
            off = 1
            while off <= max_scan:
                at = pos - off
                if at < PREFIX_LEN:
                    break
                if d[at] == b0 and d[at + 1] == b1:
                    l = 2
                    while l < max_len and pos + l < n and at + l < n and d[at + l] == d[pos + l]:
                        l += 1
                    if l > length:
                        length, offset = l, off
                    break
                off += 1

        return length, offset


def _short(length: int, offset: int) -> bool:
    return MIN_MATCH <= length <= SHORT_MAX_LEN and offset <= SHORT_DISTANCE


def _match_cost(length: int, offset: int) -> int:
    if _short(length, offset):
        return 12
    if length < 10:
        return 18
    return 18 + ((length - 9 + 254) // 255) * 8


class _LZSSWriter:
    def __init__(self) -> None:
        self.out = bytearray()
        self.accum = 0
        self.count = 0
        self.flag_pos = 0

    def bit(self, v: int) -> None:
        old = self.count
        if self.count == 0:
            self.flag_pos = len(self.out)
            self.out.append(0)
        self.count += 1
        self.accum |= (v & 1) << old
        if self.count > 7:
            self.out[self.flag_pos] = self.accum & 0xFF
            self.accum >>= 8
            self.count -= 8
            if self.count > 0:
                self.flag_pos = len(self.out)
                self.out.append(0)

    def put(self, b: int) -> None:
        self.out.append(b & 0xFF)


def compress(data: bytes) -> bytes:
    buf = bytes(PREFIX_LEN) + data
    m = _MatchFinder(buf)
    w = _LZSSWriter()

    n = len(buf)
    pos = PREFIX_LEN
    while pos < n:
        length, offset = m.find(pos)

        if pos == PREFIX_LEN:
            length = 0

        if length >= MIN_MATCH and pos + 1 < n:
            next_len, next_off = m.find(pos + 1)
            curr_short, next_short = _short(length, offset), _short(next_len, next_off)

            adjust = 1
            if curr_short:
                adjust = 2
            if curr_short and not next_short and next_len >= MIN_MATCH:
                adjust += 2
            if next_short and not curr_short:
                adjust -= 1
            if adjust < 1:
                adjust = 1
            if curr_short and next_short:
                adjust = 1

            if next_len >= length + adjust:
                length = 0

        if length >= MIN_MATCH and _match_cost(length, offset) >= 9 * length:
            length = 0

        if length < MIN_MATCH:
            w.bit(0)
            w.put(buf[pos])
            pos += 1
            continue

        w.bit(1)
        if _short(length, offset):
            w.bit(0)
            len_bits = length - 2
            w.bit(len_bits)
            w.bit(len_bits >> 1)
            w.put(offset - 1)
        else:
            w.bit(1)
            if length < 10:
                w.put(((length - 2) << 5) | (offset & 0x1F))
                w.put(offset >> 5)
            else:
                w.put(offset & 0x1F)
                w.put(offset >> 5)
                # Strictly greater than 0xFF, not >=: a remainder of exactly
                # 255 is one byte 0xFF, not 0x00 0x00 -- see the Go source.
                remaining = length - 9
                while remaining > 0xFF:
                    w.put(0)
                    remaining -= 0xFF
                w.put(remaining)
        pos += length

    # A long match with a zero distance ends the stream.
    w.bit(1)
    w.bit(1)
    w.put(_EOS[0])
    w.put(_EOS[1])

    if w.count > 0:
        w.out[w.flag_pos] = ((1 << w.count) - 1) & w.accum
    return bytes(w.out)


# --- container framing (parse / build) --------------------------------------


def parse_container(data: bytes) -> dict:
    if len(data) < HEADER_SIZE:
        raise ErrMalformed(f"{len(data)} bytes is too short for a header")

    magic = int.from_bytes(data[4:12], "little")
    if magic != MAGIC:
        raise ErrMalformed(f"magic is {magic:#018x}, want {MAGIC:#018x}")

    header = {
        "total_size": int.from_bytes(data[0:4], "little"),
        "version": int.from_bytes(data[12:14], "little"),
        "compression": data[14],
        "chunk_size": int.from_bytes(data[15:19], "little"),
    }

    pos = HEADER_SIZE
    chunks = []
    recovered = 0
    while recovered < header["total_size"]:
        if pos >= len(data):
            raise ErrMalformed(f"truncated chunk header at {pos}")

        flag = data[pos]
        if flag == 0:
            if pos + STORED_CHUNK_HEADER_SIZE > len(data):
                raise ErrMalformed(f"truncated stored chunk header at {pos}")
            size = int.from_bytes(data[pos + 1 : pos + 5], "little")
            compressed = size
            checksum = 0
            pos += STORED_CHUNK_HEADER_SIZE
        else:
            if pos + CHUNK_HEADER_SIZE > len(data):
                raise ErrMalformed(f"truncated chunk header at {pos}")
            compressed = int.from_bytes(data[pos + 1 : pos + 5], "little")
            size = int.from_bytes(data[pos + 5 : pos + 9], "little")
            checksum = int.from_bytes(data[pos + 9 : pos + 13], "little")
            pos += CHUNK_HEADER_SIZE

        if pos + compressed > len(data):
            raise ErrMalformed("chunk payload runs past the end")
        chunks.append({"flag": flag, "size": size, "checksum": checksum, "data": data[pos : pos + compressed]})
        pos += compressed
        recovered += size

    return {"header": header, "chunks": chunks}


def container_payload(container: dict) -> bytes:
    out = bytearray()
    for i, ch in enumerate(container["chunks"]):
        if ch["flag"] == 0:
            out += ch["data"]
            continue
        try:
            out += decompress(ch["data"], ch["size"])
        except ErrCorrupt as e:
            raise ErrMalformed(f"chunk {i}: {e}") from e
    return bytes(out)


def _block_mode(container: dict) -> str:
    flags = {ch["flag"] for ch in container["chunks"]}
    if flags <= {0}:
        return "stored"
    if 0 not in flags:
        return "compressed"
    raise ErrMalformed(
        "block mixes stored and compressed chunks per-chunk; neither Build nor "
        "BuildCompressed in internal/scimitar produces that, so this is not supported"
    )


def build_container_stored(payload: bytes, compression: int, chunk_size: int = DEFAULT_CHUNK_SIZE) -> bytes:
    if compression > COMPRESSION_LZX:
        raise ValueError(f"compression {compression} is past the codec table")
    out = bytearray()
    out += len(payload).to_bytes(4, "little")
    out += MAGIC.to_bytes(8, "little")
    out += (1).to_bytes(2, "little")
    out.append(compression)
    out += chunk_size.to_bytes(4, "little")

    offset = 0
    while offset < len(payload):
        end = min(offset + chunk_size, len(payload))
        piece = payload[offset:end]
        out.append(0)
        out += len(piece).to_bytes(4, "little")
        out += piece
        offset = end
    return bytes(out)


def build_container_compressed(payload: bytes, chunk_size: int = DEFAULT_CHUNK_SIZE) -> bytes:
    out = bytearray()
    out += len(payload).to_bytes(4, "little")
    out += MAGIC.to_bytes(8, "little")
    out += (1).to_bytes(2, "little")
    out.append(COMPRESSION_LZO2A)
    out += chunk_size.to_bytes(4, "little")

    offset = 0
    while offset < len(payload):
        end = min(offset + chunk_size, len(payload))
        piece = payload[offset:end]
        packed = compress(piece)
        out.append(1)
        out += len(packed).to_bytes(4, "little")
        out += len(piece).to_bytes(4, "little")
        out += adler32(packed).to_bytes(4, "little")
        out += packed
        offset = end
    return bytes(out)


# --- internal/cxb/cxb.go (archive directory / trailer) ----------------------

NAME_LEN = 32
SIZE_LEN = 8
ENTRY_LEN = NAME_LEN + SIZE_LEN


def _trim_field(b: bytes) -> str:
    idx = b.find(b"\x00")
    if idx >= 0:
        b = b[:idx]
    return b.decode("ascii")


def _append_field(s: str, width: int) -> bytes:
    enc = s.encode("ascii")
    if len(enc) >= width:
        raise ValueError(f"{s!r} does not fit in {width} bytes")
    return enc + bytes(width - len(enc))


def _trailer_id_offset(data: bytes) -> int:
    off = 0
    while off + ENTRY_LEN <= len(data):
        if data[off + NAME_LEN] == 0:
            return off
        off += ENTRY_LEN
    return -1


def trailer_crc(data: bytes) -> int:
    """CRC-32 (IEEE) of the whole file with the trailer's 32 identifier bytes
    zeroed. zlib.crc32 implements the same, fully standardised IEEE CRC-32 the
    client uses -- unlike DEFLATE, there is no encoder ambiguity to worry about
    here, so calling the standard library is not a hack, it's the correct
    algorithm."""
    idx = _trailer_id_offset(data)
    if idx < 0:
        return 0
    scratch = bytearray(data)
    for i in range(idx, min(idx + NAME_LEN, len(scratch))):
        scratch[i] = 0
    return zlib.crc32(bytes(scratch)) & MASK32


def parse_archive(data: bytes) -> dict:
    entries = []
    trailer_id = None
    trailer_rest = None

    pos = 0
    while pos + ENTRY_LEN <= len(data):
        name = _trim_field(data[pos : pos + NAME_LEN])
        size_field = _trim_field(data[pos + NAME_LEN : pos + ENTRY_LEN])

        if size_field == "":
            trailer_id = name
            trailer_rest = data[pos + NAME_LEN : pos + ENTRY_LEN]
            pos += ENTRY_LEN
            break

        try:
            size = int(size_field)
        except ValueError:
            raise ErrMalformed(f"entry {name!r} has size {size_field!r}") from None
        entries.append({"name": name, "size": size})
        pos += ENTRY_LEN

    if trailer_id is None and not entries:
        raise ErrMalformed("no directory and no trailer")

    for e in entries:
        if pos + e["size"] > len(data):
            raise ErrMalformed(f"block {e['name']!r} wants {e['size']} bytes but only {len(data) - pos} remain")
        e["offset"] = pos
        e["data"] = data[pos : pos + e["size"]]
        pos += e["size"]

    if pos != len(data):
        raise ErrMalformed(f"{len(data) - pos} trailing bytes after the last block")

    return {"entries": entries, "trailer_id": trailer_id or "", "trailer_rest": trailer_rest or bytes(SIZE_LEN)}


def build_archive(entries: list[dict], trailer_rest: bytes = b"") -> bytes:
    for e in entries:
        if len(e["name"]) >= NAME_LEN:
            raise ValueError(f"entry name {e['name']!r} does not fit in {NAME_LEN} bytes")
        if len(str(len(e["data"]))) >= SIZE_LEN:
            raise ValueError(f"entry {e['name']!r} is too large to record its size")

    out = bytearray()
    for e in entries:
        out += _append_field(e["name"], NAME_LEN)
        out += _append_field(str(len(e["data"])), SIZE_LEN)

    id_at = len(out)
    out += _append_field("", NAME_LEN)
    rest = trailer_rest[:SIZE_LEN]
    out += rest
    out += bytes(SIZE_LEN - len(rest))

    for e in entries:
        out += e["data"]

    crc = trailer_crc(bytes(out))
    out[id_at : id_at + NAME_LEN] = _append_field(str(crc), NAME_LEN)
    return bytes(out)


# --- internal/settings/build.go (block order) --------------------------------

# The reference archive's own block order. Sorting alphabetically does NOT
# reproduce it. Nothing is known to depend on this positionally, but matching
# it keeps a rebuilt archive different from a known-good one in as few ways as
# possible.
REFERENCE_ORDER = [
    "abilitymanagermulti",
    "communityinfo",
    "custommanagermulti",
    "gamemodemanagermulti",
    "gamemodeparams_advteamwanted",
    "gamemodeparams_advwanted",
    "gamemodeparams_assassinate",
    "gamemodeparams_catsmice",
    "gamemodeparams_free",
    "gamemodeparams_pacman",
    "gamemodeparams_teamvip",
    "gamemodeparams_teamwanted",
    "gamemodeparams_vip",
    "gamemodeparams_wanted_2",
    "gamemode_advteamwanted",
    "gamemode_advwanted",
    "gamemode_assassinate",
    "gamemode_catsmice",
    "gamemode_free",
    "gamemode_pacman",
    "gamemode_teamvip",
    "gamemode_teamwanted",
    "gamemode_vip",
    "gamemode_wanted_2",
    "globalparams",
    "levelxpmanager",
    "mapmanagermulti",
    "scorebonusmanager",
]


def order_blocks(names: list[str]) -> list[str]:
    have = set(names)
    out = []
    for n in REFERENCE_ORDER:
        if n in have:
            out.append(n)
            have.discard(n)
    return out + sorted(have)


# --- CLI ----------------------------------------------------------------


def _first_difference(a: bytes, b: bytes) -> int:
    for i in range(min(len(a), len(b))):
        if a[i] != b[i]:
            return i
    return min(len(a), len(b))


def cmd_unpack(args: argparse.Namespace) -> int:
    with open(args.archive, "rb") as f:
        data = f.read()

    archive = parse_archive(data)
    recomputed = trailer_crc(data)
    stated = int(archive["trailer_id"]) if archive["trailer_id"] else 0

    os.makedirs(args.out_dir, exist_ok=True)
    for e in archive["entries"]:
        container = parse_container(e["data"])
        raw = container_payload(container)
        with open(os.path.join(args.out_dir, e["name"] + ".xml"), "wb") as f:
            f.write(raw)

    print(f"unpacked {len(archive['entries'])} blocks to {args.out_dir}")
    print(f"trailer id (stated):      {archive['trailer_id']}")
    print(f"trailer CRC (recomputed): {recomputed}")
    if stated and stated != recomputed:
        print(
            "FAIL: stated trailer id does not match the recomputed CRC-32 -- "
            "this archive is corrupt or was hand-edited",
            file=sys.stderr,
        )
        return 1
    return 0


def cmd_pack(args: argparse.Namespace) -> int:
    names = sorted(f[:-4] for f in os.listdir(args.src_dir) if f.endswith(".xml"))
    names = order_blocks(names)
    if not names:
        print(f"no .xml documents in {args.src_dir}", file=sys.stderr)
        return 1

    entries = []
    for name in names:
        with open(os.path.join(args.src_dir, name + ".xml"), "rb") as f:
            doc = f.read()
        block = build_container_stored(doc, COMPRESSION_LZO2A) if args.stored else build_container_compressed(doc)
        entries.append({"name": name, "data": block})

    archive_bytes = build_archive(entries)
    with open(args.out, "wb") as f:
        f.write(archive_bytes)

    parsed = parse_archive(archive_bytes)
    print(f"packed {len(entries)} blocks into {args.out} ({len(archive_bytes)} bytes)")
    print(f"trailer id: {parsed['trailer_id']}")
    return 0


def cmd_repack(args: argparse.Namespace) -> int:
    with open(args.archive, "rb") as f:
        data = f.read()

    archive = parse_archive(data)
    entries = []
    for e in archive["entries"]:
        container = parse_container(e["data"])
        mode = _block_mode(container)
        raw = container_payload(container)
        block = build_container_stored(raw, COMPRESSION_LZO2A) if mode == "stored" else build_container_compressed(raw)
        entries.append({"name": e["name"], "data": block})

    rebuilt = build_archive(entries, trailer_rest=archive["trailer_rest"])

    stated = int(archive["trailer_id"]) if archive["trailer_id"] else 0
    orig_crc = trailer_crc(data)
    rebuilt_crc = trailer_crc(rebuilt)

    print(f"original: {len(data)} bytes, {len(archive['entries'])} blocks, stated trailer id {archive['trailer_id']}, recomputed CRC {orig_crc}")
    print(f"rebuilt:  {len(rebuilt)} bytes, recomputed CRC {rebuilt_crc}")

    bytes_ok = rebuilt == data
    checksum_ok = stated != 0 and stated == orig_crc == rebuilt_crc

    if bytes_ok:
        print("PASS: rebuilt archive is byte-identical to the original")
    else:
        offset = _first_difference(data, rebuilt)
        print(
            f"FAIL: rebuilt archive differs from the original at byte offset {offset} "
            f"(original {len(data)} bytes, rebuilt {len(rebuilt)} bytes)",
            file=sys.stderr,
        )

    if checksum_ok:
        print("PASS: trailer CRC-32 matches (stated == recomputed original == recomputed rebuilt)")
    else:
        print(
            f"FAIL: trailer CRC mismatch -- stated {stated}, original recomputed {orig_crc}, "
            f"rebuilt recomputed {rebuilt_crc}",
            file=sys.stderr,
        )

    return 0 if (bytes_ok and checksum_ok) else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    p_unpack = sub.add_parser("unpack", help="decompress every block of a .cxb archive to XML files")
    p_unpack.add_argument("archive", help="path to the .cxb archive")
    p_unpack.add_argument("out_dir", help="directory to write <block>.xml files into")
    p_unpack.set_defaults(func=cmd_unpack)

    p_pack = sub.add_parser("pack", help="build a .cxb archive from a directory of *.xml block documents")
    p_pack.add_argument("src_dir", help="directory containing <block>.xml documents")
    p_pack.add_argument("out", help="path to write the .cxb archive to")
    p_pack.add_argument(
        "--stored", action="store_true", help="store blocks uncompressed instead of LZSS-compressing them"
    )
    p_pack.set_defaults(func=cmd_pack)

    p_repack = sub.add_parser(
        "repack",
        help="unpack then rebuild a .cxb archive and report whether it round-trips byte-identically",
    )
    p_repack.add_argument("archive", help="path to the .cxb archive to round-trip")
    p_repack.set_defaults(func=cmd_repack)

    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except (ErrMalformed, ErrCorrupt, ValueError, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
