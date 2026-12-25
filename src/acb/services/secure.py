"""Protocol 0x0B: registration on the secure port."""

import logging
import secrets
from collections.abc import Callable
from datetime import UTC, datetime

from acb.formats.npticket import BadTicket, NpTicket, Signature, TicketChecker
from acb.game import MOST_URLS, Departure, Matchmaking, OnlinePlayer
from acb.log import EventLog, Who, address_text
from acb.messages import Url
from acb.messages.secure import Register, RegisterEx, RegisterExReply, RegisterReply
from acb.services.caller import Caller, is_player_name
from acb.services.dispatcher import ACCESS_DENIED, SUCCESS, CallRefused, Service, handles

_log = EventLog("player")

_TICKET_CLASS = "SonyNPTicket"
_SUSPICIOUS = (Signature.INVALID, Signature.UNSIGNED)

_RPCS3_SAYS = 3658
_RPCS3_LISTENS = 3659


def port_correction(remap: bool) -> Callable[[Url], Url]:
    """What to do with each address that a client publishes, before other players get it.

    RPCS3 keeps UDP port 3658 for its own PSN emulation. When the game binds that port, RPCS3
    binds 3659 and does not tell the game, which publishes 3658, where nobody reads what its
    peers send (docs/services.md, NATTraversalRelay). A real console is right about its port, and
    with the correction it could not be reached. So a setting decides.
    """

    def correct(url: Url) -> Url:
        if not remap or url.port != _RPCS3_SAYS:
            return url
        return Url(url.scheme, url.params | {"port": str(_RPCS3_LISTENS)})

    return correct


class SecureService(Service):
    """`correct_port` gets each address that a client registers, before others are told of it."""

    def __init__(
        self,
        checker: TicketChecker,
        matchmaking: Matchmaking,
        correct_port: Callable[[Url], Url],
    ) -> None:
        self._checker = checker
        self._matchmaking = matchmaking
        self._correct_port = correct_port

    @handles(Register)
    def register(self, request: Register, caller: Caller) -> RegisterReply:
        return self._registered(request, caller, RegisterReply)

    @handles(RegisterEx)
    def register_ex(self, request: RegisterEx, caller: Caller) -> RegisterExReply:
        self._look_at_ticket(request, caller)
        return self._registered(request, caller, RegisterExReply)

    def _look_at_ticket(self, request: RegisterEx, caller: Caller) -> None:
        """Logs what the ticket is worth. Nothing in it stops the registration, and nothing is
        taken from it, so a refused ticket is only left out. What it says is not logged."""
        login = request.login_data
        size = len(login.contents)
        if login.class_name != _TICKET_CLASS:
            _log.warning(
                "player.no_psn_ticket",
                "registers without a PSN ticket, with {size} bytes",
                who=caller.who,
                size=size,
            )
            return
        try:
            ticket = NpTicket.from_login_data(login.contents)
        except BadTicket:
            _log.warning(
                "player.psn_ticket_unreadable",
                "the PSN ticket of {size} bytes cannot be read",
                who=caller.who,
                size=size,
            )
            return
        if not is_player_name(ticket.online_id):
            _log.warning(
                "player.psn_ticket_refused",
                "PSN ticket refused, no player can have its name",
                who=caller.who,
            )
            return
        result = self._checker.check(ticket)
        admitted = self._checker.admits(result)
        _log.log(
            logging.INFO if admitted and result not in _SUSPICIOUS else logging.WARNING,
            "player.psn_ticket_checked",
            "PSN ticket signature: {signature}, admitted: {admitted}",
            who=caller.who,
            signature=result,
            admitted=admitted,
        )
        if ticket.expires is not None and ticket.expires < datetime.now(UTC):
            _log.warning("player.psn_ticket_expired", "the PSN ticket is expired", who=caller.who)
        if caller.name and ticket.online_id != caller.name:
            _log.warning(
                "player.psn_ticket_of_another", "the PSN ticket is for another name", who=caller.who
            )

    def _registered[R: RegisterReply](self, request: Register, caller: Caller, reply: type[R]) -> R:
        if len(request.urls) > MOST_URLS:
            raise CallRefused(ACCESS_DENIED)
        # The address may have started another version of the game.
        caller.session.build = None
        # Never 0: it becomes the client's RVCID, and at 0 it does not attempt NAT traversal.
        connection_id = 1 + secrets.randbelow(0xFFFFFFFF)
        public_url = _public_url(request.urls, caller.address)
        self._arrive(caller, [self._correct_port(url) for url in request.urls], public_url)
        _log.info(
            "player.registered",
            "registered as connection {connection_id}",
            who=caller.who,
            connection_id=connection_id,
        )
        return reply(result=SUCCESS, connection_id=connection_id, public_url=public_url)

    def _arrive(self, caller: Caller, urls: list[Url], public_url: Url) -> None:
        """Makes the caller known to the matchmaking, if it is a player."""
        previous, caller.player = caller.player, None
        players = self._matchmaking.players
        if caller.principal:
            replaced = players.find(caller.principal)
            caller.player = OnlinePlayer(
                caller.principal,
                caller.name,
                urls=urls,
                public_url=public_url,
                push=lambda probe: caller.push(probe),  # whichever it has by then
                connection=caller.connection,
            )
            gone = self._matchmaking.arrive(caller.player)
            if replaced is not None:
                same = replaced is previous
                reason = "registered again" + ("" if same else " on another connection")
                log_offline(_who(replaced), reason, gone)
            _log.info("player.online", "is online", who=caller.who)
        # Only the last registration ends with the connection, so an earlier one ends here. After
        # the arrival: a player who only registers again does not go offline in between.
        if previous is not None and players.has(previous):
            gone = self._matchmaking.depart(previous)
            log_offline(_who(previous), "its connection registered as somebody else", gone)


def log_offline(who: Who, reason: str, gone: Departure, *, quiet: bool = False) -> None:
    """Tells that a registration ended, once for each. `who` is its player. It is a warning if it
    cost a session, unless it was a `quiet` end."""
    cost = bool(gone.ended or gone.left)
    _log.log(
        logging.WARNING if cost and not quiet else logging.INFO,
        "player.offline",
        "is offline, {reason}: sessions ended: {ended}, left: {left}",
        who=who,
        reason=reason,
        ended=gone.ended,
        left=gone.left,
    )


def _who(player: OnlinePlayer) -> Who:
    """Not that of the caller, which may be another player or on another connection."""
    seen = player.public_url.params  # with the address we saw, see `_public_url`
    address = address_text(seen["address"], seen["port"])
    return Who(player.connection, address, player.name, player.principal)


def _public_url(urls: list[Url], address: tuple[str, int]) -> Url:
    """The client's own URL with the address we saw, which it cannot know behind a NAT.

    A peer uses the other keys as they are, so they stay, known or not. Without a stream it
    would send to stream 0, which carries nothing.
    """
    # A client without a URL was never seen; most sessions have sid 15.
    url = urls[0] if urls else Url("prudp", {"sid": "15"})
    params = url.params | {"address": address[0], "port": str(address[1])}
    if not params.get("stream"):
        params["stream"] = "3"
    params["type"] = "3"  # public, and behind a NAT
    return Url(url.scheme, params)
