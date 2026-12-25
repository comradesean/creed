"""The file with the news of the menu, which the owner may edit while the server runs."""

import json
import re
import time
from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from acb.log import EventLog

_log = EventLog("server")

_VERSION = 1
_LARGEST_FILE = 64 * 1024  # bytes. Far more than can be shown, for notes of the owner
_MOST_TOLD = 20  # problems of the whole file that are remembered; an edit can make any number
_NO_LINK = "This server publishes no news link."

# A reply longer than one packet has hung the game's loading screen. This is what one has for the
# items: 963 bytes without the header of the reply (14) and the length of the list (4).
_ROOM = 945
# What an item needs besides its texts: seven numbers and a date (36 bytes), the name "Ubisoft",
# and for each of its four strings the length and the closing zero (3).
_ITEM_SIZE = 55

_DATE = re.compile(
    r"\d{4}-\d\d-\d\d( \d\d:\d\d|T\d\d:\d\d:\d\d(\.\d+)?(Z|[+-]\d\d:\d\d))?", re.ASCII
)


@dataclass(frozen=True)
class NewsItem:
    """No text is empty: an empty string has crashed a console."""

    title: str
    body: str
    link: str
    date: datetime | None  # in UTC


@dataclass(frozen=True)
class _Problem:
    """Why an item is left out."""

    item: int  # its place in the file, from 1
    reason: str


