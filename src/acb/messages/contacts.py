"""Protocol 0x72, ContactsExtensions: which contacts are in a game.

Addresses are in the 1.0 multiplayer program. Captured replies are our own server's.
"""

from acb.messages.game_session import SessionSearchResult
from acb.rmc import Protocol, Reply, Request
from acb.wire import U32, Bool, List, Nested, Record, String

_REQUEST = "capture 20260823-051250-rdv; internal/services/contacts.go"


class ContactSession(Record):
    #: The account name the client knows the contact by. Another name is dropped.
    name = String(evidence="compared at 0x154ef10; capture 20260823-051250-rdv")
    #: Kept even with no session: it is how the client learns a contact's principal.
    principal = U32(evidence="stored at 0x139f6a4")
    #: Whether to import `session`, which is sent either way. It is not is-friend, is-online or
    #: is-invitable, each of which it was once guessed to be.
    has_session = Bool(evidence="tested at 0x139f698")
    #: Never read, only copied.
    unknown_flag = Bool(evidence="copied at 0x1b0eb14", meaning="unknown")
    session = Nested(SessionSearchResult, evidence="decoder 0x14a3608")


class RetrieveGameSessionFromContact(Request, protocol=Protocol.CONTACTS_EXTENSIONS, method=3):
    #: Presumably a `SessionKey.type_id`. Always 1.
    session_type = U32(evidence=_REQUEST, meaning="hypothesis")
    names = List(String, evidence=_REQUEST)


class RetrieveGameSessionFromContactReply(Reply, to=RetrieveGameSessionFromContact):
    #: Only contacts who are in a session.
    contacts = List(ContactSession, evidence="0x139f6a4; capture 20260823-051250-rdv")


CALLS = (RetrieveGameSessionFromContact,)
