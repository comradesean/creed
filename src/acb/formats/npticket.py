"""PlayStation Network tickets, and the check of the signature on them.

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
The footer is the issuer and the signature.

RPCN signs the body section, its four-byte header included, with ECDSA on secp224k1 over
SHA-224. The digest was measured against a captured ticket. An RPCN without a signing key leaves
the issuer's name empty. What each field is, and RPCN's source for it: docs/authentication.md.

Sony signs the whole ticket up to the signature, with ECDSA on secp192r1 over SHA-1. Its issuer is
the number of a key, in four bytes, and each game or series has its own. That is from other
projects and expected here: we have no ticket of Sony's for this game. docs/authentication.md
names them.
"""

import hashlib
import re
import struct
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from enum import StrEnum, auto
from pathlib import Path

from acb.formats.ecdsa import SECP192R1, SECP224K1, read_public_key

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
#: The issuer of the tickets of RPCN.
RPCN = "RPCN"
_KEY_SUFFIX = ".pem"
#: What the file of a key may be called, before the suffix.
_KEY_NAME = re.compile(r"[A-Za-z0-9]{1,16}")
_HEX = re.compile(r"([0-9A-Fa-f]{2})+")
#: The longest signature in DER on secp192r1, and so the longest field that can hold one with
#: something behind it. That Sony fills it up to that is expected, not shown.
_SIGNATURE_FIELD = 56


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
    FOREIGN_ISSUER = auto()  # there is no key for it here


class BadTicket(ValueError):
    """A ticket or a key that cannot be read. The message holds sizes and names, never contents."""


