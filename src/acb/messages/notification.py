"""Protocols 0x0E and 0x01: what the server may tell a client of its own accord.

Neither was ever captured, and our Go server sends neither. The layouts are those that the 1.0
multiplayer program decodes; it holds no writer for a request of either.
"""

from acb.rmc import Protocol, Reply, ServerRequest
from acb.wire import U32, String

_EVENT = "decoder 0x1417100"


class ProcessNotificationEvent(
    ServerRequest, protocol=Protocol.GLOBAL_NOTIFICATION_EVENT, method=1
):
    """Decoded at 0x13f49b0 and handed to the listeners. The members follow ref/acb-rdv's
    `NotificationEvent`, where `text` is `ParamStr`."""

    source_principal = U32(evidence=_EVENT, meaning="hypothesis")
    #: Said to be a type times 1000 plus a subtype; 1002 is said to be MetaSession's type.
    type = U32(evidence=_EVENT, meaning="hypothesis")
    param1 = U32(evidence=_EVENT, meaning="hypothesis")
    param2 = U32(evidence=_EVENT, meaning="hypothesis")
    text = String(evidence=_EVENT, meaning="hypothesis")
    param3 = U32(evidence=_EVENT, meaning="hypothesis")


class ProcessNotificationEventReply(Reply, to=ProcessNotificationEvent):
    """Success with an empty body (0x13f49f4)."""


class RemoteLog(ServerRequest, protocol=Protocol.REMOTE_LOG_DEVICE, method=1):
    """Handed to a log device, if one is set (0x13ed9c0). The constructor sets none."""

    line = String(evidence="handler 0x1416f38, read at 0x1417000", meaning="hypothesis")


class RemoteLogReply(Reply, to=RemoteLog):
    """Success with an empty body (0x141703c)."""


CALLS = (RemoteLog, ProcessNotificationEvent)
