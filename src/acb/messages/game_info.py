"""Protocol 0x71, GameInfo. Addresses are in the 1.0 multiplayer program."""

from acb.rmc import Protocol, Reply, Request
from acb.wire import U32, List, Record, String


class GameFile(Record):
    name = String(evidence="capture 20260811-171031-rdv; docs/services.md")
    #: Must be the delivered size, or the checksum fails (0x46e7f4) as for a corrupt file.
    #: Never list a size for a file that cannot be served.
    size = U32(evidence="download callback 0x46367c reads it at 0x4638b4")


class GetFileListOnGameStorage(Request, protocol=Protocol.GAME_INFO, method=5):
    min_elements = U32(evidence="literal 0 at 0x46eb98", meaning="hypothesis")
    #: The client refuses to ask for more than 50 (0x13ca1d0): never claim more than that.
    max_elements = U32(evidence="literal 50 at 0x46eb9c")
    name = String(evidence="file name built at 0x4479dc")


class GetFileListOnGameStorageReply(Reply, to=GetFileListOnGameStorage):
    files = List(GameFile, evidence="capture 20260811-171031-rdv; docs/services.md")


CALLS = (GetFileListOnGameStorage,)
