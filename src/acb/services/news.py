"""Protocols 0x21 and 0x1F: the one news channel, and what is published to it.

The client asks News about the channel that UbiNews named, by its id. No text here is empty:
an empty string has crashed a console.
"""

import time
from datetime import UTC, datetime, timedelta
from typing import Any

from acb.formats.news_file import NewsFile, NewsItem
from acb.messages import Moment
from acb.messages.common import Gathering, ParticipationPolicy
from acb.messages.news import (
    GetChannelsByTypes,
    GetChannelsByTypesReply,
    GetNewsHeaders,
    GetNewsHeadersReply,
    GetNewsMessages,
    GetNewsMessagesReply,
    GetNumberOfNews,
    GetNumberOfNewsReply,
    NewsHeader,
    NewsMessage,
    NewsRecipient,
)
from acb.messages.ubi_news import GetNewsChannel, GetNewsChannelReply, NewsChannel
from acb.services.caller import Caller
from acb.services.dispatcher import Service, handles
from acb.services.wire_text import to_wire

_CHANNEL = NewsRecipient(id=2, recipient_type=2)  # type 2 is a gathering


class NewsService(Service):
    """The id of an item is its place in the list, from 1."""

    def __init__(self, news: NewsFile) -> None:
        self._news = news

    @handles(GetNewsChannel)
    def news_channel(self, request: GetNewsChannel, caller: Caller) -> GetNewsChannelReply:
        """The values are those of the PC community server."""
        gathering = Gathering(
            id=_CHANNEL.id,
            owner_principal=caller.principal,
            max_participants=64,
            participation_policy=ParticipationPolicy.NEWS_CHANNEL_DEFAULT,
            unknown_flags=1,
            description="Description",
        )
        channel = NewsChannel(
            gathering=gathering,
            name="Name",
            class_name="UbiNews",
            locale="en-US",
            subscribable=False,
        )
        return GetNewsChannelReply(channel=channel)

    @handles(GetChannelsByTypes)
    def channels_by_types(
        self, request: GetChannelsByTypes, caller: Caller
    ) -> GetChannelsByTypesReply:
        """The client asks for maintenance notices only, so a channel would announce one."""
        return GetChannelsByTypesReply()

    @handles(GetNumberOfNews)
    def number_of_news(self, request: GetNumberOfNews, caller: Caller) -> GetNumberOfNewsReply:
        return GetNumberOfNewsReply(count=len(self._items_for(request.recipient)))

    @handles(GetNewsHeaders)
    def news_headers(self, request: GetNewsHeaders, caller: Caller) -> GetNewsHeadersReply:
        start, size = request.range.offset, request.range.size
        page = self._items_for(request.recipient)[start : start + size]
        return GetNewsHeadersReply(
            headers=[
                NewsHeader(**_header(number, item, caller))
                for number, item in enumerate(page, start + 1)
            ]
        )

    @handles(GetNewsMessages)
    def news_messages(self, request: GetNewsMessages, caller: Caller) -> GetNewsMessagesReply:
        """An id we never gave out is left out, and one that is asked for twice comes once."""
        items = dict(enumerate(self._news.items(), 1))
        return GetNewsMessagesReply(
            messages=[
                NewsMessage(
                    **_header(number, items[number], caller), body=to_wire(items[number].body)
                )
                for number in dict.fromkeys(request.ids)
                if number in items
            ]
        )

    def _items_for(self, recipient: NewsRecipient) -> tuple[NewsItem, ...]:
        return self._news.items() if recipient == _CHANNEL else ()


def _header(number: int, item: NewsItem, caller: Caller) -> dict[str, Any]:
    """The fields that the header and the message share."""
    # The console's clock may be behind ours, and an item from the future may be hidden.
    a_day_ago = datetime.fromtimestamp(time.time(), UTC) - timedelta(days=1)
    return {
        "id": number,
        "recipient_id": _CHANNEL.id,
        "recipient_type": _CHANNEL.recipient_type,
        # A principal that the client can look up.
        "sender_principal": caller.principal,
        "published": Moment.from_datetime(item.date or a_day_ago),
        "text": to_wire(item.title),
        "publisher_name": "Ubisoft",
        "link": to_wire(item.link),
    }
