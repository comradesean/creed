"""The news of the menu as the game gets it. tests/services/test_menu.py has the shipped file."""

import json
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from consoles import Console, Lobby

from acb.formats.news_file import NewsFile
from acb.messages import Moment
from acb.messages.common import ResultRange
from acb.messages.news import (
    GetChannelsByTypes,
    GetChannelsByTypesReply,
    GetNewsHeaders,
    GetNewsHeadersReply,
    GetNewsMessages,
    GetNewsMessagesReply,
    GetNumberOfNews,
    GetNumberOfNewsReply,
    NewsHeader,
    NewsMessage,
    NewsRecipient,
)
from acb.prudp import FRAGMENT_SIZE
from acb.rmc import RequestEnvelope

NOW = datetime(2026, 8, 24, 12, tzinfo=UTC)
THREE = (
    {"title": "First", "body": "First body", "date": "2026-08-23 14:30"},
    {"title": "Second"},
    {"title": "Third", "body": "Third body", "link": "Third link"},
)


@pytest.fixture
def path(lobby: Lobby, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The news file of the lobby, with three items."""
    monkeypatch.setattr(time, "time", NOW.timestamp)
    path = tmp_path / "news.json"
    write(path, *THREE)
    lobby.serve(news=NewsFile(path))
    return path


def write(path: Path, *items: Any) -> None:
    path.write_text(json.dumps({"version": 1, "items": items}), encoding="utf-8")


def count(console: Console, recipient: int = 2, kind: int = 2) -> int:
    request = GetNumberOfNews(recipient=NewsRecipient(id=recipient, recipient_type=kind))
    return console.ask(request, GetNumberOfNewsReply).count


def headers(
    console: Console, offset: int = 0, size: int = 10, recipient: int = 2, kind: int = 2
) -> list[NewsHeader]:
    request = GetNewsHeaders(
        recipient=NewsRecipient(id=recipient, recipient_type=kind),
        range=ResultRange(offset=offset, size=size),
    )
    return console.ask(request, GetNewsHeadersReply).headers


def messages(console: Console, *ids: int) -> list[NewsMessage]:
    return console.ask(GetNewsMessages(ids=list(ids)), GetNewsMessagesReply).messages


def test_every_item_with_its_own_texts_and_date(lobby: Lobby, path: Path) -> None:
    assert count(lobby.host) == 3
    found = headers(lobby.host)
    no_link = "This server publishes no news link."
    assert [(each.id, each.text, each.link) for each in found] == [
        (1, "First", no_link),
        (2, "Second", no_link),
        (3, "Third", "Third link"),
    ]
    authored = Moment.from_datetime(datetime(2026, 8, 23, 14, 30, tzinfo=UTC))
    a_day_ago = Moment.from_datetime(NOW - timedelta(days=1))
    assert [each.published for each in found] == [authored, a_day_ago, a_day_ago]
    bodies = messages(lobby.host, 1, 2, 3)
    assert [each.body for each in bodies] == ["First body", "Second", "Third body"]
    for header, message in zip(found, bodies, strict=True):
        shared = {field.name: getattr(header, field.name) for field in NewsHeader.fields()}
        assert message == NewsMessage(**shared, body=message.body)


def test_texts_go_out_as_utf_8(lobby: Lobby, path: Path) -> None:
    write(path, {"title": "Été – 1", "body": "“Σ”", "link": "→"})
    [header] = headers(lobby.host)
    [message] = messages(lobby.host, 1)
    sent = [text.encode("latin-1").decode() for text in (header.text, header.link, message.body)]
    assert sent == ["Été – 1", "→", "“Σ”"]


def test_a_page_keeps_the_ids(lobby: Lobby, path: Path) -> None:
    assert [each.id for each in headers(lobby.host, 1, 1)] == [2]
    assert [each.id for each in headers(lobby.host, 1, 0xFFFFFFFF)] == [2, 3]
    assert headers(lobby.host, 0, 0) == []
    assert headers(lobby.host, 3, 1) == []
    assert headers(lobby.host, 0xFFFFFFFF, 0xFFFFFFFF) == []


def test_unknown_ids_are_left_out(lobby: Lobby, path: Path) -> None:
    assert [each.id for each in messages(lobby.host, 3, 4, 0, 1, 0xFFFFFFFF, 3)] == [3, 1]
    assert messages(lobby.host, 4) == []
    assert messages(lobby.host) == []


@pytest.mark.parametrize(("recipient", "kind"), [(1, 2), (2, 1), (0, 0)])
def test_nothing_for_another_recipient(lobby: Lobby, path: Path, recipient: int, kind: int) -> None:
    assert count(lobby.host, recipient, kind) == 0
    assert headers(lobby.host, recipient=recipient, kind=kind) == []


def test_every_call_reads_the_file_again(lobby: Lobby, path: Path) -> None:
    assert count(lobby.host) == 3
    write(path, {"title": "Fourth"})
    assert [each.text for each in headers(lobby.host)] == ["Fourth"]
    write(path, {"title": "Fifth!"})
    assert [each.body for each in messages(lobby.host, 1)] == ["Fifth!"]
    write(path, {"title": "Sixth"}, {"title": "Seventh"})
    assert count(lobby.host) == 2


def test_an_empty_list_clears_the_news(lobby: Lobby, path: Path) -> None:
    assert count(lobby.host) == 3
    write(path)
    assert count(lobby.host) == 0
    assert headers(lobby.host) == []
    assert messages(lobby.host, 1) == []


def test_without_a_file_there_is_no_news(lobby: Lobby, tmp_path: Path) -> None:
    lobby.serve(news=NewsFile(tmp_path / "news.json"))
    assert count(lobby.host) == 0
    assert headers(lobby.host) == []
    assert messages(lobby.host, 1) == []


def test_the_largest_reply_fits_in_one_packet(lobby: Lobby, path: Path) -> None:
    write(path, {"title": "a", "body": "x" * 1000}, *THREE)  # too long, so the news stays
    assert messages(lobby.host, 1) == []  # nothing was read before it
    write(path, {"title": "é", "link": "l", "body": "x" * (945 - 55 - 3)}, *THREE)
    [message] = messages(lobby.host, 1, 2, 3)
    assert len(message.encode()) == 945
    call = RequestEnvelope(0x1F, 3, 9, GetNewsMessages(ids=[1, 2, 3]).encode())
    answer = lobby.dispatcher.answer(call.encode(), lobby.host.caller)
    assert answer is not None
    assert len(answer) == FRAGMENT_SIZE


def test_no_channel_announces_maintenance(lobby: Lobby, path: Path) -> None:
    request = GetChannelsByTypes(types=["Maintenance"], range=ResultRange(offset=0, size=1))
    assert lobby.host.ask(request, GetChannelsByTypesReply).channels == []
