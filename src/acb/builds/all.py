"""Every version of the game that the server knows."""

from acb.builds import v1_00
from acb.builds.base import GameBuild
from acb.messages import virgin
from acb.rmc import CallSet

ALL_BUILDS: tuple[GameBuild, ...] = (v1_00.BUILD,)

#: For a client that has not asked for its settings archive yet: the calls of 1.0, and those
#: that only later versions make.
UNIDENTIFIED: CallSet = v1_00.BUILD.calls.with_calls(*virgin.CALLS)


def build_for_archive(name: str) -> GameBuild | None:
    """The build that asks for this settings archive, whatever the case of the name."""
    wanted = name.lower()
    return next((b for b in ALL_BUILDS if b.settings_archive.lower() == wanted), None)
