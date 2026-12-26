"""Who is online and which sessions they are in, as plain objects.

No bytes, sockets or SQL. Everything here runs on the one thread that `acb.services` runs on.
"""

from acb.game.cross_mode import SearchStreaks
from acb.game.invitations import Invitations
from acb.game.limits import LONGEST_MESSAGE, MOST_PLAYERS, addresses_fit
from acb.game.matchmaking import Matchmaking
from acb.game.overlay_tokens import OverlayTokens, account_id
from acb.game.players import OnlinePlayer, OnlinePlayers
from acb.game.sessions import (
    Departure,
    GameSession,
    NotInSession,
    SessionFull,
    Sessions,
    TooManyPlayers,
    TooManyProperties,
    UnknownSession,
)

__all__ = [
    "LONGEST_MESSAGE",
    "MOST_PLAYERS",
    "Departure",
    "GameSession",
    "Invitations",
    "Matchmaking",
    "NotInSession",
    "OnlinePlayer",
    "OnlinePlayers",
    "OverlayTokens",
    "SearchStreaks",
    "SessionFull",
    "Sessions",
    "TooManyPlayers",
    "TooManyProperties",
    "UnknownSession",
    "account_id",
    "addresses_fit",
]
