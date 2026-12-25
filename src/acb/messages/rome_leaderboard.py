"""Protocol 0x73, AC2RomeLeaderboard: the boards of the single-player challenges.

The single-player program (EBOOT 1.0, 0x275abc) registers it. Names and types are its own DDL
(docs/ddl/EBOOT.ddl.md). Only `SubmitStats` was ever seen, in server logs. The writers of
methods 1, 3, 4 and 5 were read and agree with the DDL; there is none for 2 and 6, so the
program cannot send those. The reply decoders (dispatcher 0x705f0) were read field by field and
agree too: research/notes/2026-12-25-challenge-replies.md.

A board from 100 up holds points, and higher is better. One below holds a time, and lower is better
(0x2761a0, 0x1302fa4).
"""

from acb.messages.common import ResultRange
from acb.rmc import Protocol, Reply, Request
from acb.wire import U32, List, Nested, Record, String

_DDL = "DDL in EBOOT.elf, docs/ddl/EBOOT.ddl.md; never seen"
_SUBMIT = "EBOOT 1.0 writer 0x6fff8; DDL; 12 byte bodies in server logs"
_PLAYER_RANKS = "EBOOT 1.0 writer 0x6fa1c; DDL in EBOOT.elf, docs/ddl/EBOOT.ddl.md"
_COUNT = "EBOOT 1.0 writer 0x73fd4; DDL in EBOOT.elf, docs/ddl/EBOOT.ddl.md"
_RANKS = "EBOOT 1.0 writer 0x74a68; DDL in EBOOT.elf, docs/ddl/EBOOT.ddl.md"
_ENTRY = "EBOOT 1.0 decoder 0x3ad5e8; DDL in EBOOT.elf, docs/ddl/EBOOT.ddl.md"
_RANKED = "EBOOT 1.0 decoder 0x215e2c; DDL in EBOOT.elf, docs/ddl/EBOOT.ddl.md"
_SCORES = "EBOOT 1.0 list decoder 0x15efe98; DDL in EBOOT.elf, docs/ddl/EBOOT.ddl.md"
_ROWS = "EBOOT 1.0 list decoder 0x15efb78; DDL in EBOOT.elf, docs/ddl/EBOOT.ddl.md"
_STORED_COUNT = (
    "EBOOT 1.0 decoder 0x15e9154, stored by 0x276334; DDL in EBOOT.elf, docs/ddl/EBOOT.ddl.md"
)


class StatboardEntry(Record):
    player_id = U32(evidence=_ENTRY)
    #: The only text of the row. The game looks a principal up only for the player's card
    #: (0x22da98).
    player_name = String(evidence=_ENTRY)
    #: Unsigned. 0 and 0xFFFFFFFF are shown blank (0x130e25c).
    score = U32(evidence=_ENTRY)


class LeaderboardEntry(Record):
    #: From 1. The game drops a row outside of the page that it asked for (0x130ebf4).
    rank = U32(evidence=_RANKED)
    entry = Nested(StatboardEntry, evidence=_RANKED)


class SubmitStats(Request, protocol=Protocol.AC2_ROME_LEADERBOARD, method=1):
    """Returns nothing: the client does not look, whether the call failed or not."""

    #: Which board. 100 and above: points (0x21e360). Below: a time (0x21da98). Which mission
    #: belongs to which number is not known.
    mission_type = U32(evidence=_SUBMIT)
    #: The principals of the PSN friends, once the menu has fetched them (0x226ff0). Empty before,
    #: as in every logged call.
    friend_ids = List(U32, evidence=_SUBMIT)
    #: The DDL's name, which is wrong. It is the player's saved best: points on a board from 100
    #: up, else ticks / 30000 * 100 (0x12e2d40). That is 1/100 s if 30000 ticks are a second,
    #: which is inferred.
    time_in_milliseconds = U32(evidence=_SUBMIT, meaning="hypothesis")


class SubmitStatsReply(Reply, to=SubmitStats):
    pass


class GetFriendScores(Request, protocol=Protocol.AC2_ROME_LEADERBOARD, method=2):
    """The 1.0 program holds no writer for it."""

    mission_type = U32(evidence=_DDL, meaning="hypothesis")
    friend_ids = List(U32, evidence=_DDL, meaning="hypothesis")


class GetFriendScoresReply(Reply, to=GetFriendScores):
    """Rows without ranks."""

    entries = List(StatboardEntry, evidence=_SCORES)


class GetPlayerRanks(Request, protocol=Protocol.AC2_ROME_LEADERBOARD, method=3):
    mission_type = U32(evidence=_PLAYER_RANKS)
    player_ids = List(U32, evidence=_PLAYER_RANKS)


class GetPlayerRanksReply(Reply, to=GetPlayerRanks):
    entries = List(LeaderboardEntry, evidence=_ROWS)


class GetRanksCount(Request, protocol=Protocol.AC2_ROME_LEADERBOARD, method=4):
    mission_type = U32(evidence=_COUNT)


class GetRanksCountReply(Reply, to=GetRanksCount):
    #: How many players hold a score on the board.
    count = U32(evidence=_STORED_COUNT)


class GetRanks(Request, protocol=Protocol.AC2_ROME_LEADERBOARD, method=5):
    mission_type = U32(evidence=_RANKS)
    #: `offset` counts from 0, and `size` is the number of rows (0x130eb5c to 0x130ec00).
    range = Nested(ResultRange, evidence=f"{_RANKS}; encoder 0x603c4")


class GetRanksReply(Reply, to=GetRanks):
    entries = List(LeaderboardEntry, evidence=_ROWS)


class GetRanksNearPlayer(Request, protocol=Protocol.AC2_ROME_LEADERBOARD, method=6):
    """The 1.0 program holds no writer for it."""

    mission_type = U32(evidence=_DDL, meaning="hypothesis")
    player_id = U32(evidence=_DDL, meaning="hypothesis")
    count = U32(evidence=_DDL, meaning="hypothesis")


class GetRanksNearPlayerReply(Reply, to=GetRanksNearPlayer):
    entries = List(LeaderboardEntry, evidence=_ROWS)


CALLS = (
    SubmitStats,
    GetFriendScores,
    GetPlayerRanks,
    GetRanksCount,
    GetRanks,
    GetRanksNearPlayer,
)
