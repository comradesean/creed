"""The players that are online."""

from collections.abc import Callable
from dataclasses import dataclass, field

from acb.messages import Url
from acb.messages.nat_traversal import InitiateProbe


@dataclass(eq=False)
class OnlinePlayer:
    """One registration on the secure port."""

    principal: int
    name: str = field(repr=False)
    urls: list[Url]  # as registered, with the port corrected
    public_url: Url
    push: Callable[[InitiateProbe], bool]  # sends to the player; whether that was possible
    connection: int = 0  # the number of the one it came on, for the log


class OnlinePlayers:
    """The registration of each player that is online, one for each principal.

    A game that crashed and signs in again registers before its old connection is given up. The
    new registration replaces the old one, which then counts no more.
    """

    def __init__(self) -> None:
        self._registrations: dict[int, OnlinePlayer] = {}  # by principal
        #: The most that were online at a time.
        self.most = 0

    def __len__(self) -> int:
        """How many are online."""
        return len(self._registrations)

    def add(self, player: OnlinePlayer) -> None:
        """Replaces an older registration of the same principal."""
        self._registrations[player.principal] = player
        self.most = max(self.most, len(self._registrations))

    def remove(self, player: OnlinePlayer) -> bool:
        """Whether the principal is now offline. A registration that was replaced or removed
        before changes nothing."""
        if not self.has(player):
            return False
        del self._registrations[player.principal]
        return True

    def has(self, player: OnlinePlayer) -> bool:
        """Whether this registration still counts: it has neither ended nor been replaced."""
        return self._registrations.get(player.principal) is player

    def find(self, principal: int) -> OnlinePlayer | None:
        return self._registrations.get(principal)
