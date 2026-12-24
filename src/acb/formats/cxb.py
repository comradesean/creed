"""The settings archive: a directory of blocks, sealed by a checksum of the whole file.

The layout is a directory of records, a trailer, and the blocks in the order of the directory:

    entry[]   { char name[32]; char size[8] }   ASCII, NUL padded; the size is decimal
    trailer   { char id[32];   char rest[8]  }
    blocks    one after another

There is no count. The directory ends at the first record whose size field is empty, which is the
trailer: the client's parser at 0x46e064 takes `strlen` of each size field and stops at zero.

The trailer's id is the CRC-32 of the whole file with those 32 bytes zeroed, in decimal. The
client zeroes them in place (0x46e768), hashes the file (0x46e7f4) and on a mismatch rejects it
(0x46e7fc), so the settings never load. It skips the check when the first byte of the id is NUL
(0x46e0a8) or its value is zero (0x46e0e0); `parse` skips it in neither case. The eight bytes
after the id are never read, but the CRC covers them. They are zero in the archives we know.
"""

import struct
import zlib
from collections.abc import Sequence

from acb.formats import BadArchive

_ENTRY = struct.Struct("32s8s")
_NAME_SIZE = 32
_SIZE_SIZE = 8


def _trailer_id(data: bytes, at: int) -> bytes:
    """The id field that the archive `data` must have at `at`."""
    crc = zlib.crc32(data[:at])
    crc = zlib.crc32(bytes(_NAME_SIZE), crc)
    crc = zlib.crc32(data[at + _NAME_SIZE :], crc)
    return str(crc).encode().ljust(_NAME_SIZE, b"\0")


def build(blocks: Sequence[tuple[str, bytes]]) -> bytes:
    """The archive that holds `blocks`, each a name and its bytes, in this order."""
    directory = bytearray()
    for name, block in blocks:
        encoded = name.encode("ascii")
        size = str(len(block)).encode()
        # A field keeps a NUL at its end.
        if len(encoded) >= _NAME_SIZE or len(size) >= _SIZE_SIZE:
            raise ValueError(f"block {name!r} of {len(block)} bytes does not fit the directory")
        directory += _ENTRY.pack(encoded, size)
    at = len(directory)
    data = bytes(directory) + bytes(_ENTRY.size) + b"".join(block for _, block in blocks)
    return data[:at] + _trailer_id(data, at) + data[at + _NAME_SIZE :]


def parse(data: bytes) -> list[tuple[str, bytes]]:
    """The names and bytes of the blocks of an archive, once its checksum has been checked."""
    entries: list[tuple[str, int]] = []
    for at in range(0, len(data) - _ENTRY.size + 1, _ENTRY.size):
        name, size = (field.split(b"\0", 1)[0] for field in _ENTRY.unpack_from(data, at))
        if not size:
            break
        if not size.isdigit() or not name.isascii():
            raise BadArchive(f"the record at {at} is not a name and a size")
        entries.append((name.decode("ascii"), int(size)))
    else:
        raise BadArchive("the directory has no end")

    if data[at : at + _NAME_SIZE] != _trailer_id(data, at):
        raise BadArchive("the checksum in the trailer is not that of the file")

    start = at + _ENTRY.size
    if start + sum(size for _, size in entries) != len(data):
        raise BadArchive("the blocks do not have the sizes that the directory gives")
    blocks = []
    for name_of_block, length in entries:
        blocks.append((name_of_block, data[start : start + length]))
        start += length
    return blocks
