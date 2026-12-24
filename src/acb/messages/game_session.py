"""Protocol 0x2A, GameSession: matchmaking. Addresses are in the 1.0 multiplayer program.

A session is described wholly by numbered properties (`common.SessionAttribute`). No DDL for
these types survives. Captured replies are our own server's.
"""

from acb.messages.common import ResultRange, SessionKey, SessionProperty
from acb.rmc import Protocol, Reply, Request
from acb.wire import U32, DateTime, List, Nested, Record, StationUrl, String

_RESULT = "decoder 0x14a3608; capture 20260823-052809-rdv"
_PROPERTIES = "addAttribute 0x15bd208"
_INVITATION = "internal/services/gamesession.go and ref/acb-rdv; never captured or logged"
_GET = "request encoder 0x14a2a60; internal/services/gamesession.go; never captured"
_GET_REPLY = "decoder 0x14a3608, as for a search result; never captured"


class SessionSearchResult(Record):
    """A session as `SearchSessions`, `GetSession` and `ContactsExtensions` describe it.

    Without a property that the reader at 0x11afd0 looks for, the client crashes (list in
    research/notes/2026-12-24-message-port.md). A result must carry slot counts 3 to 6; a
    missing one is logged (0x13aa0f4).
    """

    key = Nested(SessionKey, evidence=_RESULT)
    host_principal = U32(evidence=_RESULT, meaning="hypothesis")
    #: Where the host can be reached.
    urls = List(StationUrl, evidence=_RESULT)
    properties = List(SessionProperty, evidence=_RESULT)


class Invitation(Record):
    """A pending invitation, which `AcceptInvitation` sends back whole. Inferred."""

    key = Nested(SessionKey, evidence=_INVITATION, meaning="hypothesis")
    sender_principal = U32(evidence=_INVITATION, meaning="hypothesis")
    message = String(evidence=_INVITATION, meaning="hypothesis")
    #: Orders the list; nothing else is known to read it.
    created = DateTime(evidence=_INVITATION, meaning="hypothesis")


class CreateSession(Request, protocol=Protocol.GAME_SESSION, method=1):
    """The host is not in the new session until its `AddParticipants`."""

    #: Always 1. `SessionKey.type_id` then repeats it.
    type_id = U32(evidence="capture 20260811-202043-rdv", meaning="hypothesis")
    properties = List(SessionProperty, evidence=f"{_PROPERTIES}; capture 20260811-202043-rdv")


class CreateSessionReply(Reply, to=CreateSession):
    key = Nested(SessionKey, evidence="capture 20260811-202544-rdv")


class UpdateSession(Request, protocol=Protocol.GAME_SESSION, method=2):
    """Only the properties that changed."""

    key = Nested(SessionKey, evidence="capture 20260812-030037-rdv")
    properties = List(SessionProperty, evidence=f"{_PROPERTIES}; capture 20260812-030037-rdv")


class UpdateSessionReply(Reply, to=UpdateSession):
    pass


class MigrateSession(Request, protocol=Protocol.GAME_SESSION, method=4):
    """Hands the session to a new host. The caller is that successor, not the old host."""

    key = Nested(SessionKey, evidence="capture 20260823-074312-rdv")


class MigrateSessionReply(Reply, to=MigrateSession):
    """Only our server's reply was captured, and whether the client reads it is unsettled:
    its dispatcher 0x14a3db0 was never followed for this method."""

    key = Nested(
        SessionKey,
        evidence="ref/acb-rdv; capture 20260823-095535-rdv",
        meaning="hypothesis",
    )


class LeaveSession(Request, protocol=Protocol.GAME_SESSION, method=5):
    key = Nested(SessionKey, evidence="capture 20260823-074312-rdv")


class LeaveSessionReply(Reply, to=LeaveSession):
    pass


class GetSession(Request, protocol=Protocol.GAME_SESSION, method=6):
    """In no capture, but our server logged it twice. A search result already carries the
    host's addresses."""

    key = Nested(SessionKey, evidence=_GET, meaning="hypothesis")


class GetSessionReply(Reply, to=GetSession):
    #: One, with no count before it.
    session = Nested(SessionSearchResult, evidence=_GET_REPLY, meaning="hypothesis")


