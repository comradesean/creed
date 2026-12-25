"""The bootstrap reply over real HTTP, on loopback, and what the log says of it."""

import errno
import http.client
import logging
import socket
import sys
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import closing
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from types import SimpleNamespace

import pytest
from server_log import caught

from acb.log import Who
from acb.web import HttpListener, Response, listener, online_config, online_config_route

PATH = "/OnlineConfigService.svc/GetOnlineConfig"
MULTIPLAYER = "1ebebc7e4d514f60a3f15f90029adf1e"
SINGLE_PLAYER = "d2f9d73de80e4e10971ff979e9d25649"
TICKET = "aW52ZW50ZWQgdGlja2V0"

#: The names, order and values of `entries("")` in internal/onlineconfig/service.go.
BODY = (
    b'[{"Name":"SandboxUrlPS3","Values":["prudp:/address=192.0.2.10;port=21030"]},'
    b'{"Name":"TrackingSandboxURLPS3","Values":["prudp:/address=192.0.2.10;port=21030"]},'
    b'{"Name":"SandboxUrl","Values":["prudp:/address=192.0.2.10;port=21030"]},'
    b'{"Name":"SandboxUrlWS","Values":["192.0.2.10:21030"]},'
    b'{"Name":"uplay_WebServiceBaseUrl","Values":["http://192.0.2.10/UplayServices/UplayFacade/'
    b'ProfileServicesFacadeRESTXML.svc/REST/"]},'
    b'{"Name":"uplay_PackageBaseUrl","Values":["http://192.0.2.10/u/Uplay/Packages/1.0.1/"]},'
    b'{"Name":"uplay_DynContentBaseUrl","Values":["http://192.0.2.10/u/Uplay/"]},'
    b'{"Name":"uplay_DynContentSecureBaseUrl","Values":["http://192.0.2.10/"]},'
    b'{"Name":"uplay_DownloadServiceUrl","Values":["http://192.0.2.10/UplayServices/UplayFacade/'
    b'DownloadServicesRESTXML.svc/REST/XML/?url="]},'
    b'{"Name":"uplay_LinkappBaseUrl","Values":["http://192.0.2.10/u/Uplay/Packages/linkapp/1.1/"]}]'
)


def broken(query: Mapping[str, str]) -> Response:
    raise RuntimeError(f"no {query}")


@pytest.fixture
def server(caplog: pytest.LogCaptureFixture) -> Iterator[HttpListener]:
    caplog.set_level(logging.DEBUG)
    routes = {PATH: online_config_route(online_config("192.0.2.10", 21030)), "/broken": broken}
    server = HttpListener("127.0.0.1", 0, routes)
    server.start()
    yield server
    server.stop()


def ask(server: HttpListener, target: str, method: str = "GET") -> tuple[int, str | None, bytes]:
    with closing(http.client.HTTPConnection("127.0.0.1", server.port, timeout=5)) as client:
        client.request(method, target)
        reply = client.getresponse()
        return reply.status, reply.getheader("Content-Type"), reply.read()


def send(server: HttpListener, data: bytes) -> bytes:
    """Everything the server says to `data`."""
    with socket.create_connection(("127.0.0.1", server.port), timeout=5) as client:
        client.sendall(data)
        answer = b""
        while chunk := client.recv(4096):
            answer += chunk
        return answer


@pytest.mark.parametrize(
    "query", ["", f"?onlineConfigID={MULTIPLAYER}&target=client&psnTicket={TICKET}"]
)
def test_the_reply_is_the_same_with_and_without_a_ticket(server: HttpListener, query: str) -> None:
    assert ask(server, PATH + query) == (200, "application/json; charset=utf-8", BODY)


def test_a_target_with_the_host_in_it(server: HttpListener) -> None:
    assert ask(server, f"http://onlineconfigservice.ubi.com{PATH}?target=client")[2] == BODY


@pytest.mark.parametrize("path", ["/", "/OnlineConfigService.svc", PATH + "/x"])
def test_other_paths_are_not_found(server: HttpListener, path: str) -> None:
    status, _, body = ask(server, path)
    assert (status, body) == (404, b"")


def test_only_get_is_answered(server: HttpListener) -> None:
    assert ask(server, PATH, "DELETE")[0] == 501


@pytest.mark.parametrize(
    ("identifier", "program"),
    [
        (SINGLE_PLAYER, "single-player program"),
        (MULTIPLAYER, "multiplayer program"),
        (MULTIPLAYER.upper(), "multiplayer program"),
        ("0123456789", "unknown program"),
    ],
)
def test_the_log_names_the_program_and_nothing_else_of_the_query(
    server: HttpListener,
    caplog: pytest.LogCaptureFixture,
    capfd: pytest.CaptureFixture[str],
    identifier: str,
    program: str,
) -> None:
    ask(server, f"{PATH}?onlineConfigID={identifier}&psnTicket={TICKET}")
    [event] = caught(caplog)
    assert event.name == "web.request"
    assert dict(event.fields) == {"method": "GET", "path": PATH, "status": 200, "note": program}
    assert str(event) == f"GET {PATH}: 200, {program}"
    assert event.who
    assert event.who.address.startswith("127.0.0.1:")
    assert identifier not in caplog.text
    assert TICKET not in caplog.text
    assert capfd.readouterr() == ("", "")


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


def test_silent_clients_do_not_hold_up_others(server: HttpListener) -> None:
    silent = [socket.create_connection(("127.0.0.1", server.port), timeout=5) for _ in range(20)]
    try:
        start = time.perf_counter()
        assert ask(server, PATH)[2] == BODY
        assert time.perf_counter() - start < 2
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
            while time.perf_counter() - start < 5:
                client.sendall(b"x")
                time.sleep(0.05)
        assert time.perf_counter() - start < 3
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
        assert time.perf_counter() - start < 2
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


def test_many_requests_leave_few_events_and_their_number(
    server: HttpListener, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    now = 1000.0
    monkeypatch.setattr(listener, "time", SimpleNamespace(monotonic=lambda: now))
    for _ in range(98):
        server._server.handle_error(None, ("192.0.2.7", 3074))
    for _ in range(12):
        assert ask(server, "/nothing")[0] == 404
    assert ask(server, PATH)[2] == BODY
    assert [event.name for event in caught(caplog)] == ["web.request_failed"] * 98 + [
        "web.request"
    ] * 2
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
    for _ in range(150):
        server._server.handle_error(None, ("192.0.2.7", 3074))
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
