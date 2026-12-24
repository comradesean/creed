"""What differs from one version of the game to another."""

from dataclasses import dataclass

from acb.rmc import CallSet


@dataclass(frozen=True)
class GameBuild:
    name: str
    settings_archive: str  # the file the game asks the persistent store for
    session_marker: int  # what it puts in property 0x70 of its sessions and searches
    calls: CallSet
    programs: dict[str, str]  # the MD5 of each executable, by its file name
