"""HTTP on a thread of its own, with one more thread for each request.

The query of a request can hold a PSN ticket, and `http.server` writes requests and errors to
stderr as they are. So everything here that logs is replaced: a line has the method, the path
without its query, and the status.
"""

import errno
import http.client
import logging
import re
import socket
import socketserver
import sys
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from http import HTTPMethod, HTTPStatus
from http.server import BaseHTTPRequestHandler
from io import BytesIO
from typing import Any
from urllib.parse import parse_qsl, urlsplit

from acb.log import EventLog, Limit, Who, address_text

# Our limits on what a client sends before its answer: all of it in this time and size.
_TIME_LIMIT = 10.0  # seconds
_SIZE_LIMIT = 16 * 1024
_CHUNK = 4096
_MOST_EVENTS = 100  # in 10 s, as anybody can cause them
# On Windows nothing wakes a thread that waits for a client, so it looks by itself.
_LOOK_UP = 0.1  # seconds

_END = re.compile(rb"\r?\n\r?\n")
# A path is logged up to the first other character: a client may have escaped its `?`.
_PLAIN_PATH = re.compile(r"[\w./:-]{0,200}", re.ASCII)

_log = EventLog("web")


@dataclass(frozen=True)
class Response:
    status: int
    body: bytes = b""
    headers: Mapping[str, str] = field(default_factory=dict)
    note: str = ""  # for the log


#: Answers a request, given its query. It runs on the thread of that request.
Route = Callable[[Mapping[str, str]], Response]


class HttpListener:
    """Answers GET for the paths in `routes`, and 404 for others.

    It has its port once it is made, but answers only after `start`. An `OSError` for a port that
    cannot be had names it in `strerror`.
    """

    def __init__(self, host: str, port: int, routes: Mapping[str, Route]) -> None:
        try:
            self._server = _Server(host, port, routes)
        except OSError as error:
            raise _explained(error, port) from error
        self.port: int = self._server.socket.getsockname()[1]
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        thread = threading.Thread(
            target=self._server.serve_forever, args=(0.05,), name=f"http-{self.port}", daemon=True
        )
        thread.start()
        self._thread = thread  # only once it runs, as `stop` waits for it

    def stop(self) -> None:
        """Ends all threads. A client that is still sending its request gets no answer."""
        if self._thread:
            self._server.shutdown()
            self._thread.join()
            self._thread = None
        self._server.stopping = True
        self._server.server_close()


def _explained(error: OSError, port: int) -> OSError:
    match error.errno:
        case errno.EADDRINUSE:
            text = f"HTTP port {port} is in use"
        case errno.EACCES:
            # Windows says this for both of the first two.
            text = (
                f"HTTP port {port} is held by another program, reserved by the system, "
                "or needs administrator rights"
            )
        case _:
            text = f"HTTP port {port} cannot be opened: {error.strerror or error}"
    return OSError(error.errno, text)


def _probe(port: int) -> None:
    """Raises an `OSError` if another program has the port, on whatever address.

    Windows lets a socket on 127.0.0.1 have a port that another has on all addresses. The Go
    servers listen on [::], which receives IPv4 too, and beside that even 0.0.0.0 can be had. So
    ask for both. `_probe` in acb/prudp/udp.py is the same for UDP: keep the two alike, as
    neither package may import the other.
    """
    _bind_exclusively("0.0.0.0", port).close()
    try:
        _bind_exclusively("::", port).close()
    except OSError as error:
        if error.errno in (errno.EADDRINUSE, errno.EACCES):
            raise
        # Otherwise this machine has no IPv6, and nobody listens there.


def _bind_exclusively(host: str, port: int) -> socket.socket:
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    bound = socket.socket(family, socket.SOCK_STREAM)
    try:
        if family == socket.AF_INET6:
            bound.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
        if sys.platform == "win32":
            bound.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        bound.bind((host, port))
    except BaseException:
        bound.close()
        raise
    return bound


