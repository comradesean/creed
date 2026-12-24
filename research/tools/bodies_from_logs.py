"""Request bodies that the Go server logged, by call.

    python research/tools/bodies_from_logs.py [folder]      (default: runtime/logs)

It prints calls, sizes and counts, and never a body: logged bodies hold names, e-mail
addresses and passwords. Two line shapes are read: the gateway's `protocol=... method=...`,
and the older `call=Protocol.Method` of some handlers.
"""

import re
import sys
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

from acb.builds import v1_00
from acb.messages import virgin
from acb.rmc import Protocol

_BY_NUMBER = re.compile(r'\sprotocol=(\S+) method=(\d+) body=("[^"]*"|\S*)')
_BY_NAME = re.compile(r'\scall=(\w+)\.(\w+)\s.*?\sbody=("[^"]*"|\S*)')
_UNNAMED = re.compile(r"Protocol\((0x[0-9a-f]+)\)")
_NUMBERED = re.compile(r"(?:Unknown|method)(\d+)")
_WHOLE = re.compile(r"(?:[0-9a-f]{2})*")
# The handler names of the older lines that hold no number.
_HANDLERS = {"UbiSignin": 4, "CreateUbiAccount": 1}
_PROTOCOLS = {protocol.name.replace("_", "").lower(): protocol for protocol in Protocol}


@dataclass(frozen=True)
class Logged:
    """One request. `body` is None where the log holds only part of it."""

    protocol: int
    method: int
    body: bytes | None = field(repr=False)


def _protocol(name: str) -> int | None:
    name = name.strip('"')
    if unnamed := _UNNAMED.fullmatch(name):
        return int(unnamed[1], 16)
    return _PROTOCOLS.get(name.lower())


def _read_line(line: str) -> Logged | None:
    if found := _BY_NUMBER.search(line):
        number = int(found[2])
    elif found := _BY_NAME.search(line):
        named = _NUMBERED.fullmatch(found[2])
        known = int(named[1]) if named else _HANDLERS.get(found[2])
        if known is None:
            return None
        number = known
    else:
        return None
    protocol = _protocol(found[1])
    if protocol is None:
        return None
    text = found[3].strip('"')
    # A file that stops in the middle of a line may have cut the body short.
    whole = line.endswith("\n") and _WHOLE.fullmatch(text)
    return Logged(protocol, number, bytes.fromhex(text) if whole else None)


def read_logs(folder: Path) -> list[Logged]:
    """The requests of every file in `folder`, in order of the file names."""
    logged: list[Logged] = []
    for path in sorted(folder.glob("*")):
        if not path.is_file():
            continue
        with path.open(encoding="utf-8", errors="replace") as lines:
            for line in lines:
                if "body=" in line and (entry := _read_line(line)):
                    logged.append(entry)
    return logged


def summary(logged: Sequence[Logged]) -> list[str]:
    """A line for each call: how often it was logged, and at which sizes."""
    calls = v1_00.BUILD.calls.with_calls(virgin.SendInformation)
    grouped: dict[tuple[int, int], list[Logged]] = {}
    for entry in logged:
        grouped.setdefault((entry.protocol, entry.method), []).append(entry)
    lines = []
    for (protocol, method), entries in sorted(grouped.items()):
        name = Protocol(protocol).name if protocol in set(Protocol) else f"{protocol:#04x}"
        parts = [f"{len(entries)} calls"]
        sizes = Counter(len(entry.body) for entry in entries if entry.body is not None)
        if sizes:
            parts.append(" ".join(f"{size} bytes x{n}" for size, n in sorted(sizes.items())))
        if truncated := len(entries) - sizes.total():
            parts.append(f"{truncated} truncated")
        if calls.find(protocol, method) is None:
            parts.append("no class")
        lines.append(f"{name}/{method}: {', '.join(parts)}")
    return lines


def main() -> None:
    root = Path(__file__).parents[2]
    folder = Path(sys.argv[1]) if len(sys.argv) > 1 else root / "runtime" / "logs"
    logged = read_logs(folder)
    if not logged:
        sys.exit(f"no logged bodies in {folder}")
    print("\n".join(summary(logged)))


if __name__ == "__main__":
    main()
