"""Protocol 0x23, Privileges."""

from enum import IntEnum

from acb.rmc import Protocol, Reply, Request
from acb.wire import U32, List, Record, String

_REPLY = "capture 20260811-190203-rdv; internal/services/privileges.go"


class PrivilegeKey(IntEnum):
    """`PlayerProgressionManager::KeyIDs`, 1.0 multiplayer program, 0x2234b08."""

    PLAY_ONLINE = 1
    LGS01 = 1000
    LGS02 = 1001
    LGS03 = 1002
    LGS04 = 1003
    SKIN01 = 1004
    SKIN02 = 1005
    SKIN03 = 1006
    SKIN04 = 1007
    UPLAY = 1008


class Privilege(Record):
    #: The key of the collection; the same number as `id`.
    key = U32(evidence=_REPLY)
    #: A `PrivilegeKey`, or a number we have no name for.
    id = U32(evidence=f"{_REPLY}; KeyIDs at 0x2234b08")
    description = String(evidence=f"{_REPLY}; nothing displays it", meaning="hypothesis")


class GetPrivileges(Request, protocol=Protocol.PRIVILEGES, method=1):
    """Refusing it strands the client."""

    locale_code = String(evidence="capture 20260811-190203-rdv", meaning="hypothesis")


class GetPrivilegesReply(Reply, to=GetPrivileges):
    """Nothing shows that it changes what a player can do: PLAY_ONLINE (1) is never tested,
    and the gates of 1000-1008 read the local save file, not this reply.
    """

    privileges = List(Privilege, evidence=_REPLY)


CALLS = (GetPrivileges,)
