"""The signature that we offer in the answer to a SYN, which only its receiver can know.

The client carries it back in its CONNECT and in all that follows: so did every client in our
captures. So a SYN, whose sender can be invented, needs no place: the CONNECT shows whether
somebody was there to get our answer. Nothing is kept for that. The offer is a keyed hash of the
address and the time, and can be made again to compare.
"""

import secrets
from hashlib import blake2s

from acb.prudp.places import Address

# An offer is good in its own period and in the next. The client sends its CONNECT again for about
# 65 seconds (20 attempts, 0x146bb90), and this is longer.
_PERIOD = 120.0  # seconds

# No server was ever seen to offer a number with the highest bit. Nothing is known to depend on it.
_BITS = 0x7FFFFFFF


class Offers:
    """Its key is its own, so an offer means nothing to another run of the server. The caller says
    what time it is."""

    def __init__(self) -> None:
        self._key = secrets.token_bytes(blake2s.MAX_KEY_SIZE)

    def make(self, address: Address, now: float) -> int:
        """The offer for this address, the same for all its virtual ports. Never 0, which is what
        a packet carries that knows of no offer."""
        return self._in_period(address, int(now // _PERIOD))

    def is_ours(self, offer: int, address: Address, now: float) -> bool:
        """Whether this address got this offer from us, not long ago."""
        period = int(now // _PERIOD)
        return any(offer == self._in_period(address, each) for each in (period, period - 1))

    def _in_period(self, address: Address, period: int) -> int:
        text = f"{address[0]} {address[1]} {period}".encode()
        digest = blake2s(text, key=self._key, digest_size=4).digest()
        return int.from_bytes(digest, "little") & _BITS or 1
