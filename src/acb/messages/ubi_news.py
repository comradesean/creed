"""Protocol 0x21, UbiNews: the one news channel.

Addresses are in the 1.0 multiplayer program. News (0x1F) is then asked about the channel by
`gathering.id`, with recipient type 2. Captured replies are our own server's.
"""

from acb.messages.common import Gathering
from acb.rmc import Protocol, Reply, Request
from acb.wire import Bool, Nested, Record, String

_CHANNEL = "decoder 0x13e6eb4; docs/services.md, UbiNews; capture 20260811-191544-rdv"


class NewsChannel(Record):
    """A gathering that news is published to. The values our server sends are the PC
    reference server's."""

    gathering = Nested(Gathering, evidence=f"decoder 0x13d79a0; {_CHANNEL}")
    name = String(evidence=_CHANNEL, meaning="hypothesis")
    #: The client may construct the object from this, so send the exact class name.
    class_name = String(evidence=_CHANNEL, meaning="hypothesis")
    locale = String(evidence=_CHANNEL, meaning="hypothesis")
    subscribable = Bool(evidence=_CHANNEL, meaning="hypothesis")


class GetNewsChannel(Request, protocol=Protocol.UBI_NEWS, method=1):
    pass


class GetNewsChannelReply(Reply, to=GetNewsChannel):
    """One channel and not a list, so there is no empty answer."""

    channel = Nested(NewsChannel, evidence=_CHANNEL)


CALLS = (GetNewsChannel,)
