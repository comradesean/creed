"""Protocol 0x73, AC2RomeLeaderboard: the boards of the single-player timed challenges.

The single-player program (EBOOT 1.0, 0x275abc) registers it. Names and types are its own DDL
(docs/ddl/EBOOT.ddl.md). Only `SubmitStats` was ever seen, in server logs. The writers of
methods 1, 3, 4 and 5 were read and agree with the DDL; there is none for 2 and 6, so the
program cannot send those. The reply decoders (dispatcher 0x705f0) were not read field by field.
"""

from acb.messages.common import ResultRange
from acb.rmc import Protocol, Reply, Request
from acb.wire import U32, List, Nested, Record, String

_DDL = "DDL in EBOOT.elf, docs/ddl/EBOOT.ddl.md; never seen"
_SUBMIT = "EBOOT 1.0 writer 0x6fff8; DDL; 12 byte bodies in server logs"
_PLAYER_RANKS = "EBOOT 1.0 writer 0x6fa1c; DDL in EBOOT.elf, docs/ddl/EBOOT.ddl.md"
_COUNT = "EBOOT 1.0 writer 0x73fd4; DDL in EBOOT.elf, docs/ddl/EBOOT.ddl.md"
_RANKS = "EBOOT 1.0 writer 0x74a68; DDL in EBOOT.elf, docs/ddl/EBOOT.ddl.md"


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
    """The 1.0 program holds no writer for it."""

    mission_type = U32(evidence=_DDL, meaning="hypothesis")
    friend_ids = List(U32, evidence=_DDL, meaning="hypothesis")


class GetFriendScoresReply(Reply, to=GetFriendScores):
    """Rows without ranks."""

    entries = List(StatboardEntry, evidence=_DDL, meaning="hypothesis")


class GetPlayerRanks(Request, protocol=Protocol.AC2_ROME_LEADERBOARD, method=3):
    mission_type = U32(evidence=_PLAYER_RANKS)
    player_ids = List(U32, evidence=_PLAYER_RANKS)


class GetPlayerRanksReply(Reply, to=GetPlayerRanks):
    entries = List(LeaderboardEntry, evidence=_DDL, meaning="hypothesis")


class GetRanksCount(Request, protocol=Protocol.AC2_ROME_LEADERBOARD, method=4):
    mission_type = U32(evidence=_COUNT)


class GetRanksCountReply(Reply, to=GetRanksCount):
    #: How many players hold a score on the board.
    count = U32(evidence=_DDL, meaning="hypothesis")


class GetRanks(Request, protocol=Protocol.AC2_ROME_LEADERBOARD, method=5):
    mission_type = U32(evidence=_RANKS)
    range = Nested(ResultRange, evidence=f"{_RANKS}; encoder 0x603c4")


class GetRanksReply(Reply, to=GetRanks):
    entries = List(LeaderboardEntry, evidence=_DDL, meaning="hypothesis")


class GetRanksNearPlayer(Request, protocol=Protocol.AC2_ROME_LEADERBOARD, method=6):
    """The 1.0 program holds no writer for it."""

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
