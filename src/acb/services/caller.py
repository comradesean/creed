"""Who makes a call."""

from collections.abc import Callable
from dataclasses import dataclass, field

from acb.builds import GameBuild
from acb.game import OnlinePlayer
from acb.log import Who
from acb.rmc import ServerRequest

_LONGEST_NAME = 16  # an online ID, as a `SceNpId` holds it


@dataclass
class Session:
    """What the connections of one address on the secure port share."""

    build: GameBuild | None = None  # until the settings archive is asked for


def _no_connection(request: ServerRequest) -> bool:
    return False


@dataclass
class Caller:
    """One connection. Its player is known from the Login, or from the CONNECT."""

    address: tuple[str, int] = field(repr=False)
    session: Session
    principal: int = 0
    name: str = field(default="", repr=False)
    #: Sends a call of the server's own to this client; whether that was possible.
    push: Callable[[ServerRequest], bool] = _no_connection
    player: OnlinePlayer | None = None  # its registration
    connection: int = 0  # its number in this run
    _who: Who | None = field(default=None, init=False, repr=False, compare=False)

    @property
    def who(self) -> Who:
        """For the log. Made anew only when something about it has changed, as every call asks."""
        who = self._who
        if (
            who is None
            or who.principal != self.principal
            or who.player != self.name
            or who.connection != self.connection
        ):
            address = f"{self.address[0]}:{self.address[1]}"
            who = self._who = Who(self.connection, address, self.name, self.principal)
        return who

    def __str__(self) -> str:
        who = f" ({self.name or self.principal})" if self.principal else ""
        return f"{self.address[0]}:{self.address[1]}{who}"


def is_player_name(name: str) -> bool:
    """Whether a player may have this name. It reaches the logs and the database."""
    return 0 < len(name) <= _LONGEST_NAME and name.isprintable()
