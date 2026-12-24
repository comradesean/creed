"""Protocol 0x1F, News: items published to a recipient, the channel that UbiNews names.

Addresses are in the 1.0 multiplayer program unless they name another. The title menu of the
single-player program shows the same items. Captured replies are our own server's.
"""

from acb.messages.common import ResultRange
from acb.messages.ubi_news import NewsChannel
from acb.rmc import Protocol, Reply, Request
from acb.wire import U32, DateTime, List, Nested, Record, String

_HEADER = "decoder 0x13e6bc0 over 0x1417378; EBOOT 1.0 0x75df44; capture 20260823-045319-rdv"
_DRAWN = "EBOOT 1.0 0x2e3628; capture 20260823-045319-rdv"
_RECIPIENT = "captures 20260811-191544-rdv, 20260812-093921-rdv"


class NewsRecipient(Record):
    """Whom news is for. Every captured one is the channel's gathering, type 2."""

    #: The channel's `Gathering.id`: the client asks about whichever we published.
    id = U32(evidence=_RECIPIENT)
    recipient_type = U32(evidence=_RECIPIENT, meaning="hypothesis")


class NewsHeader(Record):
    """A news item without its body. No string here should be empty: an empty one crashed
    the console on UbiAccountManagement method 5."""

    #: What `GetNewsMessages` asks by.
    id = U32(evidence=f"{_HEADER}; copied out at 0x4c4f80")
    #: The request's `NewsRecipient`, sent back. Said to be matched on; no address is given.
    recipient_id = U32(evidence=_HEADER, meaning="hypothesis")
    recipient_type = U32(evidence=_HEADER, meaning="hypothesis")
    #: This name and the three like it are another project's (`UserMessage` of acb-docs).
    parent_id = U32(evidence=_HEADER, meaning="hypothesis")
    sender_principal = U32(evidence=_HEADER, meaning="hypothesis")
    #: Shown as the item's date (seen on console). The game is believed, not shown, to hide an
    #: item that it takes for not yet published. Our server's choice, so that clock skew cannot
    #: hide one (internal/services/news.go): an item without a date is backdated a day, and its
    #: news file refuses a future date.
    published = DateTime(evidence=f"{_HEADER}; drawn on console 2026-08-24")
    life_time = U32(evidence=_HEADER, meaning="hypothesis")
    flags = U32(evidence=_HEADER, meaning="hypothesis")
    #: The line the player sees.
    text = String(evidence=_DRAWN)
    #: Read and never drawn by the title menu.
    publisher_name = String(evidence=_HEADER, meaning="hypothesis")
    #: Opened by the menu's `LinkNewsItem` event.
    link = String(evidence=_DRAWN)


class NewsMessage(NewsHeader):
    """A header with the body after it."""

    #: Seen on the news screen on console; its drawing code was not found. Not to be empty.
    body = String(evidence="decoder 0x13e6c14; capture 20260823-101632-rdv")


class GetChannelsByTypes(Request, protocol=Protocol.NEWS, method=2):
    """The client asks for maintenance notices here (internal/services/news.go), so a
    channel in the reply would announce maintenance."""

    types = List(String, evidence="capture 20260811-192654-rdv", meaning="hypothesis")
    #: Every captured call asks for one.
    range = Nested(ResultRange, evidence="capture 20260811-192654-rdv", meaning="hypothesis")


class GetChannelsByTypesReply(Reply, to=GetChannelsByTypes):
    """Only the empty list was captured. The element reader is that of `GetNewsChannel`'s
    reply."""

    channels = List(NewsChannel, evidence="list reader 0x1ad2cc4, element reader 0x13e6eb4")


class GetNewsHeaders(Request, protocol=Protocol.NEWS, method=8):
    recipient = Nested(NewsRecipient, evidence=_RECIPIENT)
    range = Nested(ResultRange, evidence="capture 20260811-192654-rdv", meaning="hypothesis")


class GetNewsHeadersReply(Reply, to=GetNewsHeaders):
    #: In the order shown, whatever their dates.
    headers = List(NewsHeader, evidence=_HEADER)


class GetNewsMessages(Request, protocol=Protocol.NEWS, method=9):
    """Only the multiplayer program asks, once after each `GetNewsHeaders` that returned an
    item, and only for bodies it does not hold, so the list can be empty."""

    #: `NewsHeader.id` values.
    ids = List(
        U32,
        evidence="encoder 0x13e82f0, list writer 0x1ad1fe8; capture 20260823-045319-rdv",
    )


class GetNewsMessagesReply(Reply, to=GetNewsMessages):
    messages = List(
        NewsMessage,
        evidence="list reader 0x1ad255c; EBOOT 1.0 0x191d970; capture 20260823-101632-rdv",
    )


class GetNumberOfNews(Request, protocol=Protocol.NEWS, method=10):
    recipient = Nested(NewsRecipient, evidence=_RECIPIENT)


class GetNumberOfNewsReply(Reply, to=GetNumberOfNews):
    #: With 0 the client never asks for headers.
    count = U32(
        evidence="dispatcher 0x13e78b4, docs/services.md; tested at EBOOT 1.0 0x2e2abc; "
        "capture 20260811-191544-rdv"
    )


CALLS = (GetChannelsByTypes, GetNewsHeaders, GetNewsMessages, GetNumberOfNews)
