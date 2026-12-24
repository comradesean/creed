"""Every call that the 1.0 programs can make, as research/calls-1.00.json.

    python research/tools/list_calls.py [output]      (default: research/calls-1.00.json)

Needs ACB_EBOOT and ACB_MP (see program.py). Two scans do the work:

- *Registrations*: calls of `SetProtocolID` and of the two helpers that call it, with a
  constant protocol number.
- *Writers*: calls of the one library function that writes a method number into a request, with
  a constant number. Each call of the game has a function of its own that holds one such site.

Every request is sent by a function that holds such a site, and nothing takes the address of the
library function, so a method without a writer cannot be sent, not even through a function
pointer. `prove` checks this on every run (research/notes/2026-12-24-call-audit.md). A writer does
not say its protocol, which it reads from its object. `MP` and `EBOOT` assign it, with the reason,
and the tool stops at a writer, a registration or a call without a constant they do not explain.

The overlay, UPlayBrowser.ppu.elf, is a third program that this tool cannot read, and the calls
the server makes have no writer in a client. `_ELSEWHERE` lists both, each with its source. A
protocol that the overlay registers without a known call has one row with the method null and the
status `open`: it may send something there, and nobody has looked.
"""

from __future__ import annotations

import json
import re
import sys
from collections import Counter, defaultdict
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from program import Program, ProgramError, register_set

from acb.builds import v1_00

_ROOT = Path(__file__).parents[2]
_OVERLAY = "UPlayBrowser.ppu.elf 1.0"
_SERVER = "the server"

DESCRIBED, OPEN, NEVER = "described", "open", "never sent"

_DDL = "its parameters are those of the DDL"
_CAPTURED = "its calls are in our captures"
_HERMES = "wrappers load the object from the field where the registration stores it"


@dataclass(frozen=True)
class Client:
    """What one program holds for a protocol: the decoder of its replies, whose cases say which
    methods the class knows, and its writers."""

    decoder: int | None
    writers: dict[int, int]  # method -> function
    why: str  # how the writers were assigned to the protocol
    ddl: str | None = None


@dataclass(frozen=True)
class Source:
    """Where a program does what this tool looks for."""

    variable: str
    ddl: str
    write_method: int  # the number is in r4
    get_method: int  # what a decoder calls first
    send: int  # what sends a request
    streams: tuple[int, int]  # what every value is written and read with
    registrations: dict[int, int]  # helper -> the register with the number
    #: Constructors of clients. They register the number they are given, and all are given 0.
    constructors: frozenset[int]
    #: What else calls a helper without a constant -> why that registers nothing new.
    copies: dict[int, str]
    #: Two library functions call `write_method` with a number they are given: one for a reply,
    #: after the result, and one that writes the number again from the object a writer filled.
    write_reply: int
    write_again: int
    clients: dict[int, Client]


