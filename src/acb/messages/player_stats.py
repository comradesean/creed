"""Protocol 0x6C, HermesPlayerStats: multiplayer statistics and leaderboards.

Addresses are in the 1.0 multiplayer program unless they name another. "mp 01.05" is the
multiplayer program of the title update, where the leaderboard screens were read. A `part`
means something only together with its `statistic`.
"""

from acb.messages.common import StatValue
from acb.rmc import Protocol, Reply, Request
from acb.wire import F32, I8, I32, U8, U32, DateTime, List, Nested, Record, String

_CONTAINER = "decoder 0x14b377c; capture 20260811-193009-rdv"
_ENTRY = "decoder 0x14b3c30; capture 20260811-193009-rdv"
_PART = "decoder 0x14b44f8; capture 20260811-193009-rdv"
_SUBMIT = "built by 0x13cdc38; capture 20260823-074312-rdv"
_QUERY = "0x23d064; capture 20260811-192654-rdv"
_BOARD = (
    "written by marshallers 0x14b2320 (method 4), 0x14b2078 (5), element writer 0x14a2a60 (6); "
    "capture 20260812-024337-rdv (4, 5)"
)
_RANGE = "marshaller 0x14b2320; capture 20260812-024337-rdv"
_FOR_PLAYER = "marshaller 0x14b2078; capture 20260812-024337-rdv"
_BY_NAMES = "marshaller 0x14b1da0; never captured"
_ZEROED = "0 in the wrappers 0x13cf1b8, 0x13cf3fc"
_ROWS = "dispatch 0x14b2b88, decoder 0x14b377c; mp 01.05 0x14f1668"


class SubmittedPart(Record):
    """In a `value` the client sets only `int32` and the tag: `int64` and `double_bits` are
    leftover stack bytes."""

    part = U8(evidence=_SUBMIT)
    value = Nested(StatValue, evidence=_SUBMIT)
    #: 2, or 0 for experience (0x266310) and for the matches of a week in version 1.05 (0x2733bc).
    #: Believed: replace the total, or add to it.
    write_policy = U8(
        evidence="2 at 0x23caa0, 0 at 0x266310; mp 01.05 0x2733bc", meaning="hypothesis"
    )


class SubmittedStatistic(Record):
    statistic = U32(evidence=_SUBMIT)
    parts = List(SubmittedPart, evidence=_SUBMIT)


class SendPlayerStats(Request, protocol=Protocol.HERMES_PLAYER_STATS, method=2):
    """The caller's figures after a match, believed to be totals except for what is added
    (see `SubmittedPart.write_policy`). No player is named."""

    statistics = List(SubmittedStatistic, evidence=_SUBMIT)


class SendPlayerStatsReply(Reply, to=SendPlayerStats):
    pass


class StatPart(Record):
    """The client adds its next match to the `value` it is sent and submits the sum
    (0x2625b8, 0x238608), so a wrong figure becomes permanent."""

    part = I8(evidence=f"{_PART}; sign extended at 0x13d3910")
    value = Nested(StatValue, evidence=_PART)
    #: Never read on this path. The name is the single-player DDL's: docs/field-semantics.md.
    write_policy = I8(evidence=_PART, meaning="hypothesis")
    #: Neither this nor `value3` is ever read.
    value2 = Nested(StatValue, evidence=_PART)
    value3 = Nested(StatValue, evidence=_PART)


class StatEntry(Record):
    statistic = U32(evidence=_ENTRY)
    #: The row's own rank, from 1. A leaderboard needs it; 0 in `ReadPlayerStats`.
    rank = U32(evidence=f"{_ENTRY}; accessor 0x13cd1ac; mp 01.05 0x276e84")
    ratio = F32(evidence="loaded at 0x13d316c and never read again", meaning="hypothesis")
    parts = List(StatPart, evidence=_ENTRY)
    updated = DateTime(evidence=_ENTRY, meaning="hypothesis")


class StatContainer(Record):
    """One player's statistics."""

    #: The client looks up each non-zero one with SonyNP (0x13d4870); 0 asks for nothing.
    principal = U32(evidence=_CONTAINER)
    player_name = String(evidence=f"{_CONTAINER}; mp 01.05 0x276ec8")
    statistics = List(StatEntry, evidence=_CONTAINER)


