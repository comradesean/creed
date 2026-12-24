"""Who makes a call."""

from dataclasses import dataclass

from acb.builds import GameBuild

_LONGEST_NAME = 16  # an online ID, as a `SceNpId` holds it


@dataclass
class Session:
    """What the connections of one address on the secure port share."""

    build: GameBuild | None = None  # until the settings archive is asked for


@dataclass
class Caller:
    """One connection. Its player is known from the Login, or from the CONNECT."""

    address: tuple[str, int]
    session: Session
    principal: int = 0
    name: str = ""

    def __str__(self) -> str:
        who = f" ({self.name or self.principal})" if self.principal else ""
        return f"{self.address[0]}:{self.address[1]}{who}"


def is_player_name(name: str) -> bool:
    """Whether a player may have this name. It reaches the logs and the database."""
    return 0 < len(name) <= _LONGEST_NAME and name.isprintable()