MP = Source(
    variable="ACB_MP",
    ddl="mp_scimitar_fin",
    write_method=0x1416C30,
    get_method=0x1416F00,
    send=0x141E7DC,
    streams=(0x1432608, 0x1446898),
    registrations={0x1413914: 4, 0x1407DA8: 5, 0x1407AB8: 4},
    constructors=frozenset(
        [0x13D9D08, 0x13E0A68, 0x13E5C20, 0x13E7FC8, 0x13E97C0, 0x13EB938, 0x1407B08, 0x1407C58]
        + [0x141BCAC, 0x141BF0C, 0x14A31B4, 0x14ABC90, 0x14AC834, 0x14ADE38, 0x14B1B18, 0x14B4BD0]
        + [0x14B5FA8, 0x14B75D0, 0x14B7C84, 0x14BB734, 0x14C020C, 0x14C44C8]
    ),
    copies={
        0x141E27C: "gives a protocol made on demand the number of the one it is made from",
        0x1407E70: "passes the number that its object has already",
    },
    write_reply=0x1416C68,
    write_again=0x1416D18,
    clients={
        0x01: Client(None, {}, "handles a call of the server only"),
        0x03: Client(0x14C3720, {1: 0x14C3CFC, 3: 0x14C40D4}, "wrappers load the same field"),
        0x0A: Client(0x141D684, {1: 0x141FD18, 2: 0x141F8E8, 3: 0x141B0F8}, _CAPTURED),
        0x0B: Client(
            0x141C5D4,
            {1: 0x141F49C, 2: 0x141F0C0, 4: 0x141EC34},
            "4 is captured; the job of 2 is named RequestConnectionData",
        ),
        0x0E: Client(None, {}, "handles a call of the server only"),
        0x14: Client(0x14BBA5C, {}, ""),
        0x18: Client(0x13D8910, {2: 0x13DA474, 4: 0x13DA040}, "both used by PersistentStore tasks"),
        0x19: Client(
            0x140B578,
            {
                1: 0x13FBABC,
                4: 0x13FB538,
                21: 0x13FE7C0,
                23: 0x1403148,
                24: 0x1402BB8,
                26: 0x1403454,
            },
            _DDL,
            "AccountManagementProtocol",
        ),
        0x1D: Client(0x13EC8A4, {}, ""),
        0x1F: Client(0x13E787C, {2: 0x13E86C8, 8: 0x13E8B04, 9: 0x13E82F0}, _CAPTURED),
        0x21: Client(0x13E3F70, {1: 0x13E4418}, _CAPTURED),
        0x23: Client(0x14C19E0, {}, ""),
        0x24: Client(
            0x13DE760,
            {1: 0x13E1EF8, 2: 0x13E19F0, 3: 0x13E1260, 4: 0x13E0D90},
            _DDL,
            "TrackingProtocol3",
        ),
        0x27: Client(0x13E8F8C, {2: 0x13E9414}, _CAPTURED),
        0x2A: Client(
            0x14A3DB0,
            {
                1: 0x14A7188,
                2: 0x14A6A80,
                4: 0x14A66D0,
                5: 0x14A6E08,
                6: 0x14A6320,
                7: 0x14A5F70,
                8: 0x14A5BB0,
                9: 0x14A580C,
                21: 0x14A75B8,
                23: 0x14A7944,
            },
            "captured, and 6 was logged",
        ),
        0x53: Client(0x14136E4, {1: 0x13FC42C}, _CAPTURED, "SonyNPProtocol"),
        0x6C: Client(
            0x14B2AC4,
            {2: 0x14B2898, 3: 0x14B25D0, 4: 0x14B2320, 5: 0x14B2078, 6: 0x14B1DA0},
            _HERMES,
        ),
        0x6D: Client(0x14ABA74, {}, ""),
        0x6E: Client(0x14ACADC, {}, ""),
        0x70: Client(
            0x14B0B8C,
            {
                1: 0x14AD290,
                2: 0x14AFD20,
                5: 0x14AEDD4,
                6: 0x14B00DC,
                7: 0x14AF548,
                9: 0x14AD65C,
                10: 0x14AF980,
                11: 0x14B0820,
                12: 0x14AEA00,
                13: 0x14AD9E8,
                14: 0x14B04A4,
                15: 0x14AF1C8,
            },
            _HERMES,
        ),
        0x71: Client(0x14B4E48, {5: 0x14B47CC}, _HERMES),
        0x72: Client(0x14B6214, {3: 0x14B5B80}, _HERMES),
        0x74: Client(0x14B7840, {}, ""),
        0x75: Client(0x14B7B60, {}, ""),
    },
)

