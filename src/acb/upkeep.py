"""What the server does again and again while it runs, whether or not anybody sends something."""

import asyncio
import time
from collections.abc import Sequence

from acb.game import Matchmaking
from acb.log import log_counts
from acb.numbers import Known, Numbers, Seen
from acb.ports import GamePort, logged_errors
from acb.prudp import Budget
from acb.services import Dispatcher, GradeUpdates, StorageFailures
from acb.status_file import StatusRounds
from acb.web import HttpListener, OverlayEvents

_TICK = 0.1  # seconds between two passes, and so two calls of `Transport.tick`


class Upkeep:
    """Looks after the parts of a running server ten times a second, and has its live numbers
    collected and written.

    It is made before the parts that count in the numbers, as the last numbers are written when
    those are closed. `start` is given these parts.
    """

    _ports: Sequence[GamePort]
    _http: HttpListener
    _matchmaking: Matchmaking
    _dispatcher: Dispatcher
    _known: Known
    _task: asyncio.Task[None]

    def __init__(
        self,
        budget: Budget,
        failures: StorageFailures,
        overlay_events: OverlayEvents,
        grades: GradeUpdates,
        numbers: Numbers,
        rounds: StatusRounds,
    ) -> None:
        self._budget = budget
        self._failures = failures
        self._overlay_events = overlay_events
        self._grades = grades
        self._numbers = numbers
        self._rounds = rounds

    def start(
        self,
        ports: Sequence[GamePort],
        http: HttpListener,
        matchmaking: Matchmaking,
        dispatcher: Dispatcher,
        known: Known,
    ) -> None:
        """To be called on the event loop. Nothing is written before `begin_rounds`."""
        self._ports = ports
        self._http = http
        self._matchmaking = matchmaking
        self._dispatcher = dispatcher
        self._known = known
        self._numbers.look = self._look
        self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        self._task.cancel()
        await asyncio.wait([self._task])

    def begin_rounds(self) -> None:
        """For a server whose start has succeeded."""
        self._rounds.begin(time.monotonic())

    def close_rounds(self) -> None:
        """Has the last numbers written, if there were any."""
        with logged_errors("writing the last live numbers"):
            self._rounds.close(time.monotonic())

    async def _run(self) -> None:
        planned = time.monotonic() + _TICK
        while True:
            await asyncio.sleep(_TICK)
            now = time.monotonic()
            with logged_errors("measuring the event loop"):
                self._numbers.loop_late(now - planned)
            planned = now + _TICK  # from here, so that what this does itself counts too
            self._tick()

    def _tick(self) -> None:
        for port in self._ports:
            port.tick()
        with logged_errors("looking after the budget"):
            self._budget.tick(time.monotonic())
        with logged_errors("looking after the sessions"):
            self._matchmaking.tick()
        with logged_errors("counting what the database refused"):
            self._failures.tick(time.monotonic())
        with logged_errors("counting the calls that were refused"):
            self._dispatcher.tick(time.monotonic())
        with logged_errors("counting the requests of overlays"):
            self._overlay_events.tick(time.monotonic())
        with logged_errors("updating the templar grades"):
            self._grades.tick(time.monotonic())
        with logged_errors("collecting the live numbers"):
            self._rounds.tick(time.monotonic())

    def _look(self) -> Seen:
        """What the parts of the server know, for the live numbers."""
        logged = log_counts()
        players_known, accounts_known = self._known.read()
        players, sessions = self._matchmaking.players, self._matchmaking.sessions
        return Seen(
            players_online=len(players),
            most_players_online=players.most,
            sessions=len(sessions),
            players_in_sessions=sessions.players(),
            connections=sum(port.connections for port in self._ports),
            warnings=logged.warnings,
            errors=logged.errors,
            datagrams_dropped=self._budget.refused + sum(port.dropped for port in self._ports),
            requests_refused_busy=self._http.refused + self._dispatcher.without_room,
            players_known=players_known,
            accounts_known=accounts_known,
            log_events_lost=logged.lost,
        )