class StatQuery(Record):
    statistic = U32(evidence=_QUERY)
    parts = List(U32, evidence=_QUERY)


class ReadPlayerStats(Request, protocol=Protocol.HERMES_PLAYER_STATS, method=3):
    queries = List(StatQuery, evidence=_QUERY)
    players = List(String, evidence="capture 20260811-192654-rdv")


class ReadPlayerStatsReply(Reply, to=ReadPlayerStats):
    """Must mirror the request: a container per player, an entry per query and a part per
    requested part. With fewer the client reads past the end."""

    containers = List(StatContainer, evidence=_CONTAINER)


class LeaderboardBoard(Record):
    """What a leaderboard ranks: there is no board number."""

    #: The menu: 11 ranked, 10 player, 3, 13, 23 and 33 templar grade.
    statistic = U32(evidence=_BOARD)
    #: The column ranked by. Sent wide, though a part is one byte elsewhere.
    part = U32(evidence=_BOARD)


class Leaderboard(Record):
    """The results of the three leaderboard reads. No reply to them was captured.

    A row without one of its board's three column parts crashes the client (mp 01.05
    0x140aab8; the table is in docs/leaderboards.md).
    """

    rows = List(StatContainer, evidence=_ROWS)
    #: Rows on the whole board, except in `ReadLeaderboardByNamesReply`.
    board_total = U32(evidence="decoder 0x14b2be4; read at mp 01.05 0x276e9c")


class ReadLeaderboardByRange(Request, protocol=Protocol.HERMES_PLAYER_STATS, method=4):
    board = Nested(LeaderboardBoard, evidence=_RANGE)
    #: From 1. The window the screen caches, which is wider than the page it shows.
    first_rank = U32(evidence=f"{_RANGE}; UI 0x2589e4")
    count = U32(evidence=f"{_RANGE}; UI 0x2589e4")
    unknown_a = I32(evidence=_ZEROED, meaning="unknown")
    unknown_b = I32(evidence=_ZEROED, meaning="unknown")


class ReadLeaderboardByRangeReply(Reply, Leaderboard, to=ReadLeaderboardByRange):
    """Fewer rows than were asked for is safe here. Ranks must be consecutive."""


class ReadLeaderboardForPlayer(Request, protocol=Protocol.HERMES_PLAYER_STATS, method=5):
    """Count 1 asks for the player's own row. A larger one is the ME button: the screen's
    page size plus 20 (mp 01.05 0x265508), for the rows around the player."""

    board = Nested(LeaderboardBoard, evidence=_FOR_PLAYER)
    #: Only the caller's own name has been seen.
    player_name = String(evidence=f"{_FOR_PLAYER}; qString writer 0x149463c")
    count = U32(evidence=f"{_FOR_PLAYER}; 1 at 0x258864; mp 01.05 0x2658e8")
    unknown_a = I32(evidence=_ZEROED, meaning="unknown")
    unknown_b = I32(evidence=_ZEROED, meaning="unknown")


class ReadLeaderboardForPlayerReply(Reply, Leaderboard, to=ReadLeaderboardForPlayer):
    """For the ME button: consecutive ranks holding the player, from the start of their page or
    above to its end, and `board_total` no less, or the screen hangs (mp 01.05 0x276ddc)."""


class ReadLeaderboardByNames(Request, protocol=Protocol.HERMES_PLAYER_STATS, method=6):
    """The FRIENDS filter: rank only these players; one with no standing gets no row. Not in
    our captures; only ever seen on console with one query."""

    queries = List(LeaderboardBoard, evidence=_BY_NAMES)
    names = List(String, evidence=f"{_BY_NAMES}; the player and their friends")


class ReadLeaderboardByNamesReply(Reply, Leaderboard, to=ReadLeaderboardByNames):
    """Here `board_total` must reach the end of the last 10-row page the rows occupy, or the
    screen hangs. Rows of rank 0 are dropped (mp 01.05 0x2774c8, 0x277364)."""


CALLS = (
    SendPlayerStats,
    ReadPlayerStats,
    ReadLeaderboardByRange,
    ReadLeaderboardForPlayer,
    ReadLeaderboardByNames,
)