EBOOT = Source(
    variable="ACB_EBOOT",
    ddl="EBOOT",
    write_method=0x7485C8,
    get_method=0x7487C4,
    send=0x74EB3C,
    streams=(0x6E7F48, 0x6F6E58),
    registrations={0x745E50: 4, 0x7410A8: 5, 0x7359DC: 4},
    constructors=frozenset(
        [0x6EEC4, 0x70408, 0x346AF0, 0x442C28, 0x442D00, 0x740E60, 0x740F84, 0x74C584, 0x74C79C]
        + [0x755EA8, 0x759BE4, 0x75C2A0, 0x75C4B0, 0x75EC88, 0x7611A0, 0x762390, 0x765384]
        + [0x7684F8]
    ),
    copies={
        0x74E6C4: "gives a protocol made on demand the number of the one it is made from",
        0x741134: "passes the number that its object has already",
    },
    write_reply=0x7485FC,
    write_again=0x748684,
    clients={
        0x01: Client(None, {}, "handles a call of the server only"),
        0x0A: Client(0x74DBE4, {1: 0x74FD68, 2: 0x74F9B4, 3: 0x74BDE4}, _CAPTURED),
        0x0B: Client(0x74CCEC, {1: 0x74F610, 2: 0x74F29C, 4: 0x74EEC8}, "parameters as in mp"),
        0x0E: Client(None, {}, "handles a call of the server only"),
        0x14: Client(0x765630, {}, ""),
        0x15: Client(0x75D6C4, {}, ""),
        0x19: Client(
            0x72FE7C,
            {1: 0x73AD08, 4: 0x73616C, 21: 0x734C40, 23: 0x735CE4, 24: 0x734EF8, 26: 0x737658},
            _DDL,
            "AccountManagementProtocol",
        ),
        0x1D: Client(0x769738, {3: 0x7687B4}, _CAPTURED),
        0x1F: Client(0x75E90C, {8: 0x75F294, 10: 0x75EF34}, _CAPTURED),
        0x21: Client(0x75F67C, {1: 0x75FA54}, _CAPTURED),
        0x23: Client(
            0x764B90,
            {1: 0x762AF0, 2: 0x7628B4, 3: 0x7626D8},
            "1 is captured; one wrapper calls 2 or 3, and the decoder reads both alike",
        ),
        0x24: Client(
            0x7538D4,
            {1: 0x755AA8, 2: 0x7561EC, 3: 0x755440, 4: 0x7550B4},
            _DDL,
            "TrackingProtocol3",
        ),
        0x27: Client(0x7594E4, {2: 0x75989C}, _CAPTURED),
        0x32: Client(0x75CAB4, {}, ""),
        0x53: Client(0x72F830, {1: 0x73FAA4, 2: 0x740440}, _DDL, "SonyNPProtocol"),
        0x65: Client(0x333E54, {1: 0x3468E0}, _CAPTURED, "PlayerStatisticsProtocol"),
        0x6F: Client(0x42C14C, {1: 0x4424C4}, _CAPTURED, "TrackingExtensionProtocol"),
        0x73: Client(
            0x705F0,
            {1: 0x6FFF8, 3: 0x6FA1C, 4: 0x73FD4, 5: 0x74A68},
            _DDL,
            "AC2RomeLeaderboardProtocol",
        ),
        0x78: Client(0x442F78, {5: 0x4427AC, 8: 0x4422B8, 9: 0x4420B0}, "captured or logged"),
        0x79: Client(
            0x704E0,
            {
                1: 0x73400,
                2: 0x70208,
                3: 0x6FE10,
                4: 0x6FC28,
                5: 0x6F820,
                6: 0x6F63C,
                7: 0x6F444,
                8: 0x6F24C,
                9: 0x6F050,
            },
            _DDL,
            "ACBProxyGameProfileProtocol",
        ),
    },
)


@dataclass(frozen=True)
class Elsewhere:
    program: str
    protocol: int
    registered_at: int | None
    sent_at: dict[int | None, int | None]  # method, or None if not listed -> function
    why: str


_ELSEWHERE = (
    # The overlay's decrypted ELF is not on the PC the tool ran on. docs/uplay.md, "What the
    # login job asks for" and "Protocol ids"; docs/auth-model.md, section 4.
    Elsewhere(_OVERLAY, 0x0A, 0x2E4748, {1: 0x2CCC18, 2: 0x2CCC18, 3: None}, "jobs, docs/uplay.md"),
    Elsewhere(_OVERLAY, 0x0B, 0x2E45EC, {1: 0x2D0FCC, 4: 0x2D0FCC}, "jobs, docs/uplay.md"),
    Elsewhere(
        _OVERLAY,
        0x1D,
        0x2FC72C,
        {
            1: 0x2FE3E0,
            3: 0x2FDFB8,
            4: 0x2FDB04,
            5: 0x2FD5C0,
            6: 0x2FE814,
            7: 0x2FD0A4,
            8: 0x2FCC20,
            9: 0x2FC79C,
        },
        "stubs, docs/auth-model.md; 1 and 4 to 8 were logged by our server",
    ),
    # Only the stub of 7 has a recorded address.
    Elsewhere(_OVERLAY, 0x78, 0x13BC30, {7: 0x13FB84, 9: None, 11: None}, "stubs, docs/uplay.md"),
    # Registered (docs/uplay.md, "Protocol ids"), and what the overlay sends on them was never read.
    Elsewhere(_OVERLAY, 0x0E, 0x2DC274, {None: None}, "not listed"),
    Elsewhere(_OVERLAY, 0x15, 0x302A7C, {None: None}, "not listed"),
    Elsewhere(_OVERLAY, 0x19, 0x2E3628, {None: None}, "not listed"),
    Elsewhere(_OVERLAY, 0x24, 0x2F4A5C, {None: None}, "not listed"),
    Elsewhere(_OVERLAY, 0x32, 0x302A8C, {None: None}, "not listed"),
    # Calls of the server, by where the multiplayer program registers their handler.
    Elsewhere(_SERVER, 0x01, 0x13F1048, {1: None}, "handler 0x1416f38 takes method 1"),
    Elsewhere(_SERVER, 0x03, 0x14C478C, {2: None}, "handler 0x14c49e4; captured"),
    Elsewhere(_SERVER, 0x0E, 0x1409FB8, {1: None}, "handler 0x13f4870 takes method 1"),
)

