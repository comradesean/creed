"""The two UDP ports of the game while the server runs: from a datagram to the event loop, and from
a call to who sent it."""

import asyncio
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from itertools import count

from acb.game import Matchmaking, OnlinePlayer, OverlayTokens
from acb.log import EventLog, Limit
from acb.prudp import Address, Arrivals, Budget, Connection, Standing, Transport, UdpPort
from acb.rmc import ServerRequest
from acb.services import Caller, Dispatcher, Session, StorageFailures
from acb.services.dispatcher import encode_call
from acb.services.secure import log_offline
from acb.storage import Players, StorageError

# The event loop takes datagrams for so long before it does something else. To wake it for each one
# would cost the receiver's thread more than all else: in a flood of 38,000 SYN packets a second it
# then took less than half of them from the socket, and lost as much of what the players sent.
_TAKING = 0.005  # seconds
_MOST_FAILURES = 5  # errors with datagrams that are logged in 10 s, for each port


# How a connection ends when nothing went wrong.
_QUIET_ENDS = ("disconnected", "the server stopped")

_log = EventLog("server")


@contextmanager
def logged_errors(step: str) -> Iterator[None]:
    """Keeps one failure from stopping a port."""
    try:
        yield
    except Exception as error:  # noqa: BLE001 - the port must go on
        _log.error("server.step_failed", "{step} failed", error=error, step=step)


class GamePort:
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
        self._lock = threading.Lock()  # guards the next two, which both threads change
        self._waiting = Arrivals(budget.used)
        self._woken = False  # whether `_take_all` is on its way or runs
        # Only for the receiver's thread, until that has ended.
        self._dropped = 0
        self._told_full: set[Standing] = set()  # of whom it was told that all places are taken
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
        with logged_errors("closing the connections"):
            self._transport.close()
        self._udp.close()
        with self._lock:  # a call of `_take_all` may still come, and finds nothing
            self._waiting.clear()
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
        standing = self._transport.standing(address)
        with self._lock:
            full = self._waiting.add(data, address, standing)
            wake = full is None and not self._woken
            if wake:
                self._woken = True
        if wake:
            try:
                self._loop.call_soon_threadsafe(self._take_all)
            except BaseException:
                with self._lock:  # or nothing would ever wake the loop again
                    self._woken = False
                raise
        if full is None:
            return
        self._dropped += 1
        if not full:
            self._budget.tell_share(host, now)
        elif standing not in self._told_full:
            # Each apart, so that a few packets of strangers do not hide that later all is full.
            self._told_full.add(standing)
            _log.warning(
                "server.datagrams_waiting",
                "UDP port {port}: {count} datagrams wait already, so more are dropped",
                port=self._udp.number,
                count=full,
            )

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
            taken = self._waiting.take()
            if taken is None:
                self._woken = False
                return False
        data, address, standing = taken
        host = address[0]
        # Nothing may leave here: the loop would not be woken again, and the port would be deaf.
        with self._logged_failures(now):
            # Asked again: it may have used up its budget while this waited.
            if self._budget.allows(host, now):
                try:
                    with self._logged_failures(now):
                        self._transport.receive(data, address, now)
                finally:
                    took = time.perf_counter() - began
                    with self._lock:
                        self._waiting.spend(standing, took)
                    self._budget.spend(host, took, now)
        return True

    @contextmanager
    def _logged_failures(self, now: float) -> Iterator[None]:
        """`logged_errors` for a datagram. Whoever can cause one could cause any number."""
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
        with logged_errors("sending again"):
            self._transport.tick(time.monotonic())


@dataclass
class _Shared:
    """What the open connections of one address have in common."""

    session: Session
    connections: int = 0


class PortCalls:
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
        failures: StorageFailures,
    ) -> None:
        self._dispatcher = dispatcher
        self._players = players
        self._matchmaking = matchmaking
        self._overlay_tokens = overlay_tokens
        self._failures = failures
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
                self._failures.log("CONNECT", caller, error)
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
