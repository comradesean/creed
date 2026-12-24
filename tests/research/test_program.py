"""research/tools/program.py, on a made-up ELF: the game's programs are not needed."""

import hashlib
import struct
import sys
from pathlib import Path

import pytest

pytest.importorskip("capstone", reason="the `research` extra is not installed")
sys.path.insert(0, str(Path(__file__).parents[2] / "research" / "tools"))

from program import Program, ProgramError

_CODE = 0x10000
_DATA = 0x30000
_CODE_AT = 0x200  # in the file
_DATA_AT = 0x300

#: Two functions: the first calls the second, and each has a descriptor in the data.
_INSTRUCTIONS = struct.pack(
    ">6I",
    0xF821FF91,  # 10000 stdu r1, -0x70(r1)
    0x4800000D,  # 10004 bl 0x10010
    0x4E800020,  # 10008 blr
    0x60000000,  # 1000c nop
    0x38600007,  # 10010 li r3, 7
    0x4E800020,  # 10014 blr
)
_DESCRIPTORS = struct.pack(">4I", _CODE, 0x38000, _CODE + 0x10, 0x38000)


def _elf(machine: int = 21) -> bytes:
    header = struct.pack(
        ">4sBB10xHHIQQQIHHHHHH",
        *(b"\x7fELF", 2, 2, 2, machine, 1, _CODE, 64, 0x400, 0, 64, 56, 2, 64, 3, 0),
    )
    segments = b"".join(
        struct.pack(">IIQQQQQQ", 1, flags, at, address, address, size, size, 0x10000)
        for flags, at, address, size in (
            (5, _CODE_AT, _CODE, len(_INSTRUCTIONS)),
            (6, _DATA_AT, _DATA, len(_DESCRIPTORS)),
        )
    )
    sections = bytes(64) + b"".join(
        struct.pack(">IIQQQQIIQQ", 0, 1, flags, address, at, size, 0, 0, 4, 0)
        for flags, address, at, size in (
            (6, _CODE, _CODE_AT, len(_INSTRUCTIONS)),
            (3, _DATA, _DATA_AT, len(_DESCRIPTORS)),
        )
    )
    file = (header + segments).ljust(_CODE_AT, b"\0") + _INSTRUCTIONS
    file = file.ljust(_DATA_AT, b"\0") + _DESCRIPTORS
    return file.ljust(0x400, b"\0") + sections


@pytest.fixture
def program() -> Program:
    return Program(_elf())


def test_addresses_map_to_the_file(program: Program) -> None:
    assert program.offset(_CODE + 4) == _CODE_AT + 4
    assert program.offset(_DATA) == _DATA_AT
    assert program.u32(_DATA + 8) == _CODE + 0x10
    assert _CODE + 0x18 not in program


def test_an_address_outside_the_segments_is_refused(program: Program) -> None:
    for address in (0, _CODE - 4, _CODE + 0x18, _DATA + 0x10):
        with pytest.raises(ProgramError, match="in no segment"):
            program.offset(address)
    with pytest.raises(ProgramError, match="in no segment"):
        program.read(_CODE + 0x14, 8)  # runs over the end


def test_functions_and_callers(program: Program) -> None:
    assert program.descriptors == {_DATA: _CODE, _DATA + 8: _CODE + 0x10}
    assert program.functions == [_CODE, _CODE + 0x10]
    assert program.callers == {_CODE + 0x10: [_CODE + 4]}
    assert program.function_at(_CODE + 8) == _CODE
    names = [each.mnemonic for each in program.disassemble(_CODE, _CODE + 0xC)]
    assert names == ["stdu", "bl", "blr"]


def test_a_file_with_another_md5_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "program.elf"
    path.write_bytes(_elf())
    right = hashlib.md5(_elf(), usedforsecurity=False).hexdigest()
    assert Program.open(path, right).functions
    with pytest.raises(ProgramError, match="MD5"):
        Program.open(path, "0" * 32)


def test_another_kind_of_file_is_refused() -> None:
    for data in (b"", b"MZ" + bytes(100), _elf(machine=62)):
        with pytest.raises(ProgramError):
            Program(data)


def test_a_missing_path_names_the_variable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ACB_MP", raising=False)
    with pytest.raises(ProgramError, match="ACB_MP"):
        Program.from_environment("ACB_MP")
