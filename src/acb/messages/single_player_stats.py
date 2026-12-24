"""Protocol 0x65, PlayerStatisticsProtocol as the single-player program registers it.

Addresses are in EBOOT 1.0, whose embedded DDL names the call and its parameters
(docs/ddl/EBOOT.ddl.md). It is not protocol 0x6C, though the class has the same name.
"""

from acb.rmc import Protocol, Reply, Request
from acb.wire import F32, I8, I32, U32, List, Record, String

_DDL = "DDL, docs/ddl/EBOOT.ddl.md; capture 20260812-020939-rdv"


class SpStatistic(Record):
    """One property. Which of the three values counts is not known."""

    property_id = I8(evidence=_DDL, meaning="hypothesis")
    value_int = I32(evidence=_DDL, meaning="hypothesis")
    value_string = String(evidence=_DDL, meaning="hypothesis")
    value_float = F32(evidence=_DDL, meaning="hypothesis")
    #: Constant per property. Unlike `StatValue.type_tag`, 1 seems to go with the float.
    type_value = I8(evidence=_DDL, meaning="unknown")
    write_policy = I8(evidence=_DDL, meaning="unknown")


class WritePlayerStats(Request, protocol=Protocol.SINGLE_PLAYER_STATS, method=1):
    """The whole set as current totals, not as events."""

    board_id = I32(evidence=_DDL, meaning="hypothesis")
    #: The player reported on. The connection says who is calling; do not trust this.
    pid = U32(evidence=_DDL)
    stats = List(SpStatistic, evidence=_DDL)


class WritePlayerStatsReply(Reply, to=WritePlayerStats):
    """Declared as returning nothing (dispatcher 0x333e54)."""


CALLS = (WritePlayerStats,)
