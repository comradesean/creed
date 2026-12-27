"""Version 1.05, the title update of the disc: 1.0 with more modes and maps.

It builds and reads the calls that both have as 1.0 does:
research/notes/2026-12-24-call-audit.md.
"""

from dataclasses import replace

from acb.builds import v1_00
from acb.messages import virgin

BUILD = replace(
    v1_00.BUILD,
    name="1.05",
    settings_archive="gamesettings_C60257_D50041_S6155.cxb",  # docs/game-data.md
    calls=v1_00.BUILD.calls.with_calls(*virgin.CALLS),
    programs={
        "scimitar_final.elf": "d50b91e46a241354e9ed77a8dc5680be",
        "mp_scimitar_fin.elf": "45da115c8b9f8b2a88123a15f1577143",
    },
)
