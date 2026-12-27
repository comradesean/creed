"""The overlay's files, and what is refused on the way to them."""

import logging
import os
import socket
import threading
import tracemalloc
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from http_client import ask
from links import link
from server_log import caught

from acb.log import Event
from acb.web import ContentFolder, HttpListener, OverlayEvents, Response, WebRequest

BASE = "/u/Uplay/"
ENGLISH = "UPlay10/Localized/en-us.xml"
NEEDED = [
    "Packages/1.0.1/Main.pkg",
    "Packages/1.0.1/Main.pkz.cpf",
    ENGLISH,
    "Games/Common/iconList.xml",
]


@pytest.fixture
def folder(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> Path:
    """With a file outside that nobody may get."""
    caplog.set_level(logging.DEBUG)
    (tmp_path / "x").write_bytes(b"secret")
    folder = tmp_path / "content"
    folder.mkdir()
    return folder


@pytest.fixture
def events() -> OverlayEvents:
    """One for several calls of `get` whose events are counted together."""
    return OverlayEvents()


@pytest.fixture
def server(folder: Path) -> Iterator[HttpListener]:
    server = HttpListener("127.0.0.1", 0, {BASE: ContentFolder(folder, OverlayEvents()).answer})
    server.start()
    yield server
    server.stop()


def put(folder: Path, name: str, data: bytes = b"invented") -> None:
    path = folder / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def get(
    folder: Path, name: str, method: str = "GET", events: OverlayEvents | None = None
) -> Response:
    content = ContentFolder(folder, events or OverlayEvents())
    return content.answer(WebRequest(method, BASE + name, {}))


def missing_events(caplog: pytest.LogCaptureFixture) -> list[Event]:
    return caught(caplog, "overlay.content_missing")


def missing_levels(caplog: pytest.LogCaptureFixture) -> list[int]:
    return [
        record.levelno
        for record in caplog.records
        if isinstance(record.msg, Event) and record.msg.name == "overlay.content_missing"
    ]


@pytest.mark.parametrize(
    ("name", "content_type"),
    [
        (ENGLISH, "text/xml"),
        ("Packages/1.0.1/Main.pkg", "text/xml"),
        ("Packages/1.0.1/Main.pkz.cpf", "application/octet-stream"),
        ("Games/ACB/one.jpg", "image/jpeg"),
        ("Games/ACB/one.JPG", "image/jpeg"),
        ("Games/ACB/one.png", "image/png"),
        ("Games/ACB/one.bik", "application/octet-stream"),
        ("Games/ACB/one", "application/octet-stream"),
    ],
)
def test_a_file_is_served_with_its_type(
    server: HttpListener, folder: Path, name: str, content_type: str
) -> None:
    data = bytes(range(256)) * 300
    put(folder, name, data)
    assert ask(server, BASE + name) == (200, content_type, data)


@pytest.mark.parametrize(
    "path",
    [
        "",
        "../x",
        "%2e%2e/x",
        "a/../../x",
        "a/%2e%2e/x",
        "a\\..\\x",
        "..%5cx",
        "./x",
        "a/./x",
        "C:/x",
        "C:x",
        "x::$DATA",
        "/x",
        "//x",
        "a//x",
        "a/",
        "x%00.xml",
        "x%0a",
        "x.",
        "x%20",
        "a./x",
        "a%20/x",
        ".../x",
        "NUL",
        "NUL.xml",
        "nul.tar.gz",
        "NUL%20.xml",
        "a/con.jpg",
        "aux/x",
        "COM1.xml",
        "lpt9",
        "COM%C2%B9.xml",
        "CONIN$",
    ],
)
def test_a_path_out_of_the_folder_is_refused(
    server: HttpListener, folder: Path, caplog: pytest.LogCaptureFixture, path: str
) -> None:
    put(folder, "x")
    put(folder, "a/x")
    status, _, body = ask(server, BASE + path)
    assert (status, body) == (400, b"")
    assert missing_events(caplog) == []


@pytest.mark.parametrize("name", ["NULL.xml", "console.jpg", "COM12", "..x", "a.b.c", "x y"])
def test_a_name_that_only_looks_like_a_refused_one_is_served(folder: Path, name: str) -> None:
    put(folder, name)
    assert get(folder, name).body == b"invented"


def test_a_link_out_of_the_folder_is_refused(folder: Path) -> None:
    outside = folder.parent / "outside"
    put(outside, "x", b"secret")
    link(folder / "a", outside)
    answer = get(folder, "a/x")
    assert (answer.status, answer.body) == (400, b"")


def test_a_link_within_the_folder_is_followed(folder: Path) -> None:
    put(folder, "a/x")
    link(folder / "b", folder / "a")
    assert get(folder, "b/x").body == b"invented"


def test_the_folder_itself_may_be_a_link(folder: Path) -> None:
    put(folder, "a/x")
    link(folder.parent / "other", folder)
    assert get(folder.parent / "other", "a/x").body == b"invented"


@pytest.mark.parametrize("name", ["Main.pkg", "a/../x"])
def test_only_get_is_answered(folder: Path, name: str) -> None:
    put(folder, "Main.pkg")
    answer = get(folder, name, "POST")
    assert (answer.status, answer.body, answer.headers) == (405, b"", {"Allow": "GET"})


def test_another_language_gets_the_english_texts(
    folder: Path, caplog: pytest.LogCaptureFixture
) -> None:
    put(folder, ENGLISH, b"<english/>")
    put(folder, "UPlay10/Localized/de-de.xml", b"<german/>")
    answer = get(folder, "UPlay10/Localized/fr-fr.xml")
    assert (answer.status, answer.body) == (200, b"<english/>")
    assert answer.headers["Content-Type"] == "text/xml"
    assert get(folder, "UPlay10/Localized/de-de.xml").body == b"<german/>"
    assert missing_events(caplog) == []
    for name in ("UPlay10/Localized/fr.jpg", "UPlay10/Localized/a/fr.xml", "UPlay10/fr.xml"):
        assert get(folder, name).status == 404


def test_without_the_english_texts_no_language_is_found(
    folder: Path, caplog: pytest.LogCaptureFixture
) -> None:
    assert get(folder, "UPlay10/Localized/fr-fr.xml").status == 404
    [event] = missing_events(caplog)
    assert event.fields["file"] == ENGLISH


def test_a_missing_file_is_told(folder: Path, caplog: pytest.LogCaptureFixture) -> None:
    put(folder, "a/x")
    for name in ("Games/ACB/one.jpg", "a", "x" * 300):
        answer = get(folder, name)
        assert (answer.status, answer.body) == (404, b"")
    found = missing_events(caplog)
    assert [event.fields["file"] for event in found] == ["Games/ACB/one.jpg", "a", "x" * 100]
    assert set(missing_levels(caplog)) == {logging.WARNING}


def test_the_name_is_logged_only_up_to_an_odd_character(
    folder: Path, caplog: pytest.LogCaptureFixture
) -> None:
    get(folder, "Games/one?token=invented")
    get(folder, "?token=invented")
    assert [event.fields["file"] for event in missing_events(caplog)] == ["Games/one", "?"]


def test_without_its_folder_every_file_is_missing(folder: Path) -> None:
    content = ContentFolder(folder / "nothing", OverlayEvents())
    assert content.answer(WebRequest("GET", BASE + "Packages/1.0.1/Main.pkg", {})).status == 404
    put(folder / "nothing", "x")  # it may come later
    assert content.answer(WebRequest("GET", BASE + "x", {})).status == 200


def test_what_is_normally_missing_is_no_warning(
    folder: Path, events: OverlayEvents, caplog: pytest.LogCaptureFixture
) -> None:
    for _ in range(30):
        assert get(folder, "Games/ACB/rewards/reward1.bik", events=events).status == 404
    assert set(missing_levels(caplog)) == {logging.DEBUG}
    get(folder, "Games/ACB/one.jpg", events=events)  # which they do not hide
    assert missing_levels(caplog)[-1] == logging.WARNING


def test_a_flood_of_missing_files_is_counted(
    folder: Path, events: OverlayEvents, caplog: pytest.LogCaptureFixture
) -> None:
    for number in range(25):
        get(folder, f"{number}.jpg", events=events)
    assert len(missing_events(caplog)) == 20
    events.close()
    [event] = caught(caplog, "overlay.events_left_out")
    assert (event.fields["kind"], event.fields["count"]) == ("overlay.content_missing", 5)


def test_left_out_events_of_what_is_normally_missing_are_no_warning(
    folder: Path, events: OverlayEvents, caplog: pytest.LogCaptureFixture
) -> None:
    for number in range(25):
        get(folder, f"{number}.bik", events=events)
    events.close()
    [record] = [r for r in caplog.records if r.msg.name == "overlay.events_left_out"]
    assert record.levelno == logging.DEBUG
    assert dict(record.msg.fields) == {"kind": "overlay.content_missing", "count": 5}


def test_a_file_that_is_too_large_is_not_read(
    folder: Path, caplog: pytest.LogCaptureFixture
) -> None:
    put(folder, "Packages/1.0.1/Main.pkg")
    with (folder / "Packages/1.0.1/Main.pkg").open("r+b") as file:
        file.truncate(64 * 1024 * 1024 + 1)
    assert get(folder, "Packages/1.0.1/Main.pkg").status == 404
    assert len(missing_events(caplog)) == 1
    assert "Packages/1.0.1/Main.pkg" in ContentFolder(folder, OverlayEvents()).missing()


@pytest.mark.parametrize("method", ["GET", "POST"])
@pytest.mark.parametrize(
    "path",
    [
        "Facade.svc/REST/XML/UplayUserId/PS3/ACB/en-US/",
        "/REST/XML/x",
        # As the overlay asks if it got no address at all.
        "Packages/1.0.1/XML/UplayUserId/PS3/ACB/en-US/",
        "XML/UplayUserId/Profile",
    ],
)
def test_a_service_call_is_told_as_such(
    folder: Path, caplog: pytest.LogCaptureFixture, path: str, method: str
) -> None:
    answer = get(folder, path, method)
    assert (answer.status, answer.body) == (404, b"")
    [event] = caught(caplog)
    assert (event.name, event.fields["method"]) == ("overlay.unknown_call", method)


def test_missing_names_what_the_overlay_needs(
    folder: Path, caplog: pytest.LogCaptureFixture
) -> None:
    content = ContentFolder(folder, OverlayEvents())
    images = ["Games/ACB/one.jpg", "Games/ACB/two.jpg", "Games/ACB/one.jpg", "../x"]
    assert content.missing() == NEEDED
    assert content.missing(images) == [*NEEDED, "Games/ACB/one.jpg", "Games/ACB/two.jpg", "../x"]
    put(folder, "Packages/1.0.1/Main.pkg")
    put(folder, "UPlay10/Localized/de-de.xml")
    put(folder, "Games/ACB/two.jpg")
    assert content.missing(images) == [*NEEDED[1:], "Games/ACB/one.jpg", "../x"]
    for name in NEEDED:
        put(folder, name)
    assert content.missing() == []
    assert caught(caplog) == []


# One copy for all


@pytest.fixture
def opened(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The names of the files that were opened."""
    names: list[str] = []
    original = Path.open

    def recorded(self: Path, *arguments: Any, **options: Any) -> Any:
        names.append(self.name)
        return original(self, *arguments, **options)

    monkeypatch.setattr(Path, "open", recorded)
    return names


def ask_for(content: ContentFolder, name: str) -> Response:
    return content.answer(WebRequest("GET", BASE + name, {}))


def test_slow_readers_share_one_copy(server: HttpListener, folder: Path) -> None:
    large = 2_000_000
    put(folder, "large.jpg", bytes(large))
    answer = server._server.routes[BASE]
    bodies: list[bytes] = []

    def recorded(request: WebRequest) -> Response:
        response = answer(request)
        bodies.append(response.body)
        return response

    server._server.routes = {BASE: recorded}
    clients = [socket.socket() for _ in range(32)]
    tracemalloc.start()
    try:
        for client in clients:
            client.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
            client.settimeout(5)
            client.connect(("127.0.0.1", server.port))
            client.sendall(f"GET {BASE}large.jpg HTTP/1.1\r\n\r\n".encode())
        for client in clients:
            assert client.recv(1000)
        now, _ = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
        for client in clients:
            client.close()
    assert len(bodies) == 32
    assert all(body is bodies[0] for body in bodies)
    assert now < 3 * large  # with the first piece of each answer, which is 64 KB


@pytest.mark.parametrize("size", [1000, 9_000_000])
def test_who_asks_at_the_same_time_gets_one_copy(
    folder: Path, monkeypatch: pytest.MonkeyPatch, size: int
) -> None:
    """The first is still reading when the others come."""
    put(folder, "one.jpg", bytes(size))
    content = ContentFolder(folder, OverlayEvents())
    begun, go_on = threading.Event(), threading.Event()
    original = Path.open
    opened: list[Path] = []

    def slowly(self: Path, *arguments: Any, **options: Any) -> Any:
        opened.append(self)
        begun.set()
        assert go_on.wait(10)
        return original(self, *arguments, **options)

    monkeypatch.setattr(Path, "open", slowly)
    answers: list[Response] = []
    threads = [
        threading.Thread(target=lambda: answers.append(ask_for(content, "one.jpg")))
        for _ in range(8)
    ]
    for thread in threads:
        thread.start()
    assert begun.wait(10)
    go_on.set()
    for thread in threads:
        thread.join(10)
    assert len(answers) == 8
    assert all(each.body is answers[0].body for each in answers)
    assert len(opened) == 1


def test_a_replaced_file_is_read_anew(folder: Path, opened: list[str]) -> None:
    content = ContentFolder(folder, OverlayEvents())
    put(folder, "one.jpg", b"first")
    os.utime(folder / "one.jpg", ns=(10**18, 10**18))
    opened.clear()
    first = ask_for(content, "one.jpg")
    assert first.body == b"first"
    assert ask_for(content, "one.jpg").body is first.body
    assert opened == ["one.jpg"]
    put(folder, "one.jpg", b"other")
    os.utime(folder / "one.jpg", ns=(10**18, 10**18 + 1000))
    assert ask_for(content, "one.jpg").body == b"other"
    put(folder, "one.jpg", b"longer")
    os.utime(folder / "one.jpg", ns=(10**18, 10**18 + 1000))
    assert ask_for(content, "one.jpg").body == b"longer"
    (folder / "one.jpg").unlink()
    assert ask_for(content, "one.jpg").status == 404


def test_a_file_that_changes_while_it_is_read_does_not_stay(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    put(folder, "one.jpg", b"first")
    content = ContentFolder(folder, OverlayEvents())
    original = Path.open

    def replaced(self: Path, *arguments: Any, **options: Any) -> Any:
        with original(self, "wb") as file:
            file.write(b"the second")
        return original(self, *arguments, **options)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "open", replaced)
        answer = ask_for(content, "one.jpg")
    assert answer.body == b"the second"
    assert not content._copies._kept
    assert not content._copies._in_use


def test_large_files_do_not_stay(folder: Path, opened: list[str]) -> None:
    content = ContentFolder(folder, OverlayEvents())
    put(folder, "large.jpg", bytes(9_000_000))
    opened.clear()
    answer = ask_for(content, "large.jpg")
    assert len(answer.body) == 9_000_000
    assert ask_for(content, "large.jpg").body is answer.body  # while somebody has it
    assert opened == ["large.jpg"]
    del answer
    assert not content._copies._in_use
    assert not content._copies._kept


def test_only_the_last_8_mb_stay(folder: Path, opened: list[str]) -> None:
    content = ContentFolder(folder, OverlayEvents())
    for name in "abc":
        put(folder, name, bytes(3_000_000))
    opened.clear()
    for name in "ab", "a", "c", "ac", "b":  # c takes the place of b, which was not asked for last
        for each in name:
            assert len(ask_for(content, each).body) == 3_000_000
    assert opened == ["a", "b", "c", "b"]
    assert sum(file.size for file in content._copies._kept) == 6_000_000


def test_a_file_that_cannot_be_read_is_tried_again(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(self: Path, *arguments: Any, **options: Any) -> Any:
        raise PermissionError

    put(folder, "one.jpg")
    content = ContentFolder(folder, OverlayEvents())
    with monkeypatch.context() as patch:
        patch.setattr(Path, "open", fail)
        assert ask_for(content, "one.jpg").status == 404
    assert ask_for(content, "one.jpg").body == b"invented"


def test_a_link_is_checked_although_there_is_a_copy(folder: Path) -> None:
    content = ContentFolder(folder, OverlayEvents())
    put(folder, "a/x")
    link(folder / "b", folder / "a")
    assert ask_for(content, "b/x").status == 200
    (folder / "b").rmdir() if os.name == "nt" else (folder / "b").unlink()
    link(folder / "b", folder.parent)
    assert ask_for(content, "b/x").status == 400
