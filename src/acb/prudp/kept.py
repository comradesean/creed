"""How much waits on the connections of one UDP port until its client acknowledges it.

A reply is kept until then, so whoever asks for much and acknowledges nothing would fill the memory.
What is counted is what it takes in memory, about: a packet of a few bytes takes 500 (`Outbox`).
While the packets of a long reply also wait to be sent, they take up to twice as much.
"""

from acb.prudp.places import Placed

# Of one connection. The longest reply of the game's way to its menu, the settings, counts as 51 KB,
# and this holds four: 128 KB of long replies, and what their packets cost. A game makes up to 6
# calls at once (122 captures). While so much waits, the next request is not acknowledged, and the
# client sends it again until there is room.
_MOST_OF_ONE = 208 * 1024
# Of all connections whose address may be invented, together. Who has one is a flood, or a game that
# was caught by a restart of the server, for its next few minutes.
_MOST_OF_UNPROVEN = 3 * 1024 * 1024
# Of all together: 78 connections with as much as one may have. 50 players who fetch the settings
# at once need a sixth of it.
_MOST_OF_ALL = 16 * 1024 * 1024


class Kept[P: Placed]:
    """The bytes for each connection, and the sums that the limits are about."""

    def __init__(self) -> None:
        self._of: dict[P, int] = {}  # never 0, nor is anything below
        self._by_host: dict[str, int] = {}
        self._unproven: dict[P, None] = {}
        self._all = 0
        self._all_unproven = 0

    def __len__(self) -> int:
        """The bytes of all together."""
        return self._all

    def note(self, one: P, size: int) -> None:
        """So much waits on this connection now. 0 when it is over."""
        more = size - self._of.get(one, 0)
        if not more:
            return
        _set(self._of, one, size)
        host = one.address[0]
        _set(self._by_host, host, self._by_host.get(host, 0) + more)
        self._all += more
        if not one.reached:
            self._all_unproven += more
            if size:
                self._unproven[one] = None
            else:
                del self._unproven[one]

    def full_for(self, one: P) -> int:
        """The limit for its own bytes, or for all of its kind, if that is reached. Otherwise 0."""
        if self._of.get(one, 0) >= _MOST_OF_ONE:
            return _MOST_OF_ONE
        if not one.reached and self._all_unproven >= _MOST_OF_UNPROVEN:
            return _MOST_OF_UNPROVEN
        return 0

    def all_full(self) -> int:
        """The limit for all together, if that is reached. Otherwise 0."""
        return _MOST_OF_ALL if self._all >= _MOST_OF_ALL else 0

    def first_to_go(self) -> P:
        """Whose bytes are given up when all together have too many: of those that may have invented
        their address who has most, or else who has most at the IP address that has most. So a
        game that is slow to take one download is not it, while somebody collects them."""
        if self._unproven:
            return max(self._unproven, key=self._of.__getitem__)
        host = max(self._by_host, key=self._by_host.__getitem__)
        return max((one for one in self._of if one.address[0] == host), key=self._of.__getitem__)


def _set[K](sizes: dict[K, int], key: K, size: int) -> None:
    if size:
        sizes[key] = size
    else:
        del sizes[key]
