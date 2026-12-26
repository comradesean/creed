"""`App`: starts all parts of the server and stops them again."""

import asyncio
import errno
import os
import signal
import sys
import threading
import time
from collections import deque
from collections.abc import Callable, Iterator, Mapping
from contextlib import AsyncExitStack, contextmanager
from dataclasses import dataclass, replace
from datetime import datetime
from itertools import count
from pathlib import Path
from types import TracebackType
from typing import Any, Self

from acb.builds.all import ALL_BUILDS
from acb.capture import RunFolder, TrafficLog
from acb.config import Config
from acb.formats.catalog import Catalog, load_catalog
from acb.formats.news_file import NewsFile
from acb.formats.npticket import BadTicket, TicketChecker, Trust
from acb.formats.settings_archive import build_settings_archive
from acb.game import Matchmaking, OnlinePlayer, OverlayTokens
from acb.log import EventLog, Limit, clean_up, log_counts, start_logging, stop_logging
from acb.numbers import Known, Numbers, Seen
from acb.prudp import Address, Budget, Connection, TicketOffice, Transport, UdpPort
from acb.rmc import ServerRequest
from acb.services import (
    Caller,
    Dispatcher,
    SecureServer,
    Session,
    WorkThread,
    game_services,
)
from acb.services.account import privacy_statement
from acb.services.authentication import TRACKING_PRINCIPAL
from acb.services.dispatcher import (
    close_storage_failures,
    encode_call,
    log_storage_failed,
    tick_storage_failures,
)
from acb.services.secure import log_offline
from acb.status_file import StatusFile, StatusRounds
from acb.storage import Database, Players, StorageError, try_database
from acb.web import (
    PATH,
    ContentFolder,
    Count,
    HttpListener,
    OnLoop,
    OverlayApi,
    Route,
    close_overlay_events,
    online_config,
    online_config_route,
    pictures,
    tick_overlay_events,
)

_TICK = 0.1  # seconds between two calls of `Transport.tick` and of `Matchmaking.tick`
# Datagrams that wait for the event loop. More are dropped, as a full socket would do, and the
# client sends them again. With at most 4 KB each (`Transport.too_long`) they took 20 MB.
_MOST_WAITING = 4096
# Of them, those of one IP address, or a single one could keep out all others. A console sent 323
# datagrams in its busiest second and 217 in each of its busiest ten (122 captures). So this has
# room for half a second of eight at one address, while the event loop takes none.
_MOST_OF_ONE = 1024
# From an address that never received anything from us one is only taken while fewer than this wait.
# So a flood from invented addresses costs the event loop little, and what players send still finds
# the receiver's thread ready. A newcomer sends its first packets again until they are taken: every
# quarter of a second at first. The loop needs about 5 ms for so many.
_MOST_BEFORE_STRANGERS = 256
# The event loop takes datagrams for so long before it does something else. To wake it for each one
# would cost the receiver's thread more than all else: in a flood of 38,000 SYN packets a second it
# then took less than half of them from the socket, and lost as much of what the players sent.
_TAKING = 0.005  # seconds
_MOST_FAILURES = 5  # errors with datagrams that are logged in 10 s, for each port

# How a connection ends when nothing went wrong.
_QUIET_ENDS = ("disconnected", "the server stopped")

_log = EventLog("server")


class StartError(Exception):
    """The server cannot start; the message says why, in one line."""


# What a start needs. `check` tries each of these too.


def settings_archives(config: Config) -> dict[str, bytes]:
    """The settings archive of every build, by the name the game asks for."""
    archives = {}
    for build in ALL_BUILDS:
        folder = config.assets / "gamesettings" / Path(build.settings_archive).stem
        try:
            archives[build.settings_archive] = build_settings_archive(folder)
        except (OSError, ValueError) as error:
            raise StartError(
                f"server.assets: no settings archive from {folder}: {_reason(error)}"
            ) from error
    return archives


def privacy_text(config: Config) -> str:
    """The privacy statement. Without the file there is none, which is no error."""
    path = config.assets / "privacy.txt"
    try:
        text = path.read_text(encoding="utf-8-sig")
        privacy_statement(text)  # refuses one that does not fit
    except FileNotFoundError:
        return ""
    except (OSError, ValueError) as error:
        raise StartError(f"server.assets: {path}: {_reason(error)}") from error
    return text


