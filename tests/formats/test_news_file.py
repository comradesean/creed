"""The news file: what it may say, what is left out, and what an edit does to a server that runs."""

import json
import logging
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Self

import pytest
from server_log import caught

from acb.formats.news_file import NewsFile, NewsItem

SHIPPED = Path(__file__).parents[2] / "runtime" / "assets" / "news.json"
NOW = datetime(2026, 8, 24, 12, tzinfo=UTC)
NO_LINK = "This server publishes no news link."


@pytest.fixture
def path(tmp_path: Path) -> Path:
    return tmp_path / "news.json"


@pytest.fixture(autouse=True)
def _log_everything(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG, "acb")


@pytest.fixture(autouse=True)
def set_clock(monkeypatch: pytest.MonkeyPatch) -> Callable[[datetime], None]:
    def set_to(now: datetime) -> None:
        monkeypatch.setattr(time, "time", now.timestamp)

    set_to(NOW)
    return set_to


def write(path: Path, *items: Any, **others: Any) -> None:
    content = {"version": 1, "items": items} | others
    path.write_text(json.dumps(content), encoding="utf-8")


def titles(news: NewsFile) -> list[str]:
    return [item.title for item in news.items()]


def left_out(caplog: pytest.LogCaptureFixture) -> list[tuple[Any, Any]]:
    """The items that were left out since the last look, and why."""
    found = caught(caplog, "server.news_item_left_out")
    caplog.clear()
    return [(event.fields["item"], event.fields["reason"]) for event in found]


def unusable(caplog: pytest.LogCaptureFixture) -> list[tuple[Any, Any]]:
    """The problems with the whole file since the last look: how many items stay, and why."""
    found = caught(caplog, "server.news_unusable")
    caplog.clear()
    return [(event.fields["kept"], event.fields["reason"]) for event in found]


# What an item may say


def test_everything_given(path: Path, caplog: pytest.LogCaptureFixture) -> None:
    given = {"title": " Été ", "body": " More\nof it ", "link": " l ", "date": "2026-08-23 14:30"}
    write(path, given, {"title": "Second"})
    when = datetime(2026, 8, 23, 14, 30, tzinfo=UTC)
    assert NewsFile(path).items() == (
        NewsItem("Été", "More\nof it", "l", when),
        NewsItem("Second", "Second", NO_LINK, None),
    )
    assert not left_out(caplog)


@pytest.mark.parametrize("empty", ["", " \n", None])
def test_no_text_is_ever_empty(path: Path, empty: str | None) -> None:
    write(path, {"title": "Title", "body": empty, "link": empty, "date": empty})
    assert NewsFile(path).items() == (NewsItem("Title", "Title", NO_LINK, None),)


def test_unknown_keys_are_ignored(path: Path) -> None:
    write(path, {"title": "Title", "_note": 1}, _readme=["text"])
    assert titles(NewsFile(path)) == ["Title"]


def test_the_shipped_file() -> None:
    news = NewsFile(SHIPPED)
    text = "Welcome to Ubisoft news channel"
    assert news.check() == []
    assert news.items() == (NewsItem(text, text, NO_LINK, None),)


@pytest.mark.parametrize(
    ("written", "when"),
    [
        ("2026-08-23", datetime(2026, 8, 23, tzinfo=UTC)),
        ("2026-08-23 14:30", datetime(2026, 8, 23, 14, 30, tzinfo=UTC)),
        ("2026-08-23T14:30:05Z", datetime(2026, 8, 23, 14, 30, 5, tzinfo=UTC)),
        ("2026-08-23T01:30:05+02:00", datetime(2026, 8, 22, 23, 30, 5, tzinfo=UTC)),
        ("2026-08-23T14:30:05.25-01:00", datetime(2026, 8, 23, 15, 30, 5, 250000, tzinfo=UTC)),
        ("2026-08-24 12:00", NOW),
    ],
)
def test_dates_are_in_utc(path: Path, written: str, when: datetime) -> None:
    write(path, {"title": "Title", "date": written})
    [item] = NewsFile(path).items()
    assert item.date == when
    assert item.date is not None
    assert item.date.tzinfo == UTC


