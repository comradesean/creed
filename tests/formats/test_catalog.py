"""The file with the Uplay rewards and actions."""

import json
from pathlib import Path
from typing import Any

import pytest

from acb.formats.catalog import Catalog, CatalogAction, CatalogReward, load_catalog

ROOT = Path(__file__).parents[2]

REWARD: dict[str, Any] = {
    "code": "ACBREWARD02",
    "name": "Invented Robes",
    "description": "Wear them.",
    "tokenCost": 20,
    "rewardTypeName": "Single Player",
    "gameCode": "ACB",
}
ACTION: dict[str, Any] = {
    "code": "1",
    "name": "Déjà Vu",
    "description": "Do it again.",
    "award": 10,
    "gameCode": "ACB",
}


def load(folder: Path, content: object) -> Catalog:
    path = folder / "catalog.json"
    path.write_text(json.dumps(content), encoding="utf-8")
    return load_catalog(path)


def test_what_is_read(tmp_path: Path) -> None:
    reward = REWARD | {"image": "a.jpg", "download": "ondisk://a.p3t", "asset": "x"}
    content = {"_comment": ["x"], "rewards": [reward], "actions": [ACTION | {"image": "b.jpg"}]}
    assert load(tmp_path, content) == Catalog(
        rewards=(
            CatalogReward(
                code="ACBREWARD02",
                name="Invented Robes",
                description="Wear them.",
                price=20,
                type_name="Single Player",
                game_code="ACB",
                image="a.jpg",
                download="ondisk://a.p3t",
            ),
        ),
        actions=(
            CatalogAction(
                code="1",
                name="Déjà Vu",
                description="Do it again.",
                award=10,
                game_code="ACB",
                image="b.jpg",
            ),
        ),
    )


def test_images_and_downloads_may_be_missing(tmp_path: Path) -> None:
    catalog = load(tmp_path, {"rewards": [REWARD], "actions": [ACTION]})
    [reward], [action] = catalog.rewards, catalog.actions
    assert (reward.image, reward.download, action.image) == ("", "", "")


def test_the_catalog_in_git() -> None:
    catalog = load_catalog(ROOT / "runtime" / "assets" / "uplay" / "catalog.json")
    assert [each.code for each in catalog.rewards] == [f"ACBREWARD0{n}" for n in range(1, 8)]
    assert [each.price for each in catalog.rewards] == [10, 20, 20, 20, 30, 40, 0]
    assert [(each.code, each.award) for each in catalog.actions] == [
        ("1", 10),
        ("2", 20),
        ("3", 30),
        ("4", 40),
    ]


def test_a_byte_order_mark_does_no_harm(tmp_path: Path) -> None:
    path = tmp_path / "catalog.json"
    path.write_text('{"rewards": [], "actions": []}', encoding="utf-8-sig")
    assert load_catalog(path) == Catalog()


def test_no_file_is_told_apart(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        load_catalog(tmp_path / "catalog.json")


def without(entry: dict[str, Any], key: str) -> dict[str, Any]:
    return {name: value for name, value in entry.items() if name != key}


@pytest.mark.parametrize(
    ("content", "problem"),
    [
        ([], "table"),
        ({"rewards": []}, "actions"),
        ({"rewards": {}, "actions": []}, "rewards"),
        ({"rewards": [1], "actions": []}, "reward 1"),
        ({"rewards": [REWARD, REWARD], "actions": []}, "reward 2.*ACBREWARD02.*twice"),
        ({"rewards": [], "actions": [ACTION, ACTION]}, "action 2.*twice"),
        ({"rewards": [without(REWARD, "name")], "actions": []}, "reward 1.*name"),
        ({"rewards": [REWARD | {"name": 1}], "actions": []}, "reward 1.*name"),
        ({"rewards": [REWARD | {"name": "é" * 32768}], "actions": []}, "reward 1.*name.*long"),
        ({"rewards": [REWARD | {"image": 1}], "actions": []}, "reward 1.*image"),
        ({"rewards": [REWARD | {"download": None}], "actions": []}, "reward 1.*download"),
        ({"rewards": [], "actions": [ACTION | {"image": []}]}, "action 1.*image"),
        ({"rewards": [REWARD | {"code": ""}], "actions": []}, "reward 1.*code"),
        ({"rewards": [REWARD | {"code": "é"}], "actions": []}, "reward 1.*code"),
        ({"rewards": [REWARD | {"tokenCost": -1}], "actions": []}, "tokenCost"),
        ({"rewards": [REWARD | {"tokenCost": 1.5}], "actions": []}, "tokenCost"),
        ({"rewards": [REWARD | {"tokenCost": True}], "actions": []}, "tokenCost"),
        ({"rewards": [], "actions": [ACTION | {"award": 0x1_0000_0000}]}, "action 1.*award"),
        ({"rewards": [], "actions": [without(ACTION, "award")]}, "action 1.*award"),
    ],
)
def test_a_damaged_file_says_where(tmp_path: Path, content: object, problem: str) -> None:
    with pytest.raises(ValueError, match=problem):
        load(tmp_path, content)


@pytest.mark.parametrize("content", [b"", b"{", b"\xff\xfe\xff"])
def test_what_is_no_json_is_a_value_error(tmp_path: Path, content: bytes) -> None:
    path = tmp_path / "catalog.json"
    path.write_bytes(content)
    with pytest.raises(ValueError):
        load_catalog(path)
