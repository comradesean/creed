"""Protocol 0x0B: registration on the secure port."""

import logging
import math
import secrets
import time
from collections.abc import Callable
from datetime import UTC, datetime

from acb.formats.npticket import BadTicket, NpTicket, Signature, TicketChecker, Trust
from acb.game import MOST_URLS, Departure, Matchmaking, OnlinePlayer
from acb.log import EventLog, Limit, Who, address_text
from acb.messages import Url
from acb.messages.secure import Register, RegisterEx, RegisterExReply, RegisterReply
from acb.services.caller import Caller, is_player_name
from acb.services.dispatcher import (
    ACCESS_DENIED,
    SUCCESS,
    CallRefused,
    Service,
    handles,
    log_storage_failed,
)
from acb.services.own_urls import OwnUrls
from acb.storage import Players, StorageError

_log = EventLog("player")

#: The events of one registration. They are logged when it is known whether it is refused.
type _Events = list[Callable[[], None]]

# Of each IP address, so many refused registrations are logged in this time.
_MOST_REFUSALS = 5
_REFUSAL_SECONDS = 60.0

_MOST_TITLE = 40  # characters of a title that the log gets; a real one has 19
_TICKET_CLASS = "SonyNPTicket"
#: What `enforce` would admit, and no check at all.
_UNSUSPICIOUS = (Signature.VALID, Signature.UNCHECKED)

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
    """`correct_port` gets each address that a client registers, before others are told of it.

    Under `Trust.ENFORCE` only who proves a name with a PSN ticket is registered. Otherwise
    everybody is, and what is wrong with a ticket is only logged.
    """

    def __init__(
        self,
        checker: TicketChecker,
        players: Players,
        matchmaking: Matchmaking,
        correct_port: Callable[[Url], Url],
    ) -> None:
        self._checker = checker
        self._players = players
        self._matchmaking = matchmaking
        self._correct_port = correct_port
        self._own_urls = OwnUrls()
        # By IP address: when the time of a limit is over. The first to end comes first.
        self._refusals: dict[str, tuple[float, Limit]] = {}

    @handles(Register)
    def register(self, request: Register, caller: Caller) -> RegisterReply:
        return self._registered(request, caller, RegisterReply)

    @handles(RegisterEx)
    def register_ex(self, request: RegisterEx, caller: Caller) -> RegisterExReply:
        return self._registered(request, caller, RegisterExReply)

    def tick(self, now: float) -> None:
        self._own_urls.tick(now)
        self._end_refusals(now)

    def close(self) -> None:
        self._own_urls.close()
        self._end_refusals(math.inf)

    def _end_refusals(self, now: float) -> None:
        while self._refusals:
            address, (end, limit) = next(iter(self._refusals.items()))
            if now < end:
                break
            del self._refusals[address]
            limit.close()

    def _may_log_refusal(self, address: str) -> bool:
        """Whether one more refused registration from this IP address may be logged. Each has its
        own count, so that a flood does not hide why somebody else was refused."""

        def tell(count: int) -> None:
            _log.warning(
                "player.refusals_left_out",
                "{count} more registrations from this address were refused",
                who=Who(address=address),
                count=count,
            )

        now = time.monotonic()
        self._end_refusals(now)
        if address not in self._refusals:
            limit = Limit(_MOST_REFUSALS, tell, _REFUSAL_SECONDS)
            self._refusals[address] = now + _REFUSAL_SECONDS, limit
        return self._refusals[address][1].allows(now)

    def _proves(self, request: Register, caller: Caller, events: _Events) -> bool:
        """Whether the PSN ticket in the request, which only a `RegisterEx` can have, proves that
        the caller is the player it is signed in as. What is wrong with it is added to `events`,
        but not what it says, except for the title."""
        checker, who = self._checker, caller.who
        login = request.login_data if isinstance(request, RegisterEx) else None
        if login is None and checker.trust is Trust.OFF:
            return False
        if login is None or login.class_name != _TICKET_CLASS:
            size = 0 if login is None else len(login.contents)
            events.append(
                lambda: _log.warning(
                    "player.no_psn_ticket",
                    "registers without a PSN ticket, with {size} bytes",
                    who=who,
                    size=size,
                )
            )
            return False
        size = len(login.contents)
        try:
            ticket = NpTicket.from_login_data(login.contents)
        except BadTicket:
            events.append(
                lambda: _log.warning(
                    "player.psn_ticket_unreadable",
                    "the PSN ticket of {size} bytes cannot be read",
                    who=who,
                    size=size,
                )
            )
            return False
        if not is_player_name(ticket.online_id):
            events.append(
                lambda: _log.warning(
                    "player.psn_ticket_refused",
                    "PSN ticket refused, no player can have its name",
                    who=who,
                )
            )
            return False
        signature = checker.check(ticket)
        admitted = checker.admits(signature)
        events.append(
            lambda: _log.log(
                logging.INFO if admitted and signature in _UNSUSPICIOUS else logging.WARNING,
                "player.psn_ticket_checked",
                "PSN ticket signature: {signature}, admitted: {admitted}",
                who=who,
                signature=signature,
                admitted=admitted,
            )
        )
        now = datetime.fromtimestamp(time.time(), UTC)
        expired = ticket.expires is not None and ticket.expires < now
        if expired:
            events.append(
                lambda: _log.warning(
                    "player.psn_ticket_expired", "the PSN ticket is expired", who=who
                )
            )
        named = ticket.online_id == caller.name
        if not named and (caller.name or checker.trust is not Trust.OFF):
            events.append(
                lambda: _log.warning(
                    "player.psn_ticket_of_another", "the PSN ticket is for another name", who=who
                )
            )
        if checker.trust is Trust.OFF:
            return False
        for_the_game = checker.is_for_the_game(ticket)
        if not for_the_game:
            events.append(
                lambda: _log.warning(
                    "player.psn_ticket_of_another_title",
                    "the PSN ticket is for the title {title!r}, which is not in the setting "
                    "server.titles",
                    who=who,
                    title=ticket.service_id[:_MOST_TITLE],
                    length=len(ticket.service_id),
                )
            )
        if signature is not Signature.VALID or expired or not named or not for_the_game:
            return False
        return self._is_of_account(ticket, caller, events)

    def _is_of_account(self, ticket: NpTicket, caller: Caller, events: _Events) -> bool:
        """Whether a ticket that proves the caller's name is also from the account that the
        player is bound to. The first such ticket binds the player."""
        players, principal, who = self._players, caller.principal, caller.who
        account = ticket.issuer, str(ticket.account_id)
        try:
            bound = players.psn_account(principal)
            holder = players.with_psn_account(*account)
            stored = players.has(principal)
            # The number 0 says nothing: two players could have it.
            if ticket.account_id and stored and bound is None and holder is None:
                known = players.has_something(principal)
                try:
                    done = players.bind(principal, *account)
                except StorageError as error:
                    # The ticket has proved the name, and the next registration can bind it.
                    log_storage_failed(RegisterEx.__name__, caller, error)
                    return True
                if done:
                    _log_bound(who, ticket.issuer, known)
                    return True
                # Another program was faster.
                bound = players.psn_account(principal)
                holder = players.with_psn_account(*account)
        except StorageError as error:
            # It may be another account, and nobody could tell.
            log_storage_failed(RegisterEx.__name__, caller, error)
            return False
        if ticket.account_id and bound == account:
            return True
        if ticket.account_id and bound is not None:
            events.append(
                lambda: _log.warning(
                    "player.psn_account_differs",
                    "the PSN ticket is valid, but of another account than the player is bound to. "
                    'What to do: "Strict mode" in docs/authentication.md',
                    who=who,
                )
            )
            return False
        if not ticket.account_id:
            reason = "the ticket names no account"
        elif not stored:
            reason = "there is no player of this name in the database"
        else:
            reason = f"player {holder} has it, and one account can play under one name only"
        events.append(
            lambda: _log.warning(
                "player.psn_account_not_bound",
                "the PSN ticket is valid, but its account cannot be bound to this player: "
                '{reason}. What to do: "Strict mode" in docs/authentication.md',
                who=who,
                reason=reason,
            )
        )
        return False

    def _registered[R: RegisterReply](self, request: Register, caller: Caller, reply: type[R]) -> R:
        events: _Events = []
        fits = len(request.urls) <= MOST_URLS
        proven = fits and self._proves(request, caller, events)
        # Before anything changes: the player may be online on another connection.
        refused = not fits or (self._checker.trust is Trust.ENFORCE and not proven)
        logged = not refused or self._may_log_refusal(caller.address[0])
        if logged:
            for log in events:
                log()
        if refused:
            raise CallRefused(ACCESS_DENIED, logged=logged)
        # The address may have started another version of the game.
        caller.session.build = None
        # Never 0: it becomes the client's RVCID, and at 0 it does not attempt NAT traversal.
        connection_id = 1 + secrets.randbelow(0xFFFFFFFF)
        urls = self._own_urls.of(request.urls, caller, type(request).__name__)
        public_url = _public_url(urls, caller.address)
        self._arrive(caller, [self._correct_port(url) for url in urls], public_url)
        _log.info(
            "player.registered",
            "registered as connection {connection_id}",
            who=caller.who,
            connection_id=connection_id,
        )
        if proven:  # and nothing went wrong; the dispatcher has ended an earlier vouching
            caller.vouch()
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


def _log_bound(who: Who, issuer: str, known: bool) -> None:
    """`issuer` is one whose key is here, and so no invented text."""
    _log.info(
        "player.psn_account_bound",
        "is bound to its PSN account from now on, by a ticket from {issuer}",
        who=who,
        issuer=issuer,
    )
    if known:
        _log.warning(
            "player.known_player_bound",
            "had a Ubisoft account, statistics, scores, match reports or privileges here before "
            "its first valid PSN ticket, which is from {issuer} and now owns them. If this is not "
            'the player you know, see "Strict mode" in docs/authentication.md',
            who=who,
            issuer=issuer,
        )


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