class _Server(socketserver.ThreadingMixIn, socketserver.TCPServer):
    # `server_close` waits only for threads that are not daemons.
    daemon_threads = False
    request_queue_size = 32
    # Elsewhere it is what lets a restarted server have its port at once. On Windows it would let
    # two programs share the port.
    allow_reuse_address = sys.platform != "win32"

    def __init__(self, host: str, port: int, routes: Mapping[str, Route]) -> None:
        self.routes = routes
        self.stopping = False
        self._events = Limit(_MOST_EVENTS, self._log_left_out)
        super().__init__((host, port), _RequestHandler)

    def server_bind(self) -> None:
        if sys.platform == "win32":
            port = self.server_address[1]
            if port:
                _probe(port)
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def service_actions(self) -> None:
        """Called by `serve_forever` after each wait."""
        self._events.tick(time.monotonic())

    def server_close(self) -> None:
        super().server_close()  # waits for the requests
        self._events.close()

    def may_log(self, level: int) -> bool:
        """Whether an event about a request may be logged. To be asked before it is made."""
        return _log.enabled(level) and self._events.allows(time.monotonic())

    def log_failure(self, address: tuple[str, int], error: BaseException | None) -> None:
        if self.may_log(logging.ERROR):
            _log.error(
                "web.request_failed",
                "a request failed",
                who=Who(address=address_text(*address)),
                error=error,
            )

    def _log_left_out(self, count: int) -> None:
        _log.warning(
            "web.events_left_out",
            "HTTP port {port}: {count} more events about requests left out",
            port=self.server_address[1],
            count=count,
        )

    def handle_error(self, request: Any, client_address: Any) -> None:
        """Without the message of the exception, which may quote the request."""
        error = sys.exception()
        if isinstance(error, OSError):  # the client is gone
            if self.may_log(logging.DEBUG):
                _log.debug(
                    "web.hung_up",
                    "hung up",
                    who=Who(address=address_text(*client_address)),
                    error=error,
                )
        else:
            self.log_failure(client_address, error)


class _RequestHandler(BaseHTTPRequestHandler):
    """One connection, which is closed after its first answer."""

    server: _Server
    protocol_version = "HTTP/1.1"
    default_request_version = "HTTP/1.1"  # with 0.9 a refused request gets no status
    # What an answer needs, for a request that is refused before it is read.
    command: str | None = None  # type: ignore[assignment]
    path = ""
    request_version = protocol_version
    requestline = ""

    def handle(self) -> None:
        head = self._read_head()
        if head is not None:
            self.rfile.close()
            self.rfile = BytesIO(head)
            self.handle_one_request()

    def _read_head(self) -> bytes | None:
        """The request without its body. A limit on each read alone would let a client trickle."""
        end = time.monotonic() + _TIME_LIMIT
        self.connection.settimeout(_LOOK_UP)
        data = b""
        while not (found := _END.search(data)):
            if len(data) > _SIZE_LIMIT:
                self.send_error(HTTPStatus.REQUEST_HEADER_FIELDS_TOO_LARGE)
                return None
            if self.server.stopping:
                return None
            if time.monotonic() >= end:
                if self.server.may_log(logging.INFO):
                    _log.info(
                        "web.too_slow",
                        "sent no whole request in time",
                        who=Who(address=address_text(*self.client_address)),
                    )
                return None
            try:
                chunk = self.connection.recv(_CHUNK)
            except TimeoutError:
                continue
            if not chunk:
                return None
            data += chunk
        self.connection.settimeout(_TIME_LIMIT)
        return data[: found.end()]

    def do_GET(self) -> None:
        try:
            target = urlsplit(self.path)
            query = dict(parse_qsl(target.query, keep_blank_values=True))
        except ValueError:
            self.send_error(HTTPStatus.BAD_REQUEST)
            return
        route = self.server.routes.get(target.path)
        if route is None:
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        try:
            response = route(query)
        except Exception as error:  # noqa: BLE001 - whatever the route raises
            self.server.log_failure(self.client_address, error)
            response = Response(HTTPStatus.INTERNAL_SERVER_ERROR)
        self._respond(response)

    def send_error(self, code: int, message: str | None = None, explain: str | None = None) -> None:
        """`http.server` calls this too, with texts that quote the request. They are dropped."""
        self._respond(Response(code))

    def _respond(self, response: Response) -> None:
        if self.server.may_log(logging.INFO):
            self._log_request(response)
        self.send_response_only(response.status, http.client.responses.get(response.status, ""))
        for name, value in response.headers.items():
            self.send_header(name, value)
        self.send_header("Date", self.date_time_string())
        self.send_header("Content-Length", str(len(response.body)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(response.body)

    def _log_request(self, response: Response) -> None:
        method = self.command if self.command in HTTPMethod.__members__ else "?"
        if response.note:
            _log.info(
                "web.request",
                "{method} {path}: {status}, {note}",
                who=Who(address=address_text(*self.client_address)),
                method=method,
                path=self._plain_path(),
                status=response.status,
                note=response.note,
            )
        else:
            _log.info(
                "web.request",
                "{method} {path}: {status}",
                who=Who(address=address_text(*self.client_address)),
                method=method,
                path=self._plain_path(),
                status=response.status,
            )

    def _plain_path(self) -> str:
        try:
            path = urlsplit(self.path).path
        except ValueError:
            return "?"
        found = _PLAIN_PATH.match(path)
        return found[0] if found and found[0] else "?"

    def log_message(self, format: str, *args: Any) -> None:
        """Nothing: `_respond` logs."""