class SearchSessions(Request, protocol=Protocol.GAME_SESSION, method=7):
    """A session matches if it satisfies every parameter."""

    #: Always 1, as on `CreateSession`.
    type_id = U32(evidence="1 at 0x13b6020; capture 20260812-024337-rdv", meaning="hypothesis")
    #: Attribute 0, never 0 here: the client does not search while it is (0x13b49b8).
    query_mode = U32(evidence="0x13b607c; capture 20260812-024337-rdv")
    parameters = List(
        SessionProperty,
        evidence=f"{_PROPERTIES}; encoder 0x14a4f58; capture 20260812-024337-rdv",
    )


class SearchSessionsReply(Reply, to=SearchSessions):
    #: Empty is the ordinary answer: the client goes on to its next search.
    sessions = List(SessionSearchResult, evidence=_RESULT)


class AddParticipants(Request, protocol=Protocol.GAME_SESSION, method=8):
    """The host sends it right after `CreateSession`, to place itself in the session."""

    key = Nested(SessionKey, evidence="capture 20260811-202544-rdv")
    #: Principals for the public slots, and below for the private ones.
    public_participants = List(U32, evidence="ranked or public host: capture 20260823-074312-rdv")
    private_participants = List(U32, evidence="private host: capture 20260811-202544-rdv")


class AddParticipantsReply(Reply, to=AddParticipants):
    pass


class RemoveParticipants(Request, protocol=Protocol.GAME_SESSION, method=9):
    """One list, unlike `AddParticipants`: nothing says which slots a principal had."""

    key = Nested(SessionKey, evidence="capture 20260823-095535-rdv")
    participants = List(U32, evidence="capture 20260823-095535-rdv")


class RemoveParticipantsReply(Reply, to=RemoveParticipants):
    pass


class SendInvitation(Request, protocol=Protocol.GAME_SESSION, method=12):
    """Inferred. Never captured or logged: the game's Invite button sends through PSN
    (`sceNpBasicSendMessageGui`, docs/services.md) and not this call."""

    key = Nested(SessionKey, evidence=_INVITATION, meaning="hypothesis")
    recipients = List(U32, evidence=_INVITATION, meaning="hypothesis")
    message = String(evidence=_INVITATION, meaning="hypothesis")


class SendInvitationReply(Reply, to=SendInvitation):
    pass


class GetInvitationsReceived(Request, protocol=Protocol.GAME_SESSION, method=14):
    """Inferred. Our server holds invitations and pushes none: a recipient learns of one here."""

    #: 0 for any.
    session_type = U32(evidence=_INVITATION, meaning="hypothesis")
    range = Nested(ResultRange, evidence=_INVITATION, meaning="hypothesis")


class GetInvitationsReceivedReply(Reply, to=GetInvitationsReceived):
    #: Most recent first.
    invitations = List(Invitation, evidence=_INVITATION, meaning="hypothesis")


class AcceptInvitation(Request, protocol=Protocol.GAME_SESSION, method=17):
    """Inferred. It only clears the invitation: the client still has to ask for the session."""

    invitation = Nested(Invitation, evidence=_INVITATION, meaning="hypothesis")


class AcceptInvitationReply(Reply, to=AcceptInvitation):
    pass


class RegisterUrls(Request, protocol=Protocol.GAME_SESSION, method=21):
    """The host's addresses, for those who join. No session key: they belong to the session
    that the caller hosts."""

    urls = List(StationUrl, evidence="capture 20260811-202901-rdv")


class RegisterUrlsReply(Reply, to=RegisterUrls):
    pass


class AbandonSession(Request, protocol=Protocol.GAME_SESSION, method=23):
    """The body of `LeaveSession`: how a search attempt ordinarily ends."""

    key = Nested(SessionKey, evidence="capture 20260811-202544-rdv")


class AbandonSessionReply(Reply, to=AbandonSession):
    pass


CALLS = (
    CreateSession,
    UpdateSession,
    MigrateSession,
    LeaveSession,
    GetSession,
    SearchSessions,
    AddParticipants,
    RemoveParticipants,
    SendInvitation,
    GetInvitationsReceived,
    AcceptInvitation,
    RegisterUrls,
    AbandonSession,
)
