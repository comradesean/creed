"""Made-up ELFs for the tools in research/tools: the game's programs are not needed."""

import struct
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import pytest

CODE = 0x10000
DATA = 0x30000
CODE_AT = 0x200  # in the file
BLR = 0x4E800020

sys.path.insert(0, str(Path(__file__).parents[2] / "research" / "tools"))


def _elf(
    code: Sequence[int], functions: Sequence[int], data: Sequence[int] = (), machine: int = 21
) -> bytes:
    """Code at CODE, and at DATA a descriptor for each function, then `data`. A section covers
    the descriptors alone, as in the game's programs."""
    code_bytes = struct.pack(f">{len(code)}I", *code)
    descriptors = b"".join(struct.pack(">II", function, 0x38000) for function in functions)
    data_bytes = descriptors + struct.pack(f">{len(data)}I", *data)
    data_at = CODE_AT + len(code_bytes)
    sections_at = data_at + len(data_bytes)
    header = struct.pack(
        ">4sBB10xHHIQQQIHHHHHH",
        *(b"\x7fELF", 2, 2, 2, machine, 1, CODE, 64, sections_at, 0, 64, 56, 2, 64, 3, 0),
    )
    segments = b"".join(
        struct.pack(">IIQQQQQQ", 1, flags, at, address, address, size, size, 0x10000)
        for flags, at, address, size in (
            (5, CODE_AT, CODE, len(code_bytes)),
            (6, data_at, DATA, len(data_bytes)),
        )
    )
    sections = bytes(64) + b"".join(
        struct.pack(">IIQQQQIIQQ", 0, 1, flags, address, at, size, 0, 0, 4, 0)
        for flags, address, at, size in (
            (6, CODE, CODE_AT, len(code_bytes)),
            (3, DATA, data_at, len(descriptors)),
        )
    )
    return (header + segments).ljust(CODE_AT, b"\0") + code_bytes + data_bytes + sections


@pytest.fixture
def elf() -> Callable[..., bytes]:
    return _elf


@pytest.fixture
def program_of() -> Callable[..., Any]:
    """A program from its instructions: one function at CODE, and a `blr` after it."""
    pytest.importorskip("capstone", reason="the `research` extra is not installed")
    from program import Program

    def build(*words: int, data: Sequence[int] = ()) -> Program:
        return Program(_elf([*words, BLR], [CODE, CODE + 4 * len(words)], data))

    return build
