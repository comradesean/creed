"""Who is online, which sessions they are in, and the rules of the grades, as plain objects.

No bytes, sockets or SQL. Everything here runs on the one thread that `acb.services` runs on.
"""

from acb.game.cross_mode import SearchStreaks
from acb.game.game_week import game_week
from acb.game.invitations import Invitations
from acb.game.limits import LONGEST_MESSAGE, MOST_PLAYERS, too_much_in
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
from acb.game.templar_grades import SHARES, Grade, ModeGroup, TemplarGrades, WeekResult
from acb.game.templar_rules import TemplarRules

__all__ = [
    "LONGEST_MESSAGE",
    "MOST_PLAYERS",
    "SHARES",
    "Departure",
    "GameSession",
    "Grade",
    "Invitations",
    "Matchmaking",
    "ModeGroup",
    "NotInSession",
    "OnlinePlayer",
    "OnlinePlayers",
    "OverlayTokens",
    "SearchStreaks",
    "SessionFull",
    "Sessions",
    "TemplarGrades",
    "TemplarRules",
    "TooManyPlayers",
    "TooManyProperties",
    "UnknownSession",
    "WeekResult",
    "account_id",
    "game_week",
    "too_much_in",
]