class NewsFile:
    """The items of a file as it is now, or as it last was when it could be used."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._items: tuple[NewsItem, ...] = ()
        # What the file held when it was last read, and what that gave: why it is damaged, or each
        # item, with what is wrong with it in its place.
        self._data: bytes | None = None
        self._damage = ""
        self._found: tuple[NewsItem | str, ...] = ()
        # The problems that are in the log and were not repaired since.
        self._told: set[_Problem] = set()
        self._told_unusable: deque[str] = deque(maxlen=_MOST_TOLD)

    def check(self) -> list[str]:
        """What is wrong with single items, one line each. Changes and logs nothing.

        Raises `OSError` if the file cannot be read and `ValueError` if it is damaged.
        """
        _, problems = _choose(_parse(self._read()))
        return [f"item {problem.item}: {problem.reason}" for problem in problems]

    def items(self) -> tuple[NewsItem, ...]:
        """What to show now, in the order of the file.

        Reads the file each time and compares its contents: an edit can leave the size and the
        time of a file as they were. A file that cannot be used changes nothing. It may be half
        written, as an editor can save in two steps. Only an empty list takes the news away.
        """
        try:
            found = self._entries()
        except FileNotFoundError:
            self._keep("it is not there")
        except (OSError, ValueError) as error:
            self._keep((isinstance(error, OSError) and error.strerror) or str(error))
        else:
            self._take(found)
        return self._items

    def _read(self) -> bytes:
        with self._path.open("rb") as file:
            data = file.read(_LARGEST_FILE + 1)
        _check(len(data) <= _LARGEST_FILE, f"it is larger than {_LARGEST_FILE} bytes")
        return data

    def _entries(self) -> tuple[NewsItem | str, ...]:
        data = self._read()
        if data != self._data:
            self._data = data
            self._damage = ""
            try:
                self._found = _parse(data)
            except ValueError as error:
                self._damage = str(error)
        _check(not self._damage, self._damage)
        return self._found

    def _take(self, found: Sequence[NewsItem | str]) -> None:
        items, problems = _choose(found)
        for problem in problems:
            if problem not in self._told:
                _log.warning(
                    "server.news_item_left_out",
                    "item {item} of the news in {file} is left out: {reason}",
                    file=str(self._path),
                    item=problem.item,
                    reason=problem.reason,
                )
        self._told = set(problems)
        if found and not items:
            if self._items:
                self._keep('none of its items can be shown; "items": [] would clear the news')
            return
        self._told_unusable.clear()
        if items != self._items:
            self._items = items
            _log.info(
                "server.news_changed",
                "the menu now shows {count} news items, from {file}",
                file=str(self._path),
                count=len(items),
            )

    def _keep(self, reason: str) -> None:
        if reason in self._told_unusable:
            return
        self._told_unusable.append(reason)
        _log.warning(
            "server.news_unusable",
            "the news file {file} cannot be used ({reason}), so the menu keeps the {kept} news "
            "items it had",
            file=str(self._path),
            kept=len(self._items),
            reason=reason,
        )


def _choose(found: Sequence[NewsItem | str]) -> tuple[tuple[NewsItem, ...], list[_Problem]]:
    """The items to show now, and why the others are left out."""
    now = datetime.fromtimestamp(time.time(), UTC)
    items: list[NewsItem] = []
    problems = []
    room = _ROOM
    for number, item in enumerate(found, 1):
        if isinstance(item, str):
            problems.append(_Problem(number, item))
            continue
        if item.date is not None and item.date > now:
            # The game may hide it, and then nobody could tell why.
            when = f"{item.date:%Y-%m-%d %H:%M} UTC"
            problems.append(_Problem(number, f"its date is in the future, and it waits for {when}"))
            continue
        room -= _ITEM_SIZE + sum(len(text.encode()) for text in (item.title, item.body, item.link))
        if room < 0:
            reason = f"all items together may need {_ROOM} bytes, so the list ends before it"
            problems.append(_Problem(number, reason))
            break
        items.append(item)
    return tuple(items), problems


def _parse(data: bytes) -> tuple[NewsItem | str, ...]:
    """Each item, or what is wrong with it. Raises `ValueError` for a file that is damaged."""
    # UTF-16 without a mark at its start can be valid UTF-8, with a zero in each letter.
    encoding = "it is not in UTF-8: save it as UTF-8"
    _check(b"\0" not in data, encoding)
    try:
        content = json.loads(data.decode("utf-8-sig"))
    except UnicodeDecodeError:
        raise ValueError(encoding) from None
    except RecursionError:
        raise ValueError("its lists or tables are nested too deep") from None
    _check(isinstance(content, dict), "it must be a table with version and items")
    version = content.get("version")
    # Not only ==: to Python, `true` is also 1.
    _check(type(version) is int and version == _VERSION, f"version must be {_VERSION}")
    _check(isinstance(content.get("items"), list), "items must be a list")
    return tuple(_item_or_problem(entry) for entry in content["items"])


def _item_or_problem(entry: Any) -> NewsItem | str:
    try:
        _check(isinstance(entry, dict), "it must be a table")
        title = _text(entry, "title")
        _check(bool(title), "it has no title")
        body = _text(entry, "body") or title
        return NewsItem(title, body, _text(entry, "link") or _NO_LINK, _date(entry))
    except ValueError as error:
        return str(error)


def _text(entry: dict[str, Any], key: str) -> str:
    """Without the spaces around it. Empty if it is left out."""
    value = entry.get(key)
    if value is None:
        return ""
    _check(isinstance(value, str), f"{key} must be a text")
    # The game's strings end at a zero, so one in the first place would make an empty text.
    good = "\0" not in value and not any("\ud800" <= letter <= "\udfff" for letter in value)
    _check(good, f"{key} has a character that cannot be sent")
    return str(value).strip()


def _date(entry: dict[str, Any]) -> datetime | None:
    text = _text(entry, "date")
    if not text:
        return None
    try:
        _check(bool(_DATE.fullmatch(text)), "")
        when = datetime.fromisoformat(text)
        return when.astimezone(UTC) if when.tzinfo else when.replace(tzinfo=UTC)
    except (ValueError, OverflowError):  # the latter for one that is before the year 1 in UTC
        raise ValueError(
            f"the date {text[:40]!r} is not like 2026-08-23, 2026-08-23 14:30 or "
            "2026-08-23T14:30:00Z"
        ) from None


def _check(right: bool, problem: str) -> None:
    if not right:
        raise ValueError(problem)
