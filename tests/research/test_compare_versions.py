"""The masking of research/tools/compare_versions.py on made-up instructions (conftest.py)."""

from collections.abc import Callable

import pytest

pytest.importorskip("capstone", reason="the `research` extra is not installed")

from compare_versions import shape
from program import Program

_CODE = 0x10000
_NOP = 0x60000000
_BLR = 0x4E800020

Build = Callable[..., Program]


def _same(program_of: Build, one: list[int], other: list[int]) -> bool:
    first, second = (shape(program_of(*code), _CODE).words for code in (one, other))
    return first == second


@pytest.mark.parametrize(
    ("one", "other"),
    [
        ([0x48000101], [0x48000201]),  # bl elsewhere
        ([0x48001000], [0x48002000]),  # b out of the function
        ([0x80628000], [0x80629000]),  # lwz r3, n(r2): a place in the table of contents
        ([0x3D200123, 0x39294567], [0x3D200124, 0x39291234]),  # lis r9; addi r9, r9
        ([0x3D200123, 0x80694567], [0x3D200124, 0x80691234]),  # lis r9; lwz r3, n(r9)
        # lis r9; std r9, 0x70(r1); ld r10, 0x70(r1); addi r10, r10: kept on the stack
        (
            [0x3D200123, 0xF9210070, 0xE9410070, 0x394A4567],
            [0x3D200124, 0xF9210070, 0xE9410070, 0x394A1234],
        ),
        ([0x38600007, _BLR, _NOP, _NOP], [0x38600007, _BLR]),  # padding at the end
    ],
)
def test_addresses_are_masked(program_of: Build, one: list[int], other: list[int]) -> None:
    assert _same(program_of, one, other)


@pytest.mark.parametrize(
    ("one", "other"),
    [
        ([0x38A00004], [0x38A00008]),  # li r5, 4: the size of a value
        ([0x38830004], [0x38830008]),  # addi r4, r3, n: an offset into a structure
        ([0x80690004], [0x80690008]),  # lwz r3, n(r9), where r9 holds no address half
        ([0x80690004], [0x80890004]),  # another register
        ([0x48000101], [0x48000100]),  # a call and a jump
        # lis r9; li r9, 0; lwz r3, n(r9): r9 was overwritten
        ([0x3D200123, 0x39200000, 0x80690004], [0x3D200123, 0x39200000, 0x80690008]),
        # lis r3; bl; lwz r4, n(r3): the call returned another value in r3
        ([0x3C600123, 0x48000101, 0x80830004], [0x3C600123, 0x48000101, 0x80830008]),
        # beq to the next instruction, and over it
        ([0x419E0004, 0x38600001, 0x38600002], [0x419E0008, 0x38600001, 0x38600002]),
    ],
)
def test_all_else_counts(program_of: Build, one: list[int], other: list[int]) -> None:
    assert not _same(program_of, one, other)


def test_jumps_inside_do_not_depend_on_padding(program_of: Build) -> None:
    plain = [0x419E0008, 0x38600001, 0x38600002]
    padded = [0x419E000C, 0x38600001, _NOP, 0x38600002]
    assert _same(program_of, plain, padded)


def test_calls_are_kept_in_order(program_of: Build) -> None:
    code = shape(program_of(0x48000101, _NOP, 0x48000201, 0x48001000), _CODE)
    assert code.calls == (_CODE + 0x100, _CODE + 0x208, _CODE + 0x100C)
