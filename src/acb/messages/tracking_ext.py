"""Protocol 0x6F, TrackingExt. Only the single-player program registers it.

Addresses are in EBOOT 1.0.
"""

from acb.rmc import Protocol, Reply, Request
from acb.wire import Bool, String


class GetTagConfiguration(Request, protocol=Protocol.TRACKING_EXT, method=1):
    #: A 64-bit identifier, written as decimal text.
    pid = String(evidence="EBOOT 1.0 0x442718")


class GetTagConfigurationReply(Reply, to=GetTagConfiguration):
    #: When false, some telemetry tags are dropped.
    is_vip = Bool(evidence="EBOOT 1.0 stored at 0x45fdfc, read at 0x45f234")


CALLS = (GetTagConfiguration,)
