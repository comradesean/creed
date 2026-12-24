"""Protocol 0x70, MetaSession: a group of players that stays together over several sessions.

No call was ever captured or logged. Every layout was read from the 1.0 multiplayer program:
requests from their writers, replies from the dispatcher 0x14b0b8c. No DDL survives, so the
names follow the tasks that make the calls, such as `TaskRDV_JoinMetaSession`; `ById` and
`WithInformation` are ours, to tell two calls of one task apart. What the values mean was not traced (research/notes/2026-12-24-call-audit.md, "MetaSession").
"""

from acb.rmc import Protocol, Reply, Request
from acb.wire import U32, Bool, List, Nested, QBuffer, Record, String

_INFO = "encoder 0x14c3368, decoder 0x14c3220"
_CHANGED = "decoder 0x14b1a88"
_TRIPLE = "encoder 0x1416a50, decoder 0x141707c"
_RANKED = "decoder 0x14b1408"


class MetaSessionInfo(Record):
    """`VT_MetaSessionInfo`: ten numbers. Their names are the offsets in the client's object."""

    unknown_04 = U32(evidence=_INFO, meaning="unknown")
    unknown_08 = U32(evidence=_INFO, meaning="unknown")
    unknown_0c = U32(evidence=_INFO, meaning="unknown")
    unknown_10 = U32(evidence=_INFO, meaning="unknown")
    unknown_14 = U32(evidence=_INFO, meaning="unknown")
    unknown_18 = U32(evidence=_INFO, meaning="unknown")
    unknown_1c = U32(evidence=_INFO, meaning="unknown")
    unknown_20 = U32(evidence=_INFO, meaning="unknown")
    unknown_24 = U32(evidence=_INFO, meaning="unknown")
    unknown_28 = U32(evidence=_INFO, meaning="unknown")


class MetaSessionScore(Record):
    """Believed to be `VT_MetasessionScore`."""

    unknown_04 = U32(evidence=_TRIPLE, meaning="unknown")
    unknown_08 = U32(evidence=_TRIPLE, meaning="unknown")
    unknown_0c = U32(evidence=_TRIPLE, meaning="unknown")


class MetaSessionRanking(Record):
    """Believed to be `VT_MetasessionRanking`: one row of the ranking."""

    unknown_04 = U32(evidence=_RANKED, meaning="unknown")
    unknown_08 = U32(evidence=_RANKED, meaning="unknown")
    unknown_0c = String(evidence=_RANKED, meaning="unknown")
    scores = List(MetaSessionScore, evidence=f"{_RANKED}; {_TRIPLE}", meaning="hypothesis")


class SubSessionChange(Record):
    unknown_04 = U32(evidence=_CHANGED, meaning="unknown")
    unknown_08 = U32(evidence=_CHANGED, meaning="unknown")
    unknown_0c = Bool(evidence=_CHANGED, meaning="unknown")
    unknown_0d = Bool(evidence=_CHANGED, meaning="unknown")


class SendConnectionInformation(Request, protocol=Protocol.META_SESSION, method=1):
    information = QBuffer(evidence="written at 0x14ad560", meaning="hypothesis")


class SendConnectionInformationReply(Reply, to=SendConnectionInformation):
    unknown_first = U32(evidence="0x14b0dd0", meaning="unknown")
    unknown_second = U32(evidence="0x14b0d98", meaning="unknown")


class RetrieveSubSessionInformation(Request, protocol=Protocol.META_SESSION, method=2):
    """Written at 0x14afd20, without parameters."""


class RetrieveSubSessionInformationReply(Reply, to=RetrieveSubSessionInformation):
    information = QBuffer(evidence="0x14b0e68", meaning="hypothesis")
    unknown_second = U32(evidence="0x14b0d98", meaning="unknown")


class JoinMetaSession(Request, protocol=Protocol.META_SESSION, method=5):
    info = Nested(MetaSessionInfo, evidence="written at 0x14af0b4", meaning="hypothesis")
    unknown_second = U32(evidence="written at 0x14af0cc", meaning="unknown")


