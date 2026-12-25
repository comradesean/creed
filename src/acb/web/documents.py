"""The XML that the Uplay overlay gets.

It reads the elements by their exact names, and only their text. An empty element counts as absent
there: what has no code cannot be opened, and of several without one it keeps only the first.
docs/uplay.md, "The bootstrap call", and docs/mainfeu-map.md, 3.3, have the names.
"""

import re
from collections.abc import Iterable, Mapping
from collections.abc import Set as AbstractSet
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from xml.etree.ElementTree import Element, SubElement, tostring

from acb.formats.catalog import Catalog, CatalogAction, CatalogReward
from acb.storage import Account, LedgerEntry

_CONTRACTS = (
    "http://schemas.datacontract.org/2004/07/Ubisoft.OBD.ProfileServicesFacade.DataContracts"
)
_SCALARS = "http://schemas.microsoft.com/2003/10/Serialization/"

_GAME = "Assassin's Creed Brotherhood"  # shown, and compared with nothing
# Below the content, as all pictures: the overlay puts its address before them. The packshot has to
# be 120x130, as it is cut and not scaled.
_GAME_IMAGES = {
    "background": "Games/ACB/caroussel/UplayPanel.jpg",
    "packshot": "Games/ACB/gameImg/logo.jpg",
}
_INSTALLED = "ondisk://"  # the only downloads that the overlay can install

# A grant is of no game. The overlay skips a game with this code in all of its lists.
_UPLAY_CODE, _UPLAY = "UPLAY", "Uplay"
_GRANT_CODE = "UPLAYGRANT"  # and the number of the entry
_GRANT_NAME = "Uplay units"

# For who has none: the overlay looks up a text by it.
_COUNTRY = "US"

_VALIDATION = 26  # the only fault for which the overlay shows a message and goes on

# What no XML document may have, not even escaped.
_FORBIDDEN = re.compile("[^\t\n\r\u0020-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")
_EPOCH = datetime(1970, 1, 1)


@dataclass(frozen=True)
class Holder:
    """What a player has who is signed in to a Ubisoft account."""

    account: Account
    balance: int
    completed: AbstractSet[str]  # codes of actions
    owned: AbstractSet[str]  # codes of rewards
    entries: list[LedgerEntry] = field(repr=False)


def plain(text: str) -> str:
    """`text` without the characters that XML forbids."""
    return _FORBIDDEN.sub("", text)


def menu(
    catalog: Catalog, principal: int, holder: Holder | None, platform: str, game: str
) -> bytes:
    """The document that the overlay waits for before it shows anything. It has all of its elements
    also for a player without an account, who has no `holder`, and for nobody, whose `principal`
    is 0.

    `game` is the code as the overlay asked for it. Under any other code, such as that of the
    catalog, it finds nothing.
    """
    root = Element("UplayBootstrap")
    _add(root, "AccountBalance", holder.balance if holder else 0)
    entry = _add(_add(root, "UplayGames"), "Game")
    _fill(entry, {"Code": game, "Name": _GAME})
    _add_images(entry, _GAME_IMAGES)
    _add(_add(_add(root, "Games"), "Game"), "Code", game)
    _add_actions(root, catalog, holder.completed if holder else set(), platform, game)
    _add_rewards(root, catalog, holder.owned if holder else set(), platform, game)
    _add_history(_add(root, "History"), catalog, holder.entries if holder else [], game)
    _add_user(root, principal, holder)
    return _document(root)


def history(catalog: Catalog, entries: Iterable[LedgerEntry]) -> bytes:
    """The overlay does not say for which game it asks, and does not read the code here."""
    root = Element("ArrayOfUserHistory", xmlns=_CONTRACTS)
    game = catalog.rewards[0].game_code if catalog.rewards else ""
    _add_history(root, catalog, entries, game)
    return _document(root)


def no_help() -> bytes:
    """No sections. Without an answer the overlay would not go on."""
    return _document(Element("ArrayOfSectionClient"))


def pictures(catalog: Catalog) -> list[str]:
    """The paths of all pictures that the menu names."""
    listed = [each.image for each in catalog.rewards] + [each.image for each in catalog.actions]
    return [*_GAME_IMAGES.values(), *filter(None, listed)]


def text_value(text: str) -> bytes:
    return _scalar("string", text)


def decimal_value(number: int) -> bytes:
    return _scalar("decimal", str(number))


def done() -> bytes:
    """For an edit of the profile. The overlay takes any number but 0 for success."""
    root = Element("int")
    root.text = "1"
    return _document(root)


def fault(name: str) -> bytes:
    """A refusal. `name` chooses the message; docs/mainfeu-map.md, 3.1, has those it knows."""
    root = Element("Fault")
    # The overlay takes what follows the colon and one more character.
    _fill(root, {"FaultNum": _VALIDATION, "FaultDesc": f"Uplay: {name}"})
    return _document(root)


def _scalar(kind: str, text: str) -> bytes:
    root = Element(kind, xmlns=_SCALARS)
    root.text = plain(text)
    return _document(root)


