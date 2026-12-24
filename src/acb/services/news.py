"""Protocols 0x21 and 0x1F: the one news channel, and what is published to it.

The client asks News about the channel that UbiNews named, by its id. No text here is empty:
an empty string has crashed a console.
"""

from datetime import UTC, datetime, timedelta
from typing import Any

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

_CHANNEL = NewsRecipient(id=2, recipient_type=2)  # type 2 is a gathering
_ITEM = 1  # the id of the only item
_TEXT = "Welcome to Ubisoft news channel"


class NewsService(Service):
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
        return GetNumberOfNewsReply(count=int(request.recipient == _CHANNEL))

    @handles(GetNewsHeaders)
    def news_headers(self, request: GetNewsHeaders, caller: Caller) -> GetNewsHeadersReply:
        wanted = request.range.offset == 0 and request.range.size > 0
        if request.recipient != _CHANNEL or not wanted:
            return GetNewsHeadersReply()
        return GetNewsHeadersReply(headers=[NewsHeader(**_item(caller))])

    @handles(GetNewsMessages)
    def news_messages(self, request: GetNewsMessages, caller: Caller) -> GetNewsMessagesReply:
        """An id we never gave out is left out."""
        if _ITEM not in request.ids:
            return GetNewsMessagesReply()
        return GetNewsMessagesReply(messages=[NewsMessage(**_item(caller), body=_TEXT)])


def _item(caller: Caller) -> dict[str, Any]:
    """The fields that the header and the message share."""
    return {
        "id": _ITEM,
        "recipient_id": _CHANNEL.id,
        "recipient_type": _CHANNEL.recipient_type,
        # A principal that the client can look up.
        "sender_principal": caller.principal,
        # The console's clock may be behind ours, and an item from the future may be hidden.
        "published": Moment.from_datetime(datetime.now(UTC) - timedelta(days=1)),
        "text": _TEXT,
        "publisher_name": "Ubisoft",
        "link": "This server publishes no news link.",
    }