# What is left out


@pytest.mark.parametrize(
    ("item", "names"),
    [
        ({}, "title"),
        ({"title": "  "}, "title"),
        ({"title": None}, "title"),
        ({"title": 5}, "title"),
        ({"title": "\0"}, "title"),
        ({"title": "\ud800"}, "title"),
        ({"title": "Bad", "body": ["text"]}, "body"),
        ({"title": "Bad", "body": "\0text"}, "body"),
        ({"title": "Bad", "link": 5}, "link"),
        ({"title": "Bad", "date": 20260823}, "date"),
        ({"title": "Bad", "date": "23.08.2026"}, "date '23.08.2026'"),
        ({"title": "Bad", "date": "20260823"}, "date"),
        ({"title": "Bad", "date": "2026-02-30"}, "date"),
        ({"title": "Bad", "date": "2026-08-23 25:00"}, "date"),
        ({"title": "Bad", "date": "2026-08-23T14:30:05"}, "date"),
        ({"title": "Bad", "date": "0001-01-01T00:00:00+23:00"}, "date"),
        ({"title": "Bad", "date": "2026-08-24 12:01"}, "future"),
        ("text", "table"),
        (None, "table"),
    ],
)
def test_a_bad_item_is_left_out_and_the_others_kept(
    path: Path, caplog: pytest.LogCaptureFixture, item: Any, names: str
) -> None:
    write(path, {"title": "First"}, item, {"title": "Last"})
    news = NewsFile(path)
    assert titles(news) == ["First", "Last"]
    [(number, reason)] = left_out(caplog)
    assert number == 2
    assert names in reason
    [line] = news.check()
    assert line == f"item 2: {reason}"
    assert "\n" not in line


def cost(item: NewsItem) -> int:
    return 55 + sum(len(text.encode()) for text in (item.title, item.body, item.link))


@pytest.mark.parametrize("letter", ["x", "é"])
def test_the_list_ends_before_the_item_that_does_not_fit(
    path: Path, caplog: pytest.LogCaptureFixture, letter: str
) -> None:
    one = {"title": "1", "body": "1", "link": "1"}
    room = 945 - 58 - 55 - 2
    size = room // len(letter.encode())
    rest = room - size * len(letter.encode())
    write(path, one, {"title": "2", "body": letter * size + "x" * rest, "link": "2"})
    news = NewsFile(path)
    assert sum(cost(item) for item in news.items()) == 945
    assert not left_out(caplog)
    # One byte more, and a small one after it that would have had room.
    write(path, one, {"title": "2", "body": letter * size + "x" * (rest + 1), "link": "2"}, one)
    assert titles(news) == ["1"]
    [(number, reason)] = left_out(caplog)
    assert number == 2
    assert "945" in reason


def test_what_is_left_out_takes_no_room(path: Path, caplog: pytest.LogCaptureFixture) -> None:
    write(path, {"title": "Later", "body": "x" * 800, "date": "2030-01-01"}, {"title": "y" * 400})
    assert titles(NewsFile(path)) == ["y" * 400]
    assert [number for number, _ in left_out(caplog)] == [1]


# The whole file


def nested(path: Path) -> None:
    path.write_text("[" * 60_000, encoding="utf-8")


GOOD = '{"version": 1, "items": [{"title": "Été"}]}'
DAMAGED: list[tuple[str, Callable[[Path], object]]] = [
    ("line 1", lambda path: path.write_bytes(b"")),
    ("line 1", lambda path: path.write_bytes(b'{"version": 1, "items": [{"title": "Cu')),
    ("save it as UTF-8", lambda path: path.write_text(GOOD, encoding="utf-16")),
    ("save it as UTF-8", lambda path: path.write_text(GOOD, encoding="utf-16-le")),
    ("save it as UTF-8", lambda path: path.write_text(GOOD, encoding="utf-16-be")),
    ("save it as UTF-8", lambda path: path.write_text("{}", encoding="utf-16-le")),
    ("save it as UTF-8", lambda path: path.write_text(GOOD, encoding="cp1252")),
    ("table", lambda path: path.write_bytes(b"[]")),
    ("version", lambda path: path.write_bytes(b'{"items": []}')),
    ("version", lambda path: write(path, version=2)),
    ("version", lambda path: write(path, version=True)),
    ("items", lambda path: path.write_bytes(b'{"version": 1}')),
    ("items", lambda path: write(path, items={"title": "Title"})),
    ("items", lambda path: write(path, items=None)),
    ("deep", nested),
    ("larger", lambda path: write(path, {"title": "Title"}, _readme="x" * 70_000)),
]


