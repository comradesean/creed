"""Login tickets and the challenge in the CONNECT to the secure port.

A Login or RequestTicket reply carries a ticket. The game opens it with a key derived from its
principal, takes the session key, and hands the body on unread in its CONNECT:

    ticket     RC4(derived key, session key (16) | u32 target principal | u32 size | body)
               HMAC-MD5(derived key, the sealed bytes)
    challenge  u32 size | body
               u32 sealed size, which counts the HMAC
               RC4(session key, u32 principal | u32 connection id | u32 number)
               HMAC-MD5(session key, the ciphertext)

The server answers with the number plus 1; the client's one check of it is at 0x13f3290. It
builds the challenge at 0x13f3034, with the session key of its ticket. Every ticket and
challenge of this kind in our captures has these layouts, HMACs included; the captured
servers' bodies were 16 and 56 bytes, ours is 32.

The body is ours to choose, as the client never reads it. Both ports are one process here, so
it is a random handle to the login held in memory, where the Go server sealed the session key
into it.
"""

import hashlib
import hmac
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import lru_cache

from acb.log import EventLog, Who
from acb.prudp.packet import rc4
from acb.wire import DecodeError, Reader, pack_int

#: What a CONNECT is opened with when nobody knows its ticket body, as the Go server does. It
#: comes from the PC community server and is not a constant of this game: it is in none of the
#: PS3 binaries, and the client has no way to make a challenge without a ticket (0x140ca08).
FALLBACK_KEY = bytes.fromhex("9cb01d7a2c5a6c5bed12684569ae090d")

_PASSWORD = b"PS3NPDummyPwd"  # the placeholder in the PS3 binaries, not anybody's password
_KEY_SIZE = 16
_BODY_SIZE = 32
_MAC_SIZE = 16
_LIFETIME = 600.0  # seconds; it only has to cover the way from one port to the other

_log = EventLog("connection")


@lru_cache(maxsize=1024)  # a principal can be chosen by a client, so the cache has an end
def derive_key(principal: int, password: bytes = _PASSWORD) -> bytes:
    """The key of a principal: MD5 applied 65000 + principal % 1024 times to the password."""
    key = password
    for _ in range(65000 + principal % 1024):
        key = hashlib.md5(key).digest()
    return key


def _mac(key: bytes, data: bytes) -> bytes:
    return hmac.digest(key, data, "md5")


@dataclass(frozen=True)
class Login:
    """What a ticket body stands for."""

    principal: int
    name: str
    session_key: bytes = field(repr=False)


class TicketOffice:
    """The tickets that were issued and have not expired.

    A ticket can be used more than once, because a CONNECT is resent and the game may connect
    again with the one it has.
    """

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        # By ticket body, with the time of expiry. The oldest is first.
        self._logins: dict[bytes, tuple[Login, float]] = {}

    def issue(self, principal: int, name: str, target: int) -> bytes:
        """A ticket for `principal` to the server `target`, as the game receives it."""
        now = self._clock()
        self._forget_expired(now)
        login = Login(principal, name, secrets.token_bytes(_KEY_SIZE))
        body = secrets.token_bytes(_BODY_SIZE)
        plain = login.session_key + pack_int(target, 4) + pack_int(len(body), 4) + body
        key = derive_key(principal)
        sealed = rc4(key, plain)
        self._logins[body] = login, now + _LIFETIME
        return sealed + _mac(key, sealed)

    def find(self, body: bytes) -> Login | None:
        """The login of a ticket body, or `None` if it is unknown or expired."""
        login, expires = self._logins.get(body, (None, 0.0))
        return login if self._clock() <= expires else None

    def _forget_expired(self, now: float) -> None:
        while self._logins:
            body, (_, expires) = next(iter(self._logins.items()))
            if now <= expires:
                return
            del self._logins[body]


def open_ticket(ticket: bytes, principal: int) -> tuple[bytes, int, bytes]:
    """The session key, target principal and body of a ticket, as the client reads them."""
    sealed, mac = ticket[:-_MAC_SIZE], ticket[-_MAC_SIZE:]
    key = derive_key(principal)
    if not hmac.compare_digest(mac, _mac(key, sealed)):
        raise DecodeError("the ticket's HMAC is wrong")
    reader = Reader(rc4(key, sealed))
    session_key = reader.take(_KEY_SIZE)
    target = reader.take_int(4)
    return session_key, target, reader.take(reader.take_int(4))


@dataclass(frozen=True)
class Challenge:
    """The payload of a CONNECT to the secure port, opened."""

    ticket_body: bytes = field(repr=False)
    principal: int  # as the client claims it
    connection_id: int
    number: int
    verified: bool  # the HMAC is right for the key


def open_challenge(
    payload: bytes, key_for: Callable[[bytes], bytes], who: Who | None = None
) -> Challenge:
    """Open an unsealed CONNECT payload. `key_for` gives the session key of a ticket body.

    A wrong HMAC does not refuse the challenge, because the Go server never checked it: it is
    logged, as an event about `who`, and `verified` is false.
    """
    reader = Reader(payload)
    body = reader.take(reader.take_int(4))
    sealed_size = reader.take_int(4)
    if sealed_size < _MAC_SIZE:
        raise DecodeError(f"a sealed challenge of {sealed_size} bytes has no room for its HMAC")
    ciphertext = reader.take(sealed_size - _MAC_SIZE)
    mac = reader.take(_MAC_SIZE)
    key = key_for(body)
    verified = hmac.compare_digest(mac, _mac(key, ciphertext))
    plain = Reader(rc4(key, ciphertext))
    principal, connection_id, number = (plain.take_int(4) for _ in range(3))
    if not verified:
        _log.warning(
            "connection.wrong_hmac",
            "a CONNECT challenge of {size} bytes has a wrong HMAC",
            who=who,
            size=len(payload),
        )
    return Challenge(body, principal, connection_id, number, verified)


def seal_challenge(login: Login, body: bytes, connection_id: int, number: int) -> bytes:
    """The payload of the client's CONNECT, before the packet is sealed."""
    plain = pack_int(login.principal, 4) + pack_int(connection_id, 4) + pack_int(number, 4)
    ciphertext = rc4(login.session_key, plain)
    sealed = ciphertext + _mac(login.session_key, ciphertext)
    return pack_int(len(body), 4) + body + pack_int(len(sealed), 4) + sealed


def challenge_answer(number: int) -> bytes:
    """The payload of the server's CONNECT reply: u32 4, u32 `number` + 1, which wraps."""
    return pack_int(4, 4) + pack_int((number + 1) & 0xFFFFFFFF, 4)
