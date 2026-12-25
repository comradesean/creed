"""Protocol 0x72: which contacts are in a session, so that the lobby can offer to join them."""

from acb.game import Matchmaking
from acb.log import EventLog
from acb.messages.contacts import (
    ContactSession,
    RetrieveGameSessionFromContact,
    RetrieveGameSessionFromContactReply,
)
from acb.services.caller import Caller
from acb.services.dispatcher import ACCESS_DENIED, CallRefused, Service, handles
from acb.storage import Players

_log = EventLog("matchmaking")

_MOST_NAMES = 256  # as in the Go server


class ContactsService(Service):
    def __init__(self, matchmaking: Matchmaking, players: Players) -> None:
        self._sessions = matchmaking.sessions
        self._players = players

    @handles(RetrieveGameSessionFromContact)
    def sessions_of_contacts(
        self, request: RetrieveGameSessionFromContact, caller: Caller
    ) -> RetrieveGameSessionFromContactReply:
        """Only those who are in a session. It may be private: the caller knows the player."""
        if len(request.names) > _MOST_NAMES:
            raise CallRefused(ACCESS_DENIED)
        names = dict.fromkeys(request.names)
        found = (self._contact(name, caller) for name in names)
        contacts = [contact for contact in found if contact is not None]
        # Who somebody's friends are is nobody's business.
        _log.debug(
            "contacts.looked_up",
            "asked for the sessions of {names} contacts and got {found}",
            who=caller.who,
            names=len(names),
            found=len(contacts),
        )
        return RetrieveGameSessionFromContactReply(contacts=contacts)

    def _contact(self, name: str, caller: Caller) -> ContactSession | None:
        principal = self._players.principal_of(name)
        session = None if principal is None else self._sessions.with_player(principal)
        if principal is None or session is None or not session.may_be_told_to(caller.session.build):
            return None
        return ContactSession(
            name=name,  # as the client spelled it, which it compares
            principal=principal,
            has_session=True,
            unknown_flag=True,  # as the Go server sent it; the client never reads it
            session=session.result(),
        )
