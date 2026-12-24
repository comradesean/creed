"""One PlayStation 3 executable (big-endian PowerPC, 64-bit ELF), read by runtime address.

The programs belong to the owner of the game and are never in the repository. Set the
environment variables of `PROGRAMS` to their paths. A file with another MD5 is refused, as every
address in the notes belongs to exactly one build.
"""

from __future__ import annotations

import bisect
import hashlib
import os
import struct
import sys
from array import array
from collections import defaultdict
from collections.abc import Iterator
from functools import cached_property
from pathlib import Path

import capstone  # type: ignore[import-untyped]

#: Environment variable -> (name of the program in notes, MD5). From
#: docs/superpowers/specs/2026-12-24-python-rewrite-design.md, "The executables".
PROGRAMS = {
    "ACB_EBOOT": ("EBOOT.elf 1.0", "d26ad03546e70e81793ded4887f95bcb"),
    "ACB_MP": ("mp_scimitar_fin.elf 1.0", "eef169923c5734543d2efafe15a2084b"),
    "ACB_EBOOT_105": ("scimitar_final.elf 1.05", "d50b91e46a241354e9ed77a8dc5680be"),
    "ACB_MP_105": ("mp_scimitar_fin.elf 1.05", "45da115c8b9f8b2a88123a15f1577143"),
}

_ELF_HEADER = struct.Struct(">4sBB10xHHIQQQIHHHHHH")
_SEGMENT = struct.Struct(">IIQQQQQQ")
_SECTION = struct.Struct(">IIQQQQIIQQ")
_LOAD = 1
_PROGBITS = 1
_SECTION_EXECUTABLE = 4
_EXECUTABLE = 1


class ProgramError(Exception):
    pass


