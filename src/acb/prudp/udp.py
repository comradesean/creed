"""One UDP port: its socket, a thread that receives and a thread that sends.

Threads, and not asyncio's endpoint: on Windows that one receives nothing more after the first
client that closed its socket, and its shortest pause is far above 2 ms. Both are measured, in
research/notes/2026-12-24-transport-measurements.md and in the design.
"""

import errno
import socket
import sys
import threading
import time
from collections import Counter, deque
from collections.abc import Callable
from contextlib import suppress

from acb.log import EventLog, Limit
from acb.prudp.outbox import Outgoing
from acb.prudp.packet import VPort
from acb.prudp.places import Address

_BUFFER = 65535  # the largest datagram, so that none is cut off or an error

# A socket that reports nothing but errors would keep a processor busy. Those about a packet that
# found nobody do not count: there is only one for each packet that we sent, and what others send
# waits behind them. 60 clients that vanished in a download caused thousands.
_MAX_ERRORS = 100  # in a row, before the receiver pauses
_PAUSE = 0.05  # seconds between two tries from then on

# So many small packets may wait that are sent at once, and so many of them for one IP address. It
# gets no more than are still free, so that some stay free for whoever has few. A console sent 323
# datagrams in its busiest second (122 captures). With an acknowledgement and a reply for each, this
# holds what eight at one address cause in a fifth of a second, while none leaves. Without a limit
# 1.7 million waited in a flood of small calls. What finds no place counts as lost: the client
# repeats what was not acknowledged, and we repeat a reply.
_MOST_URGENT = 4096
_MOST_URGENT_OF_ONE = 1024
# Of one IP address, before the next one has its turn. While somebody downloads there are up to 500
# turns in a second, so those eight get all they can cause.
_URGENT_AT_ONCE = 16

# So many small packets to who may have invented the address may wait. Anybody can cause any number:
# in a flood of SYN packets up to 42,000 waited, and the replies to players behind them. Who gets
# none asks again.
_MOST_LAST = 512
# So many of them for one IP address, and as above no more than are free: five addresses that began
# connections anew filled all, and newcomers got no answer. Eight consoles that sign in at one
# address get about 4 each.
_MOST_LAST_OF_ONE = 128
_LAST_AT_ONCE = 16  # of them, before the rest is looked at again; and of their paced ones too

# So many ports of one IP address get their next packet of a long reply before the pause, and fewer
# of those that go last. Each console has one port. Without a limit 600 ports of five addresses made
# a round so long that a newcomer waited 5 s for the 35 packets of the settings.
_PACED_OF_ONE = 16
_PACED_LAST_OF_ONE = 4

_MOST_FAILURES = 5  # that are logged in 10 s, for each port

_log = EventLog("connection")


class PortBusy(OSError):
    """Another program, or another socket of ours, has the port."""


class _Small:
    """Packets that need no pause between them. Each IP address has its turn, whatever its port is,
    which a client can change at will. Those of one address keep their order."""

    def __init__(self, most: int, most_of_one: int) -> None:
        self._most = most
        self._most_of_one = most_of_one
        self._of: dict[str, deque[tuple[Address, bytes, Outgoing | None]]] = {}  # none is empty
        self._waiting = 0  # in all of them

    def __len__(self) -> int:
        return self._waiting

    def add(self, address: Address, data: bytes, packet: Outgoing | None) -> bool:
        """False if there is no room."""
        held = len(self._of.get(address[0], ()))
        if held >= min(self._most - self._waiting, self._most_of_one):
            return False
        self._of.setdefault(address[0], deque()).append((address, data, packet))
        self._waiting += 1
        return True

    def take(self, turns: int, at_once: int) -> list[tuple[Address, bytes, Outgoing | None]]:
        """So many IP addresses have a turn with up to `at_once` packets, and then go to the end."""
        taken = []
        for _ in range(turns):
            if not self._of:
                break
            host = next(iter(self._of))
            waiting = self._of.pop(host)
            taken += [waiting.popleft() for _ in range(min(len(waiting), at_once))]
            if waiting:
                self._of[host] = waiting
        self._waiting -= len(taken)
        return taken

    def take_of_each(self, at_once: int) -> list[tuple[Address, bytes, Outgoing | None]]:
        return self.take(len(self._of), at_once)

    def clear(self) -> None:
        self._of.clear()
        self._waiting = 0


