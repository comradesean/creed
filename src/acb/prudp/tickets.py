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
from functools import cache

from acb.prudp.packet import rc4
from acb.wire import DecodeError, Reader, pack_int

#: What a CONNECT is opened with when nobody knows its ticket body, as the Go server does. It
#: comes from the PC community server and is not a constant of this game: it is in none of the
#: PS3 binaries, and the client has no way to make a challenge without a ticket (0x140ca08).
FALLBACK_KEY = bytes.fromhex("9cb01d7a2c5a6c5bed12684569ae090d")

_PASSWORD = b"PS3NPDummyPwd"  # the placeholder in the PS3 binaries, not anybody's password
_FIRST_KEY = 65000  # times that MD5 is applied, and once more for each of the next keys
_KEYS = 1024
_KEY_SIZE = 16
_BODY_SIZE = 32
_MAC_SIZE = 16
_LIFETIME = 600.0  # seconds; it only has to cover the way from one port to the other

# A Login needs no password, so anybody can cause any number of tickets. Each takes 500 bytes, and
# one address could get a million of them in their lifetime. A console asks for 2 or 3 to sign in
# and uses them within seconds, so this is for eight at one address that start again ten times.
_MOST_OF_ONE = 256
# Of all addresses, 17 MB. One gets no more than are free, so that some stay free for the others.
_MOST_TICKETS = 32_768


@cache
def _derived_keys() -> tuple[bytes, ...]:
    """All 1,024 keys there are. They follow each other in one chain, so all of them take no longer
    than one: about 50 ms, for which the event loop would stand still at each new player."""
    key = _PASSWORD
    for _ in range(_FIRST_KEY):
        key = hashlib.md5(key).digest()
    keys = [key]
    while len(keys) < _KEYS:
        keys.append(hashlib.md5(keys[-1]).digest())
    return tuple(keys)


def derive_key(principal: int) -> bytes:
    """The key of a principal: MD5 applied 65000 + principal % 1024 times to the password."""
    return _derived_keys()[principal % _KEYS]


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
        self._logins: dict[bytes, tuple[Login, float, str]] = {}
        # The same by the IP address that asked, which is the third. None of these is empty.
        self._by_host: dict[str, dict[bytes, None]] = {}
        _derived_keys()  # now, while nobody plays yet

    def __len__(self) -> int:
        return len(self._logins)

    def issue(self, principal: int, name: str, target: int, host: str = "") -> bytes:
        """A ticket for `principal` to the server `target`, as the game receives it. If too many are
        there, the oldest of the IP address `host` is forgotten, or the oldest of all if it has
        none."""
        now = self._clock()
        self._forget_expired(now)
        login = Login(principal, name, secrets.token_bytes(_KEY_SIZE))
        body = secrets.token_bytes(_BODY_SIZE)
        plain = login.session_key + pack_int(target, 4) + pack_int(len(body), 4) + body
        key = derive_key(principal)
        sealed = rc4(key, plain)
        self._make_room(host)
        self._logins[body] = login, now + _LIFETIME, host
        self._by_host.setdefault(host, {})[body] = None
        return sealed + _mac(key, sealed)

    def find(self, body: bytes) -> Login | None:
        """The login of a ticket body, or `None` if it is unknown or expired."""
        login, expires, _ = self._logins.get(body, (None, 0.0, ""))
        return login if self._clock() <= expires else None

    def _forget_expired(self, now: float) -> None:
        while self._logins:
            body, (_, expires, _) = next(iter(self._logins.items()))
            if now <= expires:
                return
            self._forget(body)

    def _make_room(self, host: str) -> None:
        own = self._by_host.get(host)
        free = _MOST_TICKETS - len(self._logins)
        if own and len(own) >= min(free, _MOST_OF_ONE):
            self._forget(next(iter(own)))
        elif not free:
            self._forget(next(iter(self._logins)))

    def _forget(self, body: bytes) -> None:
        _, _, host = self._logins.pop(body)
        del self._by_host[host][body]
        if not self._by_host[host]:
            del self._by_host[host]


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


def open_challenge(payload: bytes, key_for: Callable[[bytes], bytes]) -> Challenge:
    """Open an unsealed CONNECT payload. `key_for` gives the session key of a ticket body.

    A wrong HMAC does not refuse the challenge, because the Go server never checked it: then
    `verified` is false.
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
