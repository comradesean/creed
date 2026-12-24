"""The players that are online."""

from collections.abc import Callable
from dataclasses import dataclass

from acb.messages import Url
from acb.messages.nat_traversal import InitiateProbe


@dataclass(eq=False)
class OnlinePlayer:
    """One registration on the secure port."""

    principal: int
    name: str
    urls: list[Url]  # as registered, with the port corrected
    public_url: Url
    push: Callable[[InitiateProbe], bool]  # sends to the player; whether that was possible


class OnlinePlayers:
    """Every registration. A player has two for a while when its game crashed and it signs in
    again before the old connection is given up."""

    def __init__(self) -> None:
        self._registrations: dict[int, list[OnlinePlayer]] = {}  # the newest last

    def add(self, player: OnlinePlayer) -> None:
        self._registrations.setdefault(player.principal, []).append(player)

    def remove(self, player: OnlinePlayer) -> bool:
        """Whether the principal is now offline."""
        left = [one for one in self._registrations.get(player.principal, []) if one is not player]
        if left:
            self._registrations[player.principal] = left
        else:
            self._registrations.pop(player.principal, None)
        return not left

    def find(self, principal: int) -> OnlinePlayer | None:
        """The newest registration."""
        registrations = self._registrations.get(principal)
        return registrations[-1] if registrations else None
