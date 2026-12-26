"""The listener over real HTTP, on loopback, and what the log says of it."""

import errno
import logging
import socket
import sys
import threading
import time
import tracemalloc
from collections.abc import Buffer, Callable, Iterator
from contextlib import closing
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from types import SimpleNamespace

import pytest
from http_client import ask, rest, send
from server_log import caught

from acb.log import Event, Who, label
from acb.web import PATH as CONFIG
from acb.web import HttpListener, Response, WebRequest, listener, online_config_route
from acb.web.on_loop import LoopBusy

PATH = "/page"
BODY = b"the page"
TICKET = "aW52ZW50ZWQgdGlja2V0"
TOKEN = "invented-token_of_testplayer1"


def page(request: WebRequest) -> Response:
    return Response(200, BODY)


def broken(request: WebRequest) -> Response:
    raise RuntimeError(f"no {request.query} {request.token} {request.body!r}")


class Kept:
    """A route that keeps its requests."""

    def __init__(self) -> None:
        self.requests: list[WebRequest] = []

    def __call__(self, request: WebRequest) -> Response:
        self.requests.append(request)
        return Response(200)


@pytest.fixture
def kept() -> Kept:
    return Kept()


@pytest.fixture
def server(caplog: pytest.LogCaptureFixture, kept: Kept) -> Iterator[HttpListener]:
    caplog.set_level(logging.DEBUG)
    routes = {PATH: page, "/broken": broken, "/kept/": kept}
    server = HttpListener("127.0.0.1", 0, routes)
    server.start()
    yield server
    server.stop()


def post(*headers: str, target: str = "/kept/call") -> bytes:
    """The head of a request as the overlay sends it, with `headers` besides."""
    lines = [
        f"POST {target} HTTP/1.1",
        "Host: 127.0.0.1",
        "Connection: close",
        "MIME-Version: 1.0",
        "UPlayVersion: 1.0",
        "User-Agent: UPLAYPS3",
        "Content-Type: text/html; charset=utf-8",
        *headers,
    ]
    return "\r\n".join([*lines, "", ""]).encode()


EXPECT = "Expect: 100-continue"
CONTINUE = b"HTTP/1.1 100 Continue\r\n\r\n"


def test_the_longest_prefix_wins() -> None:
    def named(name: bytes) -> Callable[[WebRequest], Response]:
        return lambda request: Response(200, name)

    keys = ["/a/", "/a/b/", "/a/b/c", "/a/b/é"]
    server = HttpListener("127.0.0.1", 0, {key: named(key.encode()) for key in keys})
    server.start()
    try:
        for path, key in [
            ("/a/x", "/a/"),
            ("/a/b", "/a/"),
            ("/a/b/x/y", "/a/b/"),
            ("/a/b/c", "/a/b/c"),
            ("/a/b/c/", "/a/b/"),
            ("/a/b/cd", "/a/b/"),
            ("/a%2Fb/%63", "/a/b/c"),  # chosen after decoding
            ("/a/b/%C3%A9", "/a/b/é"),
        ]:
            assert ask(server, path) == (200, None, key.encode()), path
        for path in ("/a", "/", "/b/a/"):
            assert ask(server, path)[0] == 404, path
    finally:
        server.stop()


def test_a_path_is_decoded_once(server: HttpListener, kept: Kept) -> None:
    assert ask(server, "/kept/%C3%A9%20%2541?a=%26&b=")[0] == 200
    [request] = kept.requests
    assert request == WebRequest("GET", "/kept/é %41", {"a": "&", "b": ""})


@pytest.mark.parametrize("path", ["/kept/%E9", "/kept/%C3", "/kept/%zz", "/kept/%4", "/kept/%"])
def test_a_path_that_cannot_be_decoded_is_400(server: HttpListener, kept: Kept, path: str) -> None:
    assert ask(server, path)[0] == 400
    assert not kept.requests


@pytest.mark.parametrize("in_bytes", [False, True])
@pytest.mark.parametrize("expect", [(), (EXPECT,)])
def test_a_post_body_arrives(
    server: HttpListener, kept: Kept, expect: tuple[str, ...], in_bytes: bool
) -> None:
    body = "<a>é\r\n\r\n</a>".encode()
    # Without waiting for the 100.
    data = post(f"Token: {TOKEN}", *expect, f"Content-Length: {len(body)}") + body
    parts = [data[i : i + 1] for i in range(len(data))] if in_bytes else [data]
    answer = send(server, *parts)
    assert answer.startswith((CONTINUE if expect else b"") + b"HTTP/1.1 200 OK\r\n")
    assert kept.requests == [WebRequest("POST", "/kept/call", {}, body, TOKEN)]


def test_continue_is_said_before_the_body(server: HttpListener, kept: Kept) -> None:
    with socket.create_connection(("127.0.0.1", server.port), timeout=5) as client:
        client.sendall(post(EXPECT, "Content-Length: 5"))
        said = b""
        while len(said) < len(CONTINUE):
            chunk = client.recv(len(CONTINUE) - len(said))
            assert chunk
            said += chunk
        assert said == CONTINUE
        assert not kept.requests
        client.sendall(b"12345")
        assert rest(client).startswith(b"HTTP/1.1 200 OK\r\n")
    assert [request.body for request in kept.requests] == [b"12345"]


@pytest.mark.parametrize(
    ("head", "status"),
    [
        (post(EXPECT, "Content-Length: 5", target="/nothing"), b"404"),
        (post(EXPECT, "Content-Length: 65537"), b"413"),
        (post(EXPECT, "Content-Length: x"), b"400"),
        (post(EXPECT, "Content-Length: 5").replace(b"POST", b"PUT"), b"501"),
    ],
)
def test_a_refused_request_gets_no_continue(
    server: HttpListener, head: bytes, status: bytes
) -> None:
    assert send(server, head).startswith(b"HTTP/1.1 " + status)


