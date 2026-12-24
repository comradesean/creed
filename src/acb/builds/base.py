"""What differs from one version of the game to another."""

from dataclasses import dataclass

from acb.rmc import CallSet, Request


@dataclass(frozen=True)
class GameBuild:
    name: str
    settings_archive: str  # the file the game asks the persistent store for
    calls: CallSet
    programs: dict[str, str]  # the MD5 of each executable, by its file name
    captured: frozenset[type[Request]]  # calls whose request is in our captures
    logged: frozenset[type[Request]]  # in no capture, but a server log holds a whole request
    call_list: str  # research's list of every call the programs can make, from the root
