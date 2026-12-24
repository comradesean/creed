"""Who makes a call."""

from collections.abc import Callable
from dataclasses import dataclass, field

from acb.builds import GameBuild
from acb.game import OnlinePlayer
from acb.rmc import ServerRequest

#: How many addresses a client may register or publish at once, as in the Go server. Each
#: is kept and sent to other players.
MOST_URLS = 64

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

    def __str__(self) -> str:
        who = f" ({self.name or self.principal})" if self.principal else ""
        return f"{self.address[0]}:{self.address[1]}{who}"


def is_player_name(name: str) -> bool:
    """Whether a player may have this name. It reaches the logs and the database."""
    return 0 < len(name) <= _LONGEST_NAME and name.isprintable()
