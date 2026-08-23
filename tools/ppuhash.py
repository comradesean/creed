#!/usr/bin/env python3
"""ppuhash -- the key an RPCS3 patch has to be filed under.

Computes the PPU executable hash RPCS3 assigns to a decrypted PS3 PPU ELF, so a
patch in patches/ can be aimed at a build without booting it first and reading
the hash back out of RPCS3.log. Also prints the program header table, which is
what the hash is computed over.

    python3 tools/ppuhash.py mp_scimitar_fin.elf

Verified against a published key: it reproduces
PPU-9df60dc1aa5005a0c80e9066e4951dc0471553e6 for The Last of Us BCUS98174 01.00.
See docs/client-patches.md.

Ported from RPCS3's ppu_load_exec() in rpcs3/Emu/Cell/PPUModule.cpp:
for every program header, in order, SHA-1 absorbs the big-endian p_type and
p_flags; for LOAD segments with a non-zero p_memsz it then absorbs the
big-endian p_vaddr and p_memsz and the segment's p_filesz bytes of file data.
The digest is printed as "PPU-" + lowercase hex.
"""
import hashlib
import struct
import sys


def ppu_hash(path):
    data = open(path, "rb").read()
    assert data[:4] == b"\x7fELF", "not an ELF"
    assert data[4] == 2 and data[5] == 2, "expected 64-bit big-endian"
    e_phoff, = struct.unpack_from(">Q", data, 0x20)
    e_phentsize, e_phnum = struct.unpack_from(">HH", data, 0x36)

    sha = hashlib.sha1()
    segs = []
    for i in range(e_phnum):
        o = e_phoff + i * e_phentsize
        (p_type, p_flags, p_offset, p_vaddr, p_paddr,
         p_filesz, p_memsz, p_align) = struct.unpack_from(">IIQQQQQQ", data, o)
        segs.append((p_type, p_flags, p_offset, p_vaddr, p_filesz, p_memsz))
        sha.update(struct.pack(">I", p_type))
        sha.update(struct.pack(">I", p_flags))
        if p_type == 1 and p_memsz:
            sha.update(struct.pack(">Q", p_vaddr))
            sha.update(struct.pack(">Q", p_memsz))
            sha.update(data[p_offset:p_offset + p_filesz])
    return "PPU-" + sha.hexdigest(), segs


for p in sys.argv[1:]:
    h, segs = ppu_hash(p)
    print(p)
    print("  " + h)
    for (t, f, off, va, fsz, msz) in segs:
        print("    type=0x%x flags=0x%x offset=0x%x vaddr=0x%x filesz=0x%x memsz=0x%x"
              % (t, f, off, va, fsz, msz))
