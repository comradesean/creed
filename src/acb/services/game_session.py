"""Protocol 0x2A: the sessions, and the invitations to them."""

import logging
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime

from acb.game import (
    LONGEST_MESSAGE,
    MOST_PLAYERS,
    Matchmaking,
    NotInSession,
    OnlinePlayer,
    SessionFull,
    TooManyPlayers,
    TooManyProperties,
    UnknownSession,
    too_much_in,
)
from acb.log import EventLog
from acb.messages import Moment, Url
from acb.messages.common import SessionAttribute
from acb.messages.game_session import (
    AbandonSession,
    AbandonSessionReply,
    AcceptInvitation,
    AcceptInvitationReply,
    AddParticipants,
    AddParticipantsReply,
    CreateSession,
    CreateSessionReply,
    GetInvitationsReceived,
    GetInvitationsReceivedReply,
    GetSession,
    GetSessionReply,
    LeaveSession,
    LeaveSessionReply,
    MigrateSession,
    MigrateSessionReply,
    RegisterUrls,
    RegisterUrlsReply,
    RemoveParticipants,
    RemoveParticipantsReply,
    SearchSessions,
    SearchSessionsReply,
    SendInvitation,
    SendInvitationReply,
    UpdateSession,
    UpdateSessionReply,
)
from acb.services.caller import Caller
from acb.services.dispatcher import ACCESS_DENIED, CallRefused, Service, handles
from acb.services.own_urls import OwnUrls

_log = EventLog("matchmaking")

# docs/rmc.md, "Result codes".
_INVALID_SESSION_KEY = 0x80120003
_NO_PUBLIC_SLOT_LEFT = 0x80120006
_NO_PRIVATE_SLOT_LEFT = 0x80120007
_NOT_A_PARTICIPANT = 0x8012000A


@contextmanager
def _refusals() -> Iterator[None]:
    """Turns what can go wrong with a session into the error that the client is sent."""
    try:
        yield
    except UnknownSession:
        raise CallRefused(_INVALID_SESSION_KEY) from None
    except SessionFull as full:
        code = _NO_PRIVATE_SLOT_LEFT if full.private else _NO_PUBLIC_SLOT_LEFT
        raise CallRefused(code) from None
    except NotInSession:
        raise CallRefused(_NOT_A_PARTICIPANT) from None
    except (TooManyPlayers, TooManyProperties):
        raise CallRefused(ACCESS_DENIED) from None


def _refuse_a_crowd(*principals: list[int]) -> None:
    if sum(map(len, principals)) > MOST_PLAYERS:
        raise CallRefused(ACCESS_DENIED)


