"""The small calls on the way to the menu, one or two of each protocol.

Refusing one stops the client, while an empty list is something it can handle.
"""

from collections.abc import Mapping
from typing import ClassVar

from acb.messages.localization import SetLocaleCode, SetLocaleCodeReply
from acb.messages.privileges import (
    GetPrivileges,
    GetPrivilegesReply,
    Privilege,
    PrivilegeKey,
)
from acb.messages.tracking_ext import GetTagConfiguration, GetTagConfigurationReply
from acb.rmc import Reply, Request
from acb.services.caller import Caller
from acb.services.dispatcher import Service, handles
from acb.storage import Players


class LobbyService(Service):
    if_unreadable: ClassVar[Mapping[type[Request], Reply]] = {GetPrivileges: GetPrivilegesReply()}
    if_storage_fails = if_unreadable
    if_handler_fails = if_unreadable
    if_not_vouched = if_unreadable

    def __init__(self, players: Players) -> None:
        self._players = players

    @handles(SetLocaleCode)
    def set_locale(self, request: SetLocaleCode, caller: Caller) -> SetLocaleCodeReply:
        return SetLocaleCodeReply()

    @handles(GetPrivileges)
    def privileges(self, request: GetPrivileges, caller: Caller) -> GetPrivilegesReply:
        """What this player was granted. It belongs to the player, not to the Ubisoft account."""
        numbers = self._players.privileges(caller.principal)
        return GetPrivilegesReply(
            privileges=[
                Privilege(key=number, id=number, description=_privilege_name(number))
                for number in numbers
            ]
        )

    @handles(GetTagConfiguration)
    def tag_configuration(
        self, request: GetTagConfiguration, caller: Caller
    ) -> GetTagConfigurationReply:
        """With false the game would leave out some of its telemetry."""
        return GetTagConfigurationReply(is_vip=True)


def _privilege_name(number: int) -> str:
    """Nothing displays it. It is never empty, as an empty text has crashed a console."""
    try:
        return PrivilegeKey(number).name
    except ValueError:
        return str(number)
