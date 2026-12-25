"""The XML that the overlay gets."""

from dataclasses import replace
from xml.etree.ElementTree import Element, fromstring

import pytest

from acb.formats.catalog import Catalog, CatalogAction, CatalogReward
from acb.storage import Account, LedgerEntry
from acb.web.documents import (
    Holder,
    decimal_value,
    fault,
    history,
    menu,
    no_help,
    pictures,
    text_value,
)

CATALOG = Catalog(
    rewards=(
        CatalogReward("R1", "Robes", "Wear them.", 20, "Single Player", "AC_BH", image="r.jpg"),
        CatalogReward("R2", "Theme", "See it.", 5, "Downloadable", "AC_BH", download="ondisk://t"),
        CatalogReward("R3", "Web", "Get it.", 5, "Downloadable", "AC_BH", download="http://t"),
    ),
    actions=(CatalogAction("1", "Leap", "Leap once.", 10, "AC_BH"),),
)
ACCOUNT = Account(
    account=1,
    username="testplayer1",
    email="player1@example.com",
    status=2,
    date_of_birth=1980 << 26 | 1 << 22 | 1 << 17,
    country_code="ca",
    language="en",
    opt_in=True,
    third_party_opt_in=False,
    first_name="",
    last_name="",
    gender="M",
    timezone="",
    avatar="9",
    quote="",
    created=0,
    updated=0,
    locked=False,
)


def holder(*entries: LedgerEntry, account: Account = ACCOUNT) -> Holder:
    return Holder(account, 5, {"1"}, {"R1"}, list(entries))


def texts(root: Element, path: str) -> list[str]:
    return [each.text or "" for each in root.findall(path)]


def test_a_document_says_that_it_is_utf_8() -> None:
    assert no_help() == (
        b"<?xml version='1.0' encoding='utf-8'?>\n<ArrayOfSectionClient></ArrayOfSectionClient>"
    )


@pytest.mark.parametrize(
    ("text", "shown"),
    [("a&b<c>", "a&b<c>"), ("é", "é"), ("x\x00\x0by", "xy"), ("]]>", "]]>"), ("\ud800\uffff", "")],
)
def test_odd_text_stays_valid_xml(text: str, shown: str) -> None:
    catalog = Catalog(actions=(replace(CATALOG.actions[0], name=text, description=text),))
    grant = LedgerEntry(1, 0, 10, "grant", "", text)
    account = replace(ACCOUNT, quote=text, first_name=text)
    root = fromstring(menu(catalog, 65536, holder(grant, account=account), text, text))
    for path in (
        "Actions/Achievement/Name",
        "Actions/Achievement/GameCode",
        "Actions/Achievement/Platforms/AchievementPlatform/PlatformCode",
        "History/UserHistory/Description",
        "User/FirstName",
    ):
        assert texts(root, path) == [shown]
    assert shown in texts(root, "User/Profile/UserProfileData/Value")
    assert fromstring(text_value(text)).text == (shown or None)


def test_only_what_is_on_the_disc_is_a_download() -> None:
    root = fromstring(menu(CATALOG, 0, None, "PS3", "ACB"))
    download = "DownloadSpecifications/RewardDownloadSpecification/Localisation"
    assert [texts(each, download) for each in root.findall("Rewards/Reward")] == [
        [],
        ["ondisk://t"],
        [],
    ]


def test_flags_are_in_small_letters() -> None:
    root = fromstring(menu(CATALOG, 65536, holder(), "PS3", "ACB"))
    assert texts(root, "Actions/Achievement/Platforms/AchievementPlatform/Completed") == ["true"]
    purchased = "Rewards/Reward/Platforms/RewardPlatformDataContract/Purchased"
    assert texts(root, purchased) == ["true", "false", "false"]
    assert texts(root, "User/OptInUbisoft") + texts(root, "User/OptInThirdParty") == [
        "true",
        "false",
    ]


@pytest.mark.parametrize("born", [0, 1, 13 << 22, -1, 1 << 63])
def test_a_date_that_is_none_is_empty(born: int) -> None:
    account = replace(ACCOUNT, date_of_birth=born)
    grant = LedgerEntry(1, 1 << 62, 10, "grant", "", "")
    root = fromstring(menu(CATALOG, 65536, holder(grant, account=account), "PS3", "ACB"))
    assert texts(root, "User/BirthDate") == texts(root, "History/UserHistory/Date") == [""]


def test_the_history_has_every_kind() -> None:
    entries = [
        LedgerEntry(7, 1_700_000_003, -20, "reward", "R1", ""),
        LedgerEntry(6, 1_700_000_002, 10, "action", "1", ""),
        LedgerEntry(5, 1_700_000_001, 30, "action", "gone", ""),
        LedgerEntry(4, 1_700_000_000, 10, "grant", "", "a gift"),
        LedgerEntry(3, 1_600_000_000, 1, "action", "\x01", ""),
    ]
    game = "Assassin's Creed Brotherhood"
    root = fromstring(history(CATALOG, entries))
    space = (
        "{http://schemas.datacontract.org/2004/07/Ubisoft.OBD.ProfileServicesFacade.DataContracts}"
    )
    assert root.tag == f"{space}ArrayOfUserHistory"
    assert [[each.text or "" for each in entry] for entry in root] == [
        ["R1", "2023-11-14T22:13:23", "Wear them.", "AC_BH", game, "Robes", "Reward", "-20"],
        ["1", "2023-11-14T22:13:22", "Leap once.", "AC_BH", game, "Leap", "Achievement", "10"],
        ["gone", "2023-11-14T22:13:21", "", "AC_BH", game, "gone", "Achievement", "30"],
        [
            "UPLAYGRANT4",
            "2023-11-14T22:13:20",
            "a gift",
            "UPLAY",
            "Uplay",
            "Uplay units",
            "Grant",
            "10",
        ],
        [
            "UPLAYGRANT3",
            "2020-09-13T12:26:40",
            "",
            "AC_BH",
            game,
            "UPLAYGRANT3",
            "Achievement",
            "1",
        ],
    ]


def test_a_fault_has_the_number_that_shows_a_message() -> None:
    root = fromstring(fault("LspError"))
    assert [(each.tag, each.text) for each in root] == [
        ("FaultNum", "26"),
        ("FaultDesc", "Uplay: LspError"),
    ]


def test_the_pictures_are_those_that_the_menu_names() -> None:
    catalog = replace(
        CATALOG, actions=(replace(CATALOG.actions[0], image="a.jpg"), CATALOG.actions[0])
    )
    document = fromstring(menu(catalog, 0, None, "PS3", "ACB"))
    found = pictures(catalog)
    assert set(found) == {url.text for url in document.iter("Url")}
    assert len(found) == 4


def test_a_number_is_a_bare_decimal() -> None:
    root = fromstring(decimal_value(10))
    assert root.tag == "{http://schemas.microsoft.com/2003/10/Serialization/}decimal"
    assert (root.text, len(root)) == ("10", 0)
