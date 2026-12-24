"""Protocol 0x79, ACBProxyGameProfile: the link to Project Legacy, a Facebook game.

Single-player only, and sent from title update 01.01 on. Names and types are the program's own
DDL (docs/ddl/EBOOT.ddl.md). The addresses are from docs/facebook.md and were checked against
EBOOT 1.0 (research/notes/2026-12-24-call-audit.md). No capture holds a call. All nine were seen
live through our Go handlers, but only `RegisterSaveGame` has a logged body. Every figure in a
reply is a lifetime total: the game acts only on the rise over the figure in the save.
"""

from acb.rmc import Protocol, Reply, Request
from acb.wire import I8, U32, U64, List, Nested, Record, String

_DDL = "DDL in EBOOT.elf, docs/ddl/EBOOT.ddl.md"
# The handle served was 1, and 1 came back in every call that our handlers logged.
_ECHO = f"{_DDL}; 1, the handle served, in server logs"
_SAVE = f"{_DDL}; read off the save slot at EBOOT 1.0 0x9f2fa8; a logged body"


class ACPLAssassin(Record):
    #: `ACFacebookAssassinEntry.Index`; an id that no entry has is ignored.
    id = U32(evidence=f"{_DDL}; matched at EBOOT 1.0 0xa04bc4")
    #: The recruit's total, not an increment.
    xp = U32(evidence=f"{_DDL}; applied at EBOOT 1.0 0x9dd548")


class AssassinType(Record):
    armor = U32(evidence=f"{_DDL}; built at EBOOT 1.0 0x9dce60")
    id = U32(evidence=f"{_DDL}; built at EBOOT 1.0 0x9dce60")
    gear = U32(evidence=f"{_DDL}; built at EBOOT 1.0 0x9dce60")
    gender = U32(evidence=f"{_DDL}; built at EBOOT 1.0 0x9dce60")
    icon = U32(evidence=f"{_DDL}; built at EBOOT 1.0 0x9dce60")
    level = U32(evidence=f"{_DDL}; built at EBOOT 1.0 0x9dce60")
    name = U32(evidence=f"{_DDL}; built at EBOOT 1.0 0x9dce60")
    weapon = U32(evidence=f"{_DDL}; built at EBOOT 1.0 0x9dce60")
    xp = U32(evidence=f"{_DDL}; built at EBOOT 1.0 0x9dce60")


class ContractType(Record):
    """Two bit masks over the contract table."""

    #: The assignment exists.
    contract_unlock = U32(evidence=f"{_DDL}; built at EBOOT 1.0 0x9dcde4")
    #: Its state is 3, completed.
    contract_success = U32(evidence=f"{_DDL}; built at EBOOT 1.0 0x9dcde4")


class RegisterSaveGame(Request, protocol=Protocol.ACB_PROXY_GAME_PROFILE, method=1):
    """Names the save to be linked, though the client decides nothing on the three fields.
    Skipped when the save already holds an `sgid`."""

    display_index = I8(evidence=_SAVE)
    label = String(evidence=_SAVE)
    last_save_time = U32(evidence=_SAVE)


class RegisterSaveGameReply(Reply, to=RegisterSaveGame):
    #: Only tested for non-zero. With 0 the page stays unlinked and nothing else is sent.
    sgid = U64(evidence=f"{_DDL}; tested at EBOOT 1.0 0x9f2f44 and 0xa04814")


class GetACPLAssassins(Request, protocol=Protocol.ACB_PROXY_GAME_PROFILE, method=2):
    sgid = U64(evidence=_ECHO, meaning="hypothesis")


class GetACPLAssassinsReply(Reply, to=GetACPLAssassins):
    assassins = List(ACPLAssassin, evidence=f"{_DDL}; read at EBOOT 1.0 0xa04bc4 and 0x9dd548")


class GetACPLCash(Request, protocol=Protocol.ACB_PROXY_GAME_PROFILE, method=3):
    pass


class GetACPLCashReply(Reply, to=GetACPLCash):
    cash = U32(evidence=f"{_DDL}; committed at EBOOT 1.0 0x9dd230")


class GetACPLCollections(Request, protocol=Protocol.ACB_PROXY_GAME_PROFILE, method=4):
    pass


class GetACPLCollectionsReply(Reply, to=GetACPLCollections):
    """Any figure above 0 grants both capes, once per save, and cannot be taken back."""

    collections = U32(evidence=f"{_DDL}; EBOOT 1.0 0xa04868, committed at 0x9dd220")


class GetACPLContracts(Request, protocol=Protocol.ACB_PROXY_GAME_PROFILE, method=5):
    sgid = U64(evidence=_ECHO, meaning="hypothesis")


class GetACPLContractsReply(Reply, to=GetACPLContracts):
    #: A bit for each entry of the contract table.
    contracts = U32(evidence=f"{_DDL}; committed at EBOOT 1.0 0x9dd2c0")


class GetACPLLandmarks(Request, protocol=Protocol.ACB_PROXY_GAME_PROFILE, method=6):
    pass


class GetACPLLandmarksReply(Reply, to=GetACPLLandmarks):
    #: A bit for each entry of the landmark table.
    landmarks = U32(evidence=f"{_DDL}; tested at EBOOT 1.0 0xa04cc4, committed at 0x9dd284")


class UpdateAssassins(Request, protocol=Protocol.ACB_PROXY_GAME_PROFILE, method=7):
    """The game reports its recruits. It reads nothing in the reply."""

    sgid = U64(evidence=_ECHO, meaning="hypothesis")
    assassins = List(AssassinType, evidence=f"{_DDL}; built at EBOOT 1.0 0x9dce60")


class UpdateAssassinsReply(Reply, to=UpdateAssassins):
    pass


class UpdateContracts(Request, protocol=Protocol.ACB_PROXY_GAME_PROFILE, method=8):
    sgid = U64(evidence=_ECHO, meaning="hypothesis")
    contracts = Nested(ContractType, evidence=f"{_DDL}; writer EBOOT 1.0 0x6033c4")


class UpdateContractsReply(Reply, to=UpdateContracts):
    pass


class UpdateSaveGame(Request, protocol=Protocol.ACB_PROXY_GAME_PROFILE, method=9):
    """The save was written again."""

    sgid = U64(evidence=_ECHO, meaning="hypothesis")
    last_save_time = U32(evidence=_DDL, meaning="hypothesis")


class UpdateSaveGameReply(Reply, to=UpdateSaveGame):
    pass


CALLS = (
    RegisterSaveGame,
    GetACPLAssassins,
    GetACPLCash,
    GetACPLCollections,
    GetACPLContracts,
    GetACPLLandmarks,
    UpdateAssassins,
    UpdateContracts,
    UpdateSaveGame,
)
