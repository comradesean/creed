"""A lobby: players who are signed in and registered, on one dispatcher."""

from pathlib import Path

from acb.builds import v1_00
from acb.formats.npticket import TicketChecker, Trust
from acb.game import Matchmaking, OnlinePlayer
from acb.messages import Url
from acb.messages.secure import Register, RegisterReply
from acb.rmc import (
    ErrorEnvelope,
    Reply,
    ReplyEnvelope,
    Request,
    RequestEnvelope,
    ServerRequest,
    decode_envelope,
)
from acb.services import Caller, Dispatcher, SecureServer, Session, game_services
from acb.storage import Database


class Console:
    """One connection of a registered player, and what the server pushed to it."""

    def __init__(self, lobby: "Lobby", number: int) -> None:
        self._lobby = lobby
        name = f"testplayer{number}"
        self.principal = lobby.database.players.principal_for(name)
        self.caller = Caller(
            (f"192.0.2.{number}", 3074), Session(v1_00.BUILD), self.principal, name
        )
        self.pushed: list[ServerRequest] = []
        self.caller.push = self._push
        self.register(Url("prudp", {"address": f"192.0.2.{100 + number}", "port": "3658"}))

    def _push(self, request: ServerRequest) -> bool:
        self.pushed.append(request)
        return True

    @property
    def player(self) -> OnlinePlayer:
        assert self.caller.player is not None
        return self.caller.player

    def register(self, *urls: Url) -> None:
        self.ask(Register(urls=list(urls)), RegisterReply)
        # The registration forgets it, and the download of the settings archive tells it again.
        self.caller.session.build = v1_00.BUILD

    def envelope(self, request: Request) -> ReplyEnvelope | ErrorEnvelope:
        call = RequestEnvelope(request.protocol, 3, request.method, request.encode())
        answer = self._lobby.dispatcher.answer(call.encode(), self.caller)
        assert answer is not None
        envelope = decode_envelope(answer)
        assert isinstance(envelope, ReplyEnvelope | ErrorEnvelope)
        return envelope

    def ask[R: Reply](self, request: Request, reply: type[R]) -> R:
        envelope = self.envelope(request)
        assert isinstance(envelope, ReplyEnvelope)
        return reply.decode(envelope.body)

    def refusal(self, request: Request) -> int:
        envelope = self.envelope(request)
        assert isinstance(envelope, ErrorEnvelope)
        return envelope.code


class Lobby:
    """testplayer1 to testplayer3, all registered and on 1.0."""

    def __init__(self, remap_peer_port: bool = False) -> None:
        self.database = Database(None)
        self.matchmaking = Matchmaking(cross_mode=False)
        self.dispatcher = Dispatcher(
            game_services(
                database=self.database,
                matchmaking=self.matchmaking,
                secure_server=SecureServer("192.0.2.10", 21031),
                issue_ticket=lambda principal, name, target: b"a ticket",
                checker=TicketChecker(Trust.OFF, Path()),
                archives={},
                privacy="",
                starting_xp=1000,
                remap_peer_port=remap_peer_port,
            )
        )
        self.host, self.guest, self.other = (Console(self, number) for number in (1, 2, 3))