def _add_actions(
    root: Element, catalog: Catalog, completed: AbstractSet[str], platform: str, game: str
) -> None:
    actions = _add(root, "Actions")
    for each in catalog.actions:
        entry = _add(actions, "Achievement")
        _fill(
            entry,
            {
                "Code": each.code,
                "Name": each.name,
                "Description": each.description,
                "GameCode": game,
                "Value": each.award,
            },
        )
        _add_images(entry, {"background": each.image})
        _fill(
            _add(_add(entry, "Platforms"), "AchievementPlatform"),
            {
                "PlatformCode": platform,
                "Completed": each.code in completed,
                "SpecificKey": each.code,
            },
        )


def _add_rewards(
    root: Element, catalog: Catalog, owned: AbstractSet[str], platform: str, game: str
) -> None:
    rewards = _add(root, "Rewards")
    for each in catalog.rewards:
        entry = _add(rewards, "Reward")
        _fill(
            entry,
            {
                "Code": each.code,
                "Name": each.name,
                "Description": each.description,
                "GameCode": game,
                "Value": each.price,
                "RewardTypeName": each.type_name,
            },
        )
        _add_images(entry, {"background": each.image})
        _fill(
            _add(_add(entry, "Platforms"), "RewardPlatformDataContract"),
            {"PlatformCode": platform, "Purchased": each.code in owned},
        )
        if each.download.startswith(_INSTALLED):
            download = _add(_add(entry, "DownloadSpecifications"), "RewardDownloadSpecification")
            _add(download, "Localisation", each.download)


def _add_history(
    parent: Element, catalog: Catalog, entries: Iterable[LedgerEntry], game: str
) -> None:
    actions = {each.code: each for each in catalog.actions}
    rewards = {each.code: each for each in catalog.rewards}
    for entry in entries:
        # The overlay opens an entry by its code, so each needs one.
        code = plain(entry.code) or f"{_GRANT_CODE}{entry.entry}"
        game_code, game_name = game, _GAME
        name = description = ""
        known: CatalogReward | CatalogAction | None
        match entry.kind:
            case "reward":
                kind, known = "Reward", rewards.get(entry.code)
            case "action":
                kind, known = "Achievement", actions.get(entry.code)
            case _:
                # Of another type, or the overlay would show the picture of some reward.
                kind, known = "Grant", None
                code = f"{_GRANT_CODE}{entry.entry}"
                name, description = _GRANT_NAME, entry.note
                game_code, game_name = _UPLAY_CODE, _UPLAY
        if known is not None:
            name, description = known.name, known.description
        _fill(
            _add(parent, "UserHistory"),
            {
                "Code": code,
                "Date": _date(entry.at),
                "Description": description,
                "GameCode": game_code,
                "GameName": game_name,
                "Name": name or code,  # the catalog may have lost it
                "Type": kind,
                "Value": entry.delta,
            },
        )


def _add_user(root: Element, principal: int, holder: Holder | None) -> None:
    account = holder.account if holder else None
    # Stored as the console sent it, in small letters, and looked up in capitals.
    country = plain(account.country_code).upper() if account else ""
    user = _add(root, "User")
    _fill(
        user,
        {
            "Id": principal,
            "FirstName": account.first_name if account else "",
            "LastName": account.last_name if account else "",
            "Email": account.email if account else "",
            "BirthDate": _birth_date(account.date_of_birth) if account else "",
            "Gender": account.gender if account else "",
            "CountryCode": country or _COUNTRY,
            # Otherwise the overlay offers to join Uplay, which leads nowhere.
            "IsUplayUser": True,
            "OptInUbisoft": account.opt_in if account else False,
            "OptInThirdParty": account.third_party_opt_in if account else False,
            "UserName": account.username if account else "",
        },
    )
    profile = _add(user, "Profile")
    for name, value in {
        "avatar": account.avatar if account else "",
        "quote": account.quote if account else "",
        "timezone": account.timezone if account else "",
    }.items():
        _fill(_add(profile, "UserProfileData"), {"Field": name, "Value": value})
    # Only with this does the overlay show the online ID, which it has from the console.
    _add(_add(_add(user, "ExternalAccounts"), "ExternalAccount"), "ExternalAccountType", "psn")


def _add_images(parent: Element, images: Mapping[str, str]) -> None:
    """The kind of an image is called its code. An empty path is none."""
    found = _add(parent, "ImagesLocalized")
    for kind, path in images.items():
        if path:
            _fill(_add(found, "ImageLocalized"), {"Code": kind, "Url": path})


def _fill(parent: Element, values: Mapping[str, str | int]) -> None:
    for name, value in values.items():
        _add(parent, name, value)


def _add(parent: Element, name: str, value: str | int = "") -> Element:
    element = SubElement(parent, name)
    # The overlay compares with "true", in small letters.
    element.text = str(value).lower() if isinstance(value, bool) else plain(str(value))
    return element


def _document(root: Element) -> bytes:
    data: bytes = tostring(root, "utf-8", xml_declaration=True, short_empty_elements=False)
    return data


def _date(seconds: int) -> str:
    try:
        return (_EPOCH + timedelta(seconds=seconds)).isoformat()
    except OverflowError:
        return ""


def _birth_date(packed: int) -> str:
    """`packed` is the number of the wire, whose fields are in `acb.wire.Moment`."""
    try:
        return datetime(packed >> 26, packed >> 22 & 0xF, packed >> 17 & 0x1F).isoformat()
    except (ValueError, OverflowError):  # not set, or no date
        return ""
