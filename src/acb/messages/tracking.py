"""Protocol 0x24, Tracking: Ubisoft's telemetry. The DDL calls it TrackingProtocol3.

Never captured or logged. Names and types are the DDL's (docs/ddl/mp_scimitar_fin.ddl.md), and
the order was read from the writers and the reply decoder 0x13de760 of the 1.0 multiplayer
program. The single-player program has the same four writers (from 0x7550b4 on).
"""

from acb.rmc import Protocol, Reply, Request
from acb.wire import U32, List, Nested, Record, String

_DDL = "DDL, docs/ddl/mp_scimitar_fin.ddl.md"
_INFO = f"encoder 0x13dbf3c, decoder 0x13dbfd8; {_DDL}"


class TrackingInformation(Record):
    ipn = U32(evidence=_INFO)
    user_id = String(evidence=_INFO)
    machine_id = String(evidence=_INFO)
    visitor_id = String(evidence=_INFO)
    uts_version = String(evidence=_INFO)


class SendTag(Request, protocol=Protocol.TRACKING, method=1):
    tracking_id = U32(evidence=f"written at 0x13e21e0; {_DDL}")
    tag = String(evidence=f"written at 0x13e21f0; {_DDL}")
    attributes = String(evidence=f"written at 0x13e2200; {_DDL}")
    delta_time = U32(evidence=f"written at 0x13e2218; {_DDL}")


class SendTagReply(Reply, to=SendTag):
    pass


class SendTagAndUpdateUserInfo(Request, protocol=Protocol.TRACKING, method=2):
    tracking_id = U32(evidence=f"written at 0x13e1ce4; {_DDL}")
    tag = String(evidence=f"written at 0x13e1cf4; {_DDL}")
    attributes = String(evidence=f"written at 0x13e1d04; {_DDL}")
    delta_time = U32(evidence=f"written at 0x13e1d1c; {_DDL}")
    user_id = String(evidence=f"written at 0x13e1d2c; {_DDL}")


class SendTagAndUpdateUserInfoReply(Reply, to=SendTagAndUpdateUserInfo):
    pass


class SendUserInfo(Request, protocol=Protocol.TRACKING, method=3):
    tracking_info = Nested(TrackingInformation, evidence=f"written at 0x13e1548; {_DDL}")
    delta_time = U32(evidence=f"written at 0x13e155c; {_DDL}")


class SendUserInfoReply(Reply, to=SendUserInfo):
    tracking_info = Nested(TrackingInformation, evidence=f"0x13de8b8; {_DDL}")
    tracking_id = U32(evidence=f"0x13de8e8; {_DDL}")


class GetConfiguration(Request, protocol=Protocol.TRACKING, method=4):
    """Written at 0x13e0d90, without parameters."""


class GetConfigurationReply(Reply, to=GetConfiguration):
    tags = List(String, evidence=f"count 0x13dea48, texts 0x13deae0; {_DDL}")


CALLS = (SendTag, SendTagAndUpdateUserInfo, SendUserInfo, GetConfiguration)
