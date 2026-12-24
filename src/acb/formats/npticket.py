"""PlayStation Network tickets, and the check of RPCN's signature on them.

The client presents its ticket when it registers with the secure server. The game does not read
it: the PS3 system software makes it and the game forwards it. The ticket carries the player's
online ID, so a checked signature means that nobody else can claim that name.

The wrapper is Quazal's `SonyNPTicket`, little endian:

    u32  size of everything after this field
    u32  ticket size
    u16  buffer length
    ...  the ticket

The ticket is Sony's, big endian: u32 version (0x21010000 here), u32 length, then entries of
u16 type, u16 length and data. Its two top entries are sections of further entries, the body
(0x3000) and the footer (0x3002). Entries are told apart by their place. RPCN pads the serial,
the first of the body, to 0x14 bytes and the service ID to 0x18; strings are padded with NULs.
The footer is the issuer's name and the signature.

RPCN signs the body section, its four-byte header included, with ECDSA on secp224k1 over
SHA-224. The digest was measured against a captured ticket. An RPCN without a signing key leaves
the issuer's name empty. What each field is, and RPCN's source for it: docs/authentication.md.
"""

import hashlib
import struct
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from enum import StrEnum, auto
from pathlib import Path

from acb.formats import secp224k1

_BODY = 0x3000
_FOOTER = 0x3002
# Places in the body: serial, issuer number, issued, expires, account, online ID, region,
# domain, service ID, status, and in some tickets more.
_EXPIRES = 3
_ACCOUNT = 4
_ONLINE_ID = 5
_SERVICE_ID = 8
_WRAPPER = struct.Struct("<IIH")
_ENTRY = struct.Struct(">HH")
_RPCN = "RPCN"


class Trust(StrEnum):
    """What a ticket's signature is held to."""

    OFF = auto()
    LOG = auto()
    ENFORCE = auto()


class Signature(StrEnum):
    """What the check of one ticket found."""

    UNCHECKED = auto()
    VALID = auto()
    INVALID = auto()
    UNSIGNED = auto()  # the issuer did not sign: no claim at all, rather than a false one
    FOREIGN_ISSUER = auto()  # such as Sony's "np", whose key nobody here has


class BadTicket(ValueError):
    """A ticket or a key that cannot be read. The message holds sizes and names, never contents."""


@dataclass(frozen=True)
class NpTicket:
    """What a ticket says. Until it is checked, any of it may be invented."""

    online_id: str = field(repr=False)
    account_id: int = field(repr=False)
    service_id: str = field(repr=False)
    issuer: str
    expires: datetime | None = field(repr=False)
    #: The body section as it arrived, header and all: what the signature covers.
    signed_bytes: bytes = field(repr=False)
    signature: bytes = field(repr=False)

    @classmethod
    def from_login_data(cls, data: bytes) -> "NpTicket":
        """Read the contents of a `SonyNPTicket`."""
        if len(data) < _WRAPPER.size:
            raise BadTicket(f"SonyNPTicket of {len(data)} bytes is too short")
        size, _, length = _WRAPPER.unpack_from(data)
        if size != len(data) - 4:
            raise BadTicket(f"structure size {size} for {len(data) - 4} bytes")
        if length > len(data) - _WRAPPER.size:
            raise BadTicket(f"buffer length {length} is more than the structure holds")
        return cls._from_ticket(data[_WRAPPER.size : _WRAPPER.size + length])

    @classmethod
    def _from_ticket(cls, ticket: bytes) -> "NpTicket":
        if len(ticket) < 8:
            raise BadTicket(f"ticket of {len(ticket)} bytes is too short")
        length = int.from_bytes(ticket[4:8])
        if length > len(ticket) - 8:
            raise BadTicket(f"ticket length {length} for {len(ticket) - 8} bytes")
        sections: dict[int, tuple[bytes, bytes]] = {}
        for kind, content, whole in _entries(ticket[8 : 8 + length]):
            # A second body would let the fields come from one that is not signed.
            if kind in (_BODY, _FOOTER) and kind in sections:
                raise BadTicket(f"two sections of type {kind:#06x}")
            sections[kind] = content, whole
        if _BODY not in sections or _FOOTER not in sections:
            raise BadTicket("body or footer section is missing")
        body = [content for _, content, _ in _entries(sections[_BODY][0])]
        footer = [content for _, content, _ in _entries(sections[_FOOTER][0])]
        if len(body) <= _SERVICE_ID:
            raise BadTicket(f"body of {len(body)} fields")
        if len(footer) < 2:
            raise BadTicket(f"footer of {len(footer)} fields")
        return cls(
            online_id=_text(body[_ONLINE_ID], "online ID"),
            account_id=_number(body[_ACCOUNT], "account ID"),
            service_id=_text(body[_SERVICE_ID], "service ID"),
            issuer=_text(footer[0], "issuer"),
            expires=_moment(body[_EXPIRES]),
            signed_bytes=sections[_BODY][1],
            signature=footer[1],
        )