class JoinMetaSessionReply(Reply, to=JoinMetaSession):
    unknown_first = U32(evidence="0x14b0dd0", meaning="unknown")
    unknown_second = U32(evidence="0x14b0d98", meaning="unknown")


class JoinMetaSessionById(Request, protocol=Protocol.META_SESSION, method=6):
    """The other branch of the join task (0x13c4184), whose log speaks of "a join by id"."""

    id = U32(evidence="written at 0x14b03ac", meaning="hypothesis")


class JoinMetaSessionByIdReply(Reply, to=JoinMetaSessionById):
    unknown_first = U32(evidence="0x14b0d98", meaning="unknown")


class ChangeSubSession(Request, protocol=Protocol.META_SESSION, method=7):
    unknown_texts = List(
        String, evidence="count written at 0x14af828, texts at 0x14af854", meaning="unknown"
    )


class ChangeSubSessionReply(Reply, to=ChangeSubSession):
    change = Nested(SubSessionChange, evidence="0x14b0ec8", meaning="hypothesis")
    unknown_second = U32(evidence="0x14b0ef8", meaning="unknown")
    unknown_third = U32(evidence="0x14b0d98", meaning="unknown")


class ValidateConnection(Request, protocol=Protocol.META_SESSION, method=9):
    unknown_first = Bool(evidence="written at 0x14ad90c", meaning="unknown")


class ValidateConnectionReply(Reply, to=ValidateConnection):
    pass


class ValidateConnectionWithInformation(Request, protocol=Protocol.META_SESSION, method=10):
    """The same task as `ValidateConnection` (0x13c4c14), when it has a buffer to send."""

    unknown_first = Bool(evidence="written at 0x14afc38", meaning="unknown")
    information = QBuffer(evidence="written at 0x14afc48", meaning="hypothesis")


class ValidateConnectionWithInformationReply(Reply, to=ValidateConnectionWithInformation):
    pass


class LeaveMetaSession(Request, protocol=Protocol.META_SESSION, method=11):
    """Written at 0x14b0820, without parameters."""


class LeaveMetaSessionReply(Reply, to=LeaveMetaSession):
    pass


class UpdateScores(Request, protocol=Protocol.META_SESSION, method=12):
    scores = List(
        MetaSessionScore,
        evidence="count written at 0x14aecbc, elements at 0x14aece4",
        meaning="hypothesis",
    )


class UpdateScoresReply(Reply, to=UpdateScores):
    pass


class GetRanking(Request, protocol=Protocol.META_SESSION, method=13):
    unknown_first = U32(evidence="written at 0x14adcec", meaning="unknown")
    unknown_second = U32(evidence="written at 0x14add04", meaning="unknown")
    unknown_third = U32(evidence="written at 0x14add1c", meaning="unknown")


class GetRankingReply(Reply, to=GetRanking):
    unknown_first = U32(evidence="0x14b0f4c", meaning="unknown")
    rankings = List(
        MetaSessionRanking, evidence="0x14b0f78, list reader 0x1b0b3e0", meaning="hypothesis"
    )
    unknown_third = Bool(evidence="0x14b0fa0", meaning="unknown")
    unknown_fourth = U32(evidence="0x14b0d98", meaning="unknown")


class UpdateNewHost(Request, protocol=Protocol.META_SESSION, method=14):
    """Written at 0x14b04a4, without parameters."""


class UpdateNewHostReply(Reply, to=UpdateNewHost):
    pass


class UpdateNewHostWithInformation(Request, protocol=Protocol.META_SESSION, method=15):
    """The same task as `UpdateNewHost` (0x13c4b3c), when it has a buffer to send."""

    information = QBuffer(evidence="written at 0x14af474", meaning="hypothesis")


class UpdateNewHostWithInformationReply(Reply, to=UpdateNewHostWithInformation):
    pass


CALLS = (
    SendConnectionInformation,
    RetrieveSubSessionInformation,
    JoinMetaSession,
    JoinMetaSessionById,
    ChangeSubSession,
    ValidateConnection,
    ValidateConnectionWithInformation,
    LeaveMetaSession,
    UpdateScores,
    GetRanking,
    UpdateNewHost,
    UpdateNewHostWithInformation,
)