class GameSessionService(Service):
    """`correct_port` gets each address that a host publishes, before others are told of it."""

    def __init__(self, matchmaking: Matchmaking, correct_port: Callable[[Url], Url]) -> None:
        self._matchmaking = matchmaking
        self._sessions = matchmaking.sessions
        self._invitations = matchmaking.invitations
        self._correct_port = correct_port
        self._own_urls = OwnUrls()

    def tick(self, now: float) -> None:
        self._own_urls.tick(now)

    def close(self) -> None:
        self._own_urls.close()

    @handles(CreateSession)
    def create(self, request: CreateSession, caller: Caller) -> CreateSessionReply:
        host = self._registered(caller)
        build = caller.session.build
        with _refusals():
            session = self._sessions.create(host, build, request.type_id, request.properties)
        marker = {each.id: each.value for each in request.properties}.get(
            SessionAttribute.OPAQUE_CALLER_VALUE_2
        )
        if build is None:
            _log.warning(
                "session.build_unknown",
                "nobody finds session {session}: the build of its host is unknown",
                who=caller.who,
                session=session.key.session_id,
            )
        elif marker != build.session_marker:
            _log.warning(
                "session.marker_unexpected",
                "session {session} has marker {marker}, but build {build} has {expected}",
                who=caller.who,
                session=session.key.session_id,
                marker=marker,
                build=build.name,
                expected=build.session_marker,
            )
        return CreateSessionReply(key=session.key)

    @handles(UpdateSession)
    def update(self, request: UpdateSession, caller: Caller) -> UpdateSessionReply:
        with _refusals():
            self._sessions.update(request.key, caller.principal, request.properties)
        return UpdateSessionReply()

    @handles(MigrateSession)
    def migrate(self, request: MigrateSession, caller: Caller) -> MigrateSessionReply:
        successor = self._registered(caller)
        with _refusals():
            return MigrateSessionReply(key=self._sessions.migrate(request.key, successor))

    @handles(LeaveSession)
    def leave(self, request: LeaveSession, caller: Caller) -> LeaveSessionReply:
        self._sessions.leave(request.key, caller.principal)
        return LeaveSessionReply()

    @handles(AbandonSession)
    def abandon(self, request: AbandonSession, caller: Caller) -> AbandonSessionReply:
        self._sessions.leave(request.key, caller.principal)
        return AbandonSessionReply()

    @handles(GetSession)
    def describe(self, request: GetSession, caller: Caller) -> GetSessionReply:
        with _refusals():
            session = self._sessions.describe(request.key, caller.session.build)
            return GetSessionReply(session=session.result())

    @handles(SearchSessions)
    def search(self, request: SearchSessions, caller: Caller) -> SearchSessionsReply:
        found = self._matchmaking.search(
            caller.principal, caller.session.build, request.query_mode, request.parameters
        )
        if _log.enabled(logging.DEBUG):
            wanted = {each.id: each.value for each in request.parameters}
            _log.debug(
                "session.searched",
                "searched for mode {mode} and found {found} sessions",
                who=caller.who,
                mode=wanted.get(SessionAttribute.GAME_MODE),
                found=len(found),
            )
        return SearchSessionsReply(sessions=[session.result() for session in found])

    @handles(AddParticipants)
    def add(self, request: AddParticipants, caller: Caller) -> AddParticipantsReply:
        _refuse_a_crowd(request.public_participants, request.private_participants)
        with _refusals():
            self._sessions.add(
                request.key,
                caller.principal,
                request.public_participants,
                request.private_participants,
            )
        return AddParticipantsReply()

    @handles(RemoveParticipants)
    def remove(self, request: RemoveParticipants, caller: Caller) -> RemoveParticipantsReply:
        _refuse_a_crowd(request.participants)
        with _refusals():
            self._sessions.remove(request.key, caller.principal, request.participants)
        return RemoveParticipantsReply()

    @handles(RegisterUrls)
    def publish(self, request: RegisterUrls, caller: Caller) -> RegisterUrlsReply:
        if reason := too_much_in(request.urls):
            raise CallRefused(ACCESS_DENIED, reason=reason)
        own = self._own_urls.of(request.urls, caller, RegisterUrls.__name__)
        urls = [self._correct_port(url) for url in own]
        if self._sessions.publish(caller.principal, urls) is None:
            _log.warning(
                "addresses.dropped",
                "publishes addresses, but has no session to take them",
                who=caller.who,
            )
        return RegisterUrlsReply()

    @handles(SendInvitation)
    def invite(self, request: SendInvitation, caller: Caller) -> SendInvitationReply:
        _refuse_a_crowd(request.recipients)
        if len(request.message) > LONGEST_MESSAGE:  # not cut, which could split a character
            raise CallRefused(ACCESS_DENIED)
        self._invitations.send(
            caller.principal,
            request.key,
            request.recipients,
            request.message,
            Moment.from_datetime(datetime.now(UTC)),
        )
        return SendInvitationReply()

    @handles(GetInvitationsReceived)
    def invitations(
        self, request: GetInvitationsReceived, caller: Caller
    ) -> GetInvitationsReceivedReply:
        page = request.range
        return GetInvitationsReceivedReply(
            invitations=self._invitations.received(
                caller.principal, request.session_type, page.offset, page.size
            )
        )

    @handles(AcceptInvitation)
    def accept(self, request: AcceptInvitation, caller: Caller) -> AcceptInvitationReply:
        self._invitations.accept(caller.principal, request.invitation)
        return AcceptInvitationReply()

    def _registered(self, caller: Caller) -> OnlinePlayer:
        """The caller's registration, which has the addresses that a host needs."""
        player = self._matchmaking.players.find(caller.principal)
        if player is None:
            raise CallRefused(ACCESS_DENIED)
        return player
