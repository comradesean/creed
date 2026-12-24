"""Whether 1.0 and 1.05 build each request and read each reply with the same code.

    python research/tools/compare_versions.py [-v]      (-v: a line for each function)

Needs all four variables of program.py. For every writer and reply decoder that list_calls.py
assigns, single-player program first, it looks in 1.05 for the function with the same
instructions once addresses are masked: call targets, jumps out of the function, absolute
addresses and offsets into the table of contents. Offsets into structures, constants and
register numbers all count, so the match is exact and there is no similarity threshold. Only
the padding for alignment is ignored.

- `same`: one function of 1.05 matches, and so does every function it calls, to any depth, that
  leads to the reading or writing of a value. Calls through a pointer are not followed. The two
  functions that move bytes in and out of a message, and the library code that at least half
  of the writers or of the decoders call (the envelope, sending, errors), are left out here:
  they are compared once, and listed as `shared`.
- `different`: one of these does not match, or the function itself does not and one function of
  1.05 is left over with the same role: the same method number, or for a decoder the same number
  of methods. Whether the bytes on the wire differ is then for a person to read.
- `not found`: neither.
"""

from __future__ import annotations

import sys
from collections import Counter, defaultdict
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from functools import cached_property

import list_calls
from list_calls import Client, Source
from program import Program

_PADDING = {0, 0x60000000, 0x48000000}  # zero, `nop`, a jump to itself
_RETURN = 0x4E800020  # `blr`
_STACK = 1
_TABLE = 2  # r2, the table-of-contents pointer
_RESULT = 3  # r3, the one register that a call sets and the code after it reads
# The extended opcodes of 31 that set their second register, and those that set none.
_SET_BASE = {24, 26, 27, 28, 60, 124, 284, 316, 412, 444, 476, 536, 539, 792, 794, 824, 922, 954}
_SET_BASE |= {826, 827, 986}  # shifts and sign extensions of 64 bits
_SET_NONE = {0, 4, 32, 54, 86, 149, 150, 151, 183, 214, 215, 246, 278, 407, 467, 598, 662, 1014}
_LOADS = {32, 33, 34, 35, 40, 41, 42, 43, 58}
_WITH_OFFSET = {14, *range(32, 56), 58, 62}


type Pair = tuple[int, int]  # a function of 1.0 and its counterpart in 1.05


@dataclass(frozen=True)
class Shape:
    """A function without its addresses."""

    words: tuple[int, ...]
    calls: tuple[int, ...]  # where it calls or jumps to, in order


def _leaves(word: int) -> bool:
    return word == _RETURN or (word >> 26 == 18 and not word & 1)


def shape(program: Program, function: int) -> Shape:
    size = program.end_of(function) - function
    words = [
        (function + 4 * index, word)
        for index, word in enumerate(program.instructions(function, size))
        if word not in _PADDING
    ]
    # What follows a jump or a return at the very end is padding: nothing reaches it.
    while len(words) > 1 and _leaves(words[-1][1]) and _leaves(words[-2][1]):
        words.pop()
    place = {address: index for index, (address, _) in enumerate(words)}
    masked = []
    calls = []
    halves: set[int] = set()  # the registers with the upper half of an address
    saved: set[int] = set()  # and the places on the stack
    for address, word in words:
        opcode, target, base = word >> 26, word >> 21 & 31, word >> 16 & 31
        if opcode == 18:
            to = address + ((word & 0x3FFFFFC) ^ 0x2000000) - 0x2000000
            if word & 1:
                halves.discard(_RESULT)
            if word & 1 or to not in place:
                calls.append(to)
                word = opcode << 26 | word & 1
            else:
                word = opcode << 26 | place[to]
        elif opcode == 16:
            to = address + ((word & 0xFFFC) ^ 0x8000) - 0x8000
            word = word & 0xFFFF0000 | place.get(to, 0xFFFF)
        elif opcode == 15 and base == 0:
            halves.add(target)
            word &= 0xFFFF0000
        elif opcode in (58, 62) and base == _STACK:
            if opcode == 62:
                (saved.add if target in halves else saved.discard)(word & 0xFFFC)
            else:
                (halves.add if word & 0xFFFC in saved else halves.discard)(target)
        elif opcode in _WITH_OFFSET:
            if base == _TABLE or base in halves:
                word &= 0xFFFF0000
            if opcode == 14 or opcode in _LOADS:
                halves.discard(target)
        elif opcode in range(20, 31):
            halves.discard(base)  # these name the register they set second
        elif opcode == 31:
            extended = word >> 1 & 0x3FF
            if extended not in _SET_NONE:
                halves.discard(base if extended in _SET_BASE else target)
        elif opcode in (7, 8, 12, 13):
            halves.discard(target)
        masked.append(word)
    return Shape(tuple(masked), tuple(calls))


@dataclass(frozen=True)
class Result:
    protocol: int
    method: int | None  # None for the decoder of the protocol's replies
    function: int
    verdict: str
    found: int | None = None
    reason: str = ""


