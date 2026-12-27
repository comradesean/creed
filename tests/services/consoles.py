"""A lobby: players who are signed in and registered, on one dispatcher. And their sessions."""

from pathlib import Path

import pytest

from acb.builds import v1_00
from acb.formats.catalog import Catalog
from acb.formats.news_file import NewsFile
from acb.formats.npticket import TicketChecker, Trust
from acb.game import Matchmaking, OnlinePlayer, OverlayTokens
from acb.messages import Url
from acb.messages.common import SessionKey, SessionProperty
from acb.messages.game_session import (
    AddParticipants,
    AddParticipantsReply,
    CreateSession,
    CreateSessionReply,
)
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
from acb.services import Caller, Dispatcher, SecureServer, Session, StorageFailures, game_services
from acb.services.project_legacy import ProjectLegacy
from acb.storage import Database

#: The news file in git, with one item.
NEWS = Path(__file__).parents[2] / "runtime" / "assets" / "news.json"

#: Public, with two slots, mode 4.
PROPERTIES = {3: 2, 4: 0, 0x64: 9, 0x65: 7, 0x66: 0, 0x67: 1, 0x6B: 1, 0x6C: 4, 0x6E: 1, 0x70: 0}


class Console:
    """One connection of a registered player, and what the server pushed to it."""

    def __init__(self, lobby: "Lobby", number: int, connection: int = 0) -> None:
        self._lobby = lobby
        name = f"testplayer{number}"
        self.principal = lobby.database.players.principal_for(name)
        self.caller = Caller(
            (f"192.0.2.{number}", 3074),
            Session(v1_00.BUILD),
            self.principal,
            name,
            connection=connection,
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
        self.tokens = OverlayTokens()
        self._remap_peer_port = remap_peer_port
        self.serve()
        self.host, self.guest, self.other = (Console(self, number) for number in (1, 2, 3))

    def serve(
        self,
        *,
        catalog: Catalog | None = None,
        sign_up_units: int = 10,
        granted_privileges: tuple[int, ...] = (),
        news: NewsFile | None = None,
        project_legacy: ProjectLegacy | None = None,
    ) -> None:
        """Has the lobby served by new services with these settings."""
        self.failures = StorageFailures()
        self.dispatcher = Dispatcher(
            game_services(
                database=self.database,
                matchmaking=self.matchmaking,
                overlay_tokens=self.tokens,
                secure_server=SecureServer("192.0.2.10", 21031),
                issue_ticket=lambda principal, name, target, host: b"a ticket",
                checker=TicketChecker(Trust.OFF, Path(), None, ()),
                archives={},
                privacy="",
                starting_xp=1000,
                remap_peer_port=self._remap_peer_port,
                sign_in_screen=True,
                catalog=catalog or Catalog(),
                sign_up_units=sign_up_units,
                granted_privileges=granted_privileges,
                news=news or NewsFile(NEWS),
                project_legacy=project_legacy or ProjectLegacy(),
                failures=self.failures,
            ),
            self.failures,
        )


def listed(properties: dict[int, int]) -> list[SessionProperty]:
    return [SessionProperty(id=key, value=value) for key, value in properties.items()]


def create(console: Console, changes: dict[int, int] | None = None) -> SessionKey:
    request = CreateSession(type_id=1, properties=listed(PROPERTIES | (changes or {})))
    return console.ask(request, CreateSessionReply).key


def add(
    console: Console, key: SessionKey, *public: Console, private: tuple[Console, ...] = ()
) -> None:
    request = AddParticipants(
        key=key,
        public_participants=[one.principal for one in public],
        private_participants=[one.principal for one in private],
    )
    assert console.ask(request, AddParticipantsReply) == AddParticipantsReply()


def match(lobby: Lobby, changes: dict[int, int] | None = None) -> SessionKey:
    """A session with its host and the guest in it."""
    key = create(lobby.host, changes)
    add(lobby.host, key, lobby.host, lobby.guest)
    return key


def messages(caplog: pytest.LogCaptureFixture, level: int) -> list[str]:
    return [record.getMessage() for record in caplog.records if record.levelno == level]
