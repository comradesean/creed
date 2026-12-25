"""Protocol 0x0A: signing in, and the ticket for the secure port."""

from collections.abc import Callable
from dataclasses import dataclass

from acb.log import EventLog
from acb.messages import Url
from acb.messages.authentication import (
    Login,
    LoginEx,
    LoginExReply,
    LoginReply,
    RequestTicket,
    RequestTicketReply,
)
from acb.services.caller import Caller, is_player_name
from acb.services.dispatcher import (
    ACCESS_DENIED,
    SUCCESS,
    CallRefused,
    Service,
    handles,
    log_storage_failed,
)
from acb.storage import Players, StorageError

_log = EventLog("player")

_INVALID_USERNAME = 0x80030064  # RendezVous::InvalidUsername

#: What the telemetry connection signs in as. It is no player, so it is not stored.
_TRACKING = "Tracking"
_TRACKING_PRINCIPAL = 105


@dataclass(frozen=True)
class SecureServer:
    """Where the game goes with its ticket."""

    address: str
    port: int
    principal: int = 4096

    @property
    def url(self) -> Url:
        """Stream 3 is the one that carries calls, and type 2 marks a public address."""
        params = {
            "address": self.address,
            "port": str(self.port),
            "CID": "1",
            "PID": str(self.principal),
            "sid": "1",
            "stream": "3",
            "type": "2",
        }
        return Url("prudps", params)


class AuthenticationService(Service):
    def __init__(
        self,
        players: Players,
        secure_server: SecureServer,
        issue_ticket: Callable[[int, str, int], bytes],
        starting_xp: int,
    ) -> None:
        self._players = players
        self._secure_server = secure_server
        self._issue_ticket = issue_ticket
        self._starting_xp = starting_xp

    @handles(Login)
    def login(self, request: Login, caller: Caller) -> LoginReply:
        return self._sign_in(request, caller, LoginReply)

    @handles(LoginEx)
    def login_ex(self, request: LoginEx, caller: Caller) -> LoginExReply:
        return self._sign_in(request, caller, LoginExReply)

    def _sign_in[R: LoginReply](
        self, request: Login | LoginEx, caller: Caller, reply: type[R]
    ) -> R:
        name = request.username
        if name == _TRACKING:
            principal = _TRACKING_PRINCIPAL
        elif is_player_name(name):
            principal = self._players.principal_for(name, starting_xp=self._starting_xp)
            try:
                self._players.record_sign_in(principal)
            except StorageError as error:  # no reason to keep a known player out
                log_storage_failed(type(request).__name__, caller, error)
        else:
            _log.warning(
                "player.name_refused",
                "signs in with a name of {length} characters that no player can have",
                who=caller.who,
                length=len(name),
            )
            raise CallRefused(_INVALID_USERNAME)
        ticket = self._issue_ticket(principal, name, self._secure_server.principal)
        caller.principal, caller.name = principal, name
        _log.info(
            "player.signed_in",
            "signed in as principal {signed_in_as}",
            who=caller.who,
            signed_in_as=principal,
        )
        return reply(
            result=SUCCESS,
            principal=principal,
            ticket=ticket,
            connection_url=self._secure_server.url,
        )

    @handles(RequestTicket)
    def request_ticket(self, request: RequestTicket, caller: Caller) -> RequestTicketReply:
        """Only for who signed in on this connection: the secure port believes the ticket."""
        if not caller.principal or request.source_principal not in (0, caller.principal):
            _log.warning(
                "player.ticket_refused",
                "asks for a ticket of {source}",
                who=caller.who,
                source=request.source_principal,
            )
            raise CallRefused(ACCESS_DENIED)
        ticket = self._issue_ticket(caller.principal, caller.name, request.target_principal)
        return RequestTicketReply(result=SUCCESS, ticket=ticket)
