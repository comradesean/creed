"""Every version of the game that the server knows."""

from collections.abc import Iterable

from acb.builds import v1_00, v1_05
from acb.builds.base import GameBuild
from acb.rmc import CallSet

ALL_BUILDS: tuple[GameBuild, ...] = (v1_00.BUILD, v1_05.BUILD)


def calls_of_any(builds: Iterable[GameBuild]) -> CallSet:
    """The calls that at least one of these builds makes.

    Raises `SchemaError` if two of them have different classes for one call: nobody could read it
    before the version of the client is known.
    """
    return CallSet(*dict.fromkeys(call for build in builds for call in build.calls))


#: For a client whose version is not known: it has not asked for its settings archive, and its
#: player has had no version yet since the server started.
UNIDENTIFIED: CallSet = calls_of_any(ALL_BUILDS)


def build_for_archive(name: str) -> GameBuild | None:
    """The build that asks for this settings archive, whatever the case of the name."""
    wanted = name.lower()
    return next((b for b in ALL_BUILDS if b.settings_archive.lower() == wanted), None)
