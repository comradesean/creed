"""Version 1.0, as on the PlayStation 3 disc (BLUS30537)."""

from acb.builds.base import GameBuild
from acb.rmc import CallSet

BUILD = GameBuild(
    name="1.0",
    settings_archive="gamesettings_C50049_D50041_S6155.cxb",  # docs/game-data.md
    # One line for each module of `acb.messages`: `*authentication.CALLS,`
    calls=CallSet(),
    programs={
        "EBOOT.elf": "d26ad03546e70e81793ded4887f95bcb",
        "mp_scimitar_fin.elf": "eef169923c5734543d2efafe15a2084b",
    },
)