_LOAD_IMMEDIATE = 14


def constant_before(program: Program, call: int, register: int) -> int | None:
    """The constant that an `li` puts in a register shortly before a call, if nothing else sets
    the register in between."""
    for address in range(call - 4, max(call - 64, program.function_at(call)) - 4, -4):
        word = program.u32(address)
        if word >> 26 == 18 and word & 1:
            return None  # an earlier call: the register does not survive it
        if register_set(word) == register:
            is_li = word >> 26 == _LOAD_IMMEDIATE and not word >> 16 & 31 and not word & 0x8000
            return word & 0xFFFF if is_li else None
    return None


def registrations(program: Program, source: Source) -> dict[int, list[int]]:
    """Protocol -> where it is registered. A call of a helper without a constant has to be one
    that is explained in `source`."""
    explained = source.registrations.keys() | source.constructors | source.copies.keys()
    found: dict[int, list[int]] = defaultdict(list)
    for helper, register in source.registrations.items():
        for call in program.callers.get(helper, []) + program.branches.get(helper, []):
            if number := constant_before(program, call, register):
                found[number].append(call)
            elif program.function_at(call) not in explained:
                raise ProgramError(f"{program.name}: no constant protocol number at {call:#x}")
    for function in source.constructors:
        for call in program.callers.get(function, []):
            if constant_before(program, call, 4) != 0:
                raise ProgramError(f"{program.name}: a constructor gets a number at {call:#x}")
    return dict(found)


def writers(program: Program, source: Source) -> dict[int, int]:
    """Function -> the method number it writes into a request."""
    found: dict[int, int] = {}
    for call in program.callers.get(source.write_method, []):
        function = program.function_at(call)
        method = constant_before(program, call, 4)
        if method:
            if function in found:
                raise ProgramError(f"{program.name}: {function:#x} writes two method numbers")
            found[function] = method
        elif function not in (source.write_reply, source.write_again) and not _is_handler(
            program, source, call
        ):
            raise ProgramError(f"{program.name}: no constant method number at {call:#x}")
    return found


def prove(program: Program, source: Source) -> None:
    """Checks what makes a method without a writer impossible to send, and a protocol that the
    scan did not find impossible to register: nothing uses the functions that the scans look for
    in a way the scans do not see, and only functions that write a method number send."""
    for function in (source.send, source.write_method, source.write_reply, source.write_again):
        if uses := program.other_uses(function):
            raise ProgramError(f"{program.name}: {function:#x} is also used at {uses[0]:#x}")
    described = set(program.descriptors.values())
    for function in (*source.registrations, *source.constructors, *source.copies):
        # `registrations` looks at jumps to the helpers. For the others there must be none.
        jumps = function not in source.registrations and program.branches.get(function)
        if function in described or jumps:
            raise ProgramError(f"{program.name}: {function:#x} is not only called directly")
    senders, numbering, again = (
        {program.function_at(call) for call in program.callers.get(function, [])}
        for function in (source.send, source.write_method, source.write_again)
    )
    if odd := senders - numbering:
        raise ProgramError(f"{program.name}: {min(odd):#x} sends and writes no method number")
    if odd := again - writers(program, source).keys():
        raise ProgramError(f"{program.name}: {min(odd):#x} writes a number of unknown origin")


def _is_handler(program: Program, source: Source, call: int) -> bool:
    """Whether a function without a constant answers calls, writing the method with 0x8000."""
    function = program.function_at(call)
    calls = program.callers.get(source.get_method, [])
    return any(program.function_at(at) == function for at in calls)


def decoded(program: Program, decoder: int) -> range:
    """The methods whose replies a decoder accepts. It subtracts 0x8001 and compares with the
    last index (always so before a jump table), or compares with numbers from 0x8001 on."""
    last = 0
    for instruction in program.disassemble(decoder, program.end_of(decoder)):
        operand = instruction.op_str.split(", ")[-1]
        if instruction.mnemonic in ("cmplwi", "cmpwi", "ori") and re.match(r"-?\d", operand):
            number = int(operand, 16) & 0xFFFF
            if 0x8000 < number < 0x8100:
                last = max(last, number - 0x8000)
            elif instruction.mnemonic == "cmplwi" and not last:
                return range(1, number + 2)
    if not last:
        raise ProgramError(f"{program.name}: {decoder:#x} compares with no method number")
    return range(1, last + 1)


