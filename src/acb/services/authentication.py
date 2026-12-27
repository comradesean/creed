"""Protocol 0x0A: signing in, and the ticket for the secure port."""

import time
from collections.abc import Callable
from dataclasses import dataclass

from acb.log import EventLog, Limit, LimitByAddress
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
)
from acb.services.storage_failures import StorageFailures
from acb.storage import Players, StorageError

_log = EventLog("player")

_INVALID_USERNAME = 0x80030064  # RendezVous::InvalidUsername

#: What the telemetry connection signs in as. It is no player, so it is not stored.
_TRACKING = "Tracking"
TRACKING_PRINCIPAL = 105

# New players in an hour. A Login needs no password, and each new name is a row that stays.
_NEW_SECONDS = 3600.0
# From one IP address: 8 consoles behind one router, each with a second user, and some to spare.
_MOST_NEW = 20
# From all those together that find no place in the `LimitByAddress`, which knows 1,000 addresses
# for an hour each and lets only `_MOST_NEW` of all others in. Those are more than ever play here at
# once. So then somebody invents addresses, and newcomers get in until these are used up too. No
# hour adds more than about 21,000 players.
_MOST_NEW_OF_OTHERS = 1_000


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


def _tell_nothing(*_: object) -> None:
    """For the limits that are not on events."""


class _NewPlayers:
    """How many more new players an IP address may bring."""

    def __init__(self) -> None:
        self._of_address = LimitByAddress(_MOST_NEW, _tell_nothing, _NEW_SECONDS)
        self._of_others = Limit(_MOST_NEW_OF_OTHERS, _tell_nothing, _NEW_SECONDS)
        self._told = LimitByAddress(1, _tell_nothing, _NEW_SECONDS)

    def allows(self, address: str) -> bool:
        """Whether one more is let in, who then counts."""
        now = time.monotonic()
        if self._of_address.allows(address, now):
            return True
        # Who has a limit of its own and used it up gets nothing of the others'.
        return address not in self._of_address and self._of_others.allows(now)

    def give_back(self, address: str) -> None:
        """The one who was let in last was not stored, so nobody counts."""
        if address in self._of_address:
            self._of_address.give_back(address)
        else:
            self._of_others.give_back()

    def tell(self, address: str) -> bool:
        """Whether a refusal is the first in an hour, so that it is logged once."""
        return self._told.allows(address, time.monotonic())


class AuthenticationService(Service):
    def __init__(
        self,
        players: Players,
        secure_server: SecureServer,
        issue_ticket: Callable[[int, str, int, str], bytes],
        starting_xp: int,
        failures: StorageFailures,
    ) -> None:
        self._players = players
        self._secure_server = secure_server
        self._issue_ticket = issue_ticket
        self._starting_xp = starting_xp
        self._failures = failures
        self._new_players = _NewPlayers()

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
            principal = TRACKING_PRINCIPAL
        elif is_player_name(name):
            principal = self._principal(name, caller)
            try:
                self._players.record_sign_in(principal)
            except StorageError as error:  # no reason to keep a known player out
                self._failures.log(type(request).__name__, caller, error)
        else:
            _log.warning(
                "player.name_refused",
                "signs in with a name of {length} characters that no player can have",
                who=caller.who,
                length=len(name),
            )
            raise CallRefused(_INVALID_USERNAME)
        ticket = self._issue_ticket(
            principal, name, self._secure_server.principal, caller.address[0]
        )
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

    def _principal(self, name: str, caller: Caller) -> int:
        known = self._players.principal_of(name)
        if known is not None:
            return known
        self._refuse_too_many(caller)
        try:
            return self._players.principal_for(name, starting_xp=self._starting_xp)
        except BaseException:
            self._new_players.give_back(caller.address[0])
            raise

    def _refuse_too_many(self, caller: Caller) -> None:
        """Only for a new name: who is known gets in, however many others come."""
        address = caller.address[0]  # without the port, which each connection can choose
        if self._new_players.allows(address):
            return
        if self._new_players.tell(address):
            _log.warning(
                "player.too_many_new",
                "signs in with a new name and is refused, as too many new players came within an "
                "hour",
                who=caller.who,
            )
        raise CallRefused(_INVALID_USERNAME)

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
        ticket = self._issue_ticket(
            caller.principal, caller.name, request.target_principal, caller.address[0]
        )
        return RequestTicketReply(result=SUCCESS, ticket=ticket)
