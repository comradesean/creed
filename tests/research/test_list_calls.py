"""The scans of research/tools/list_calls.py on short made-up instructions (conftest.py)."""

from collections.abc import Callable
from typing import Any

import pytest

pytest.importorskip("capstone", reason="the `research` extra is not installed")

import list_calls
from list_calls import Client, Source
from program import Program, ProgramError

_CODE = 0x10000
_NOP = 0x60000000
_BLR = 0x4E800020

Build = Callable[..., Program]


@pytest.mark.parametrize(
    ("before", "expected"),
    [
        ([0x3880002A], 0x2A),  # li r4, 0x2a
        ([0x38800000], 0),  # li r4, 0
        ([0x3880002A, 0x38A00001, 0x7C7D1B78], 0x2A),  # then li r5, 1; mr r29, r3
        ([0x3880002A, 0x38800003], 3),  # the last one counts
        ([0x3880002A, 0x4800003D], None),  # a call in between
        ([0x3880002A, 0x7FE4FB78], None),  # then mr r4, r31
        ([0x3880002A, 0x57E4063E], None),  # then clrlwi r4, r31, 24
        ([0x3880002A, 0x789C0020], 0x2A),  # then clrldi r28, r4, 32: r4 is read
        ([0x3880002A, 0x7BE40020], None),  # then clrldi r4, r31, 32
        ([0x3880002A, 0x88830018], None),  # then lbz r4, 0x18(r3)
        ([0x3880002A, 0x3C800001], None),  # then lis r4, 1
        ([0x38840001], None),  # addi r4, r4, 1
        ([0x3880FFFF], None),  # li r4, -1
        ([_NOP], None),
    ],
)
def test_constant_before(program_of: Build, before: list[int], expected: int | None) -> None:
    program = program_of(*before, 0x48000101)
    assert list_calls.constant_before(program, _CODE + 4 * len(before), 4) == expected


def test_a_constant_of_another_function_does_not_count(elf: Callable[..., bytes]) -> None:
    code = [0x3880002A, _NOP, 0x48000101]  # li r4, 0x2a; and the next function
    program = Program(elf(code, [_CODE, _CODE + 4]))
    assert list_calls.constant_before(program, _CODE + 8, 4) is None


@pytest.mark.parametrize(
    ("code", "last"),
    [
        ([0x28030008, 0x4E800420], 9),  # cmplwi r3, 8; bctr: a table from 0x8001 on
        ([0x2F800004, 0x28030008], 9),  # a small cmpwi before it says nothing
        ([0x28038001, 0x28038005, 0x28038003], 5),  # numbers, in any order
        ([0x60008002, 0x2F830000], 2),  # ori r0, r0, 0x8002
    ],
)
def test_decoded(program_of: Build, code: list[int], last: int) -> None:
    assert list_calls.decoded(program_of(*code), _CODE) == range(1, last + 1)


def test_a_decoder_that_compares_with_nothing_is_refused(program_of: Build) -> None:
    with pytest.raises(ProgramError, match="no method number"):
        list_calls.decoded(program_of(_NOP), _CODE)


# A program with all that `prove` and `registrations` look at, one function each 16 bytes.

_SEND, _WRITE, _GET, _REPLY, _AGAIN, _SET, _NEW = (_CODE + 0x10 * i for i in range(7))
_WRITER, _REGISTER = _CODE + 0x70, _CODE + 0x90


def _call(at: int, to: int) -> int:
    return 0x48000001 | (to - at) & 0x3FFFFFC


def _code(**changes: int) -> list[int]:
    """`changes`: an instruction by its address, as `at_10070`."""
    code = dict.fromkeys(range(_CODE, _CODE + 0xC0, 4), _NOP)
    code |= {start + 0xC: _BLR for start in range(_CODE, _CODE + 0xC0, 0x10)}
    code |= {
        _NEW: _call(_NEW, _SET),  # a constructor: registers the number it is given
        _WRITER: 0x38800007,  # li r4, 7
        _WRITER + 4: _call(_WRITER + 4, _WRITE),
        _WRITER + 8: _call(_WRITER + 8, _AGAIN),
        _WRITER + 0xC: _call(_WRITER + 0xC, _SEND),
        _REGISTER: 0x38800000,  # li r4, 0
        _REGISTER + 4: _call(_REGISTER + 4, _NEW),
        _REGISTER + 8: 0x3880002A,  # li r4, 0x2a
        _REGISTER + 0xC: _call(_REGISTER + 0xC, _SET),
    }
    code |= {int(name.removeprefix("at_"), 16): word for name, word in changes.items()}
    return [code[address] for address in sorted(code)]


def _source(**changes: Any) -> Source:
    values: dict[str, Any] = {
        "variable": "",
        "ddl": "",
        "write_method": _WRITE,
        "get_method": _GET,
        "send": _SEND,
        "streams": (0, 0),
        "registrations": {_SET: 4},
        "constructors": frozenset([_NEW]),
        "copies": {},
        "write_reply": _REPLY,
        "write_again": _AGAIN,
        "clients": {0x2A: Client(None, {7: _WRITER}, "")},
    }
    return Source(**values | changes)


@pytest.fixture
def build(elf: Callable[..., bytes]) -> Build:
    def built(data: tuple[int, ...] = (), **changes: int) -> Program:
        return Program(elf(_code(**changes), [_WRITER, _REGISTER], data))

    return built


def test_the_made_up_program_passes(build: Build) -> None:
    program = build()
    list_calls.prove(program, _source())
    assert list_calls.registrations(program, _source()) == {0x2A: [_REGISTER + 0xC]}
    assert list_calls.writers(program, _source()) == {_WRITER: 7}


@pytest.mark.parametrize("function", [_SEND, _WRITE, _AGAIN, _REPLY])
def test_a_pointer_to_a_library_function_is_refused(build: Build, function: int) -> None:
    with pytest.raises(ProgramError, match="also used at 0x30010"):
        list_calls.prove(build(data=(function,)), _source())


def test_a_jump_to_send_is_refused(build: Build) -> None:
    jump = _call(0x100A0, _SEND) & ~1
    with pytest.raises(ProgramError, match="also used at 0x100a0"):
        list_calls.prove(build(at_100a0=jump), _source())


def test_a_sender_without_a_method_number_is_refused(build: Build) -> None:
    with pytest.raises(ProgramError, match="0x10090 sends and writes no method number"):
        list_calls.prove(build(at_100a0=_call(0x100A0, _SEND)), _source())


def test_a_method_number_of_unknown_origin_is_refused(build: Build) -> None:
    program = build(at_10070=_NOP)
    with pytest.raises(ProgramError, match="no constant method number at 0x10074"):
        list_calls.writers(program, _source())


def test_a_registration_without_a_constant_has_to_be_explained(build: Build) -> None:
    program = build(at_10098=0x7FE4FB78)  # mr r4, r31
    with pytest.raises(ProgramError, match="no constant protocol number at 0x1009c"):
        list_calls.registrations(program, _source())
    assert not list_calls.registrations(program, _source(copies={_REGISTER: "a reason"}))


def test_a_constructor_that_is_given_a_number_is_refused(build: Build) -> None:
    program = build(at_10090=0x38800005)  # li r4, 5
    with pytest.raises(ProgramError, match="a constructor gets a number at 0x10094"):
        list_calls.registrations(program, _source())


def test_a_jump_to_a_helper_registers_too(build: Build) -> None:
    program = build(at_1009c=_call(0x1009C, _SET) & ~1)
    assert list_calls.registrations(program, _source()) == {0x2A: [_REGISTER + 0xC]}