def ddl_methods(name: str) -> dict[str, list[str]]:
    """Protocol class -> its methods in order, from the DDL embedded in a program."""
    found: dict[str, list[str]] = {}

    def item_name(node: Any) -> str:
        match = re.search(r'"nsItemName": "([^"]+)"', json.dumps(node))
        assert match
        return match[1]

    def walk(node: Any) -> None:
        if isinstance(node, list):
            for item in node:
                walk(item)
        elif isinstance(node, dict):
            if node.get("elemType") == "ProtocolDeclaration":
                items = (node.get("methods") or node["namespace"])["items"]
                found[item_name(node["decl"]) if "decl" in node else item_name(node)] = [
                    item_name(item) for item in items
                ]
            walk(list(node.values()))

    walk(json.loads((_ROOT / "docs" / "ddl" / f"{name}.ddl.json").read_text("utf-8")))
    return found


def _row(
    program: str,
    protocol: int,
    method: int | None,
    registered_at: int | None,
    sent_at: int | None,
    status: str,
    name: str | None = None,
) -> dict[str, Any]:
    call = None if method is None else v1_00.BUILD.calls.find(protocol, method)
    return {
        "program": program,
        "protocol": f"{protocol:#04x}",
        "method": method,
        "name": call.__name__ if call else name,
        "registered_at": registered_at and f"{registered_at:#x}",
        "sent_at": sent_at and f"{sent_at:#x}",
        "status": status,
    }


def _status(protocol: int, method: int | None) -> str:
    described = method is not None and v1_00.BUILD.calls.find(protocol, method)
    return DESCRIBED if described else OPEN


def scan(program: Program, source: Source) -> Iterator[dict[str, Any]]:
    """The rows of one program: every method it can send, and every other one it knows."""
    prove(program, source)
    registered = registrations(program, source)
    if registered.keys() != source.clients.keys():
        odd = sorted(map(hex, registered.keys() ^ source.clients.keys()))
        raise ProgramError(f"{program.name}: protocols registered or assigned, not both: {odd}")
    assigned = {
        function: method
        for client in source.clients.values()
        for method, function in client.writers.items()
    }
    found = writers(program, source)
    if found != assigned:
        odd = sorted(f"{function:#x}: {n}" for function, n in found.items() ^ assigned.items())
        raise ProgramError(f"{program.name}: writers found or assigned, not both: {odd}")
    trees = ddl_methods(source.ddl)
    for protocol, client in source.clients.items():
        names = trees[client.ddl] if client.ddl else []
        known = set(client.writers) | set(range(1, len(names) + 1))
        known |= set(decoded(program, client.decoder)) if client.decoder else set()
        for method in sorted(known):
            sent_at = client.writers.get(method)
            yield _row(
                program.name,
                protocol,
                method,
                registered[protocol][0],
                sent_at,
                _status(protocol, method) if sent_at else NEVER,
                names[method - 1] if method <= len(names) else None,
            )


def elsewhere() -> Iterator[dict[str, Any]]:
    for entry in _ELSEWHERE:
        for method, sent_at in entry.sent_at.items():
            status = _status(entry.protocol, method)
            yield _row(entry.program, entry.protocol, method, entry.registered_at, sent_at, status)


def main(arguments: Sequence[str]) -> None:
    output = Path(arguments[0]) if arguments else _ROOT / "research" / "calls-1.00.json"
    rows = []
    for source in (EBOOT, MP):
        program = Program.from_environment(source.variable)
        rows += scan(program, source)
        print(f"{program.name}: {len(source.clients)} protocols registered")
    rows += elsewhere()
    output.write_text(
        "[\n" + ",\n".join(f"  {json.dumps(row)}" for row in rows) + "\n]\n", "utf-8", newline="\n"
    )
    counts = Counter((row["program"], row["status"]) for row in rows)
    for (program, status), count in sorted(counts.items()):
        print(f"{program}: {count} {status}")
    print(f"{len(rows)} rows, {dict(Counter(row['status'] for row in rows))}")
    gaps = ", ".join(row["protocol"] for row in rows if row["method"] is None)
    print(f"NOT LISTED: what {_OVERLAY} sends on {gaps}, which it registers")


if __name__ == "__main__":
    main(sys.argv[1:])
