"""The small calls on the way to the menu, one or two of each protocol.

Refusing one stops the client, while an empty list is something it can handle.
"""

from acb.messages.contacts import (
    RetrieveGameSessionFromContact,
    RetrieveGameSessionFromContactReply,
)
from acb.messages.localization import SetLocaleCode, SetLocaleCodeReply
from acb.messages.privileges import GetPrivileges, GetPrivilegesReply
from acb.messages.tracking_ext import GetTagConfiguration, GetTagConfigurationReply
from acb.messages.uplay_win import GetRewards, GetRewardsReply
from acb.services.caller import Caller
from acb.services.dispatcher import Service, handles


class LobbyService(Service):
    @handles(SetLocaleCode)
    def set_locale(self, request: SetLocaleCode, caller: Caller) -> SetLocaleCodeReply:
        return SetLocaleCodeReply()

    @handles(GetPrivileges)
    def privileges(self, request: GetPrivileges, caller: Caller) -> GetPrivilegesReply:
        return GetPrivilegesReply()

    @handles(GetRewards)
    def rewards(self, request: GetRewards, caller: Caller) -> GetRewardsReply:
        return GetRewardsReply()

    @handles(RetrieveGameSessionFromContact)
    def sessions_of_contacts(
        self, request: RetrieveGameSessionFromContact, caller: Caller
    ) -> RetrieveGameSessionFromContactReply:
        return RetrieveGameSessionFromContactReply()

    @handles(GetTagConfiguration)
    def tag_configuration(
        self, request: GetTagConfiguration, caller: Caller
    ) -> GetTagConfigurationReply:
        """With false the game would leave out some of its telemetry."""
        return GetTagConfigurationReply(is_vip=True)
