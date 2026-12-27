"""`App`: starts all parts of the server and stops them again."""

import asyncio
import signal
import sys
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import AsyncExitStack, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from itertools import count
from pathlib import Path
from types import TracebackType
from typing import Any, Self

from acb.capture import RunFolder
from acb.config import Config
from acb.formats.catalog import Catalog
from acb.formats.news_file import NewsFile
from acb.formats.npticket import TicketChecker, Trust
from acb.game import Matchmaking, OverlayTokens, TemplarRules
from acb.log import EventLog, clean_up, start_logging, stop_logging
from acb.numbers import Known, Numbers
from acb.own_command import own_command
from acb.ports import GamePort, PortCalls
from acb.prudp import Address, Budget, TicketOffice, Transport, UdpPort
from acb.services import (
    Dispatcher,
    GradeUpdates,
    SecureServer,
    StorageFailures,
    WorkThread,
    game_services,
)
from acb.services.authentication import TRACKING_PRINCIPAL
from acb.startup import (
    StartError,
    catalog_file,
    content_folder,
    database_file,
    missing_content,
    missing_settings,
    news_file,
    open_http,
    open_traffic_log,
    open_udp,
    privacy_text,
    reason_of,
    runs_error,
    settings_archives,
    ticket_checker,
    uplay_catalog,
)
from acb.status_file import StatusFile, StatusRounds
from acb.storage import Database, StorageError
from acb.upkeep import Upkeep
from acb.web import (
    PATH,
    ContentFolder,
    HttpListener,
    OnLoop,
    OverlayApi,
    OverlayEvents,
    online_config,
    online_config_route,
)

_log = EventLog("server")


