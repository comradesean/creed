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


def hash_password(password: str) -> str:
    """`scrypt$14$8$5$<salt>$<key>`, the last two in base64. Every character counts, spaces too."""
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
    nothing matches a record that cannot be read."""
    if not password:
        return False
    try:
        kind, log_n, r, p, salt, key = record.split("$")
        if kind != _KIND:
            return False
        expected = base64.b64decode(key, validate=True)
        found = _derive(
            password,
            base64.b64decode(salt, validate=True),
            int(log_n),
            int(r),
            int(p),
            len(expected),
        )
    except ValueError:
        return False
    return hmac.compare_digest(found, expected)


def _record(salt: bytes, key: bytes) -> str:
    return f"{_KIND}${_LOG_N}${_R}${_P}${_base64(salt)}${_base64(key)}"


def _derive(password: str, salt: bytes, log_n: int, r: int, p: int, size: int) -> bytes:
    n = 1 << log_n
    # All that OpenSSL needs. Its own limit is just below it.
    memory = 128 * r * (n + p + 2)
    # What is no valid text, as from a command line, would raise an error that quotes it.
    data = password.encode(errors="surrogatepass")
    return hashlib.scrypt(data, salt=salt, n=n, r=r, p=p, maxmem=memory, dklen=size)


def _base64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")
