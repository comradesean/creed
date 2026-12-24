"""Protocol 0x0B, Secure (SecureConnection).

A client publishes the addresses that peers can reach it on, and learns the one the server saw.
"""

from acb.rmc import Protocol, Reply, Request
from acb.wire import U32, AnyData, Bool, List, Record, StationUrl

_DECODER = (
    "Register reply decoder UPlayBrowser.ppu.elf 1.0 0x2eddf0; "
    "RegisterEx reply in capture 20260811-170559-rdv"
)


class Register(Request, protocol=Protocol.SECURE, method=1):
    """Not in any capture. All three programs of 1.0 can send it."""

    urls = List(StationUrl, evidence="mp_scimitar_fin.elf 1.0 count 0x141f694, URLs 0x141f6bc")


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
    login_data = AnyData(evidence="capture 20260811-164942-rdv; src/acb/formats/npticket.py")


class RegisterExReply(RegisterReply, to=RegisterEx):
    pass


class ConnectionData(Record):
    """Read at 0x1416ea0 of the 1.0 multiplayer program."""

    url = StationUrl(evidence="mp_scimitar_fin.elf 1.0 0x1416ec8")
    connection_id = U32(evidence="mp_scimitar_fin.elf 1.0 0x1416ee0", meaning="hypothesis")


class RequestConnectionData(Request, protocol=Protocol.SECURE, method=2):
    """Never captured or logged. Both 1.0 programs hold a writer; the name is that of its step
    in the program (`StRequestConnectionData`)."""

    connection_id = U32(evidence="mp_scimitar_fin.elf 1.0 0x141f39c", meaning="hypothesis")
    principal = U32(evidence="mp_scimitar_fin.elf 1.0 0x141f3b4", meaning="hypothesis")


class RequestConnectionDataReply(Reply, to=RequestConnectionData):
    success = Bool(evidence="mp_scimitar_fin.elf 1.0 0x141c7ac", meaning="hypothesis")
    connections = List(ConnectionData, evidence="mp_scimitar_fin.elf 1.0 0x141c864, 0x141c920")


CALLS = (Register, RequestConnectionData, RegisterEx)