def catalog_file(config: Config) -> Path:
    return config.assets / "uplay" / "catalog.json"


def uplay_catalog(config: Config) -> Catalog | None:
    """The Uplay rewards and actions. `None` without the file, which is no error."""
    path = catalog_file(config)
    try:
        return load_catalog(path)
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as error:
        raise StartError(f"server.assets: {path}: {_reason(error)}") from error


def content_folder(config: Config) -> Path | None:
    """Where the files lie that the Uplay overlay downloads. `None` if all is kept in memory."""
    return None if config.data is None else config.data / "content"


def missing_content(config: Config, catalog: Catalog) -> list[Path]:
    """The files that the Uplay overlay needs and that are not there, which is no error."""
    folder = content_folder(config)
    if folder is None:
        return []
    return [folder / name for name in ContentFolder(folder).missing(pictures(catalog))]


def news_file(config: Config) -> tuple[NewsFile, list[str]]:
    """The news of the menu, and what the owner should know about its file.

    The file may come later, and an item that cannot be shown is left out. Neither is an error.
    """
    path = config.assets / "news.json"
    news = NewsFile(path)
    try:
        return news, [f"{path}: {problem}" for problem in news.check()]
    except FileNotFoundError:
        return news, [f"there is no {path}, so the menu shows no news"]
    except (OSError, ValueError) as error:
        raise StartError(f"server.assets: {path}: {_reason(error)}") from error


def psn_keys_folder(config: Config) -> Path | None:
    """Where the keys of Sony lie that `ticket_checker` reads."""
    return None if config.data is None else config.data / "psn_keys"


def ticket_checker(config: Config) -> TicketChecker:
    rpcn_key = config.assets / "ticket_public.pem"
    try:
        return TicketChecker(
            Trust(config.ticket_trust), rpcn_key, psn_keys_folder(config), config.titles
        )
    except BadTicket as error:
        raise StartError(f"server.ticket_trust: {error}") from error


def try_runs(config: Config) -> None:
    """Whether a run could have its folder. For `check`, so it leaves nothing behind."""
    if problem := _folder_problem(config.runs):
        raise _runs_error(config, problem)


def try_data(config: Config) -> None:
    """Whether the database could be opened or made. For `check`, so it leaves nothing behind."""
    file = database_file(config)
    if file is None:
        return
    # SQLite needs files beside the database, so the folder matters also if that is there.
    if problem := _folder_problem(file.parent):
        raise StartError(f"server.data: no database in {file.parent}: {problem}")
    try:
        try_database(file)
    except StorageError as error:
        raise StartError(f"server.data: {error}") from error


def _folder_problem(wanted: Path) -> str:
    """Why nothing can be put in this folder, which need not be there yet, or nothing."""
    places = (wanted, *wanted.parents)
    try:
        folder = next((path for path in places if path.exists()), None)
        if folder is None:  # such as a drive that is not there
            return f"{places[-1]} does not exist"
        if not folder.is_dir():
            return f"{folder} is not a folder"
        trial = folder / f".acb-check-{os.getpid()}"
        trial.mkdir()
        trial.rmdir()
    except OSError as error:
        return _reason(error)
    return ""


def database_file(config: Config) -> Path | None:
    """`None` if the server keeps everything in memory."""
    return None if config.data is None else config.data / "acb.sqlite"


def _runs_error(config: Config, reason: str) -> StartError:
    return StartError(f"server.runs: no logs in {config.runs}: {reason}")


def open_udp(
    config: Config, setting: str, tap: Callable[[bool, Address, bytes], None] | None = None
) -> UdpPort:
    """The port that `setting` names, `login_port` or `secure_port`."""
    port = getattr(config, setting)
    try:
        return UdpPort(config.listen, port, pace=config.fragment_pace_ms / 1000, tap=tap)
    except OSError as error:
        raise _port_error(config, setting, error) from error


def open_http(
    config: Config, routes: Mapping[str, Route], count: Count | None = None
) -> HttpListener:
    try:
        return HttpListener(config.listen, config.http_port, routes, count)
    except OSError as error:
        raise _port_error(config, "http_port", error) from error