class Comparison:
    """One program in two versions."""

    def __init__(self, old: Program, new: Program, source: Source) -> None:
        self.old = old
        self.new = new
        self.source = source
        self._matches: dict[int, int | None] = {}
        self._shapes: dict[int, Shape] = {}
        self._on_wire: dict[int, bool] = {}
        self._agrees: dict[Pair, Pair | None] = {}
        self._shared_pairs: set[Pair] = set()

    @cached_property
    def _by_words(self) -> dict[tuple[int, ...], list[int]]:
        found = defaultdict(list)
        for function in self.new.functions:
            found[shape(self.new, function).words].append(function)
        return found

    def shape_of(self, function: int) -> Shape:
        if function not in self._shapes:
            self._shapes[function] = shape(self.old, function)
        return self._shapes[function]

    def match(self, function: int) -> int | None:
        """The one function of 1.05 with the same instructions."""
        if function not in self._matches:
            same = self._by_words.get(self.shape_of(function).words, [])
            self._matches[function] = same[0] if len(same) == 1 else None
        return self._matches[function]

    def _carries_values(self, function: int) -> bool:
        """Whether a function of 1.0 reads or writes values, itself or through what it calls."""
        if function in self.shared:
            return function in self.source.streams
        if function not in self._on_wire:
            self._on_wire[function] = function in self.source.streams  # and ends a recursion
            self._on_wire[function] |= any(map(self._carries_values, self.shape_of(function).calls))
        return self._on_wire[function]

    def disagreement(self, function: int, found: int) -> Pair | None:
        """The first function under `function`, or itself, that is not the same in `found`."""
        if function in self.shared:
            return None
        pair = function, found
        if pair not in self._agrees:
            self._agrees[pair] = None  # ends a recursion
            old, new = self.shape_of(function), shape(self.new, found)
            if old.words != new.words:
                self._agrees[pair] = pair
            else:
                below = (
                    self.disagreement(*calls)
                    for calls in zip(old.calls, new.calls, strict=True)
                    if self._carries_values(calls[0])
                )
                self._agrees[pair] = next((at for at in below if at is not None), None)
        return self._agrees[pair]

    @cached_property
    def shared(self) -> set[int]:
        """The functions of 1.0 that belong to no call in particular."""
        clients = self.source.clients.values()
        writers = [function for client in clients for function in client.writers.values()]
        decoders = [client.decoder for client in clients if client.decoder]
        found = set(self.source.streams)
        for group in (writers, decoders):
            uses = Counter(to for each in group for to in set(self.shape_of(each).calls))
            found |= {to for to, count in uses.items() if count >= len(group) / 2}
        return found

    def changed_shared(self) -> list[int]:
        """The shared functions that differ from what stands in their place in 1.05."""
        return sorted(
            old
            for old, new in self._shared_pairs
            if self.shape_of(old).words != shape(self.new, new).words
        )

    def _what_differs(self, function: int, found: int) -> str:
        old, new = self.shape_of(function).calls, shape(self.new, found).calls
        if len(old) != len(new) or any(
            self.disagreement(*pair) for pair in zip(old, new, strict=True)
        ):
            return "other calls"
        return "the same calls in the same order"

    def helpers(self) -> tuple[int, int]:
        """The writer of method numbers and its reader, in 1.05."""
        found = self.match(self.source.write_method), self.match(self.source.get_method)
        if found[0] is None or found[1] is None:
            raise SystemExit(f"{self.new.name}: the library functions for methods were not found")
        return found[0], found[1]

    def results(self) -> Iterator[Result]:
        write_method, get_method = self.helpers()
        pairs = [
            (protocol, method, function)
            for protocol, client in self.source.clients.items()
            for method, function in _functions(client)
        ]
        matched = {self.match(function) for *_, function in pairs}
        left_writers = defaultdict(list)
        for call in self.new.callers[write_method]:
            function = self.new.function_at(call)
            if function not in matched:
                method = list_calls.constant_before(self.new, call, 4)
                left_writers[method].append(function)
        left_decoders = {self.new.function_at(call) for call in self.new.callers[get_method]}
        left_decoders -= matched
        for protocol, method, function in pairs:
            found = self.match(function)
            if found is not None:
                shared = zip(
                    self.shape_of(function).calls, shape(self.new, found).calls, strict=True
                )
                self._shared_pairs.update(pair for pair in shared if pair[0] in self.shared)
                differs = self.disagreement(function, found)
                if differs is None:
                    yield Result(protocol, method, function, "same", found)
                else:
                    reason = f"in {differs[0]:#x}, {self._what_differs(*differs)}"
                    yield Result(protocol, method, function, "different", found, reason)
                continue
            if method is None:
                known = list_calls.decoded(self.old, function)
                left = [f for f in left_decoders if _decodes(self.new, f, known)]
            else:
                left = left_writers[method]
            if len(left) == 1:
                reason = self._what_differs(function, left[0])
                yield Result(protocol, method, function, "different", left[0], reason)
            else:
                yield Result(protocol, method, function, "not found")


def _functions(client: Client) -> Iterator[tuple[int | None, int]]:
    if client.decoder:
        yield None, client.decoder
    yield from client.writers.items()


def _decodes(program: Program, function: int, methods: range) -> bool:
    try:
        return list_calls.decoded(program, function) == methods
    except list_calls.ProgramError:
        return False


def main(arguments: Sequence[str]) -> None:
    for source, newer in ((list_calls.EBOOT, "ACB_EBOOT_105"), (list_calls.MP, "ACB_MP_105")):
        old, new = Program.from_environment(source.variable), Program.from_environment(newer)
        comparison = Comparison(old, new, source)
        results = list(comparison.results())
        print(f"{old.name} against {new.name}: {dict(Counter(r.verdict for r in results))}")
        changed = ", ".join(f"{function:#x}" for function in comparison.changed_shared())
        print(f"  shared: {len(comparison.shared)} functions, of which differ: {changed or 'none'}")
        for result in results:
            if result.verdict != "same" or "-v" in arguments:
                what = "replies" if result.method is None else f"method {result.method}"
                found = f" {result.found:#x}" if result.found else ""
                where = f"{result.verdict} {result.function:#x}{found} {result.reason}".rstrip()
                print(f"  {result.protocol:#04x} {what}: {where}")


if __name__ == "__main__":
    main(sys.argv[1:])