@pytest.mark.parametrize(("names", "damage"), DAMAGED)
def test_a_damaged_file(
    path: Path, caplog: pytest.LogCaptureFixture, names: str, damage: Callable[[Path], object]
) -> None:
    damage(path)
    with pytest.raises(ValueError, match=names):
        NewsFile(path).check()
    write(path, {"title": "Good"})
    news = NewsFile(path)
    assert titles(news) == ["Good"]
    damage(path)
    assert titles(news) == ["Good"]
    [(kept, reason)] = unusable(caplog)
    assert kept == 1
    assert names in reason


def test_no_more_than_the_limit_is_read(path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    write(path, _readme="x" * 1_000_000)
    sizes: list[int] = []
    real = Path.open

    def watched(self: Path, *args: Any, **kwargs: Any) -> Any:
        file = real(self, *args, **kwargs)
        read = file.read

        class Watched:
            def __enter__(self) -> Self:
                return self

            def __exit__(self, *_: object) -> None:
                file.close()

            def read(self, size: int = -1) -> bytes:
                data: bytes = read(size)
                sizes.append(len(data))
                return data

        return Watched()

    monkeypatch.setattr(Path, "open", watched)
    with pytest.raises(ValueError, match="larger"):
        NewsFile(path).check()
    assert sum(sizes) < 100_000
    assert sizes


def test_a_byte_order_mark_is_allowed(path: Path) -> None:
    write(path, {"title": "Title"})
    path.write_bytes(b"\xef\xbb\xbf" + path.read_bytes())
    assert titles(NewsFile(path)) == ["Title"]


def test_a_missing_file_is_no_news_until_it_appears(
    path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    news = NewsFile(path)
    with pytest.raises(FileNotFoundError):
        news.check()
    assert news.items() == news.items() == ()
    assert [kept for kept, _ in unusable(caplog)] == [0]
    write(path, {"title": "New"})
    assert titles(news) == ["New"]


def test_a_folder_in_its_place(path: Path, caplog: pytest.LogCaptureFixture) -> None:
    path.mkdir()
    with pytest.raises(OSError):
        NewsFile(path).check()
    assert NewsFile(path).items() == ()
    assert len(unusable(caplog)) == 1


def test_an_empty_list_is_no_problem_at_the_start(
    path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    write(path)
    news = NewsFile(path)
    assert news.check() == []
    assert news.items() == ()
    assert not caught(caplog)


# While the server runs


def test_an_edit_of_the_same_length_is_seen(path: Path, caplog: pytest.LogCaptureFixture) -> None:
    write(path, {"title": "Before"})
    news = NewsFile(path)
    assert titles(news) == ["Before"]
    write(path, {"title": "After!"})
    assert titles(news) == ["After!"]
    assert titles(news) == ["After!"]
    changes = caught(caplog, "server.news_changed")
    assert [event.fields["count"] for event in changes] == [1, 1]


def test_an_edit_that_breaks_the_file_keeps_the_news(
    path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    write(path, {"title": "Good"}, {"title": "Too"})
    news = NewsFile(path)
    news.items()
    good = path.read_bytes()
    for _ in range(2):  # told again once it was repaired
        path.write_bytes(good[:30])
        for _ in range(3):
            assert titles(news) == ["Good", "Too"]
        [(kept, reason)] = unusable(caplog)
        assert kept == 2
        assert "line 1" in reason
        path.write_bytes(good)
        assert titles(news) == ["Good", "Too"]
        assert not unusable(caplog)


def test_another_problem_is_told_too(path: Path, caplog: pytest.LogCaptureFixture) -> None:
    write(path, {"title": "Good"})
    news = NewsFile(path)
    news.items()
    path.write_bytes(b"{")
    news.items()
    path.unlink()
    for _ in range(3):
        assert titles(news) == ["Good"]
    assert len(unusable(caplog)) == 2


def test_an_empty_list_clears_the_news(path: Path, caplog: pytest.LogCaptureFixture) -> None:
    write(path, {"title": "Good"})
    news = NewsFile(path)
    news.items()
    path.write_bytes(b"{")
    news.items()
    caplog.clear()
    write(path)
    assert news.items() == news.items() == ()
    [cleared] = caught(caplog)
    assert (cleared.name, cleared.fields["count"]) == ("server.news_changed", 0)
    caplog.clear()
    # It is the last good state now, and what was told before is told again.
    path.write_bytes(b"{")
    assert news.items() == ()
    assert [kept for kept, _ in unusable(caplog)] == [0]
    write(path, {"title": ""})
    assert news.items() == ()


@pytest.mark.parametrize(
    "items",
    [[{"title": ""}], [{"title": "x" * 1000}], [{"title": "Later", "date": "2030-01-01"}]],
)
def test_a_file_without_a_valid_item_keeps_the_news(
    path: Path, caplog: pytest.LogCaptureFixture, items: list[Any]
) -> None:
    write(path, {"title": "Good"})
    news = NewsFile(path)
    news.items()
    caplog.clear()
    write(path, *items)
    for _ in range(3):
        assert titles(news) == ["Good"]
    assert len(caught(caplog, "server.news_item_left_out")) == len(items)
    [(kept, reason)] = unusable(caplog)
    assert kept == 1
    assert '"items": []' in reason


def test_problems_that_take_turns_are_told_once_each(
    path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    write(path, {"title": "Good"})
    news = NewsFile(path)
    news.items()
    for _ in range(3):
        path.write_bytes(b"{")
        news.items()
        path.unlink()
        news.items()
        write(path, {"title": ""})
        news.items()
    assert len(unusable(caplog)) == 3
    write(path, {"title": "Good"})
    news.items()
    path.unlink()
    news.items()
    assert len(unusable(caplog)) == 1


def test_problems_are_not_remembered_without_end(
    path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    news = NewsFile(path)
    for length in [*range(100), 0]:
        path.write_bytes(b"[" + b" " * length)  # each names another place
        news.items()
    assert len(unusable(caplog)) == 101


def test_an_item_left_out_is_told_once_until_it_was_repaired(
    path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    news = NewsFile(path)
    for _ in range(2):
        write(path, {"title": "Good"}, {"title": ""})
        for _ in range(3):
            assert titles(news) == ["Good"]
        assert len(left_out(caplog)) == 1
        # Another edit that leaves the problem as it was, and a moment without the file.
        write(path, {"title": "Else"}, {"title": ""})
        assert titles(news) == ["Else"]
        path.unlink()
        news.items()
        write(path, {"title": "Good"}, {"title": ""})
        assert titles(news) == ["Good"]
        assert not left_out(caplog)
        write(path, {"title": "Good"}, {"title": "Repaired"})
        assert titles(news) == ["Good", "Repaired"]


def test_an_item_appears_when_its_time_has_come(
    path: Path, caplog: pytest.LogCaptureFixture, set_clock: Callable[[datetime], None]
) -> None:
    write(path, {"title": "Now"}, {"title": "Later", "date": "2026-08-25"})
    news = NewsFile(path)
    assert titles(news) == ["Now"]
    set_clock(datetime(2026, 8, 24, 23, 59, 59, tzinfo=UTC))
    assert titles(news) == ["Now"]
    assert len(left_out(caplog)) == 1
    set_clock(datetime(2026, 8, 25, tzinfo=UTC))
    assert titles(news) == ["Now", "Later"]
    assert not left_out(caplog)


def test_a_file_is_parsed_once_for_each_edit(path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    write(path, {"title": "Title"})
    news = NewsFile(path)
    news.items()

    def refuse(*_: object, **__: object) -> None:
        raise AssertionError("parsed again")

    monkeypatch.setattr(json, "loads", refuse)
    assert titles(news) == ["Title"]
