"""Protocol 0x76, Virgin: the multiplayer game's report about a session.

Title update 01.05 only, so it is in no 1.0 call set. "mp 01.05" is that update's multiplayer
program; its dispatcher (0x78aec0) takes method 1 alone and returns nothing. No DDL survives:
the names come from acb-docs. The layout rests on logged bodies; no capture holds the call.
"""

from acb.rmc import Protocol, Reply, Request
from acb.wire import I8, I32, U32, U64, Bool, DateTime

_LOGGED = "logged bodies of 01.05, Go server, virgin_bodies.hex"


class SendInformation(Request, protocol=Protocol.VIRGIN, method=1):
    """Two per public match: an opening report with `end` zero and no outcome, and a closing one
    with the same `pid` and `session_id`. Nothing in the game reads any of it back.

    The game makes them in 0x271030, and only for sessions whose menu says "Everyone" (0x102cd0).
    So ranked and private matches should send none, which is inferred. While a report waits for
    its reply, the next one is skipped (0x271074)."""

    #: The caller's own principal.
    pid = U32(evidence=_LOGGED)
    #: Small numbers, the same from both consoles of a match; reused after a server restart.
    session_id = U64(evidence=_LOGGED, meaning="hypothesis")
    begin = DateTime(evidence=_LOGGED)
    end = DateTime(evidence=_LOGGED)
    host = Bool(evidence=_LOGGED)
    #: The session ended before this console came to the final scores.
    has_quit = Bool(evidence=f"{_LOGGED}; mp 01.05 0x2710f4")
    #: How many players were added to the scoreboard, so who comes back may count twice. 0 with
    #: `has_quit`, as the scoreboard is empty then.
    unique_player_max = I32(evidence=f"{_LOGGED}; counter mp 01.05 0xace864")
    #: The number of the mode, as in session attribute 0x6C: 4 is Wanted. With `has_quit` it is 4 in
    #: any mode, probably as the first in the list of modes: the game has left the real one by then.
    game_mode = I8(evidence=f"{_LOGGED}; mp 01.05 0x107264")
    #: The program always sends 0.
    platform = I8(evidence=f"{_LOGGED}; literal 0 at mp 01.05 0x271124", meaning="unknown")
    #: Neither this nor `kill_number` was checked against a figure seen in game.
    score = I32(evidence=_LOGGED, meaning="hypothesis")
    kill_number = I32(evidence=_LOGGED, meaning="hypothesis")


class SendInformationReply(Reply, to=SendInformation):
    pass


CALLS = (SendInformation,)
