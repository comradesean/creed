"""Protocol 0x18, PersistentStore. Addresses are in the 1.0 multiplayer program."""

from acb.rmc import Protocol, Reply, Request
from acb.wire import U32, Bool, Buffer, String

_INSERT = "request writer 0x13da474"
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


class InsertItem(Request, protocol=Protocol.PERSISTENT_STORE, method=2):
    """Never captured or logged, though the program has a task that sends it (0x13cba64). The
    names are those of Quazal's library in other games."""

    group = U32(evidence=f"{_INSERT}, 0x13da768", meaning="hypothesis")
    name = String(evidence=f"{_INSERT}, 0x13da778", meaning="hypothesis")
    contents = Buffer(evidence=f"{_INSERT}, 0x13da788", meaning="hypothesis")
    #: The task always sends true (0x13cbae4).
    replace = Bool(evidence=f"{_INSERT}, 0x13da798", meaning="hypothesis")


class InsertItemReply(Reply, to=InsertItem):
    success = Bool(evidence="dispatcher 0x13d8910, 0x13d8b58", meaning="hypothesis")


CALLS = (InsertItem, GetItem)
