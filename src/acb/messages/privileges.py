"""Protocol 0x23, Privileges."""

from enum import IntEnum

from acb.rmc import Protocol, Reply, Request
from acb.wire import U32, List, Nested, Record, String

_REPLY = "capture 20260811-190203-rdv; internal/services/privileges.go"
_GROUP = "EBOOT 1.0 group reader 0x763914, element reader 0x761ee8"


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


class GroupPrivilege(Record):
    """A `Privilege` without the key of the collection."""

    id = U32(evidence=_GROUP, meaning="hypothesis")
    description = String(evidence=_GROUP, meaning="hypothesis")


class GetPrivileges(Request, protocol=Protocol.PRIVILEGES, method=1):
    """Refusing it strands the client."""

    locale_code = String(evidence="capture 20260811-190203-rdv", meaning="hypothesis")


class GetPrivilegesReply(Reply, to=GetPrivileges):
    """Nothing shows that it changes what a player can do: PLAY_ONLINE (1) is never tested,
    and the gates of 1000-1008 read the local save file, not this reply.
    """

    privileges = List(Privilege, evidence=_REPLY)


class PrivilegeGroup(Record):
    description = String(evidence=_GROUP, meaning="hypothesis")
    privileges = List(GroupPrivilege, evidence=_GROUP)


class ActivateKey(Request, protocol=Protocol.PRIVILEGES, method=2):
    """Redeems a code. Only the single-player program sends it; never captured or logged. The
    names are those of Quazal's library in other games."""

    unique_key = String(evidence="EBOOT 1.0 0x76297c", meaning="hypothesis")
    locale_code = String(evidence="EBOOT 1.0 0x762988", meaning="hypothesis")


class ActivateKeyReply(Reply, to=ActivateKey):
    group = Nested(PrivilegeGroup, evidence="EBOOT 1.0 0x764c38", meaning="hypothesis")


class ActivateKeyWithExpectedPrivileges(Request, protocol=Protocol.PRIVILEGES, method=3):
    """`ActivateKey` when the caller expects certain privileges (EBOOT 1.0 0x762aac)."""

    unique_key = String(evidence="EBOOT 1.0 0x7627a0", meaning="hypothesis")
    locale_code = String(evidence="EBOOT 1.0 0x7627ac", meaning="hypothesis")
    expected_privilege_ids = List(
        U32, evidence="EBOOT 1.0 count 0x7627cc, elements 0x7627fc", meaning="hypothesis"
    )


class ActivateKeyWithExpectedPrivilegesReply(Reply, to=ActivateKeyWithExpectedPrivileges):
    group = Nested(PrivilegeGroup, evidence="EBOOT 1.0 0x764c38", meaning="hypothesis")


CALLS = (GetPrivileges, ActivateKey, ActivateKeyWithExpectedPrivileges)
