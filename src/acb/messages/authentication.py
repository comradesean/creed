"""Protocol 0x0A, Authentication (the DDL calls it TicketGranting).

Addresses are in the 1.0 multiplayer program unless they name another one.
"""

from acb.rmc import Protocol, Reply, Request
from acb.wire import U8, U32, AnyData, Buffer, List, StationUrl, String

_LOGIN = "Login marshaller 0x141fd18"
_LOGIN_EX = "LoginEx marshaller 0x141f8e8"
_REPLY = "UPlayBrowser.ppu.elf 1.0 0x44ad84; Login reply in capture 20260811-164152-auth"
_CONNECTION = "RVConnectionData decoder 0x141d3c4; Login reply in capture 20260811-164152-auth"


class Login(Request, protocol=Protocol.AUTHENTICATION, method=1):
    """Sent for the player, and again for the telemetry pseudo-user `Tracking`."""

    username = String(evidence=f"{_LOGIN}; filled from the online ID at 0x13efec0")


class LoginReply(Reply, to=Login):
    result = U32(evidence=_REPLY)
    principal = U32(evidence=_REPLY)
    #: Sealed; see docs/authentication.md.
    ticket = Buffer(evidence=f"{_REPLY}; the game reserves 1024 bytes at 0x13f146c")
    #: Where the secure server is.
    connection_url = StationUrl(evidence=_CONNECTION)
    special_protocols = List(U8, evidence=_CONNECTION, meaning="hypothesis")
    special_protocol_url = String(evidence=_CONNECTION, meaning="hypothesis")
    #: Has to be there; nothing reads it.
    return_message = String(
        evidence="reader 0x1ae783c; Login reply in capture 20260811-164152-auth",
        meaning="hypothesis",
    )


class LoginEx(Login, protocol=Protocol.AUTHENTICATION, method=2):
    """The 1.0 game never sends it: the branch at 0x13fa8a4 always takes `Login`.

    No PSN ticket travels here (see `RegisterEx`), and `UbiAuthenticationLoginCustomData`
    is dead code.
    """

    username = String(evidence=_LOGIN_EX)
    custom_data = AnyData(evidence=_LOGIN_EX)


class LoginExReply(LoginReply, to=LoginEx):
    pass


class RequestTicket(Request, protocol=Protocol.AUTHENTICATION, method=3):
    """A ticket for one principal to show another, in practice the secure server."""

    source_principal = U32(evidence="capture 20260811-164152-auth; docs/authentication.md")
    target_principal = U32(evidence="capture 20260811-164152-auth; docs/authentication.md")


class RequestTicketReply(Reply, to=RequestTicket):
    result = U32(evidence="capture 20260811-164152-auth; internal/services/authentication.go")
    ticket = Buffer(evidence="capture 20260811-164152-auth; docs/authentication.md")


CALLS = (Login, LoginEx, RequestTicket)
