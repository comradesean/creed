"""Who makes a call."""

from collections.abc import Callable
from dataclasses import dataclass, field

from acb.builds import GameBuild
from acb.game import OnlinePlayer
from acb.log import Who, address_text
from acb.rmc import ServerRequest

_LONGEST_NAME = 16  # an online ID, as a `SceNpId` holds it


@dataclass
class Session:
    """What the connections of one address on the secure port share."""

    #: From the settings archive that was asked for. Before that it is the one that the player had
    #: last (`LastBuilds`), or None.
    build: GameBuild | None = None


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
    closed: bool = False  # the connection is over, and nothing can be sent to it any more
    told_not_vouched: bool = False  # the log was told that `enforce` would refuse its calls
    _vouched_for: tuple[int, str] | None = field(default=None, init=False, repr=False)
    _who: Who | None = field(default=None, init=False, repr=False, compare=False)

    @property
    def vouched(self) -> bool:
        """Whether a valid PSN ticket has proved that this connection belongs to the player it is
        signed in as. Another Login, or another CONNECT, ends that by itself, and so does a
        registration that proves nothing."""
        return self._vouched_for == (self.principal, self.name)

    def vouch(self) -> None:
        """Makes `vouched` true for the player who is signed in now."""
        self._vouched_for = (self.principal, self.name)

    def end_vouching(self) -> None:
        self._vouched_for = None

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
            address = address_text(*self.address)
            who = self._who = Who(self.connection, address, self.name, self.principal)
        return who


def is_player_name(name: str) -> bool:
    """Whether a player may have this name. It reaches the logs and the database."""
    return 0 < len(name) <= _LONGEST_NAME and name.isprintable()
