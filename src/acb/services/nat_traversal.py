"""Protocol 0x03: introduces players to each other, so that both send and their NATs let it in.

`RequestProbeInitiationExt` has no handler: it was never seen, and what it means is a guess.
"""

import logging

from acb.game import OnlinePlayers
from acb.messages.nat_traversal import (
    InitiateProbe,
    RequestProbeInitiation,
    RequestProbeInitiationReply,
)
from acb.services.caller import Caller
from acb.services.dispatcher import ACCESS_DENIED, CallRefused, Service, handles

_log = logging.getLogger("acb.services")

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
            _log.warning("%s asks for an introduction, but is not registered", caller)
            return RequestProbeInitiationReply()
        probe = InitiateProbe(url=player.urls[0] if player.urls else player.public_url)
        for principal in dict.fromkeys(url.pid for url in request.target_urls):
            if principal not in (0, player.principal):
                self._introduce(probe, principal, caller)
        return RequestProbeInitiationReply()

    def _introduce(self, probe: InitiateProbe, principal: int, caller: Caller) -> None:
        target = self._players.find(principal)
        if target is None:
            _log.info("%s is not introduced to player %d, who is offline", caller, principal)
        elif not target.push(probe):
            _log.info("%s is not introduced to player %d: nothing can be sent", caller, principal)
        else:
            _log.info("%s is introduced to player %d", caller, principal)
