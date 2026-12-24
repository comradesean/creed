"""Protocol 0x18, PersistentStore. Addresses are in the 1.0 multiplayer program."""

from acb.rmc import Protocol, Reply, Request
from acb.wire import U32, Bool, Buffer, String

_WRITER = "request writer 0x13da310"


class GetItem(Request, protocol=Protocol.PERSISTENT_STORE, method=4):
    """How the game asks for the settings archive; its reply carries it."""

    #: A zero-init at 0x13d71dc is its only writer.
    always_zero = U32(evidence=f"{_WRITER}; read at 0x13cbac8")
    name = String(evidence=_WRITER)


class GetItemReply(Reply, to=GetItem):
    contents = Buffer(evidence="capture 20260811-172318-rdv; protos/cxb_archive.ksy")
    #: Thrown away: false does not stop a load. The size in the file list is the gate.
    success = Bool(evidence="stub 0x13da43c passes no place for it", meaning="hypothesis")


CALLS = (GetItem,)
