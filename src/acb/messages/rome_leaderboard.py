"""Protocol 0x73, AC2RomeLeaderboard: the boards of the single-player timed challenges.

The single-player program (EBOOT 1.0, 0x275abc) registers it. Names and types are its own DDL
(docs/ddl/EBOOT.ddl.md). Only `SubmitStats` was ever seen, in server logs; the other five lay
out the DDL as 0x6C and 0x79 do, which was never tried here. No encoder or decoder was read.
"""

from acb.messages.common import ResultRange
from acb.rmc import Protocol, Reply, Request
from acb.wire import U32, List, Nested, Record, String

_DDL = "DDL in EBOOT.elf, docs/ddl/EBOOT.ddl.md; never seen"
_SUBMIT = "DDL in EBOOT.elf, docs/ddl/EBOOT.ddl.md; 12 byte bodies in server logs"


class StatboardEntry(Record):
    player_id = U32(evidence=_DDL, meaning="hypothesis")
    #: Never send it empty: the client resolves the principal through SonyNP, and a row it
    #: cannot resolve is a known crash.
    player_name = String(evidence=_DDL, meaning="hypothesis")
    score = U32(evidence=_DDL, meaning="hypothesis")


class LeaderboardEntry(Record):
    rank = U32(evidence=_DDL, meaning="hypothesis")
    entry = Nested(StatboardEntry, evidence=_DDL, meaning="hypothesis")


class SubmitStats(Request, protocol=Protocol.AC2_ROME_LEADERBOARD, method=1):
    """Returns nothing: the client does not look, whether the call failed or not."""

    #: Which board. No table of the values is known.
    mission_type = U32(evidence=_SUBMIT, meaning="hypothesis")
    #: Empty in every logged call.
    friend_ids = List(U32, evidence=_SUBMIT, meaning="hypothesis")
    #: Not checked that every board holds a time and not a score.
    time_in_milliseconds = U32(evidence=_SUBMIT, meaning="hypothesis")


class SubmitStatsReply(Reply, to=SubmitStats):
    pass


class GetFriendScores(Request, protocol=Protocol.AC2_ROME_LEADERBOARD, method=2):
    mission_type = U32(evidence=_DDL, meaning="hypothesis")
    friend_ids = List(U32, evidence=_DDL, meaning="hypothesis")


class GetFriendScoresReply(Reply, to=GetFriendScores):
    """Rows without ranks."""

    entries = List(StatboardEntry, evidence=_DDL, meaning="hypothesis")


class GetPlayerRanks(Request, protocol=Protocol.AC2_ROME_LEADERBOARD, method=3):
    mission_type = U32(evidence=_DDL, meaning="hypothesis")
    player_ids = List(U32, evidence=_DDL, meaning="hypothesis")


class GetPlayerRanksReply(Reply, to=GetPlayerRanks):
    entries = List(LeaderboardEntry, evidence=_DDL, meaning="hypothesis")


class GetRanksCount(Request, protocol=Protocol.AC2_ROME_LEADERBOARD, method=4):
    mission_type = U32(evidence=_DDL, meaning="hypothesis")


class GetRanksCountReply(Reply, to=GetRanksCount):
    #: How many players hold a score on the board.
    count = U32(evidence=_DDL, meaning="hypothesis")


class GetRanks(Request, protocol=Protocol.AC2_ROME_LEADERBOARD, method=5):
    mission_type = U32(evidence=_DDL, meaning="hypothesis")
    range = Nested(ResultRange, evidence=_DDL, meaning="hypothesis")


class GetRanksReply(Reply, to=GetRanks):
    entries = List(LeaderboardEntry, evidence=_DDL, meaning="hypothesis")


class GetRanksNearPlayer(Request, protocol=Protocol.AC2_ROME_LEADERBOARD, method=6):
    mission_type = U32(evidence=_DDL, meaning="hypothesis")
    player_id = U32(evidence=_DDL, meaning="hypothesis")
    count = U32(evidence=_DDL, meaning="hypothesis")


class GetRanksNearPlayerReply(Reply, to=GetRanksNearPlayer):
    entries = List(LeaderboardEntry, evidence=_DDL, meaning="hypothesis")


CALLS = (
    SubmitStats,
    GetFriendScores,
    GetPlayerRanks,
    GetRanksCount,
    GetRanks,
    GetRanksNearPlayer,
)
