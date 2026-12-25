"""The public key that Sony signs a game's tickets with, computed from tickets.

An ECDSA signature (r, s) of the digest e comes from a point R whose x is r modulo n. With
Q for the public key and G for the generator, s * R = e * G + r * Q, so

    Q = r^-1 * (s * R - e * G)

Two points have the same x, so one ticket gives two candidates for Q. Each of them verifies that
ticket. A second ticket has the real key among its candidates, and another false one.

This finds a public key, with which tickets can be checked and not made. That Sony signs the
tickets of this game with secp192r1 and SHA-1 is expected and not shown: docs/authentication.md.
"""

import os
from collections.abc import Sequence
from contextlib import suppress
from pathlib import Path

from acb.formats.ecdsa import SECP192R1, parse_signature, read_public_key, write_public_key
from acb.formats.npticket import NpTicket, psn_signature


class NoKey(ValueError):
    """An issuer has no key afterwards. The message says why, and nothing of a ticket."""


def candidates(digest: bytes, signature: bytes) -> set[tuple[int, int]]:
    """Every key with which `signature`, two integers in DER, signs `digest`: none if it cannot
    be a signature on secp192r1."""
    curve = SECP192R1
    n = curve.n
    parsed = parse_signature(signature)
    if parsed is None:
        return set()
    r, s = parsed
    if not (0 < r < n and 0 < s < n):
        return set()
    # A digest of SHA-1 is shorter than n, so all of it counts.
    e = int.from_bytes(digest)
    inverse = pow(r, -1, n)
    minus_eg = curve.multiply(-e * inverse % n, curve.g)
    found = set()
    for point in _points(r) + _points(r + n):
        key = curve.add(curve.multiply(s * inverse % n, point), minus_eg)
        if key is not None:
            found.add(key)
    return found


def _points(x: int) -> list[tuple[int, int]]:
    """The points of the curve with this x: two or none, as none has y = 0."""
    p = SECP192R1.p
    if x >= p:
        return []
    # p is 3 modulo 4, so this is a square root if there is one.
    y = pow((x * x + SECP192R1.a) * x + SECP192R1.b, (p + 1) // 4, p)
    return [(x, y), (x, p - y)] if SECP192R1.on_curve((x, y)) else []


def readable(ticket: NpTicket) -> bool:
    """Whether the ticket's signature could be one, so that it tells something of the key."""
    parsed = parse_signature(psn_signature(ticket)[1])
    return parsed is not None and all(0 < number < SECP192R1.n for number in parsed)


def different(tickets: Sequence[NpTicket]) -> list[NpTicket]:
    """The tickets without repeats: of those with one signature or one digest, only the first
    says something about the key."""
    digests: set[bytes] = set()
    signatures: set[bytes] = set()
    kept = []
    for ticket in tickets:
        digest, signature = psn_signature(ticket)
        if digest not in digests and signature not in signatures:
            kept.append(ticket)
        digests.add(digest)
        signatures.add(signature)
    return kept


def find_key(tickets: Sequence[NpTicket]) -> tuple[int, int] | None:
    """The key that signed every one of the tickets, which must be of one issuer. Those without a
    readable signature are left out. `None` if there are not two different others, or no key
    signed them all."""
    usable = [ticket for ticket in tickets if readable(ticket)]
    signed = [psn_signature(ticket) for ticket in different(usable)]
    if len(signed) < 2:
        return None
    shared = set.intersection(*(candidates(*each) for each in signed))
    if len(shared) != 1:
        return None
    [key] = shared
    return key if all(SECP192R1.verify(key, *each) for each in signed) else None


def store_key(file: Path, key: tuple[int, int]) -> bool:
    """Writes the key, completely or not at all. False if the file has it already. One with
    anything else in it is left as it is, with `NoKey`."""
    try:
        present = file.read_bytes()
    except FileNotFoundError:
        pass
    else:
        with suppress(ValueError):
            if read_public_key(present, SECP192R1) == key:
                return False
        raise NoKey(f"{file} does not hold this key, and was not changed")
    file.parent.mkdir(parents=True, exist_ok=True)
    # The server takes only the files that end in .pem for keys.
    unfinished = file.with_name(file.name + ".part")
    try:
        with unfinished.open("wb") as output:
            output.write(write_public_key(SECP192R1, key))
            output.flush()
            os.fsync(output.fileno())
        os.rename(unfinished, file)
    except OSError:
        with suppress(OSError):
            unfinished.unlink()
        raise
    return True