class UdpPort:
    """A `Link` over a real socket. Its methods can be called from any thread.

    `tap` is given every datagram, with whether it came in, on the thread that has it. `errors`
    counts what the socket reported. The usual one is a client that is gone. `Outgoing.sent_at`
    is by `time.monotonic`.
    """

    def __init__(
        self,
        host: str,
        port: int,
        *,
        pace: float = 0.002,
        tap: Callable[[bool, Address, bytes], None] | None = None,
    ) -> None:
        self._socket = _bind(host, port)
        self.number: int = self._socket.getsockname()[1]
        self.errors = 0
        self._pace = pace
        self._tap = tap
        self._failures = Limit(_MOST_FAILURES, self._log_left_out)  # of both threads
        self._receiver: threading.Thread | None = None
        self._sender: threading.Thread | None = None
        # Ends the receiver's pause. Not `_changed`, whose `notify` is meant for the sender.
        self._closed = threading.Event()
        # Guards everything below, and `errors`. Told when there is something to send.
        self._changed = threading.Condition()
        self._closing = False
        self._urgent = _Small(_MOST_URGENT, _MOST_URGENT_OF_ONE)
        self._paced: dict[Address, deque[tuple[VPort, bytes, Outgoing]]] = {}
        self._last = _Small(_MOST_LAST, _MOST_LAST_OF_ONE)
        self._paced_last: dict[Address, deque[tuple[VPort, bytes, Outgoing]]] = {}

    def start(self, deliver: Callable[[bytes, Address], None]) -> None:
        """Start both threads. `deliver` is called on the receiver thread."""
        receiver = threading.Thread(
            target=self._receive, args=(deliver,), name=f"udp-{self.number}-in", daemon=True
        )
        sender = threading.Thread(
            target=self._send_queued, name=f"udp-{self.number}-out", daemon=True
        )
        # `close` waits for these, so each is noted only once it runs.
        receiver.start()
        self._receiver = receiver
        sender.start()
        self._sender = sender

    def close(self) -> None:
        """End both threads. What still waits is not sent."""
        with self._changed:
            if self._closing:
                return
            self._closing = True
            self._urgent.clear()
            self._paced.clear()
            self._last.clear()
            self._paced_last.clear()
            self._changed.notify()
        self._closed.set()
        if self._sender:
            self._sender.join()
        # On Linux only this wakes a thread in `recvfrom`, although it also reports an error,
        # as the socket has no peer. On Windows closing is what wakes it.
        with suppress(OSError):
            self._socket.shutdown(socket.SHUT_RDWR)
        self._socket.close()
        if self._receiver:
            self._receiver.join()
        self._failures.close()
        if self.errors:
            _log.info(
                "port.socket_errors",
                "UDP port {port} had {count} socket errors",
                port=self.number,
                count=self.errors,
            )

    def send(self, address: Address, data: bytes, packet: Outgoing | None = None) -> None:
        self._add(self._urgent, address, data, packet)

    def send_last(self, address: Address, data: bytes, packet: Outgoing | None = None) -> None:
        self._add(self._last, address, data, packet)

    def _add(self, small: _Small, address: Address, data: bytes, packet: Outgoing | None) -> None:
        with self._changed:
            if self._closing:
                return
            if small.add(address, data, packet):
                self._changed.notify()
            elif packet:
                packet.sent_at = time.monotonic()  # as if it was lost, so that it is sent again

    def send_paced(
        self,
        address: Address,
        vport: VPort,
        packets: list[tuple[bytes, Outgoing]],
        *,
        last: bool = False,
    ) -> None:
        with self._changed:
            if packets and not self._closing:
                waiting = (self._paced_last if last else self._paced).setdefault(address, deque())
                waiting.extend((vport, data, packet) for data, packet in packets)
                self._changed.notify()

    def drop(self, address: Address, vport: VPort) -> int:
        dropped = 0
        with self._changed:
            for paced in (self._paced, self._paced_last):
                waiting = paced.pop(address, None)
                if not waiting:
                    continue
                kept = deque(item for item in waiting if item[0] != vport)
                if kept:
                    paced[address] = kept
                dropped += len(waiting) - len(kept)
        return dropped

    def _receive(self, deliver: Callable[[bytes, Address], None]) -> None:
        failures = 0  # in a row
        while True:
            if failures >= _MAX_ERRORS:
                self._closed.wait(_PAUSE)
            try:
                data, address = self._socket.recvfrom(_BUFFER)
            except OSError as error:
                if not self._count_error():
                    return
                if not _is_about_a_packet(error):
                    failures += 1
                continue
            failures = 0
            if self._closing:
                return
            self._record(True, address, data)
            try:
                deliver(data, address)
            except Exception as error:  # noqa: BLE001 - the port must go on
                if not self._closing and self._failures.allows(time.monotonic()):
                    _log.error(
                        "port.receiver_failed",
                        "UDP port {port}: handing on a datagram failed",
                        error=error,
                        port=self.number,
                    )

    def _send_queued(self) -> None:
        while True:
            with self._changed:
                while not (
                    self._urgent or self._paced or self._last or self._paced_last or self._closing
                ):
                    self._changed.wait()
                if self._closing:
                    return
                batch = self._urgent.take_of_each(_URGENT_AT_ONCE)
                paced = bool(self._paced or self._paced_last)
                batch += _one_of_each(self._paced, len(self._paced), _PACED_OF_ONE)
                batch += self._last.take(_LAST_AT_ONCE, 1)
                batch += _one_of_each(self._paced_last, _LAST_AT_ONCE, _PACED_LAST_OF_ONE)
            for address, data, outgoing in batch:
                self._transmit(address, data, outgoing)
            if paced:
                time.sleep(self._pace)

    def _transmit(self, address: Address, data: bytes, packet: Outgoing | None) -> None:
        self._record(False, address, data)
        try:
            self._socket.sendto(data, address)
        except OSError:
            self._count_error()
        except Exception as error:  # noqa: BLE001 - without its thread the port would be mute
            if self._failures.allows(time.monotonic()):
                _log.error(
                    "port.sender_failed",
                    "UDP port {port}: sending a datagram failed",
                    error=error,
                    port=self.number,
                )
        if packet:
            # After an error too: then it is late in time and is sent again.
            packet.sent_at = time.monotonic()

    def _log_left_out(self, count: int) -> None:
        _log.warning(
            "port.failures_left_out",
            "UDP port {port}: {count} more errors with datagrams left out",
            port=self.number,
            count=count,
        )

    def _count_error(self) -> bool:
        """Count a socket error. False if it only means that we are closing."""
        with self._changed:
            if self._closing:
                return False
            self.errors += 1
            return True

    def _record(self, inbound: bool, address: Address, data: bytes) -> None:
        tap = self._tap
        if tap is None:
            return
        try:
            tap(inbound, address, data)
        except Exception as error:  # noqa: BLE001 - the port must go on
            self._tap = None
            _log.error(
                "port.recording_ended",
                "UDP port {port}: no more datagrams are recorded",
                error=error,
                port=self.number,
            )


