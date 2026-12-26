"""Passwords, of which only a salted hash is kept.

One hash takes most of a second, in which other threads go on. So the server never hashes on the
event loop's thread, and whoever hashes for a client limits how often.
"""

import base64
import hashlib
import hmac
import secrets

_KIND = "scrypt"
_LOG_N, _R, _P = 14, 8, 5  # of a new hash; an older one says its own
_SALT, _KEY = 16, 32  # bytes

# Of a record that is checked: the bytes that scrypt needs, times P, as both that and the time grow
# with it. For a new hash that is 84 MB, of which it needs 17 at a time. This allows some seconds,
# and at most this much memory. It is a little above 512 MB, as common costs need that and some KB
# more, such as N = 2 ** 18, R = 8 and P = 2.
_MOST_COST = 520 * 1024 * 1024


def hash_password(password: str) -> str:
    """`scrypt$14$8$5$<salt>$<key>`, the last two in base64. Every character counts, spaces too.

    `MemoryError` if there is not enough for it.
    """
    if not password:
        raise ValueError("a password must not be empty")
    salt = secrets.token_bytes(_SALT)
    key = _derive(password, salt, _LOG_N, _R, _P, _KEY)
    return _record(salt, key)


def record_of_nobody() -> str:
    """A record that no password is known for. To check one against it takes as long as with a new
    record, but this makes no hash."""
    salt, key = secrets.token_bytes(_SALT), secrets.token_bytes(_KEY)
    return _record(salt, key)


def password_matches(password: str, record: str) -> bool:
    """Whether this is the password that `record` was made from. An empty one never is, and
    nothing matches a record that cannot be read or whose costs are impossible or absurd.

    `MemoryError` if there is not enough to tell.
    """
    if not password:
        return False
    try:
        kind, *costs, salt_text, key_text = record.split("$")
        log_n, r, p = map(int, costs)
        salt, expected = (base64.b64decode(each, validate=True) for each in (salt_text, key_text))
    except ValueError:
        return False
    if kind != _KIND or not expected or not _is_possible(log_n, r, p):
        return False
    found = _derive(password, salt, log_n, r, p, len(expected))
    return hmac.compare_digest(found, expected)


def _record(salt: bytes, key: bytes) -> str:
    return f"{_KIND}${_LOG_N}${_R}${_P}${_base64(salt)}${_base64(key)}"


def _is_possible(log_n: int, r: int, p: int) -> bool:
    # scrypt itself wants N below 2 ** (16 * r). The 32 keeps the shift in `_memory` small.
    if not (1 <= log_n < min(16 * r, 32) and p >= 1):
        return False
    return _memory(log_n, r, p) * p <= _MOST_COST


def _memory(log_n: int, r: int, p: int) -> int:
    """All that OpenSSL needs. Its own limit is just below it."""
    return 128 * r * ((1 << log_n) + p + 2)


def _derive(password: str, salt: bytes, log_n: int, r: int, p: int, size: int) -> bytes:
    """The costs must be possible ones: then all that can fail is the memory."""
    # What is no valid text, as from a command line, would raise an error that quotes it.
    data = password.encode(errors="surrogatepass")
    memory = _memory(log_n, r, p)
    try:
        return hashlib.scrypt(data, salt=salt, n=1 << log_n, r=r, p=p, maxmem=memory, dklen=size)
    except ValueError:  # so OpenSSL tells that it got no memory
        pass
    raise MemoryError("not enough memory for the hash of a password")  # out here: with no context


def _base64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")
