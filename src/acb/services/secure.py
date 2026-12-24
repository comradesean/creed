"""Protocol 0x0B: registration on the secure port."""

import logging
import secrets
from datetime import UTC, datetime

from acb.formats.npticket import BadTicket, NpTicket, Signature, TicketChecker
from acb.messages import Url
from acb.messages.secure import Register, RegisterEx, RegisterExReply, RegisterReply
from acb.services.caller import Caller, is_player_name
from acb.services.dispatcher import SUCCESS, Service, handles

_log = logging.getLogger("acb.services")

_TICKET_CLASS = "SonyNPTicket"
_SUSPICIOUS = (Signature.INVALID, Signature.UNSIGNED)


class SecureService(Service):
    def __init__(self, checker: TicketChecker) -> None:
        self._checker = checker

    @handles(Register)
    def register(self, request: Register, caller: Caller) -> RegisterReply:
        return _registered(request, caller, RegisterReply)

    @handles(RegisterEx)
    def register_ex(self, request: RegisterEx, caller: Caller) -> RegisterExReply:
        self._look_at_ticket(request, caller)
        return _registered(request, caller, RegisterExReply)

    def _look_at_ticket(self, request: RegisterEx, caller: Caller) -> None:
        """Logs what the ticket is worth. Nothing in it stops the registration, and nothing is
        taken from it, so a refused ticket is only left out. What it says is not logged."""
        login = request.login_data
        size = len(login.contents)
        if login.class_name != _TICKET_CLASS:
            _log.warning("%s registers without a PSN ticket, with %d bytes", caller, size)
            return
        try:
            ticket = NpTicket.from_login_data(login.contents)
        except BadTicket:
            _log.warning("%s: the PSN ticket of %d bytes cannot be read", caller, size)
            return
        if not is_player_name(ticket.online_id):
            _log.warning("%s: PSN ticket refused, no player can have its name", caller)
            return
        result = self._checker.check(ticket)
        refused = "" if self._checker.admits(result) else ", refused"
        level = logging.WARNING if refused or result in _SUSPICIOUS else logging.INFO
        _log.log(level, "%s: PSN ticket signature: %s%s", caller, result, refused)
        if ticket.expires is not None and ticket.expires < datetime.now(UTC):
            _log.warning("%s: the PSN ticket is expired", caller)
        if caller.name and ticket.online_id != caller.name:
            _log.warning("%s: the PSN ticket is for another name", caller)


def _registered[R: RegisterReply](request: Register, caller: Caller, reply: type[R]) -> R:
    # The address may have started another version of the game.
    caller.session.build = None
    # Never 0: it becomes the client's RVCID, and at 0 it does not attempt NAT traversal.
    connection_id = 1 + secrets.randbelow(0xFFFFFFFF)
    _log.info("%s registered as connection %d", caller, connection_id)
    return reply(
        result=SUCCESS,
        connection_id=connection_id,
        public_url=_public_url(request.urls, caller.address),
    )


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
