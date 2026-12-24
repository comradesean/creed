"""research/tools/program.py on a made-up ELF (conftest.py)."""

import hashlib
from collections.abc import Callable
from pathlib import Path

import pytest

pytest.importorskip("capstone", reason="the `research` extra is not installed")

from program import Program, ProgramError, branch_target, register_set

_CODE = 0x10000
_DATA = 0x30000

#: Two functions: the first calls the second.
_WORDS = (
    0xF821FF91,  # 10000 stdu r1, -0x70(r1)
    0x4800000D,  # 10004 bl 0x10010
    0x4E800020,  # 10008 blr
    0x60000000,  # 1000c nop
    0x38600007,  # 10010 li r3, 7
    0x4E800020,  # 10014 blr
)
_FUNCTIONS = (_CODE, _CODE + 0x10)

Elf = Callable[..., bytes]


@pytest.fixture
def program(elf: Elf) -> Program:
    return Program(elf(_WORDS, _FUNCTIONS))


def test_addresses_map_to_the_file(program: Program) -> None:
    assert program.offset(_CODE + 4) == 0x204
    assert program.offset(_DATA) == 0x218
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


def test_branch_targets_go_both_ways() -> None:
    assert branch_target(0x10000, 0x48000010) == 0x10010  # b
    assert branch_target(0x10000, 0x4BFFFFF1) == 0xFFF0  # bl
    assert branch_target(0x10000, 0x419E0008) == 0x10008  # beq cr7
    assert branch_target(0x10000, 0x409EFFFC) == 0xFFFC  # bne cr7


@pytest.mark.parametrize(
    ("word", "register"),
    [
        (0x38600007, 3),  # li r3, 7
        (0x80890004, 4),  # lwz r4, 4(r9)
        (0x7C7D1B78, 29),  # mr r29, r3
        (0x7C641A14, 3),  # add r3, r4, r3
        (0x57E4063E, 4),  # clrlwi r4, r31, 24
        (0x7BE40020, 4),  # clrldi r4, r31, 32
        (0x90890004, None),  # stw r4, 4(r9)
        (0x7F832000, None),  # cmpw cr7, r3, r4
        (0x4E800020, None),  # blr
    ],
)
def test_the_register_that_an_instruction_sets(word: int, register: int | None) -> None:
    assert register_set(word) == register


def test_other_uses_finds_all_but_calls(elf: Elf) -> None:
    code = [
        0x48000011,  # 10000 bl 0x10010
        0x4800000C,  # 10004 b 0x10010
        0x419E0008,  # 10008 beq cr7, 0x10010
        0x60000000,
        0x4E800020,  # 10010 blr
    ]
    target = _CODE + 0x10
    program = Program(elf(code, [_CODE, _CODE], data=[1, target]))
    assert program.other_uses(target) == [_CODE + 4, _CODE + 8, _DATA + 0x14]
    assert Program(elf(code, [_CODE, target])).other_uses(target)[-1] == _DATA + 8


def test_a_file_with_another_md5_is_refused(elf: Elf, tmp_path: Path) -> None:
    path = tmp_path / "program.elf"
    path.write_bytes(elf(_WORDS, _FUNCTIONS))
    right = hashlib.md5(path.read_bytes(), usedforsecurity=False).hexdigest()
    assert Program.open(path, right).functions
    with pytest.raises(ProgramError, match="MD5"):
        Program.open(path, "0" * 32)


def test_another_kind_of_file_is_refused(elf: Elf) -> None:
    for data in (b"", b"MZ" + bytes(100), elf(_WORDS, _FUNCTIONS, machine=62)):
        with pytest.raises(ProgramError):
            Program(data)


def test_a_missing_path_names_the_variable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ACB_MP", raising=False)
    with pytest.raises(ProgramError, match="ACB_MP"):
        Program.from_environment("ACB_MP")
