"""Settings that a server can start with where the game's own are not needed or not there."""

from collections.abc import Iterable
from pathlib import Path

from acb.builds import GameBuild
from acb.builds.all import ALL_BUILDS


def make_settings(assets: Path, builds: Iterable[GameBuild] = ALL_BUILDS) -> None:
    """A settings folder for each of these versions, in the folder `assets` of a server. The one
    document in it is invented, and the real game could not use it."""
    for build in builds:
        folder = assets / "gamesettings" / Path(build.settings_archive).stem
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "globalparams.xml").write_text("<invented/>", encoding="utf-8")