def _port_error(config: Config, setting: str, error: OSError) -> StartError:
    where = f"{config.listen} port {getattr(config, setting)}"
    name = "server.listen" if error.errno == errno.EADDRNOTAVAIL else f"server.{setting}"
    return StartError(f"{name}: cannot listen on {where}: {_reason(error)}")


def _reason(error: Exception) -> str:
    """Without the error number and the path that `str` adds to an `OSError`."""
    return (isinstance(error, OSError) and error.strerror) or str(error)


class App:
    """The whole server, while its `async with` block runs.

    Entering raises `StartError`, and then nothing is left open.
    """

    #: The ports in use, also if the settings say 0.
    login_port: int
    secure_port: int
    http_port: int
    #: Where this run's logs are.
    run_folder: Path
    #: Who is online, and their sessions.
    matchmaking: Matchmaking
    #: Which players the open Uplay overlays belong to.
    overlay_tokens: OverlayTokens
    _on_loop: OnLoop
    _hashing: WorkThread
    _players_at_start: int

    def __init__(self, config: Config) -> None:
        self._config = config
        self._parts: AsyncExitStack[bool | None] = AsyncExitStack()
        self._started = False

    async def __aenter__(self) -> Self:
        async with AsyncExitStack() as parts:
            self._start(parts)
            self._parts = parts.pop_all()
        return self

    async def __aexit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        await self._parts.__aexit__(kind, error, trace)

    def _start(self, parts: AsyncExitStack[bool | None]) -> None:
        """Everything put in `parts` is closed in reverse, whether or not the start succeeds."""
        config = self._config
        self._open_logs(parts)
        try:
            self._open_parts(parts)
        except StartError as error:
            # The command prints the error as well, but only to its window.
            _log.error(
                "server.not_started", "the server did not start: {reason}", reason=str(error)
            )
            raise
        except Exception as error:
            _log.error("server.not_started", "the server did not start", error=error)
            raise
        _log.info(
            "server.started",
            "server started: login on UDP {login_port}, secure server on UDP {secure_port}, "
            "HTTP on {http_port}; listening on {listen}, the game is told {told_address}; "
            "logs in {run_folder}; {players} players in {database}",
            login_port=self.login_port,
            secure_port=self.secure_port,
            http_port=self.http_port,
            listen=config.listen,
            told_address=config.address,
            run_folder=str(self.run_folder),
            database=str(database_file(config) or "memory"),
            players=self._players_at_start,
            console_levels=str(config.logging.console),
            file_levels=str(config.logging.file),
            keep_runs=config.logging.keep_runs,
            run_megabytes=config.logging.run_megabytes,
            traffic_log=config.traffic_log,
            ticket_trust=config.ticket_trust,
            titles=config.titles,
            fragment_pace_ms=config.fragment_pace_ms,
            peer_port_remap=config.peer_port_remap,
            starting_xp=config.starting_xp,
            cross_mode=config.cross_mode,
            sign_up_units=config.sign_up_units,
            granted_privileges=config.granted_privileges,
            sign_in_screen=config.sign_in_screen,
            credential_edits=config.credential_edits,
            project_legacy=str(config.project_legacy),
            # With the compiler, on one line.
            python=" ".join(sys.version.split()),
        )
        self._started = True
        # Only now, or starts that fail again and again would push out the logs of good runs.
        clean_up(config.runs, config.logging.keep_runs, self.run_folder)

    def _open_logs(self, parts: AsyncExitStack[bool | None]) -> None:
        config = self._config
        try:
            self.run_folder = RunFolder.create(config.runs, now=datetime.now()).path
            # Before the start, so that it comes after all that is logged at the end.
            parts.callback(stop_logging)
            start_logging(self.run_folder, config.logging)
            parts.push(self._log_end)
            loop = asyncio.get_running_loop()
            parts.callback(loop.set_exception_handler, loop.get_exception_handler())
            loop.set_exception_handler(_log_loop_error)
        except OSError as error:
            raise _runs_error(config, _reason(error)) from error
        except RuntimeError as error:  # the system gives no more threads
            raise StartError(str(error)) from error

    def _open_parts(self, parts: AsyncExitStack[bool | None]) -> None:
        config = self._config
        archives = settings_archives(config)
        privacy = privacy_text(config)
        checker = ticket_checker(config)
        catalog = uplay_catalog(config)
        if catalog is None:
            _log.warning(
                "server.catalog_missing",
                "there is no {file}, so no Uplay action earns units",
                file=str(catalog_file(config)),
            )
        if missing := missing_content(config, catalog or Catalog()):
            _log.warning(
                "server.overlay_files_missing",
                "the Uplay overlay lacks {count} of its files, the first is {file}. "
                "This makes them: python -m acb overlay build",
                count=len(missing),
                file=str(missing[0]),
            )
        news, _ = news_file(config)
        news.items()  # which logs what is wrong with the file, now and not at the first call
        tap = None
        if config.traffic_log:
            path = self.run_folder / "traffic.acbcap"
            try:
                traffic = TrafficLog(path)
            except OSError as error:
                raise StartError(f"server.traffic_log: {path}: {_reason(error)}") from error
            parts.callback(traffic.close)
            tap = traffic.record
        # After the ports are closed, and before the log is.
        parts.callback(close_storage_failures)
        parts.callback(close_overlay_events)
        budget = Budget()  # one for both ports
        parts.callback(budget.close)
        try:
            database = Database(database_file(config))
            parts.callback(database.close)
            self._players_at_start = database.players.count()
            database.accounts.count()  # the first time takes longest, so before anybody plays
        except StorageError as error:
            raise StartError(f"server.data: {error}") from error
        live = Numbers(time.monotonic)
        rounds = StatusRounds(live, StatusFile(self.run_folder))
        # After all that is counted has ended, and before the database is closed.
        parts.callback(_close_rounds, rounds)

        login = open_udp(config, "login_port", tap)
        parts.callback(login.close)
        secure = open_udp(config, "secure_port", tap)
        parts.callback(secure.close)
        self.login_port, self.secure_port = login.number, secure.number
        self.overlay_tokens = OverlayTokens()
        self._on_loop = OnLoop(asyncio.get_running_loop())
        overlay = OverlayApi(
            database,
            catalog or Catalog(),
            self.overlay_tokens,
            self._on_loop,
            credential_edits=config.credential_edits,
        )
        routes = {
            PATH: online_config_route(online_config(config.address, self.login_port)),
            "/UplayServices/": overlay.answer,
        }
        if folder := content_folder(config):
            routes["/u/Uplay/"] = ContentFolder(folder).answer
        http = open_http(config, routes, live.web)
        parts.callback(http.stop)
        self.http_port = http.port

        # One for both ports: a ticket from the login port is shown at the other.
        tickets = TicketOffice()
        numbers = count(1)
        self.matchmaking = Matchmaking(cross_mode=config.cross_mode)
        self._hashing = WorkThread(asyncio.get_running_loop().call_soon_threadsafe)
        parts.callback(self._hashing.close)
        dispatcher = Dispatcher(
            game_services(
                database=database,
                matchmaking=self.matchmaking,
                overlay_tokens=self.overlay_tokens,
                secure_server=SecureServer(config.address, self.secure_port),
                issue_ticket=tickets.issue,
                checker=checker,
                archives=archives,
                privacy=privacy,
                starting_xp=config.starting_xp,
                remap_peer_port=config.peer_port_remap,
                sign_in_screen=config.sign_in_screen,
                catalog=catalog or Catalog(),
                sign_up_units=config.sign_up_units,
                granted_privileges=config.granted_privileges,
                news=news,
                project_legacy=config.project_legacy,
            ),
            trust=checker.trust,
            run_later=self._hashing.run,
            charge=budget.spend,
            count=live.call,
        )
        parts.callback(dispatcher.close)
        ports = []
        for udp in (login, secure):
            calls = _Calls(dispatcher, database.players, self.matchmaking, self.overlay_tokens)
            transport = Transport(
                calls,
                udp,
                address=config.address,
                port=udp.number,
                tickets=tickets,
                enforce=checker.trust is Trust.ENFORCE,
                numbers=numbers,
                keeps_players=udp is secure,
                shared_principal=TRACKING_PRINCIPAL,
            )
            calls.send, calls.reply = transport.push, transport.reply
            port = _Port(udp, transport, budget, asyncio.get_running_loop())
            parts.callback(port.close)
            ports.append(port)
        known = Known(database, time.monotonic)
        live.look = lambda: _look(ports, budget, self.matchmaking, dispatcher, http, known)
        parts.push_async_callback(
            _cancel,
            asyncio.create_task(_tick(ports, budget, self.matchmaking, dispatcher, live, rounds)),
        )
        # The first to be closed: the stop of the listener waits for its requests, and on this
        # thread. One that waited for the event loop meanwhile would never end.
        parts.callback(self._on_loop.close)
        try:
            for port in ports:
                port.start()
            http.start()
        except RuntimeError as error:  # the system gives no more threads
            raise StartError(str(error)) from error
        rounds.begin(time.monotonic())

    def _log_end(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        """`error` may also come from a part that could not be closed."""
        if not self._started:
            return
        # Ctrl-C and a cancelled run are no `Exception`. They end the server as it should.
        if isinstance(error, Exception):
            _log.error("server.failed", "the server was ended by an error", error=error)
        else:
            _log.info("server.stopped", "server stopped")


def _log_loop_error(loop: asyncio.AbstractEventLoop, context: dict[str, Any]) -> None:
    """In the place of asyncio's own report, which shows the message of the error and the
    arguments of the callback: both can hold what a client sent.

    In its debug mode asyncio also logs slow callbacks with their arguments, and that does not
    come through here. So a callback is never given what a client sent.
    """
    _log.error(
        "server.loop_error",
        "something failed on the event loop, outside of what looks after it",
        error=context.get("exception"),
    )


class _Port:
    """Brings the datagrams of one UDP port from its receiver thread to the event loop, where
    its `Transport` runs, and with it the services and the database. What comes from an address
    that is over its `budget` is dropped without an answer, so that the client sends it again."""

    def __init__(
        self,
        udp: UdpPort,
        transport: Transport,
        budget: Budget,
        loop: asyncio.AbstractEventLoop,
    ) -> None:
        self._udp = udp
        self._transport = transport
        self._budget = budget
        self._loop = loop
        self._lock = threading.Lock()  # guards the next three, which both threads change
        self._waiting: deque[tuple[bytes, Address]] = deque()
        self._held: dict[str, int] = {}  # how many of them each IP address has, never 0
        self._woken = False  # whether `_take_all` is on its way or runs
        # Only for the receiver's thread, until that has ended.
        self._dropped = 0
        self._told_full: set[int] = set()  # which of the two limits were told of
        self._failures = Limit(_MOST_FAILURES, self._log_left_out)

    @property
    def connections(self) -> int:
        return self._transport.connections

    @property
    def dropped(self) -> int:
        """The datagrams that found no place, for any thread to read."""
        return self._dropped

    def start(self) -> None:
        self._udp.start(self._deliver)

    def close(self) -> None:
        with _logged_errors("closing the connections"):
            self._transport.close()
        self._udp.close()
        with self._lock:  # a call of `_take_all` may still come, and finds nothing
            self._waiting.clear()
            self._held.clear()
        self._failures.close()
        if self._dropped:
            _log.warning(
                "server.datagrams_dropped",
                "UDP port {port} dropped {count} datagrams",
                port=self._udp.number,
                count=self._dropped,
            )

    def _deliver(self, data: bytes, address: Address) -> None:
        """On the receiver's thread. What is dropped here costs the event loop nothing."""
        host = address[0]  # without the port, which a client can change at will
        now = time.monotonic()
        # What is too long is dropped here too, or a few thousand of them would fill the memory.
        if not self._budget.allows(host, now) or self._transport.too_long(data, address, now):
            return
        most = _MOST_WAITING if self._transport.knows(address) else _MOST_BEFORE_STRANGERS
        with self._lock:
            held = self._held.get(host, 0)
            waiting = len(self._waiting)
            if taken := held < _MOST_OF_ONE and waiting < most:
                self._held[host] = held + 1
                self._waiting.append((data, address))
                wake, self._woken = not self._woken, True
        if taken:
            if wake:
                self._loop.call_soon_threadsafe(self._take_all)
            return
        self._dropped += 1
        if waiting >= most:
            # Apart, so that a few packets of strangers do not hide that later all is full.
            full = _MOST_WAITING if waiting >= _MOST_WAITING else most
            if full not in self._told_full:
                self._told_full.add(full)
                _log.warning(
                    "server.datagrams_waiting",
                    "UDP port {port}: {count} datagrams wait already, so more are dropped",
                    port=self._udp.number,
                    count=waiting,
                )
        else:
            self._budget.tell_share(host, now)

    def _take_all(self) -> None:
        """Takes what waits. After `_TAKING` the rest has to wait for what else the loop has to do,
        such as the other port."""
        end = time.monotonic() + _TAKING
        while self._take():
            if time.monotonic() >= end:
                self._loop.call_soon(self._take_all)
                return

    def _take(self) -> bool:
        """Takes the next one. False if none waits, and then the next to come wakes the loop."""
        began = time.perf_counter()
        now = time.monotonic()
        with self._lock:
            if not self._waiting:
                self._woken = False
                return False
            data, address = self._waiting.popleft()
            host = address[0]
            left = self._held.pop(host) - 1
            if left:
                self._held[host] = left
        # Nothing may leave here: the loop would not be woken again, and the port would be deaf.
        with self._logged_failures(now):
            # Asked again: it may have used up its budget while this waited.
            if self._budget.allows(host, now):
                try:
                    with self._logged_failures(now):
                        self._transport.receive(data, address, now)
                finally:
                    self._budget.spend(host, time.perf_counter() - began, now)
        return True

    @contextmanager
    def _logged_failures(self, now: float) -> Iterator[None]:
        """`_logged_errors` for a datagram. Whoever can cause one could cause any number."""
        try:
            yield
        except Exception as error:  # noqa: BLE001 - the port must go on
            if self._failures.allows(now):
                _log.error("server.step_failed", "{step} failed", error=error, step="a datagram")

    def _log_left_out(self, count: int) -> None:
        _log.warning(
            "server.datagram_failures_left_out",
            "UDP port {port}: {count} more datagrams failed and were not logged",
            port=self._udp.number,
            count=count,
        )

    def tick(self) -> None:
        self._failures.tick(time.monotonic())
        with _logged_errors("sending again"):
            self._transport.tick(time.monotonic())


def _look(
    ports: list[_Port],
    budget: Budget,
    matchmaking: Matchmaking,
    dispatcher: Dispatcher,
    http: HttpListener,
    known: Known,
) -> Seen:
    """What the parts of the server know, for the live numbers."""
    logged = log_counts()
    players_known, accounts_known = known.read()
    return Seen(
        players_online=len(matchmaking.players),
        most_players_online=matchmaking.players.most,
        sessions=len(matchmaking.sessions),
        players_in_sessions=matchmaking.sessions.players(),
        connections=sum(port.connections for port in ports),
        warnings=logged.warnings,
        errors=logged.errors,
        datagrams_dropped=budget.refused + sum(port.dropped for port in ports),
        requests_refused_busy=http.refused + dispatcher.without_room,
        players_known=players_known,
        accounts_known=accounts_known,
        log_events_lost=logged.lost,
    )


def _close_rounds(rounds: StatusRounds) -> None:
    with _logged_errors("writing the last live numbers"):
        rounds.close(time.monotonic())


async def _tick(
    ports: list[_Port],
    budget: Budget,
    matchmaking: Matchmaking,
    dispatcher: Dispatcher,
    live: Numbers,
    rounds: StatusRounds,
) -> None:
    planned = time.monotonic() + _TICK
    while True:
        await asyncio.sleep(_TICK)
        now = time.monotonic()
        with _logged_errors("measuring the event loop"):
            live.loop_late(now - planned)
        planned = now + _TICK  # from here, so that what this does itself counts too
        for port in ports:
            port.tick()
        with _logged_errors("looking after the budget"):
            budget.tick(time.monotonic())
        with _logged_errors("looking after the sessions"):
            matchmaking.tick()
        with _logged_errors("counting what the database refused"):
            tick_storage_failures(time.monotonic())
        with _logged_errors("counting the calls that were refused"):
            dispatcher.tick(time.monotonic())
        with _logged_errors("counting the requests of overlays"):
            tick_overlay_events(time.monotonic())
        with _logged_errors("collecting the live numbers"):
            rounds.tick(time.monotonic())


async def _cancel(task: asyncio.Task[None]) -> None:
    task.cancel()
    await asyncio.wait([task])


@contextmanager
def _logged_errors(step: str) -> Iterator[None]:
    """Keeps one failure from stopping a port."""
    try:
        yield
    except Exception as error:  # noqa: BLE001 - the port must go on
        _log.error("server.step_failed", "{step} failed", error=error, step=step)


@dataclass
class _Shared:
    """What the open connections of one address have in common."""

    session: Session
    connections: int = 0


class _Calls:
    """The `Handler` of one port: knows the `Caller` of each connection, has its calls answered,
    and tells the matchmaking when its player is gone. A token of the overlay ends with it, or
    before that, when the connection no longer stands for the same proven player."""

    #: `Transport.push` and `Transport.reply`. The transport is made with its handler, so these are
    #: set after it.
    send: Callable[[Connection, bytes], bool]
    reply: Callable[[Connection, bytes], bool]

    def __init__(
        self,
        dispatcher: Dispatcher,
        players: Players,
        matchmaking: Matchmaking,
        overlay_tokens: OverlayTokens,
    ) -> None:
        self._dispatcher = dispatcher
        self._players = players
        self._matchmaking = matchmaking
        self._overlay_tokens = overlay_tokens
        self._shared: dict[Address, _Shared] = {}

    def opened(self, connection: Connection) -> None:
        shared = self._shared.setdefault(connection.address, _Shared(Session()))
        shared.connections += 1
        numbers = count(1)

        def push(request: ServerRequest) -> bool:
            return self.send(connection, encode_call(request, next(numbers)))

        connection.context = Caller(
            connection.address, shared.session, push=push, connection=connection.number
        )

    def identified(self, connection: Connection) -> None:
        caller: Caller = connection.context
        # Without a ticket there is only a number, and the name is that of the player who has it.
        if not connection.name:
            try:
                connection.name = self._players.name_of(connection.principal) or ""
            except StorageError as error:
                log_storage_failed("CONNECT", caller, error)
        with self._token_only_for_the_same(caller):
            caller.principal, caller.name = connection.principal, connection.name

    def message(self, connection: Connection, data: bytes) -> bytes | None:
        caller: Caller = connection.context
        with self._token_only_for_the_same(caller):
            reply = self._dispatcher.answer(
                data, caller, lambda later: self.reply(connection, later)
            )
        # After a Login they are known, and the transport logs them.
        connection.principal, connection.name = caller.principal, caller.name
        return reply

    @contextmanager
    def _token_only_for_the_same(self, caller: Caller) -> Iterator[None]:
        """Ends the token if the caller is another player afterwards, or is no longer vouched
        for. A registration that proves the same player again changes neither."""
        principal, vouched = caller.principal, caller.vouched
        try:
            yield
        finally:
            if caller.principal != principal or (vouched and not caller.vouched):
                self._overlay_tokens.end(caller.connection)

    def closed(self, connection: Connection, reason: str) -> None:
        caller: Caller = connection.context
        caller.closed = True
        self._overlay_tokens.end(connection.number)
        shared = self._shared[connection.address]
        shared.connections -= 1
        if not shared.connections:
            del self._shared[connection.address]
        # Only a registration makes a player, so the login connection and Tracking have none.
        if caller.player is not None:
            self._depart(caller.player, connection, reason)

    def _depart(self, player: OnlinePlayer, connection: Connection, reason: str) -> None:
        """The end of a registration that a newer one replaced was told when that came."""
        if not self._matchmaking.players.has(player):
            return
        gone = self._matchmaking.depart(player)
        # The connection may have signed in as somebody else since.
        who = replace(connection.who, player=player.name, principal=player.principal)
        log_offline(who, reason, gone, quiet=reason in _QUIET_ENDS)


async def serve(config: Config) -> None:
    """Runs the server until Ctrl-C, Ctrl-Break or SIGTERM. Raises like `App`."""
    stop = asyncio.Event()
    with _on_signals(stop):
        async with App(config):
            await stop.wait()


@contextmanager
def _on_signals(stop: asyncio.Event) -> Iterator[None]:
    """Sets `stop`, instead of ending the program at once."""
    loop = asyncio.get_running_loop()
    names = ("SIGINT", "SIGTERM", "SIGBREAK")  # The last one is only on Windows.
    numbers = [getattr(signal, name) for name in names if hasattr(signal, name)]
    earlier = [
        (number, signal.signal(number, lambda *_: loop.call_soon_threadsafe(stop.set)))
        for number in numbers
    ]
    try:
        yield
    finally:
        for number, handler in earlier:
            signal.signal(number, handler)