def _is_about_a_packet(error: OSError) -> bool:
    """Whether Windows says so that an earlier packet found nobody, or was too long on its way."""
    return isinstance(error, ConnectionResetError) or error.errno == errno.ENETRESET


def _one_of_each(
    paced: dict[Address, deque[tuple[VPort, bytes, Outgoing]]], most: int, most_of_one: int
) -> list[tuple[Address, bytes, Outgoing | None]]:
    """Takes the next packet of each of the first `most` addresses, which then go to the end. Of
    those with the same IP address only `most_of_one` have their turn."""
    taken: list[tuple[Address, bytes, Outgoing | None]] = []
    of: Counter[str] = Counter()
    for address in list(paced):
        if len(taken) == most:
            break
        if of[address[0]] == most_of_one:
            continue
        of[address[0]] += 1
        waiting = paced.pop(address)
        _, data, packet = waiting.popleft()
        taken.append((address, data, packet))
        if waiting:
            paced[address] = waiting
    return taken


def _bind(host: str, port: int) -> socket.socket:
    try:
        if sys.platform == "win32" and port:
            _probe(port)
        return _bind_exclusively(host, port)
    except OSError as error:
        # Another exclusive socket has it, or it is in a range that Windows reserved.
        denied = getattr(error, "winerror", None) == 10013
        if error.errno == errno.EADDRINUSE or denied:
            raise PortBusy(error.errno, f"UDP port {port} is in use or reserved") from error
        raise


def _probe(port: int) -> None:
    """Raises an `OSError` if another program has the port, on whatever address.

    Windows lets a socket on 127.0.0.1 have a port that another has on all addresses. The Go
    servers listen on [::], which receives IPv4 too, and beside that even 0.0.0.0 can be had. So
    ask for both. `_probe` in acb/web/listener.py is the same for TCP: keep the two alike, as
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
    # Never with SO_REUSEADDR: on Windows two programs could then share the port.
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    bound = socket.socket(family, socket.SOCK_DGRAM)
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