@dataclass(frozen=True)
class _Files:
    """What is read once, at the start."""

    archives: Mapping[str, bytes]
    privacy: str
    checker: TicketChecker
    catalog: Catalog  # empty without the file
    news: NewsFile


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
    # What several of the steps in `_open_parts` need, each set by the one that opens it.
    _failures: StorageFailures
    _overlay_events: OverlayEvents
    _budget: Budget
    _database: Database
    _players_at_start: int
    _grades: GradeUpdates
    _numbers: Numbers
    _upkeep: Upkeep
    _on_loop: OnLoop
    _tickets: TicketOffice
    _hashing: WorkThread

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
            templar_update=str(config.templar_update),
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
            raise runs_error(config, reason_of(error)) from error
        except RuntimeError as error:  # the system gives no more threads
            raise StartError(str(error)) from error

    def _open_parts(self, parts: AsyncExitStack[bool | None]) -> None:
        """Each step opens what the next ones need, so they are closed in the reverse order."""
        files = self._read_files()
        tap = self._open_traffic_log(parts)
        self._open_counts(parts)
        self._open_database(parts)
        self._open_numbers(parts)
        sockets = self._open_sockets(parts, tap)
        http = self._open_web(parts, files.catalog)
        dispatcher = self._open_services(parts, files)
        ports = self._open_ports(parts, sockets, dispatcher, files.checker.trust)
        self._run(parts, ports, http, dispatcher)

    def _read_files(self) -> _Files:
        config = self._config
        archives = settings_archives(config)
        for build, folder in missing_settings(config, archives).items():
            _log.warning(
                "server.settings_missing",
                "there is no {folder}, so version {build} of the game gets no settings archive",
                folder=str(folder),
                build=build,
            )
        privacy = privacy_text(config)
        checker = ticket_checker(config)
        catalog = uplay_catalog(config)
        if catalog is None:
            _log.warning(
                "server.catalog_missing",
                "there is no {file}, so no Uplay action earns units",
                file=str(catalog_file(config)),
            )
        catalog = catalog or Catalog()
        if missing := missing_content(config, catalog):
            _log.warning(
                "server.overlay_files_missing",
                "the Uplay overlay lacks {count} of its files, the first is {file}. "
                "This makes them: {command}",
                count=len(missing),
                file=str(missing[0]),
                command=own_command("overlay build", config.named),
            )
        news, _ = news_file(config)
        news.items()  # which logs what is wrong with the file, now and not at the first call
        return _Files(archives, privacy, checker, catalog, news)

    def _open_traffic_log(
        self, parts: AsyncExitStack[bool | None]
    ) -> Callable[[bool, Address, bytes], None] | None:
        """What records each datagram, if the settings want that."""
        if not self._config.traffic_log:
            return None
        traffic = open_traffic_log(self.run_folder / "traffic.acbcap")
        parts.callback(traffic.close)
        return traffic.record

    def _open_counts(self, parts: AsyncExitStack[bool | None]) -> None:
        """They tell what they left out after the ports are closed, and before the log is."""
        self._failures, self._overlay_events = StorageFailures(), OverlayEvents()
        parts.callback(self._failures.close)
        parts.callback(self._overlay_events.close)
        self._budget = Budget()  # one for both ports
        parts.callback(self._budget.close)

    def _open_database(self, parts: AsyncExitStack[bool | None]) -> None:
        try:
            self._database = Database(database_file(self._config))
            parts.callback(self._database.close)
            self._players_at_start = self._database.players.count()
            self._database.accounts.count()  # the first time takes longest, so before anybody plays
            self._grades = GradeUpdates(
                self._database.templar_weeks(TemplarRules()),
                self._config.templar_update,
                lambda: datetime.now(UTC),
            )
            self._grades.catch_up()  # also before anybody plays, as several weeks take a while
        except StorageError as error:
            raise StartError(f"server.data: {error}") from error

    def _open_numbers(self, parts: AsyncExitStack[bool | None]) -> None:
        self._numbers = Numbers(time.monotonic)
        rounds = StatusRounds(self._numbers, StatusFile(self.run_folder))
        self._upkeep = Upkeep(
            self._budget,
            self._failures,
            self._overlay_events,
            self._grades,
            self._numbers,
            rounds,
        )
        # After all that is counted has ended, and before the database is closed.
        parts.callback(self._upkeep.close_rounds)

    def _open_sockets(
        self,
        parts: AsyncExitStack[bool | None],
        tap: Callable[[bool, Address, bytes], None] | None,
    ) -> tuple[UdpPort, UdpPort]:
        """Those of the login port and of the secure port."""
        login = open_udp(self._config, "login_port", tap)
        parts.callback(login.close)
        secure = open_udp(self._config, "secure_port", tap)
        parts.callback(secure.close)
        self.login_port, self.secure_port = login.number, secure.number
        return login, secure

    def _open_web(self, parts: AsyncExitStack[bool | None], catalog: Catalog) -> HttpListener:
        config = self._config
        self.overlay_tokens = OverlayTokens()
        self._on_loop = OnLoop(asyncio.get_running_loop())
        overlay = OverlayApi(
            self._database,
            catalog,
            self.overlay_tokens,
            self._on_loop,
            self._overlay_events,
            credential_edits=config.credential_edits,
        )
        routes = {
            PATH: online_config_route(online_config(config.address, self.login_port)),
            "/UplayServices/": overlay.answer,
        }
        if folder := content_folder(config):
            routes["/u/Uplay/"] = ContentFolder(folder, self._overlay_events).answer
        http = open_http(config, routes, self._numbers.web)
        parts.callback(http.stop)
        self.http_port = http.port
        return http

    def _open_services(self, parts: AsyncExitStack[bool | None], files: _Files) -> Dispatcher:
        config = self._config
        # One for both ports: a ticket from the login port is shown at the other.
        self._tickets = TicketOffice()
        self.matchmaking = Matchmaking(cross_mode=config.cross_mode)
        self._hashing = WorkThread(asyncio.get_running_loop().call_soon_threadsafe)
        parts.callback(self._hashing.close)
        dispatcher = Dispatcher(
            game_services(
                database=self._database,
                matchmaking=self.matchmaking,
                overlay_tokens=self.overlay_tokens,
                secure_server=SecureServer(config.address, self.secure_port),
                issue_ticket=self._tickets.issue,
                checker=files.checker,
                archives=files.archives,
                privacy=files.privacy,
                starting_xp=config.starting_xp,
                remap_peer_port=config.peer_port_remap,
                sign_in_screen=config.sign_in_screen,
                catalog=files.catalog,
                sign_up_units=config.sign_up_units,
                granted_privileges=config.granted_privileges,
                news=files.news,
                project_legacy=config.project_legacy,
                failures=self._failures,
            ),
            self._failures,
            trust=files.checker.trust,
            run_later=self._hashing.run,
            charge=self._budget.spend,
            count=self._numbers.call,
        )
        parts.callback(dispatcher.close)
        return dispatcher

    def _open_ports(
        self,
        parts: AsyncExitStack[bool | None],
        sockets: tuple[UdpPort, UdpPort],
        dispatcher: Dispatcher,
        trust: Trust,
    ) -> list[GamePort]:
        _, secure = sockets
        numbers = count(1)  # of the connections, one for both ports
        ports = []
        for udp in sockets:
            calls = PortCalls(
                dispatcher,
                self._database.players,
                self.matchmaking,
                self.overlay_tokens,
                self._failures,
            )
            transport = Transport(
                calls,
                udp,
                address=self._config.address,
                port=udp.number,
                tickets=self._tickets,
                enforce=trust is Trust.ENFORCE,
                numbers=numbers,
                charge=self._budget.spend,
                keeps_players=udp is secure,
                shared_principal=TRACKING_PRINCIPAL,
            )
            calls.send, calls.reply = transport.push, transport.reply
            port = GamePort(udp, transport, self._budget, asyncio.get_running_loop())
            parts.callback(port.close)
            ports.append(port)
        return ports

    def _run(
        self,
        parts: AsyncExitStack[bool | None],
        ports: Sequence[GamePort],
        http: HttpListener,
        dispatcher: Dispatcher,
    ) -> None:
        """Lets the game and the overlay in."""
        known = Known(self._database, time.monotonic)
        self._upkeep.start(ports, http, self.matchmaking, dispatcher, known)
        parts.push_async_callback(self._upkeep.stop)
        # The first to be closed: the stop of the listener waits for its requests, and on this
        # thread. One that waited for the event loop meanwhile would never end.
        parts.callback(self._on_loop.close)
        try:
            for port in ports:
                port.start()
            http.start()
        except RuntimeError as error:  # the system gives no more threads
            raise StartError(str(error)) from error
        self._upkeep.begin_rounds()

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
