"""HTTP on a thread of its own, with one more thread for each request.

The query of a request can hold a PSN ticket, a header the token of a player, and `http.server`
writes requests and errors to stderr as they are. So everything here that logs is replaced: a line
has the method, the path without its query, the status and the label of the token.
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
from email import errors
from email.message import Message
from http import HTTPMethod, HTTPStatus
from http.server import BaseHTTPRequestHandler
from io import BytesIO
from typing import Any
from urllib.parse import parse_qsl, unquote_to_bytes, urlsplit

from acb.log import EventLog, Limit, LimitByAddress, Who, address_text, label
from acb.web.on_loop import LoopBusy

# Our limits on what a client sends before its answer: all of it in this time and size.
_TIME_LIMIT = 10.0  # seconds
_SIZE_LIMIT = 16 * 1024  # without the body
_BODY_LIMIT = 64 * 1024
# Parameters of an address. The overlay sends 3 at most. Of 16 KB of the shortest, the parameters
# of one request took 0.4 MB, for as long as its answer was on the way.
_MOST_PARAMETERS = 32
_CHUNK = 4096
# In 10 s, as anybody can cause them. What the owner must see has a limit of its own, so that no
# flood of the others hides it.
_MOST_EVENTS = 100
_MOST_FAILURES = 5  # each has a trace, and the first ones tell what is wrong
_MOST_REFUSALS = 5  # for each address that has all its places, and for all places together
_MOST_ENDED = 5  # connections that made room for another address
# On Windows nothing wakes a thread that waits for a client, so it looks by itself.
_LOOK_UP = 0.1  # seconds
# How long a refused client may go on sending its body.
_DRAIN_TIME = 1.0  # seconds
# An answer may take this long in all, and `_TIME_LIMIT` without any progress. It goes out in
# pieces, as a large one can take a slow client minutes, and a stop must not wait for that.
_ANSWER_LIMIT = 300.0  # seconds
_PIECE = 64 * 1024
# How much the system may take before the client does. On Linux it would grow to megabytes, and
# then a slow client shows no progress for longer than the limit.
_SEND_BUFFER = 64 * 1024
# Each connection has a thread, and a slow client can hold it for minutes.
_MOST_CONNECTIONS = 256  # at once
# One overlay was seen to ask for 9 files in a second, each answered in milliseconds. This leaves
# 4 at once for each of 8 consoles behind one router.
_MOST_PER_ADDRESS = 32
# A connection that has to make room is over only when its thread has seen it, up to `_LOOK_UP`
# later. The newcomer does not wait for that, so for so long there are more threads than places.
# This many: as many newcomers in one tenth of a second as one address may have.
_MOST_MAKING_ROOM = 32

_END = re.compile(rb"\r?\n\r?\n")
# A path is logged up to the first other character: a client may have escaped its `?`.
_PLAIN_PATH = re.compile(r"[\w./:-]{0,200}", re.ASCII)
_PLAIN_NUMBER = re.compile(r"[0-9]+")
_HALF_ESCAPE = re.compile(r"%(?![0-9A-Fa-f]{2})")
_TOKEN = re.compile(r"[A-Za-z0-9_-]{1,64}")
# What the parser notes about a header line that it cannot read. After the first of these it takes
# all lines that follow for a body, so a length or a token among them would be missed.
_BROKEN_HEAD = (
    errors.MissingHeaderBodySeparatorDefect,
    errors.FirstHeaderLineIsContinuationDefect,
    errors.MisplacedEnvelopeHeaderDefect,
    errors.InvalidHeaderDefect,
)

_log = EventLog("web")


@dataclass(frozen=True)
class WebRequest:
    """Shows only its method, as the rest can hold secrets."""

    method: str  # GET or POST
    path: str = field(repr=False)  # decoded
    query: Mapping[str, str] = field(repr=False)
    body: bytes = field(default=b"", repr=False)
    token: str = field(default="", repr=False)  # the header `Token`, if it can be one of ours


@dataclass(frozen=True)
class Response:
    status: int
    body: bytes = b""
    headers: Mapping[str, str] = field(default_factory=dict)
    note: str = ""  # for the log
    #: Whether something in the server went wrong, whatever the status. Only counted. To be busy
    #: is no failure, and neither is a request that nobody could answer.
    failed: bool = field(default=False, compare=False)
    #: Lives until the answer is sent, for who wants to know whether `body` is still in use.
    held: object = field(default=None, repr=False, compare=False)


#: Answers a request. It runs on the thread of that request. `LoopBusy` becomes a 503.
type Route = Callable[[WebRequest], Response]

#: Gets the `Response.failed` of each answer, on the thread of the request.
type Count = Callable[[bool], object]


class HttpListener:
    """Answers GET and POST for the paths in `routes`, and 404 for others.

    A key that ends in "/" answers every path that starts with it, and the longest match wins. Any
    other key is one path.

    `count` is told of each answer, also of one that the client did not get whole.

    It has its port once it is made, but answers only after `start`. An `OSError` for a port that
    cannot be had names it in `strerror`.
    """

    def __init__(
        self, host: str, port: int, routes: Mapping[str, Route], count: Count | None = None
    ) -> None:
        try:
            self._server = _Server(host, port, routes, count)
        except OSError as error:
            raise _explained(error, port) from error
        self.port: int = self._server.socket.getsockname()[1]
        self._thread: threading.Thread | None = None

    @property
    def refused(self) -> int:
        """The connections since the start that were closed at once, as they found no place."""
        return self._server.refused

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


@dataclass(eq=False)
class _Place:
    """That of one connection. Its own thread and that of the listener use it."""

    address: str
    opened: float
    answering: float | None = None  # since when
    makes_room: bool = False  # its thread has to end it


class _Places:
    """The connections that each IP address has open. One without any leaves nothing here.

    When all places are taken, an address that has fewer than another gets one of the other's. An
    address cannot be invented in TCP, so to share by address is fair. Who keeps many connections
    open then loses the first, and an honest client, whose answers take milliseconds, the last.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._taken: dict[str, dict[Any, _Place]] = {}  # by address and by socket

    def __len__(self) -> int:
        """The connections that are open, also those that make room."""
        with self._lock:
            return sum(map(len, self._taken.values()))

    def take(self, request: Any, address: str) -> tuple[int, str]:
        """Takes a place for this socket. Returns 0, or else the limit that forbids it, and the
        address that has to end a connection for it, or ""."""
        with self._lock:
            # Those that have to end take no place from anybody any more.
            staying = {
                each: [place for place in places.values() if not place.makes_room]
                for each, places in self._taken.items()
            }
            own = len(staying.get(address, ()))
            if own >= _MOST_PER_ADDRESS:
                return _MOST_PER_ADDRESS, ""
            if sum(map(len, self._taken.values())) >= _MOST_CONNECTIONS + _MOST_MAKING_ROOM:
                return _MOST_CONNECTIONS, ""
            loser = ""
            if sum(map(len, staying.values())) >= _MOST_CONNECTIONS:
                most = max(map(len, staying.values()))
                # With only one more than `own` the two would change sides, again and again.
                if most <= own + 1:
                    return _MOST_CONNECTIONS, ""
                first = min(
                    (each for places in staying.values() if len(places) == most for each in places),
                    key=_first_to_end,
                )
                first.makes_room = True
                loser = first.address
            place = _Place(address, time.monotonic())
            self._taken.setdefault(address, {})[request] = place
            return 0, loser

    def of(self, request: Any, address: str) -> _Place:
        with self._lock:
            return self._taken[address][request]

    def give_back(self, request: Any, address: str) -> None:
        with self._lock:
            del self._taken[address][request]
            if not self._taken[address]:
                del self._taken[address]


