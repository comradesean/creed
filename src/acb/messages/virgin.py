"""Protocol 0x76, Virgin: the multiplayer game's report about a session.

Title update 01.05 only, so it is in no 1.0 call set. "mp 01.05" is that update's multiplayer
program; its dispatcher (0x78aec0) takes method 1 alone and returns nothing. No DDL survives:
the names come from acb-docs. The layout rests on logged bodies; no capture holds the call.
"""

from acb.rmc import Protocol, Reply, Request
from acb.wire import I8, I32, U32, U64, Bool, DateTime

_LOGGED = "logged bodies of 01.05, internal/services/testdata/virgin_bodies.hex"


class SendInformation(Request, protocol=Protocol.VIRGIN, method=1):
    """Two per session: an opening report with `end` zero and no outcome, and a closing one
    with the same `pid` and `session_id`. Nothing in the game reads any of it back."""

    #: The caller's own principal.
    pid = U32(evidence=_LOGGED)
    #: Small numbers, the same from both consoles of a match; reused after a server restart.
    session_id = U64(evidence=_LOGGED, meaning="hypothesis")
    begin = DateTime(evidence=_LOGGED)
    end = DateTime(evidence=_LOGGED)
    host = Bool(evidence=_LOGGED)
    #: Seen on closing reports only.
    has_quit = Bool(evidence=_LOGGED, meaning="hypothesis")
    unique_player_max = I32(evidence=_LOGGED, meaning="hypothesis")
    #: 2, 7, 8 and 13; with `has_quit` it reads 4 and `unique_player_max` 0, unexplained.
    game_mode = I8(evidence=_LOGGED, meaning="unknown")
    platform = I8(evidence=f"{_LOGGED}; always 0", meaning="unknown")
    #: Neither this nor `kill_number` was checked against a figure seen in game.
    score = I32(evidence=_LOGGED, meaning="hypothesis")
    kill_number = I32(evidence=_LOGGED, meaning="hypothesis")


class SendInformationReply(Reply, to=SendInformation):
    pass


CALLS = (SendInformation,)