@dataclass(frozen=True)
class NpTicket:
    """What a ticket says. Until it is checked, any of it may be invented."""

    online_id: str = field(repr=False)
    account_id: int = field(repr=False)
    service_id: str = field(repr=False)
    #: The text if it is letters and digits, else the bytes in lower-case hex. Empty: nobody
    #: signed. It is also the name of the file with the key.
    issuer: str
    expires: datetime | None = field(repr=False)
    #: The body section as it arrived, header and all: what RPCN's signature covers.
    signed_bytes: bytes = field(repr=False)
    #: The ticket up to its signature: what Sony's covers.
    whole: bytes = field(repr=False)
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
        end = 8
        footer_end = 0
        for kind, content, whole in _entries(ticket[8 : 8 + length]):
            # A second body would let the fields come from one that is not signed.
            if kind in (_BODY, _FOOTER) and kind in sections:
                raise BadTicket(f"two sections of type {kind:#06x}")
            sections[kind] = content, whole
            end += len(whole)
            if kind == _FOOTER:
                footer_end = end
        if _BODY not in sections or _FOOTER not in sections:
            raise BadTicket("body or footer section is missing")
        body = [content for _, content, _ in _entries(sections[_BODY][0])]
        in_footer = _entries(sections[_FOOTER][0])
        footer = [content for _, content, _ in in_footer]
        if len(body) <= _SERVICE_ID:
            raise BadTicket(f"body of {len(body)} fields")
        if len(footer) < 2:
            raise BadTicket(f"footer of {len(footer)} fields")
        # It holds every length, also that of the signature. So nothing can be added behind that.
        before = footer_end - len(footer[1]) - sum(len(whole) for _, _, whole in in_footer[2:])
        return cls(
            online_id=_text(body[_ONLINE_ID], "online ID"),
            account_id=_number(body[_ACCOUNT], "account ID"),
            service_id=_text(body[_SERVICE_ID], "service ID"),
            issuer=_issuer(footer[0]),
            expires=_moment(body[_EXPIRES]),
            signed_bytes=sections[_BODY][1],
            whole=ticket[:before],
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


def _issuer(content: bytes) -> str:
    text = content.rstrip(b"\0").decode("latin-1")
    # What reads as hex would have the same name as those other bytes, or one that differs only
    # in capitals, which are the same file to Windows.
    if text.isascii() and (not text or text.isalnum()) and not _HEX.fullmatch(text):
        return text
    return content.hex()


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


def psn_signature(ticket: NpTicket) -> tuple[bytes, bytes]:
    """The digest that Sony signs, and the signature in DER."""
    return hashlib.sha1(ticket.whole).digest(), _without_padding(ticket.signature)


def psn_key_file(folder: Path, issuer: str) -> Path:
    """Where the key of an issuer belongs. `ValueError` for one that cannot have a key here."""
    file = folder / f"{issuer}{_KEY_SUFFIX}"
    _check_name(file)
    return file


class TicketChecker:
    """Checks signatures against RPCN's published key, `ticket_public.pem`, and against the keys
    in the folder `psn_keys`, each in `<issuer>.pem`. Without that folder there are none. `titles`
    are the service IDs of the game.

    All files are read here and none later: the issuer of a ticket comes from the client, and
    never becomes the name of a file to open.
    """

    def __init__(
        self, trust: Trust, rpcn_key: Path, psn_keys: Path | None, titles: Iterable[str]
    ) -> None:
        self.trust = trust
        self.titles = tuple(titles)
        self._rpcn_key = (0, 0)
        self._psn_keys: dict[str, tuple[int, int]] = {}
        if trust is Trust.OFF:
            return
        # Who asked for a check and got none would believe that tickets are checked.
        file = rpcn_key
        try:
            self._rpcn_key = read_public_key(file.read_bytes(), SECP224K1)
            file = psn_keys or file
            for file in _key_files(psn_keys):
                _check_name(file)
                self._psn_keys[file.stem] = read_public_key(file.read_bytes(), SECP192R1)
        except (OSError, ValueError) as error:
            raise BadTicket(f"ticket trust is {trust}, but {file}: {error}") from None

    @property
    def issuers(self) -> list[str]:
        """Those whose signatures can be checked."""
        return [] if self.trust is Trust.OFF else [RPCN, *self._psn_keys]

    def check(self, ticket: NpTicket) -> Signature:
        if self.trust is Trust.OFF:
            return Signature.UNCHECKED
        if not ticket.issuer:
            return Signature.UNSIGNED
        if ticket.issuer == RPCN:
            digest = hashlib.sha224(ticket.signed_bytes).digest()
            valid = SECP224K1.verify(self._rpcn_key, digest, ticket.signature)
        else:
            key = self._psn_keys.get(ticket.issuer)
            if key is None:
                return Signature.FOREIGN_ISSUER
            valid = SECP192R1.verify(key, *psn_signature(ticket))
        return Signature.VALID if valid else Signature.INVALID

    def is_for_the_game(self, ticket: NpTicket) -> bool:
        """Whether the ticket was made for one of the titles. That is only what it says, until
        the signature is found valid."""
        return ticket.service_id in self.titles

    def admits(self, result: Signature) -> bool:
        """Whether a player may register whose ticket has such a signature.

        With `enforce` only a valid one will do. A forger could otherwise leave the signature
        out, or name an issuer whose key is not here.
        """
        return self.trust is not Trust.ENFORCE or result is Signature.VALID


def _key_files(folder: Path | None) -> list[Path]:
    if folder is None:
        return []
    try:
        return sorted(file for file in folder.iterdir() if file.suffix.lower() == _KEY_SUFFIX)
    except FileNotFoundError:
        return []


def _check_name(file: Path) -> None:
    """Refuses a file whose key would never be used, as no ticket has an issuer of that name."""
    name = file.stem
    issuer = _issuer(bytes.fromhex(name)) if _HEX.fullmatch(name) else name
    if not _KEY_NAME.fullmatch(name) or not issuer or RPCN in (name, issuer):
        raise ValueError(
            "the name must be the issuer in 1 to 16 letters and digits, or its bytes in "
            "lower-case hex if it has others, and not RPCN"
        )
    if file.name != issuer + _KEY_SUFFIX:
        raise ValueError(f"the file must be called {issuer}{_KEY_SUFFIX}")


def _without_padding(signature: bytes) -> bytes:
    """The DER of the signature, without what follows it in a field of up to 56 bytes."""
    if not 2 <= len(signature) <= _SIGNATURE_FIELD:
        return signature
    return signature[: 2 + signature[1]]
