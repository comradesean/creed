"""The file with the Uplay rewards that can be bought and the actions that pay for them.

It says what there is, never who has it: that is in the database.
"""

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_LONGEST_TEXT = 0xFFFF - 1  # a string's length has 16 bits and counts the closing zero
_MOST_UNITS = 0xFFFF_FFFF  # four bytes on the wire

#: Of every reward and action. The game skips those of any other.
PLATFORM = "PS3"


@dataclass(frozen=True)
class CatalogReward:
    code: str  # ASCII, as are those of actions. The game compares it with its own
    name: str
    description: str
    price: int
    type_name: str
    game_code: str
    image: str = ""  # a path below the content of the overlay
    download: str = ""  # where the overlay finds what it installs


@dataclass(frozen=True)
class CatalogAction:
    """Something that a player can do to earn units, once."""

    code: str
    name: str
    description: str
    award: int
    game_code: str
    image: str = ""


@dataclass(frozen=True)
class Catalog:
    """No code is in one of the lists twice."""

    rewards: tuple[CatalogReward, ...] = ()
    actions: tuple[CatalogAction, ...] = ()


def load_catalog(path: Path) -> Catalog:
    """Raises `ValueError`, which says where, for a file that is damaged."""
    content = json.loads(path.read_text(encoding="utf-8-sig"))
    _check(isinstance(content, dict), "it must be a table with rewards and actions")
    return Catalog(
        rewards=_entries(content, "rewards", "reward", _reward),
        actions=_entries(content, "actions", "action", _action),
    )


def _entries[T: (CatalogReward, CatalogAction)](
    content: Any, key: str, what: str, read: Callable[[dict[str, Any]], T]
) -> tuple[T, ...]:
    values = content.get(key)
    _check(isinstance(values, list), f"{key} must be a list")
    found: dict[str, T] = {}
    for number, value in enumerate(values, 1):
        try:
            _check(isinstance(value, dict), "it must be a table")
            entry = read(value)
            _check(entry.code not in found, f"the code {entry.code} is there twice")
        except ValueError as error:
            raise ValueError(f"{what} {number}: {error}") from None
        found[entry.code] = entry
    return tuple(found.values())


def _reward(entry: dict[str, Any]) -> CatalogReward:
    return CatalogReward(
        code=_code(entry),
        name=_text(entry, "name"),
        description=_text(entry, "description"),
        price=_units(entry, "tokenCost"),
        type_name=_text(entry, "rewardTypeName"),
        game_code=_text(entry, "gameCode"),
        image=_text_if_any(entry, "image"),
        download=_text_if_any(entry, "download"),
    )


def _action(entry: dict[str, Any]) -> CatalogAction:
    return CatalogAction(
        code=_code(entry),
        name=_text(entry, "name"),
        description=_text(entry, "description"),
        award=_units(entry, "award"),
        game_code=_text(entry, "gameCode"),
        image=_text_if_any(entry, "image"),
    )


def _code(entry: dict[str, Any]) -> str:
    code = _text(entry, "code")
    plain = code.isascii() and code.isprintable()
    _check(bool(code) and plain, "code must be made of plain letters and digits")
    return code


def _text(entry: dict[str, Any], key: str) -> str:
    value: Any = entry.get(key)
    _check(isinstance(value, str), f"{key} must be a text")
    _check(len(value.encode()) <= _LONGEST_TEXT, f"{key} is too long")
    return str(value)


def _text_if_any(entry: dict[str, Any], key: str) -> str:
    return _text(entry, key) if key in entry else ""


def _units(entry: dict[str, Any], key: str) -> int:
    value: Any = entry.get(key)
    # Not isinstance: to Python, `true` is also an int.
    right = type(value) is int and 0 <= value <= _MOST_UNITS
    _check(right, f"{key} must be a whole number from 0 to {_MOST_UNITS}")
    return int(value)


def _check(right: bool, problem: str) -> None:
    if not right:
        raise ValueError(problem)