def _first_to_end(place: _Place) -> tuple[bool, float]:
    """The one that has been answering longest comes first. Those whose request is not even here
    come last, as each of them ends soon by itself."""
    if place.answering is None:
        return True, place.opened
    return False, place.answering


class _Server(socketserver.ThreadingMixIn, socketserver.TCPServer):
    request_queue_size = 32
    # Elsewhere it is what lets a restarted server have its port at once. On Windows it would let
    # two programs share the port.
    allow_reuse_address = sys.platform != "win32"

    def __init__(
        self, host: str, port: int, routes: Mapping[str, Route], count: Count | None
    ) -> None:
        self.routes = routes
        self.count = count
        self.refused = 0  # only the listener's thread changes it
        self.stopping = False
        self.places = _Places()
        self._threads_of_requests: list[threading.Thread] = []
        self._events = Limit(_MOST_EVENTS, self._log_left_out)
        self._failures = Limit(_MOST_FAILURES, self._log_failures_left_out)
        self._all_taken = Limit(
            _MOST_REFUSALS,
            lambda count: self._log_places_left_out("web.too_many", _MOST_CONNECTIONS, "", count),
        )
        self._made_room = Limit(
            _MOST_ENDED,
            lambda count: self._log_places_left_out("web.made_room", _MOST_CONNECTIONS, "", count),
        )
        # For the listener's thread only, and for the one that stops it, once it has ended.
        self._address_full = LimitByAddress(
            _MOST_REFUSALS,
            lambda address, count: self._log_places_left_out(
                "web.too_many", _MOST_PER_ADDRESS, address, count
            ),
        )
        self._limits = (
            self._events,
            self._failures,
            self._all_taken,
            self._made_room,
            self._address_full,
        )
        super().__init__((host, port), _RequestHandler)

    def server_bind(self) -> None:
        if sys.platform == "win32":
            port = self.server_address[1]
            if port:
                _probe(port)
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def route(self, path: str) -> Route | None:
        found = [
            key
            for key in self.routes
            if path == key or (key.endswith("/") and path.startswith(key))
        ]
        return self.routes[max(found, key=len)] if found else None

    def process_request(self, request: Any, client_address: Any) -> None:
        """Gives the connection a thread, or closes it at once if it finds no place.

        In place of the original, which keeps a thread that could not be started, and then fails
        to wait for it at the stop.
        """
        limit, loser = self.places.take(request, client_address[0])
        if loser:
            self._log_made_room(loser)
        if limit:
            self.refused += 1
            self._log_too_many(client_address, limit)  # before the client can act on it
            # It sends the end and closes. Neither reads or waits for the client: what is left to
            # do is up to the system, as nobody sets SO_LINGER.
            self.shutdown_request(request)
            return
        try:
            thread = threading.Thread(
                target=self.process_request_thread, args=(request, client_address), daemon=False
            )
            thread.start()
        except BaseException:
            self.places.give_back(request, client_address[0])
            raise  # to `handle_error`, and then the connection is closed
        running = [each for each in self._threads_of_requests if each.is_alive()]
        self._threads_of_requests = [*running, thread]

    def process_request_thread(self, request: Any, client_address: Any) -> None:
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.places.give_back(request, client_address[0])

    def service_actions(self) -> None:
        """Called by `serve_forever` after each wait."""
        now = time.monotonic()
        for limit in self._limits:
            limit.tick(now)

    def server_close(self) -> None:
        super().server_close()
        for thread in self._threads_of_requests:
            thread.join()
        for limit in self._limits:
            limit.close()

    def may_log(self, level: int) -> bool:
        """Whether an event about a request may be logged, other than those with a limit of their
        own. To be asked before it is made."""
        return _log.enabled(level) and self._events.allows(time.monotonic())

    def log_failure(self, address: tuple[str, int], error: BaseException | None) -> None:
        if _log.enabled(logging.ERROR) and self._failures.allows(time.monotonic()):
            _log.error(
                "web.request_failed",
                "a request failed",
                who=Who(address=address_text(*address)),
                error=error,
            )

    def _log_too_many(self, address: tuple[str, int], limit: int) -> None:
        if not _log.enabled(logging.WARNING):
            return
        now = time.monotonic()
        if limit == _MOST_PER_ADDRESS:
            allowed = self._address_full.allows(address[0], now)
        else:
            allowed = self._all_taken.allows(now)
        if allowed:
            _log.warning(
                "web.too_many",
                "closed at once, as {limit} connections are open already",
                who=Who(address=address_text(*address)),
                limit=limit,
            )

    def _log_made_room(self, address: str) -> None:
        if _log.enabled(logging.WARNING) and self._made_room.allows(time.monotonic()):
            _log.warning(
                "web.made_room",
                "has to end a connection for another address, as all {limit} are taken and it "
                "has the most",
                who=Who(address=address),
                limit=_MOST_CONNECTIONS,
            )

    def _log_left_out(self, count: int) -> None:
        _log.warning(
            "web.events_left_out",
            "HTTP port {port}: {count} more events about requests left out",
            port=self.server_address[1],
            count=count,
        )

    def _log_failures_left_out(self, count: int) -> None:
        _log.warning(
            "web.events_left_out",
            "HTTP port {port}: {count} more {kind} left out",
            port=self.server_address[1],
            kind="web.request_failed",
            count=count,
        )

    def _log_places_left_out(self, kind: str, limit: int, address: str, count: int) -> None:
        """The `address` is "" for all places, or for many addresses together."""
        _log.warning(
            "web.events_left_out",
            "HTTP port {port}: {count} more {kind} for the limit of {limit} left out",
            who=Who(address=address),
            port=self.server_address[1],
            kind=kind,
            limit=limit,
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


def _decoded(path: str) -> str:
    """Raises `ValueError` if `path` is not percent-encoded UTF-8."""
    if _HALF_ESCAPE.search(path):
        raise ValueError("half an escape")
    # `http.server` reads the request line as Latin-1.
    return unquote_to_bytes(path.encode("latin-1")).decode("utf-8")


class _RequestHandler(BaseHTTPRequestHandler):
    """One connection, which is closed after its first answer."""

    server: _Server
    disable_nagle_algorithm = True  # it would hold back the last byte, which is sent by itself
    protocol_version = "HTTP/1.1"
    default_request_version = "HTTP/1.1"  # with 0.9 a refused request gets no status
    # What an answer needs, for a request that is refused before it is read.
    command: str | None = None  # type: ignore[assignment]
    path = ""
    request_version = protocol_version
    requestline = ""
    headers = Message()  # none

    _end = 0.0  # when the whole request must be here
    _received = b""  # the start of the body, which came with the head
    _expects_continue = False
    _refused = False

    def setup(self) -> None:
        super().setup()
        self._place = self.server.places.of(self.request, self.client_address[0])
        self.connection.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, _SEND_BUFFER)

    def handle(self) -> None:
        self._end = time.monotonic() + _TIME_LIMIT
        head = self._read_head()
        if head is not None:
            self.rfile.close()
            self.rfile = BytesIO(head)
            self.handle_one_request()
            if self._refused and (
                self._has_broken_head()
                or "Content-Length" in self.headers
                or "Transfer-Encoding" in self.headers
            ):
                self._drain()

    @property
    def _must_end(self) -> bool:
        """Whether the server stops, or another address needs this place."""
        return self.server.stopping or self._place.makes_room

    def _read_head(self) -> bytes | None:
        """The request without its body, or None if there is nothing more to do."""
        data = b""
        while not (found := _END.search(data)):
            if len(data) > _SIZE_LIMIT:
                self.send_error(HTTPStatus.REQUEST_HEADER_FIELDS_TOO_LARGE)
                return None
            chunk = self._receive()
            if not chunk:
                return None
            data += chunk
        self._received = data[found.end() :]
        return data[: found.end()]

    def _read_body(self, length: int) -> bytes | None:
        """The body, or None if it did not come."""
        if length and self._expects_continue:
            self.send_response_only(HTTPStatus.CONTINUE)
            self.end_headers()
        data = bytearray(self._received)
        while len(data) < length:
            chunk = self._receive()
            if not chunk:
                return None
            data += chunk
        return bytes(data[:length])

    def _receive(self) -> bytes:
        """What comes next. Nothing if the client ended, was too slow, or if this `_must_end`.

        A limit on each read alone would let a client trickle.
        """
        while not self._must_end:
            if time.monotonic() >= self._end:
                if self.server.may_log(logging.INFO):
                    _log.info(
                        "web.too_slow",
                        "sent no whole request in time",
                        who=Who(address=address_text(*self.client_address)),
                    )
                break
            self.connection.settimeout(_LOOK_UP)
            try:
                chunk: bytes = self.connection.recv(_CHUNK)
            except TimeoutError:
                continue
            finally:
                self.connection.settimeout(_TIME_LIMIT)  # for a `100 Continue`
            return chunk
        return b""

    def _drain(self) -> None:
        """Drops what a refused client still sends. To close the connection before that would
        reset it, and the client could lose the answer."""
        end = time.monotonic() + _DRAIN_TIME
        try:
            self.connection.shutdown(socket.SHUT_WR)
            self.connection.settimeout(_LOOK_UP)
            while not self._must_end and time.monotonic() < end:
                try:
                    if not self.connection.recv(_CHUNK):
                        return
                except TimeoutError:
                    continue
        except OSError:
            pass  # the client is gone, and has its answer or does not want it

    def do_GET(self) -> None:
        self._answer("GET")

    def do_POST(self) -> None:
        self._answer("POST")

    def handle_expect_100(self) -> bool:
        """Only notes it: a request that is refused gets no `100 Continue`."""
        self._expects_continue = True
        return True

    def _answer(self, method: str) -> None:
        try:
            target = urlsplit(self.path)
            path = _decoded(target.path)
            query = dict(
                parse_qsl(target.query, keep_blank_values=True, max_num_fields=_MOST_PARAMETERS)
            )
            length = self._body_length()
        except ValueError:
            self.send_error(HTTPStatus.BAD_REQUEST)
            return
        if length > _BODY_LIMIT:
            self.send_error(HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
            return
        route = self.server.route(path)
        if route is None:
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        body = self._read_body(length)
        if body is None:
            return
        try:
            response = route(WebRequest(method, path, query, body, self._token()))
        except LoopBusy:
            response = Response(HTTPStatus.SERVICE_UNAVAILABLE)
        except Exception as error:  # noqa: BLE001 - whatever the route raises
            self.server.log_failure(self.client_address, error)
            response = Response(HTTPStatus.INTERNAL_SERVER_ERROR, failed=True)
        self._respond(response)

    def _has_broken_head(self) -> bool:
        return any(isinstance(defect, _BROKEN_HEAD) for defect in self.headers.defects)

    def _body_length(self) -> int:
        """Raises `ValueError` for a body whose end cannot be told for sure."""
        if self._has_broken_head():
            raise ValueError("a header line that cannot be read")
        if "Transfer-Encoding" in self.headers:
            raise ValueError("an encoded body")
        lengths = self.headers.get_all("Content-Length", [])
        if not lengths:
            return 0
        if len(lengths) > 1 or not _PLAIN_NUMBER.fullmatch(lengths[0].strip(" \t")):
            raise ValueError("not one plain number")
        return int(lengths[0])

    def _token(self) -> str:
        """The header `Token`, or nothing if it cannot be one of ours."""
        tokens = self.headers.get_all("Token", [])
        text = tokens[0].strip(" \t") if len(tokens) == 1 else ""
        return text if _TOKEN.fullmatch(text) else ""

    def send_error(self, code: int, message: str | None = None, explain: str | None = None) -> None:
        """`http.server` calls this too, with texts that quote the request. They are dropped."""
        self._refused = True
        self._respond(Response(code))

    def _respond(self, response: Response) -> None:
        """The last byte waits for the log and the count, so that they have the answer before the
        client can act on it. If only this byte cannot be sent, the log has a whole answer that the
        client did not get.

        The head goes out with the start of the body, as the game has only been seen to take it so.
        No more than this first piece is copied: many clients may take a large body slowly.
        """
        self._place.answering = time.monotonic()
        head, body = self._head(response), memoryview(response.body)
        size = len(head) + len(body)
        room = max(_PIECE - len(head), 0)
        first, rest = memoryview(head + body[:room]), body[room:]
        if rest:
            sent = self._send(first, rest[:-1])
        else:
            sent = self._send(first[:-1])
        self._count(response)
        if sent < size - 1:
            if self.server.may_log(logging.INFO):
                self._log_cut_off(response, sent, size)
            return
        if self.server.may_log(logging.INFO):
            self._log_request(response)
        self._send((rest or first)[-1:])

    def _count(self, response: Response) -> None:
        if self.server.count:
            try:
                self.server.count(response.failed)
            except Exception as error:  # noqa: BLE001 - the client gets its answer all the same
                self.server.log_failure(self.client_address, error)

    def _head(self, response: Response) -> bytes:
        head = BytesIO()
        self.wfile = head  # where `http.server` writes it
        self.send_response_only(response.status, http.client.responses.get(response.status, ""))
        for name, value in response.headers.items():
            self.send_header(name, value)
        self.send_header("Date", self.date_time_string())
        self.send_header("Content-Length", str(len(response.body)))
        self.send_header("Connection", "close")
        self.end_headers()
        return head.getvalue()

    def _send(self, *parts: memoryview) -> int:
        """How many bytes of them were taken. Less than all if the client is gone or too slow, or
        if this `_must_end` and the client does not take the next piece at once."""
        end = time.monotonic() + _ANSWER_LIMIT
        progress = time.monotonic()
        sent = 0
        try:
            self.connection.settimeout(_LOOK_UP)
            for left in parts:
                while left:
                    try:
                        taken = self.connection.send(left[:_PIECE])
                        left = left[taken:]
                        sent += taken
                        progress = time.monotonic()
                    except TimeoutError:
                        pass
                    now = time.monotonic()
                    # After a try of each part, so that who waits for a small answer still gets it
                    # at the end.
                    if left and (self._must_end or now >= min(end, progress + _TIME_LIMIT)):
                        return sent
        except OSError:
            pass
        return sent

    def _log_cut_off(self, response: Response, sent: int, size: int) -> None:
        _log.info(
            "web.answer_cut_off",
            "{method} {path}: {status}, but only {sent} of {size} bytes went out",
            who=Who(address=address_text(*self.client_address)),
            method=self._plain_method(),
            path=self._plain_path(),
            status=response.status,
            token_label=label(self._token()),
            sent=sent,
            size=size,
        )

    def _log_request(self, response: Response) -> None:
        method = self._plain_method()
        if response.note:
            _log.info(
                "web.request",
                "{method} {path}: {status}, {note}",
                who=Who(address=address_text(*self.client_address)),
                method=method,
                path=self._plain_path(),
                status=response.status,
                token_label=label(self._token()),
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
                token_label=label(self._token()),
            )

    def _plain_method(self) -> str:
        return self.command if self.command and self.command in HTTPMethod.__members__ else "?"

    def _plain_path(self) -> str:
        try:
            path = urlsplit(self.path).path
        except ValueError:
            return "?"
        found = _PLAIN_PATH.match(path)
        return found[0] if found and found[0] else "?"

    def log_message(self, format: str, *args: Any) -> None:
        """Nothing: `_respond` logs."""