def test_a_post_without_a_length_has_no_body(server: HttpListener, kept: Kept) -> None:
    assert send(server, post(EXPECT)).startswith(b"HTTP/1.1 200 OK")
    assert [request.body for request in kept.requests] == [b""]


def test_an_address_with_very_many_parameters_is_400(server: HttpListener, kept: Kept) -> None:
    """Of 16 KB of the shortest ones each takes far more memory than its characters."""

    def target(count: int) -> str:
        return "/kept/?" + "&".join(f"{number}=" for number in range(count))

    assert ask(server, target(32), "GET")[0] == 200
    assert ask(server, target(33), "GET")[0] == 400
    assert ask(server, target(3000), "GET")[0] == 400
    assert [len(request.query) for request in kept.requests] == [32]


def test_a_body_over_64_kb_is_413(server: HttpListener, kept: Kept) -> None:
    assert ask(server, "/kept/", "POST", b"x" * 65536)[0] == 200
    # All of it is sent before the answer is read, which must arrive all the same.
    assert ask(server, "/kept/", "POST", b"x" * 65537)[0] == 413
    assert ask(server, "/kept/", "POST", b"x" * 1_000_000)[0] == 413
    assert [len(request.body) for request in kept.requests] == [65536]


@pytest.mark.parametrize(
    "headers",
    [
        ["Content-Length: -1"],
        ["Content-Length: +5"],
        ["Content-Length: 5, 5"],
        ["Content-Length: 5", "Content-Length: 5"],
        ["Content-Length: "],
        ["Content-Length: 0x5"],
        ["Content-Length: 1_0"],
        ["Content-Length: \xb2"],
        ["Content-Length: " + "9" * 5000],
        ["Transfer-Encoding: chunked"],
        ["Transfer-Encoding: chunked", "Content-Length: 5"],
        # The parser stops at a line that it cannot read, and drops the rest or takes it for a body.
        ["Content-Length : 5"],
        ["Transfer-Encoding : chunked"],
        ["junk", "Content-Length: 5"],
        ["\x0bjunk", "Content-Length: 5"],
        ["\xe9: 5", "Content-Length: 5"],
        [": 5", "Content-Length: 5"],
    ],
)
def test_a_bad_length_is_400(server: HttpListener, kept: Kept, headers: list[str]) -> None:
    assert send(server, post(*headers) + b"12345").startswith(b"HTTP/1.1 400 ")
    assert not kept.requests


@pytest.mark.parametrize("line", ["junk", "Content-Length : 5"])
def test_a_broken_head_is_400_whatever_was_sent_behind_it(
    server: HttpListener, kept: Kept, caplog: pytest.LogCaptureFixture, line: str
) -> None:
    """The client gets its answer although nobody reads the body."""
    head = post(f"Token: {TOKEN}", line, "Content-Length: 1000000")
    assert send(server, head + b"x" * 1_000_000).startswith(b"HTTP/1.1 400 ")
    assert not kept.requests
    assert TOKEN not in caplog.text + repr(caught(caplog))


def test_a_strange_content_type_is_no_broken_head(server: HttpListener, kept: Kept) -> None:
    """The parser finds fault with the body it does not have."""
    head = post("Content-Length: 5").replace(b"text/html; charset=utf-8", b"multipart/mixed")
    assert send(server, head + b"12345").startswith(b"HTTP/1.1 200 ")
    assert [request.body for request in kept.requests] == [b"12345"]


