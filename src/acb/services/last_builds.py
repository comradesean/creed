"""Which version of the game each player had last."""

from collections import OrderedDict

from acb.builds import GameBuild

_MOST_PLAYERS = 1_000


class LastBuilds:
    """A guess at the version of a console that does not say it.

    A game that starts by accepting an invitation registers and never asks for its settings
    archive, by its program (`acceptGameInviteSequence`, mp 01.00 0x10f738, mp 01.05 0x116078; no
    log shows one). That it is the version the player had last is our own rule. It is kept in
    memory only.
    """

    def __init__(self) -> None:
        self._builds: OrderedDict[int, GameBuild] = OrderedDict()  # the newest last

    def remember(self, principal: int, build: GameBuild) -> None:
        """Makes the player the newest. With too many, the one remembered longest ago goes."""
        self._builds[principal] = build
        self._builds.move_to_end(principal)
        if len(self._builds) > _MOST_PLAYERS:
            self._builds.popitem(last=False)

    def of(self, principal: int) -> GameBuild | None:
        return self._builds.get(principal)
