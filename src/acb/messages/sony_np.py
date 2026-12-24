"""Protocol 0x53, SonyNP: principals and PlayStation Network identities, console only.

Addresses are in the 1.0 multiplayer program. The calls and their parameter names are in the
DDL embedded there (docs/ddl/mp_scimitar_fin.ddl.md).

An identity is a `SceNpId` inside a `QBuffer`. The fields here hold the bytes, which
`SceNpId.decode` reads.
"""

from acb.rmc import Protocol, Reply, Request
from acb.wire import U32, Bytes, List, Map, QBuffer, Record

_DDL = "DDL, docs/ddl/mp_scimitar_fin.ddl.md"
#: The client copies nine words from an identity and never looks at its length.
_ID = "0x13d4d50 copies 36 bytes; internal/services/sonynp.go; no identity captured"


class SceNpId(Record):
    """Sony's structure, 36 bytes. A shorter one is read past by the client.

    The names are Sony's, by way of RPCS3; the game reads none of them one by one.
    """

    name = Bytes(16, evidence=_ID, meaning="hypothesis")  # the online ID, zero padded
    terminator = Bytes(1, evidence=_ID, meaning="hypothesis")
    padding = Bytes(3, evidence=_ID, meaning="hypothesis")
    #: Sony's `opt`. RPCS3 takes the second half for a platform type.
    opt = Bytes(8, evidence=_ID, meaning="unknown")
    reserved = Bytes(8, evidence=_ID, meaning="unknown")


class LookupSceNpIds(Request, protocol=Protocol.SONY_NP, method=1):
    pids = List(U32, evidence=f"{_DDL}; capture 20260811-200402-rdv")


class LookupSceNpIdsReply(Reply, to=LookupSceNpIds):
    """No capture holds an identity. A principal may be left out: the client then zeroes its
    identity (medium confidence, docs/field-semantics.md)."""

    #: Principal to identity.
    npids = Map(U32, QBuffer, evidence=f"{_DDL}; read at 0x13d4d50")


class LookupPrincipalIds(Request, protocol=Protocol.SONY_NP, method=2):
    """Never captured. Only the single-player program sends it."""

    npids = List(QBuffer, evidence=f"{_DDL}; EBOOT 1.0 writer 0x740440, element 0x7503f8")


class LookupPrincipalIdsReply(Reply, to=LookupPrincipalIds):
    #: Identity to principal. Echo the identity byte for byte: our Go server takes it that the
    #: client looks the reply up by it.
    pids = Map(QBuffer, U32, evidence=_DDL)


CALLS = (LookupSceNpIds, LookupPrincipalIds)