def test_a_slow_body_is_given_up(
    server: HttpListener,
    kept: Kept,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setattr(listener, "_TIME_LIMIT", 0.3)
    start = time.perf_counter()
    assert send(server, post("Content-Length: 5") + b"1234") == b""
    assert time.perf_counter() - start > 0.2
    [event] = caught(caplog)
    assert event.name == "web.too_slow"
    assert not kept.requests


def test_a_body_that_ends_early_is_not_answered(server: HttpListener, kept: Kept) -> None:
    with socket.create_connection(("127.0.0.1", server.port), timeout=5) as client:
        client.sendall(post("Content-Length: 5") + b"1234")
        client.shutdown(socket.SHUT_WR)
        assert rest(client) == b""
    assert not kept.requests


@pytest.mark.parametrize("refused", [False, True])
def test_stop_does_not_wait_for_a_body(server: HttpListener, refused: bool) -> None:
    with socket.create_connection(("127.0.0.1", server.port), timeout=5) as client:
        client.sendall(post(EXPECT, f"Content-Length: {65537 if refused else 5}"))
        assert client.recv(4096)
        start = time.perf_counter()
        server.stop()
        assert time.perf_counter() - start < 5


@pytest.mark.parametrize(
    ("headers", "token"),
    [
        ([], ""),
        (["Token: "], ""),
        ([f"Token: {TOKEN}"], TOKEN),
        (["token: " + "x" * 64], "x" * 64),
        (["Token: " + "x" * 65], ""),
        (["Token: a b"], ""),
        (["Token: \xe9"], ""),
        (["Token: a", "Token: b"], ""),
    ],
)
def test_a_strange_token_counts_as_none(
    server: HttpListener, kept: Kept, headers: list[str], token: str
) -> None:
    send(server, post(*headers))
    assert [request.token for request in kept.requests] == [token]


@pytest.mark.parametrize("filler", [0, 5000])
@pytest.mark.parametrize(
    ("status", "method", "target", "length"),
    [
        (200, "POST", "/kept/call", 5),
        (404, "POST", "/nothing", 5),
        (413, "POST", "/kept/call", 65537),
        (501, "PUT", "/kept/call", 5),
    ],
)
def test_no_log_line_holds_a_token(
    server: HttpListener,
    caplog: pytest.LogCaptureFixture,
    capfd: pytest.CaptureFixture[str],
    status: int,
    method: str,
    target: str,
    length: int,
    filler: int,
) -> None:
    headers = {"Token": TOKEN, "Filler": "x" * filler}
    assert ask(server, target, method, b"y" * length, headers)[0] == status
    [event] = caught(caplog)
    assert dict(event.fields) == {
        "method": method,
        "path": target,
        "status": status,
        "token_label": label(TOKEN),
    }
    assert TOKEN not in caplog.text + repr(event)
    assert "yyyyy" not in caplog.text + repr(event)
    assert capfd.readouterr() == ("", "")


def test_a_token_of_5_kb_is_not_logged(
    server: HttpListener, caplog: pytest.LogCaptureFixture
) -> None:
    assert ask(server, PATH, headers={"Token": TOKEN * 200})[0] == 200
    [event] = caught(caplog)
    assert event.fields["token_label"] == "-"
    assert TOKEN not in caplog.text + repr(event)


def test_an_error_in_a_route_shows_no_token(
    server: HttpListener, caplog: pytest.LogCaptureFixture, capfd: pytest.CaptureFixture[str]
) -> None:
    answer = send(
        server, post(f"Token: {TOKEN}", "Content-Length: 6", target="/broken") + b"secret"
    )
    assert answer.startswith(b"HTTP/1.1 500 ")
    failed, answered = caught(caplog)
    assert (failed.name, failed.error) == ("web.request_failed", "RuntimeError")
    assert answered.fields["token_label"] == label(TOKEN)
    for secret in (TOKEN, "secret"):
        assert secret.encode() not in answer
        assert secret not in caplog.text + repr(failed) + repr(answered)
    assert capfd.readouterr() == ("", "")


def test_a_request_shows_only_its_method() -> None:
    request = WebRequest("POST", "/path", {"a": "b"}, b"body", TOKEN)
    assert repr(request) == "WebRequest(method='POST')"


@pytest.mark.parametrize(
    ("request_", "status"),
    [
        (f"GET {PATH}?psnTicket={TICKET} {TICKET} HTTP/1.1\r\n\r\n", b"400"),
        (f"GET {PATH}?psnTicket={TICKET} HTTP/{TICKET}\r\n\r\n", b"400"),
        (f"{TICKET} {PATH}?psnTicket={TICKET} HTTP/1.1\r\n\r\n", b"501"),
        (f"GET http://[{TICKET} HTTP/1.1\r\n\r\n", b"400"),
        (f"GET {PATH}&psnTicket={TICKET} HTTP/1.1\r\n\r\n", b"404"),
        (f"GET {PATH}%3FpsnTicket={TICKET} HTTP/1.1\r\n\r\n", b"404"),
        (f"GET {PATH}#{TICKET} HTTP/1.1\r\n\r\n", b"200"),
        (f"GET /broken?psnTicket={TICKET} HTTP/1.1\r\n\r\n", b"500"),
        (f"GET / HTTP/1.1\r\nA: {TICKET}{'x' * 20000}\r\n\r\n", b""),
        ("GET / HTTP/1.1\r\n" + f"A: {TICKET}\r\n" * 200 + "\r\n", b"431"),
    ],
    ids=range(10),
)
def test_a_strange_request_leaks_nothing(
    server: HttpListener,
    caplog: pytest.LogCaptureFixture,
    capfd: pytest.CaptureFixture[str],
    request_: str,
    status: bytes,
) -> None:
    try:
        answer = send(server, request_.encode())
    except ConnectionError:  # it hung up on more than it wanted to read
        answer = b""
    assert answer.startswith(b"HTTP/1.1 " + status if status else b"")
    assert TICKET.encode() not in answer
    assert TICKET not in caplog.text
    assert capfd.readouterr() == ("", "")
    assert ask(server, PATH)[2] == BODY
    assert caught(caplog, "web.request")
    assert TICKET not in "".join(repr(event) for event in caught(caplog))


def test_silent_clients_do_not_hold_up_others(
    server: HttpListener, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(listener, "_TIME_LIMIT", 60.0)
    silent = [socket.create_connection(("127.0.0.1", server.port), timeout=5) for _ in range(20)]
    try:
        assert ask(server, PATH)[2] == BODY
        for client in silent:
            client.setblocking(False)
            with pytest.raises(BlockingIOError):  # the server has not ended it
                client.recv(1)
    finally:
        for client in silent:
            client.close()


def test_a_client_that_trickles_is_cut_off(
    server: HttpListener, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(listener, "_TIME_LIMIT", 0.3)
    with socket.create_connection(("127.0.0.1", server.port), timeout=5) as client:
        start = time.perf_counter()
        with pytest.raises(ConnectionError):
            while time.perf_counter() - start < 10:
                client.sendall(b"x")
                time.sleep(0.05)
    [event] = caught(caplog)
    assert event.name == "web.too_slow"


def test_a_route_that_fails_is_logged_without_its_message(
    server: HttpListener, caplog: pytest.LogCaptureFixture
) -> None:
    assert ask(server, f"/broken?psnTicket={TICKET}")[0] == 500
    failed, answered = caught(caplog)
    assert (failed.name, failed.error) == ("web.request_failed", "RuntimeError")
    assert "in broken" in failed.trace
    assert TICKET not in failed.trace
    assert str(answered) == "GET /broken: 500"
    assert "note" not in answered.fields


@pytest.mark.parametrize(
    ("error", "name", "level"),
    [
        (ConnectionResetError(TICKET), "web.hung_up", logging.DEBUG),
        (RuntimeError(TICKET), "web.request_failed", logging.ERROR),
    ],
)
def test_what_ends_a_request_is_logged_by_its_type(
    server: HttpListener, caplog: pytest.LogCaptureFixture, error: Exception, name: str, level: int
) -> None:
    try:
        raise error
    except type(error):
        server._server.handle_error(None, ("192.0.2.7", 3074))
    [record] = caplog.records
    [event] = caught(caplog)
    assert (event.name, event.error) == (name, type(error).__name__)
    assert record.levelno == level
    assert event.who == Who(address="192.0.2.7:3074")
    assert TICKET not in repr(event)


def test_stop_waits_for_nobody_and_leaves_no_thread() -> None:
    before = set(threading.enumerate())
    server = HttpListener("127.0.0.1", 0, {})
    server.start()
    with socket.create_connection(("127.0.0.1", server.port), timeout=5) as client:
        client.sendall(b"GET / ")
        while len(set(threading.enumerate()) - before) < 2:
            time.sleep(0.001)
        time.sleep(0.2)  # it has read that, and waits for more
        start = time.perf_counter()
        server.stop()
        assert time.perf_counter() - start < 5
    assert set(threading.enumerate()) == before
    server.stop()


def test_a_thread_that_cannot_start_leaves_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(self: threading.Thread) -> None:
        raise RuntimeError("can't start new thread")

    server = HttpListener("127.0.0.1", 0, {})
    with monkeypatch.context() as patch:
        patch.setattr(threading.Thread, "start", refuse)
        with pytest.raises(RuntimeError):
            server.start()
    server.stop()  # does not wait for the thread that never was
    HttpListener("127.0.0.1", server.port, {}).stop()


def test_without_ipv6_a_port_can_still_be_had(monkeypatch: pytest.MonkeyPatch) -> None:
    original = socket.socket

    def only_ipv4(family: int = socket.AF_INET, *rest: int) -> socket.socket:
        if family == socket.AF_INET6:
            raise OSError(errno.EAFNOSUPPORT, "not supported")
        return original(family, *rest)

    [number] = [free.getsockname()[1] for free in [socket.create_server(("127.0.0.1", 0))]]
    monkeypatch.setattr(listener.socket, "socket", only_ipv4)
    HttpListener("127.0.0.1", number, {}).stop()


def test_every_answer_has_a_date(server: HttpListener) -> None:
    for path in (PATH, "/nothing"):
        head = send(server, f"GET {path} HTTP/1.1\r\n\r\n".encode()).split(b"\r\n\r\n")[0]
        [date] = [line[6:] for line in head.split(b"\r\n") if line.startswith(b"Date: ")]
        sent = parsedate_to_datetime(date.decode())
        assert abs((datetime.now(UTC) - sent).total_seconds()) < 5


LARGE = bytes(range(256)) * 2400  # 600 KB


class SmallPieces(socket.socket):
    """Takes only what has room, as sockets on Linux do. Windows takes all of one `send`, however
    large and whoever reads it, even with a small buffer."""

    def send(self, data: Buffer, flags: int = 0) -> int:
        return super().send(memoryview(data)[:4096], flags)

    def sendall(self, data: Buffer, flags: int = 0) -> None:
        """Like the original, with the timeout as a limit for all of it."""
        timeout = self.gettimeout()
        assert timeout is not None
        end, left = time.monotonic() + timeout, memoryview(data)
        try:
            while left:
                self.settimeout(max(end - time.monotonic(), 0.001))
                left = left[self.send(left, flags) :]
        finally:
            self.settimeout(timeout)


@pytest.fixture
def download(
    server: HttpListener, monkeypatch: pytest.MonkeyPatch
) -> Iterator[Callable[[], socket.socket]]:
    """Gives a client that has asked for `LARGE` and has not read any of it."""

    def get_request() -> tuple[socket.socket, tuple[str, int]]:
        accepted, address = server._server.socket.accept()
        small = SmallPieces(fileno=accepted.detach())
        small.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 4096)
        return small, address

    monkeypatch.setattr(server._server, "get_request", get_request)
    monkeypatch.setattr(server._server, "routes", {"/large": lambda request: Response(200, LARGE)})
    with socket.socket() as client:

        def ask_for_it() -> socket.socket:
            client.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
            client.settimeout(5)
            client.connect(("127.0.0.1", server.port))
            client.sendall(f"GET /large HTTP/1.1\r\nToken: {TOKEN}\r\n\r\n".encode())
            return client

        yield ask_for_it


def read_slowly(client: socket.socket) -> bytes:
    """Takes about 1.5 s for `LARGE`, with never a long pause."""
    answer = b""
    while chunk := client.recv(16384):
        answer += chunk
        time.sleep(0.04)
    return answer.partition(b"\r\n\r\n")[2]


def one_event(caplog: pytest.LogCaptureFixture) -> Event:
    limit = time.monotonic() + 5
    while not caught(caplog) and time.monotonic() < limit:
        time.sleep(0.01)
    [event] = caught(caplog)
    return event


def check_cut_off(event: Event) -> None:
    fields = dict(event.fields)
    sent, size = fields.pop("sent"), fields.pop("size")
    assert isinstance(sent, int)
    assert isinstance(size, int)
    assert 0 < sent < size
    assert size > len(LARGE)  # with the head
    assert event.name == "web.answer_cut_off"
    assert fields == {
        "method": "GET",
        "path": "/large",
        "status": 200,
        "token_label": label(TOKEN),
    }


def test_a_slow_reader_gets_every_byte(
    download: Callable[[], socket.socket],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setattr(listener, "_TIME_LIMIT", 1.0)
    start = time.perf_counter()
    assert read_slowly(download()) == LARGE
    assert time.perf_counter() - start > 1
    event = one_event(caplog)
    assert (event.name, event.fields["status"]) == ("web.request", 200)


def test_a_reader_that_stops_is_given_up(
    download: Callable[[], socket.socket],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setattr(listener, "_TIME_LIMIT", 0.5)
    client = download()
    check_cut_off(one_event(caplog))
    assert len(rest(client)) < len(LARGE)


def test_a_reader_that_takes_too_long_in_all_is_given_up(
    download: Callable[[], socket.socket],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setattr(listener, "_ANSWER_LIMIT", 0.5)
    assert len(read_slowly(download())) < len(LARGE)
    check_cut_off(one_event(caplog))


def test_a_client_that_hangs_up_in_its_answer_is_told(
    download: Callable[[], socket.socket], caplog: pytest.LogCaptureFixture
) -> None:
    client = download()
    assert client.recv(1000)
    client.close()
    check_cut_off(one_event(caplog))


def test_stop_does_not_wait_for_a_stalled_download(
    server: HttpListener, download: Callable[[], socket.socket], caplog: pytest.LogCaptureFixture
) -> None:
    assert download().recv(1000)
    start = time.perf_counter()
    server.stop()
    assert time.perf_counter() - start < 5
    check_cut_off(one_event(caplog))


@pytest.mark.parametrize("body", [b"", b"x", BODY, LARGE], ids=["none", "one", "small", "large"])
def test_the_head_goes_out_with_the_start_of_the_body(
    server: HttpListener, monkeypatch: pytest.MonkeyPatch, body: bytes
) -> None:
    """The game has only been seen to take answers in this form."""
    sent: list[bytes] = []

    class Recorded(socket.socket):
        def send(self, data: Buffer, flags: int = 0) -> int:
            taken = super().send(data, flags)
            sent.append(bytes(memoryview(data)[:taken]))
            return taken

    def get_request() -> tuple[socket.socket, tuple[str, int]]:
        accepted, address = server._server.socket.accept()
        return Recorded(fileno=accepted.detach()), address

    monkeypatch.setattr(server._server, "get_request", get_request)
    monkeypatch.setattr(server._server, "routes", {PATH: lambda request: Response(200, body)})
    answer = send(server, f"GET {PATH} HTTP/1.1\r\n\r\n".encode())
    assert answer.partition(b"\r\n\r\n")[2] == body
    server.stop()  # waits for the thread that recorded
    assert b"".join(sent) == answer
    assert sent[0] == answer[:-1][: listener._PIECE]
    assert sent[-1] == answer[-1:]


def test_many_slow_readers_share_one_answer(server: HttpListener) -> None:
    """Each waits with a part of it. Only its start is copied for them."""
    large = bytes(2_000_000)
    server._server.routes = {"/large": lambda request: Response(200, large)}
    clients = [socket.socket() for _ in range(20)]
    tracemalloc.start()
    try:
        for client in clients:
            client.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
            client.settimeout(5)
            client.connect(("127.0.0.1", server.port))
            client.sendall(b"GET /large HTTP/1.1\r\n\r\n")
        for client in clients:
            assert client.recv(1000)
        _, most = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
        for client in clients:
            client.close()
    assert most < len(large)


@pytest.mark.parametrize("body", [BODY, b"x", b""])
def test_a_stop_during_a_request_leaves_its_answer_whole(server: HttpListener, body: bytes) -> None:
    def last(request: WebRequest) -> Response:
        server._server.stopping = True
        return Response(503, body)

    server._server.routes = {PATH: last}
    assert ask(server, PATH) == (503, None, body)


@pytest.mark.parametrize(("path", "body"), [(PATH, BODY), ("/kept/", b"")])
def test_an_answer_is_logged_before_the_client_has_all_of_it(
    server: HttpListener, caplog: pytest.LogCaptureFixture, path: str, body: bytes
) -> None:
    for number in range(1, 50):
        assert ask(server, path)[2] == body
        assert len(caught(caplog, "web.request")) == number


def test_stop_without_start_frees_the_port() -> None:
    server = HttpListener("127.0.0.1", 0, {})
    server.stop()
    HttpListener("127.0.0.1", server.port, {}).stop()


def test_the_port_can_be_used_again_at_once(server: HttpListener) -> None:
    ask(server, PATH)
    server.stop()
    again = HttpListener("127.0.0.1", server.port, {})
    again.start()
    assert ask(again, PATH)[0] == 404
    again.stop()


@pytest.mark.parametrize("taken_by", ["127.0.0.1", "0.0.0.0", "::"])
def test_a_taken_port_is_named(hold_port: Callable[..., socket.socket], taken_by: str) -> None:
    with hold_port(socket.SOCK_STREAM, taken_by) as other:
        number = other.getsockname()[1]
        with pytest.raises(OSError, match=f"HTTP port {number} is in use"):
            HttpListener("127.0.0.1", number, {})
    HttpListener("127.0.0.1", number, {}).stop()


def test_a_refused_port_says_what_it_may_need(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(self: object) -> None:
        raise PermissionError(13, "denied")

    monkeypatch.setattr(listener._Server, "server_bind", refuse)
    with pytest.raises(OSError, match="HTTP port 80 .*administrator rights"):
        HttpListener("127.0.0.1", 80, {})


def test_it_does_not_share_its_port(server: HttpListener) -> None:
    # On Windows a program that asks for SO_REUSEADDR could otherwise take requests from us.
    with socket.socket() as other:
        if sys.platform == "win32":
            other.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        with pytest.raises(OSError):
            other.bind(("127.0.0.1", server.port))


def hang_up(server: HttpListener, times: int) -> None:
    for _ in range(times):
        try:
            raise ConnectionResetError
        except ConnectionResetError:
            server._server.handle_error(None, ("192.0.2.7", 3074))


def test_many_requests_leave_few_events_and_their_number(
    server: HttpListener, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    now = 1000.0
    monkeypatch.setattr(listener, "time", SimpleNamespace(monotonic=lambda: now))
    hang_up(server, 98)
    for _ in range(12):
        assert ask(server, "/nothing")[0] == 404
    assert ask(server, PATH)[2] == BODY
    assert [event.name for event in caught(caplog)] == ["web.hung_up"] * 98 + ["web.request"] * 2
    caplog.clear()
    now += 10
    # No other request comes.
    limit = time.monotonic() + 10
    while not caplog.records and time.monotonic() < limit:
        time.sleep(0.01)
    [record] = caplog.records
    [event] = caught(caplog, "web.events_left_out")
    assert record.levelno == logging.WARNING
    assert dict(event.fields) == {"port": server.port, "count": 11}
    assert ask(server, "/nothing")[0] == 404
    assert [event.name for event in caught(caplog)][1:] == ["web.request"]


def test_the_stop_tells_how_many_requests_were_left_out(
    server: HttpListener, caplog: pytest.LogCaptureFixture
) -> None:
    hang_up(server, 150)
    caplog.clear()
    server.stop()
    [event] = caught(caplog)
    assert (event.name, event.fields["count"]) == ("web.events_left_out", 50)


def test_requests_whose_events_are_off_are_not_counted_as_left_out(
    server: HttpListener, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.WARNING, "acb.web")
    for _ in range(110):
        assert ask(server, "/nothing")[0] == 404
    server.stop()
    assert not caplog.records


# Places for connections


def connect(server: HttpListener, address: str = "127.0.0.1") -> socket.socket:
    """A client at `address` that says nothing."""
    return socket.create_connection(
        ("127.0.0.1", server.port), timeout=5, source_address=(address, 0)
    )


def is_refused(server: HttpListener, address: str = "127.0.0.1") -> bool:
    """Whether a client that says nothing is closed. Only where the time limit is long."""
    with connect(server, address) as client:
        try:
            return client.recv(1) == b""
        except ConnectionError:
            return True
        except TimeoutError:
            return False


def wait_for_places(server: HttpListener, taken: int) -> None:
    limit = time.monotonic() + 10
    while len(server._server.places) != taken:
        assert time.monotonic() < limit, f"{len(server._server.places)} places are taken"
        time.sleep(0.001)


@pytest.fixture
def patient(server: HttpListener, monkeypatch: pytest.MonkeyPatch) -> HttpListener:
    """Waits for a silent client longer than any test takes."""
    monkeypatch.setattr(listener, "_TIME_LIMIT", 600.0)
    return server


def test_the_33rd_request_of_an_address_is_closed(
    patient: HttpListener, caplog: pytest.LogCaptureFixture
) -> None:
    before = threading.active_count()
    clients = [connect(patient) for _ in range(32)]
    try:
        for client in clients[:16]:  # the others say nothing at all
            client.sendall(b"GET / ")
        wait_for_places(patient, 32)
        limit = time.monotonic() + 10
        while threading.active_count() < before + 32:  # the last takes its place before it runs
            assert time.monotonic() < limit
            time.sleep(0.001)
        threads = set(threading.enumerate())
        assert is_refused(patient)
        assert set(threading.enumerate()) == threads
        assert len(patient._server.places) == 32
        [event] = caught(caplog)
        assert (event.name, dict(event.fields)) == ("web.too_many", {"limit": 32})
        assert event.who is not None
        assert event.who.address.startswith("127.0.0.1:")
        for client in clients:
            client.setblocking(False)
            with pytest.raises(BlockingIOError):  # it is still served
                client.recv(1)
    finally:
        for client in clients:
            client.close()


def test_another_address_is_still_served(patient: HttpListener) -> None:
    patient._server.routes = {CONFIG: online_config_route(b"the settings")}
    clients = [connect(patient) for _ in range(32)]
    try:
        wait_for_places(patient, 32)
        with connect(patient, "127.0.0.2") as other:
            other.sendall(f"GET {CONFIG} HTTP/1.1\r\n\r\n".encode())
            assert rest(other).endswith(b"\r\n\r\nthe settings")
    finally:
        for client in clients:
            client.close()


def test_a_place_is_given_back(server: HttpListener, monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(self: object) -> None:
        raise RuntimeError("invented")

    monkeypatch.setattr(listener, "_MOST_PER_ADDRESS", 1)
    places = server._server.places
    assert ask(server, PATH)[0] == 200
    wait_for_places(server, 0)
    assert ask(server, "/broken")[0] == 500
    wait_for_places(server, 0)
    with connect(server):  # which hangs up
        wait_for_places(server, 1)
    wait_for_places(server, 0)
    with monkeypatch.context() as patch:
        patch.setattr(listener, "_TIME_LIMIT", 0.05)
        assert send(server) == b""
        wait_for_places(server, 0)
    with monkeypatch.context() as patch:
        patch.setattr(listener._RequestHandler, "handle", fail)
        assert send(server) == b""
        wait_for_places(server, 0)
    assert ask(server, PATH)[0] == 200
    wait_for_places(server, 0)
    assert not places._taken  # nor does the address leave anything


def test_all_places_are_taken(
    patient: HttpListener, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(listener, "_MOST_CONNECTIONS", 4)
    clients = [connect(patient, f"127.0.0.{number}") for number in range(2, 6)]
    try:
        wait_for_places(patient, 4)
        assert is_refused(patient, "127.0.0.6")
        assert len(patient._server.places._taken) == 4  # not the refused address
        [event] = caught(caplog)
        assert (event.name, event.fields["limit"]) == ("web.too_many", 4)
        clients[0].close()
        wait_for_places(patient, 3)
        assert ask(patient, PATH)[2] == BODY
    finally:
        for client in clients:
            client.close()


def is_over(client: socket.socket) -> bool:
    """Waits for the end that the server makes, up to 5 seconds."""
    try:
        while client.recv(65536):
            pass
    except TimeoutError:
        return False
    except ConnectionError:
        pass
    return True


def test_a_newcomer_gets_a_place_of_the_address_with_the_most(
    patient: HttpListener, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(listener, "_MOST_CONNECTIONS", 5)
    clients = []
    try:
        for number, address in enumerate(["127.0.0.3", *["127.0.0.2"] * 3, "127.0.0.3"], 1):
            clients.append(connect(patient, address))
            wait_for_places(patient, number)
        with connect(patient, "127.0.0.4") as newcomer:
            newcomer.sendall(f"GET {PATH} HTTP/1.1\r\n\r\n".encode())
            assert rest(newcomer).endswith(BODY)
        assert is_over(clients[1])  # the oldest of those three
        wait_for_places(patient, 4)
        for client in clients[:1] + clients[2:]:
            client.setblocking(False)
            with pytest.raises(BlockingIOError):  # it is still served
                client.recv(1)
        [event] = caught(caplog, "web.made_room")
        assert dict(event.fields) == {"limit": 5}
        assert event.who == Who(address="127.0.0.2")
        assert not caught(caplog, "web.too_many")
        assert patient.refused == 0
    finally:
        for client in clients:
            client.close()


def test_a_download_ends_to_make_room(
    patient: HttpListener,
    download: Callable[[], socket.socket],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setattr(listener, "_MOST_CONNECTIONS", 2)
    with connect(patient):  # older, but it has asked for nothing yet
        wait_for_places(patient, 1)
        loading = download()
        assert loading.recv(1000)
        with connect(patient, "127.0.0.2"):
            assert is_over(loading)
            wait_for_places(patient, 2)
    [event] = caught(caplog, "web.answer_cut_off")
    check_cut_off(event)


class Taken:
    """Places without a network. A connection is a number."""

    def __init__(self) -> None:
        self.places = listener._Places()
        self.count = 0

    def take(self, address: str, answering: float | None = None) -> tuple[int, str]:
        self.count += 1
        result = self.places.take(self.count, address)
        if not result[0]:
            self.places.of(self.count, address).answering = answering
        return result

    def making_room(self) -> list[int]:
        return [
            number
            for places in self.places._taken.values()
            for number, place in places.items()
            if place.makes_room
        ]


def test_who_answers_longest_makes_room_first(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(listener, "_MOST_CONNECTIONS", 6)
    taken = Taken()
    for address, answering in [("a", None), ("a", 9.0), ("a", 7.0), ("b", 8.0), ("b", 5.0)]:
        assert taken.take(address, answering) == (0, "")
    assert taken.take("c", 1.0) == (0, "")  # the longest, but of an address with only one
    assert taken.take("d") == (0, "a")
    assert taken.making_room() == [3]
    assert taken.take("e") == (0, "b")  # two have two each, and this one answers longer
    assert taken.making_room() == [3, 5]


def test_no_place_goes_back_and_forth(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(listener, "_MOST_CONNECTIONS", 4)
    taken = Taken()
    for address in "aaab":
        assert taken.take(address) == (0, "")
    assert taken.take("b") == (0, "a")
    assert taken.take("a") == (4, "")  # it would have three, and the other has two
    assert taken.take("b") == (4, "")
    assert taken.take("c") == (0, "a")
    assert taken.take("d") == (0, "b")
    for address in "abcde":  # all have one
        assert taken.take(address) == (4, "")


def test_only_so_many_make_room_at_once(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(listener, "_MOST_CONNECTIONS", 20)
    monkeypatch.setattr(listener, "_MOST_MAKING_ROOM", 2)
    taken = Taken()
    for _ in range(20):
        assert taken.take("a") == (0, "")
    assert [taken.take(address) for address in "bcd"] == [(0, "a"), (0, "a"), (20, "")]
    assert len(taken.places) == 22
    first, second = taken.making_room()
    taken.places.give_back(first, "a")
    assert taken.take("d") == (0, "a")
    taken.places.give_back(second, "a")
    assert len(taken.places) == 21


def test_a_stop_does_not_wait_for_who_makes_room(
    patient: HttpListener, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(listener, "_MOST_CONNECTIONS", 4)
    clients = [connect(patient, "127.0.0.2") for _ in range(4)]
    try:
        wait_for_places(patient, 4)
        clients += [connect(patient, "127.0.0.3") for _ in range(2)]
        start = time.perf_counter()
        patient.stop()
        assert time.perf_counter() - start < 5
        assert len(patient._server.places) == 0
    finally:
        for client in clients:
            client.close()


def test_a_connection_without_a_thread_is_closed(
    server: HttpListener, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def refuse(self: threading.Thread) -> None:
        raise RuntimeError("can't start new thread")

    with monkeypatch.context() as patch:
        patch.setattr(threading.Thread, "start", refuse)
        for _ in range(3):
            assert send(server) == b""
    wait_for_places(server, 0)
    assert not server._server.places._taken
    assert [event.name for event in caught(caplog)] == ["web.request_failed"] * 3
    assert ask(server, PATH)[2] == BODY
    with monkeypatch.context() as patch:
        patch.setattr(threading.Thread, "start", refuse)
        assert send(server) == b""
    server.stop()  # does not wait for the thread that never was


def test_a_flood_of_refused_connections_stays_within_the_limit_of_the_log(
    server: HttpListener, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    # The time stands still, so that neither a client nor the count of the events is at its end.
    monkeypatch.setattr(listener, "time", SimpleNamespace(monotonic=lambda: 1000.0))
    monkeypatch.setattr(listener, "_MOST_PER_ADDRESS", 1)
    with closing(connect(server)):
        wait_for_places(server, 1)
        for _ in range(150):
            assert is_refused(server)
    wait_for_places(server, 0)
    server.stop()
    *refused, left_out = caught(caplog)
    assert [event.name for event in refused] == ["web.too_many"] * 5
    assert left_out.name == "web.events_left_out"
    assert left_out.who == Who(address="127.0.0.1")
    assert dict(left_out.fields) == {
        "port": server.port,
        "kind": "web.too_many",
        "limit": 1,
        "count": 145,
    }


@pytest.fixture
def frozen(server: HttpListener, monkeypatch: pytest.MonkeyPatch) -> HttpListener:
    """Its time stands still, and an address has one place."""
    monkeypatch.setattr(listener, "time", SimpleNamespace(monotonic=lambda: 1000.0))
    monkeypatch.setattr(listener, "_MOST_PER_ADDRESS", 1)
    return server


def test_refusals_and_requests_do_not_hide_an_error(
    frozen: HttpListener, caplog: pytest.LogCaptureFixture
) -> None:
    with connect(frozen, "127.0.0.2"):
        wait_for_places(frozen, 1)
        for _ in range(120):
            assert is_refused(frozen, "127.0.0.2")
    hang_up(frozen, 120)
    assert ask(frozen, "/broken")[0] == 500
    [event] = caught(caplog, "web.request_failed")
    assert event.who is not None
    assert event.who.address.startswith("127.0.0.1:")


def test_requests_and_errors_do_not_hide_a_refusal(
    frozen: HttpListener, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(listener, "_MOST_CONNECTIONS", 2)
    for _ in range(101):
        assert ask(frozen, "/nothing")[0] == 404
        wait_for_places(frozen, 0)
    for _ in range(10):
        assert ask(frozen, "/broken")[0] == 500
        wait_for_places(frozen, 0)
    with connect(frozen, "127.0.0.2"), connect(frozen, "127.0.0.3"):
        wait_for_places(frozen, 2)
        for _ in range(10):
            assert is_refused(frozen, "127.0.0.2")
        assert is_refused(frozen, "127.0.0.3")  # which the refusals of the other do not hide
        assert is_refused(frozen, "127.0.0.4")  # as all places are taken
    found = [
        (event.who.address.partition(":")[0], event.fields["limit"])
        for event in caught(caplog, "web.too_many")
        if event.who
    ]
    assert found == [("127.0.0.2", 1)] * 5 + [("127.0.0.3", 1), ("127.0.0.4", 2)]


def leave_out_every_kind(server: HttpListener) -> None:
    """Of an address with one place, of all with two, of errors and of the others."""
    for address in ("192.0.2.7", 1), ("192.0.2.8", 2):
        for _ in range(6):
            server._server._log_too_many(address, listener._MOST_PER_ADDRESS)
    for _ in range(7):
        server._server._log_too_many(("192.0.2.9", 3), listener._MOST_CONNECTIONS)
    for _ in range(9):
        server._server._log_made_room("192.0.2.9")
    for _ in range(8):
        server._server.log_failure(("192.0.2.9", 3), None)
    hang_up(server, 104)


def left_out_of_every_kind(caplog: pytest.LogCaptureFixture) -> list[tuple[object, ...]]:
    return sorted(
        (
            event.who.address if event.who else "",
            event.fields.get("kind", ""),
            event.fields.get("limit", 0),
            event.fields["count"],
        )
        for event in caught(caplog, "web.events_left_out")
    )


LEFT_OUT = [
    ("", "", 0, 4),
    ("", "web.made_room", 256, 4),
    ("", "web.request_failed", 0, 3),
    ("", "web.too_many", 256, 2),
    ("192.0.2.7", "web.too_many", 32, 1),
    ("192.0.2.8", "web.too_many", 32, 1),
]


def test_the_stop_tells_what_was_left_out_of_every_kind(
    server: HttpListener, caplog: pytest.LogCaptureFixture
) -> None:
    leave_out_every_kind(server)
    server.stop()
    assert left_out_of_every_kind(caplog) == LEFT_OUT


def test_what_was_left_out_is_told_while_the_listener_runs(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    now = 1000.0
    monkeypatch.setattr(listener, "time", SimpleNamespace(monotonic=lambda: now))
    server = HttpListener("127.0.0.1", 0, {})
    caplog.set_level(logging.DEBUG)
    leave_out_every_kind(server)
    assert left_out_of_every_kind(caplog) == []
    now += 10
    server.start()
    try:
        limit = time.monotonic() + 10
        while len(left_out_of_every_kind(caplog)) < 6 and time.monotonic() < limit:
            time.sleep(0.01)
        assert left_out_of_every_kind(caplog) == LEFT_OUT
    finally:
        server.stop()


# What the live numbers get


class Counted:
    """A listener that notes for each answer whether it was a failure of the server."""

    def __init__(self) -> None:
        self.failures: list[bool] = []
        self.server = HttpListener("127.0.0.1", 0, ROUTES, self.failures.append)


def busy(request: WebRequest) -> Response:
    raise LoopBusy


def without_memory(request: WebRequest) -> Response:
    raise MemoryError


def no_database(request: WebRequest) -> Response:
    return Response(503, failed=True)


ROUTES = {
    PATH: page,
    "/broken": broken,
    "/busy": busy,
    "/memory": without_memory,
    "/database": no_database,
}


@pytest.fixture
def counted() -> Iterator[Counted]:
    counted = Counted()
    counted.server.start()
    yield counted
    counted.server.stop()


def test_every_answer_is_counted(counted: Counted) -> None:
    assert ask(counted.server, PATH)[0] == 200
    assert counted.failures == [False]  # before the client has all of it
    assert ask(counted.server, "/nothing")[0] == 404
    send(counted.server, b"nonsense\r\n\r\n")
    assert counted.failures == [False] * 3


@pytest.mark.parametrize(
    ("line", "status"),
    [
        ("HEAD /page HTTP/1.1", 501),
        ("OPTIONS * HTTP/1.1", 501),
        ("PUT /page HTTP/1.1", 501),
        ("GET /page HTTP/2.0", 505),
        ("PRI * HTTP/2.0", 505),
    ],
)
def test_what_a_scanner_sends_is_no_failure_of_the_server(
    counted: Counted, line: str, status: int
) -> None:
    answer = send(counted.server, f"{line}\r\n\r\n".encode())
    assert answer.startswith(f"HTTP/1.1 {status} ".encode())
    assert counted.failures == [False]


@pytest.mark.parametrize(
    ("path", "status", "failed"),
    [
        ("/broken", 500, True),
        ("/memory", 500, True),
        ("/database", 503, True),
        ("/busy", 503, False),
    ],
)
def test_only_an_error_of_the_server_is_a_failure(
    counted: Counted, path: str, status: int, failed: bool
) -> None:
    assert ask(counted.server, path)[0] == status
    assert counted.failures == [failed]


def test_a_count_that_fails_costs_nobody_the_answer(caplog: pytest.LogCaptureFixture) -> None:
    def fail(failed: bool) -> None:
        raise RuntimeError("invented")

    server = HttpListener("127.0.0.1", 0, {PATH: page}, fail)
    server.start()
    try:
        assert ask(server, PATH)[2] == BODY
    finally:
        server.stop()
    assert [event.name for event in caught(caplog)] == ["web.request_failed"]


def test_the_refused_connections_are_counted(
    server: HttpListener, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(listener, "_MOST_PER_ADDRESS", 1)
    assert server.refused == 0
    with closing(connect(server)):
        wait_for_places(server, 1)
        for _ in range(7):
            assert is_refused(server)
    assert server.refused == 7