def _entries(data: bytes) -> list[tuple[int, bytes, bytes]]:
    """Each entry's type, its data, and the whole of it with its header."""
    entries = []
    start = 0
    while start < len(data):
        if len(data) - start < _ENTRY.size:
            raise BadTicket(f"{len(data) - start} bytes are too few for a field")
        kind, length = _ENTRY.unpack_from(data, start)
        end = start + _ENTRY.size + length
        if end > len(data):
            raise BadTicket(f"field length {length} is more than the section holds")
        entries.append((kind, data[start + _ENTRY.size : end], data[start:end]))
        start = end
    return entries


def _text(content: bytes, name: str) -> str:
    try:
        return content.rstrip(b"\0").decode("ascii")
    except UnicodeDecodeError:
        # `from None`: the cause holds the bytes.
        raise BadTicket(f"{name} of {len(content)} bytes is not text") from None


def _number(content: bytes, name: str) -> int:
    if len(content) != 8:
        raise BadTicket(f"{name} of {len(content)} bytes, not 8")
    return int.from_bytes(content)


def _moment(content: bytes) -> datetime | None:
    """A time in milliseconds since 1970; 0 means none."""
    milliseconds = _number(content, "expiry time")
    if not milliseconds:
        return None
    try:
        return datetime(1970, 1, 1, tzinfo=UTC) + timedelta(milliseconds=milliseconds)
    except OverflowError:
        raise BadTicket("expiry time is out of range") from None


class TicketChecker:
    """Checks signatures against RPCN's published key, `ticket_public.pem`."""

    def __init__(self, trust: Trust, key_file: Path) -> None:
        self._trust = trust
        self._key: tuple[int, int] | None = None
        if trust is Trust.OFF:
            return
        # Who asked for a check and got none would believe that tickets are checked.
        try:
            self._key = secp224k1.parse_public_key(key_file.read_bytes())
        except (OSError, ValueError) as error:
            raise BadTicket(f"ticket trust is {trust}, but {key_file}: {error}") from None

    def check(self, ticket: NpTicket) -> Signature:
        if self._key is None:
            return Signature.UNCHECKED
        if not ticket.issuer:
            return Signature.UNSIGNED
        if ticket.issuer != _RPCN:
            return Signature.FOREIGN_ISSUER
        digest = hashlib.sha224(ticket.signed_bytes).digest()
        if secp224k1.verify(self._key, digest, ticket.signature):
            return Signature.VALID
        return Signature.INVALID

    def admits(self, result: Signature) -> bool:
        """Whether a player with such a ticket may be believed.

        An unsigned ticket is refused too, or a forger would only have to leave the signature
        out. A foreign issuer is admitted, or every real console would be refused: its footer
        is not signed, so this check does not stop a forger who names such an issuer.
        """
        refused = result in (Signature.INVALID, Signature.UNSIGNED)
        return not (self._trust is Trust.ENFORCE and refused)
