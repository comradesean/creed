"""Protocol 0x0B, Secure (SecureConnection).

A client publishes the addresses that peers can reach it on, and learns the one the server saw.
"""

from acb.rmc import Protocol, Reply, Request
from acb.wire import U32, AnyData, List, StationUrl

_DECODER = (
    "Register reply decoder UPlayBrowser.ppu.elf 1.0 0x2eddf0; "
    "RegisterEx reply in capture 20260811-170559-rdv"
)


class Register(Request, protocol=Protocol.SECURE, method=1):
    """Not in any capture: the layout is what our Go server reads."""

    urls = List(
        StationUrl,
        evidence=(
            "UPlayBrowser.ppu.elf 1.0 0x2d0fcc calls it or RegisterEx; internal/services/secure.go"
        ),
        meaning="hypothesis",
    )


class RegisterReply(Reply, to=Register):
    result = U32(evidence=_DECODER)
    #: Must not be 0: it becomes the RVCID, and at 0 NAT traversal is never attempted.
    connection_id = U32(evidence=_DECODER)
    #: The client's own URL with only address and port corrected, as peers use the rest
    #: as sent. Without a `stream` no peer can reach it.
    public_url = StationUrl(evidence=_DECODER)


class RegisterEx(Register, protocol=Protocol.SECURE, method=4):
    urls = List(StationUrl, evidence="capture 20260811-164942-rdv")
    #: On PS3 the class is `SonyNPTicket`.
    login_data = AnyData(evidence="capture 20260811-164942-rdv; protos/npticket.ksy")


class RegisterExReply(RegisterReply, to=RegisterEx):
    pass


CALLS = (Register, RegisterEx)
