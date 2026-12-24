"""Builds the settings archive from a folder of XML documents, one block each.

The server builds it at start instead of serving a file that somebody generated, so that what it
serves cannot drift from the documents. Blocks are compressed as the game compresses its own, so
the result differs from a real archive only in its content.
"""

from pathlib import Path

from acb.formats import BadArchive, cxb, scimitar

_EXTENSION = ".xml"

# The block order of the reference archive, which sorting the names does not give. The client
# finds blocks by name (FindBlock at 0x4478b8), so the order is not known to matter. It is
# followed anyway, to differ from a known good archive in as few ways as possible.
_REFERENCE_ORDER = (
    "abilitymanagermulti",
    "communityinfo",
    "custommanagermulti",
    "gamemodemanagermulti",
    "gamemodeparams_advteamwanted",
    "gamemodeparams_advwanted",
    "gamemodeparams_assassinate",
    "gamemodeparams_catsmice",
    "gamemodeparams_free",
    "gamemodeparams_pacman",
    "gamemodeparams_teamvip",
    "gamemodeparams_teamwanted",
    "gamemodeparams_vip",
    "gamemodeparams_wanted_2",
    "gamemode_advteamwanted",
    "gamemode_advwanted",
    "gamemode_assassinate",
    "gamemode_catsmice",
    "gamemode_free",
    "gamemode_pacman",
    "gamemode_teamvip",
    "gamemode_teamwanted",
    "gamemode_vip",
    "gamemode_wanted_2",
    "globalparams",
    "levelxpmanager",
    "mapmanagermulti",
    "scorebonusmanager",
)
_PLACE = {name: place for place, name in enumerate(_REFERENCE_ORDER)}


def build_settings_archive(folder: Path) -> bytes:
    """The archive of every `.xml` document in `folder`, in the reference archive's order.

    A document the reference does not name comes after those it does, in alphabetical order. A
    document goes in as it is on disk, with the NUL that ends each one of the reference.
    """
    names = [
        path.name.removesuffix(_EXTENSION)
        for path in folder.iterdir()
        if path.name.endswith(_EXTENSION) and not path.is_dir()
    ]
    if not names:
        raise BadArchive(f"no {_EXTENSION} documents in {folder}")
    names.sort(key=lambda name: (_PLACE.get(name, len(_PLACE)), name))
    return cxb.build(
        [(name, scimitar.pack((folder / f"{name}{_EXTENSION}").read_bytes())) for name in names]
    )
