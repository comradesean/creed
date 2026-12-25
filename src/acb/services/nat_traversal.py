"""Protocol 0x03: introduces players to each other, so that both send and their NATs let it in.

`RequestProbeInitiationExt` has no handler: it was never seen, and what it means is a guess.
"""

from acb.game import OnlinePlayers
from acb.log import EventLog
from acb.messages.nat_traversal import (
    InitiateProbe,
    RequestProbeInitiation,
    RequestProbeInitiationReply,
)
from acb.services.caller import Caller
from acb.services.dispatcher import ACCESS_DENIED, CallRefused, Service, handles

_log = EventLog("matchmaking")

_MOST_TARGETS = 16  # as in the Go server


class NatTraversalService(Service):
    def __init__(self, players: OnlinePlayers) -> None:
        self._players = players

    @handles(RequestProbeInitiation)
    def introduce(
        self, request: RequestProbeInitiation, caller: Caller
    ) -> RequestProbeInitiationReply:
        """Tells each target where the caller is. One that cannot be told is no error: the caller
        may still reach the others."""
        if len(request.target_urls) > _MOST_TARGETS:
            raise CallRefused(ACCESS_DENIED)
        player = caller.player
        if player is None:
            _log.warning(
                "introduction.unregistered",
                "asks for an introduction, but is not registered",
                who=caller.who,
            )
            return RequestProbeInitiationReply()
        probe = InitiateProbe(url=player.urls[0] if player.urls else player.public_url)
        introduced: list[int] = []
        offline: list[int] = []
        unreachable: list[int] = []
        for principal in dict.fromkeys(url.pid for url in request.target_urls):
            if principal in (0, player.principal):
                continue
            told = self._introduce(probe, principal)
            if told is None:
                offline.append(principal)
            elif told:
                introduced.append(principal)
            else:
                unreachable.append(principal)
        if introduced or offline or unreachable:
            _log.info(
                "introduction.requested",
                "is introduced to {introduced}; offline: {offline}; nothing can be sent to: "
                "{unreachable}",
                who=caller.who,
                introduced=introduced,
                offline=offline,
                unreachable=unreachable,
            )
        return RequestProbeInitiationReply()

    def _introduce(self, probe: InitiateProbe, principal: int) -> bool | None:
        """Whether the probe could be sent, or None if the player is offline."""
        target = self._players.find(principal)
        return None if target is None else target.push(probe)