class Program:
    """The loaded segments of an ELF, and the functions in them.

    Only a function whose address is taken has a descriptor (.opd), so `functions` adds the
    targets of calls and jumps. One that is reached in no such way is counted as part of the
    function before it.
    """

    def __init__(self, data: bytes, name: str = "program") -> None:
        if len(data) < _ELF_HEADER.size:
            raise ProgramError(f"{name}: too short for an ELF")
        magic, bits, order, _, machine, _, _, ph, sh, _, _, ph_size, ph_n, sh_size, sh_n, _ = (
            _ELF_HEADER.unpack_from(data)
        )
        if (magic, bits, order, machine) != (b"\x7fELF", 2, 2, 21):
            raise ProgramError(f"{name}: not a big-endian PowerPC64 ELF")
        self.name = name
        self._data = data
        #: (runtime address, size in the file, file offset, executable)
        self.segments: list[tuple[int, int, int, bool]] = []
        for index in range(ph_n):
            kind, flags, offset, address, _, size, _, _ = _SEGMENT.unpack_from(
                data, ph + index * ph_size
            )
            if kind == _LOAD and size:
                self.segments.append((address, size, offset, bool(flags & _EXECUTABLE)))
        self.sections = [
            _SECTION.unpack_from(data, sh + index * sh_size) for index in range(sh_n if sh else 0)
        ]
        self._engine = capstone.Cs(
            capstone.CS_ARCH_PPC, capstone.CS_MODE_64 | capstone.CS_MODE_BIG_ENDIAN
        )
        self._engine.skipdata = True  # the tables of `switch` lie between the instructions

    @classmethod
    def open(cls, path: str | Path, md5: str, name: str = "program") -> Program:
        data = Path(path).read_bytes()
        found = hashlib.md5(data, usedforsecurity=False).hexdigest()
        if found != md5:
            raise ProgramError(f"{name}: MD5 {found}, expected {md5}")
        return cls(data, name)

    @classmethod
    def from_environment(cls, variable: str) -> Program:
        name, md5 = PROGRAMS[variable]
        path = os.environ.get(variable)
        if not path:
            raise ProgramError(f"{name}: set {variable} to its path")
        return cls.open(path, md5, name)

    def offset(self, address: int) -> int:
        """Where the byte at a runtime address is in the file."""
        for start, size, offset, _ in self.segments:
            if start <= address < start + size:
                return offset + address - start
        raise ProgramError(f"{self.name}: {address:#x} is in no segment of the file")

    def __contains__(self, address: int) -> bool:
        return any(start <= address < start + size for start, size, _, _ in self.segments)

    def read(self, address: int, size: int) -> bytes:
        offset = self.offset(address)
        self.offset(address + size - 1)
        return self._data[offset : offset + size]

    def u32(self, address: int) -> int:
        return int.from_bytes(self.read(address, 4))

    @cached_property
    def code(self) -> list[tuple[int, int]]:
        """(start, end) of what holds instructions. The first segment also holds constants, so
        the sections decide where there are any."""
        return [
            (address, address + size)
            for _, kind, flags, address, _, size, *_ in self.sections
            if kind == _PROGBITS and flags & _SECTION_EXECUTABLE
        ] or [(start, start + size) for start, size, _, x in self.segments if x]

    def is_code(self, address: int) -> bool:
        return any(start <= address < end for start, end in self.code)

    def instructions(self, start: int, size: int) -> array[int]:
        """The 32-bit words of a range, for scans that need no disassembly."""
        words = array("I", self.read(start, size & ~3))
        if sys.byteorder == "little":
            words.byteswap()
        return words

    @cached_property
    def descriptors(self) -> dict[int, int]:
        """Descriptor address -> function address. A descriptor is the function's address and
        the table-of-contents pointer; the .opd section holds nothing else."""
        found: dict[int, int] = {}
        for _, kind, _, address, _, size, *_ in self.sections:
            if kind != _PROGBITS or size < 16 or address not in self:
                continue
            values = struct.unpack(f">{size // 4}I", self.read(address, size & ~3))
            pairs = list(zip(values[::2], values[1::2], strict=False))
            if len({toc for _, toc in pairs}) <= 4 and all(self.is_code(a) for a, _ in pairs):
                found.update((address + 8 * i, code) for i, (code, _) in enumerate(pairs))
        return found

    @cached_property
    def functions(self) -> list[int]:
        """The start of every function with a descriptor, every target of a direct call, and
        every target of a plain branch that opens a stack frame (a tail call)."""
        starts = set(self.descriptors.values())
        starts.update(self.callers)
        starts.update(target for target in self.branches if self._opens_frame(target))
        return sorted(starts)

    def _opens_frame(self, address: int) -> bool:
        """Whether one of the first three instructions is `stdu r1, -n(r1)`."""
        return address + 12 in self and any(
            self.u32(address + 4 * index) & 0xFFFF8003 == 0xF8218001 for index in range(3)
        )

    @cached_property
    def callers(self) -> dict[int, list[int]]:
        """Function -> the addresses of the direct calls (`bl`) to it."""
        return self._targets(linked=1)

    @cached_property
    def branches(self) -> dict[int, list[int]]:
        """Address -> the addresses of the unconditional jumps (`b`) to it."""
        return self._targets(linked=0)

    def _targets(self, linked: int) -> dict[int, list[int]]:
        found: dict[int, list[int]] = defaultdict(list)
        for start, end in self.code:
            words = self.instructions(start, end - start)
            for index, word in enumerate(words):
                if word >> 26 == 18 and word & 3 == linked:
                    at = start + 4 * index
                    target = at + ((word & 0x3FFFFFC) ^ 0x2000000) - 0x2000000
                    if self.is_code(target):
                        found[target].append(at)
        return dict(found)

    def function_at(self, address: int) -> int:
        """The start of the function that holds an address."""
        index = bisect.bisect_right(self.functions, address)
        return self.functions[index - 1]

    def end_of(self, function: int) -> int:
        """The start of the next function."""
        index = bisect.bisect_right(self.functions, function)
        return self.functions[index] if index < len(self.functions) else function + 4

    def disassemble(self, start: int, end: int) -> Iterator[capstone.CsInsn]:
        yield from self._engine.disasm(self.read(start, end - start), start)
