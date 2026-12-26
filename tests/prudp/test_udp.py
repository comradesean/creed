"""The socket of a port and its two threads, on loopback."""

import errno
import queue
import socket
import sys
import threading
import time
from collections import deque
from collections.abc import Callable, Iterator
from contextlib import closing

import pytest
from server_log import caught

from acb.prudp import Address, Outgoing, PortBusy, UdpPort, VPort, udp

PLAYER = VPort(3, 15)
TRACKING = VPort(3, 14)

Received = queue.Queue[tuple[bytes, Address]]


@pytest.fixture
def received() -> Received:
    return queue.Queue()


@pytest.fixture
def port(received: Received) -> Iterator[UdpPort]:
    with closing(UdpPort("127.0.0.1", 0)) as port:
        port.start(lambda data, address: received.put((data, address)))
        yield port


@pytest.fixture
def client() -> Iterator[socket.socket]:
    with new_client() as client:
        yield client


def new_client() -> socket.socket:
    client = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    client.bind(("127.0.0.1", 0))
    client.settimeout(5)
    return client


def packets(count: int, prefix: bytes = b"") -> list[tuple[bytes, Outgoing]]:
    return [(prefix + bytes((i,)), Outgoing(True, 1, i + 1, b"")) for i in range(count)]


def eventually(condition: object) -> None:
    assert callable(condition)
    end = time.perf_counter() + 5
    while not condition():
        assert time.perf_counter() < end, "it did not happen within 5 seconds"
        time.sleep(0.001)


def test_it_receives_and_sends(port: UdpPort, received: Received, client: socket.socket) -> None:
    client.sendto(b"hello", ("127.0.0.1", port.number))
    assert received.get(timeout=5) == (b"hello", client.getsockname())
    packet = Outgoing(False, 0, 1, b"")
    before = time.monotonic()
    port.send(client.getsockname(), b"answer", packet)
    assert client.recvfrom(100) == (b"answer", ("127.0.0.1", port.number))
    eventually(lambda: packet.sent_at is not None)
    assert packet.sent_at is not None
    assert before <= packet.sent_at <= time.monotonic()


def test_it_still_receives_after_a_client_is_gone(port: UdpPort, received: Received) -> None:
    # On Windows, asyncio's endpoint receives nothing more after the first of these.
    for _ in range(3):
        with new_client() as gone:
            gone.sendto(b"hello", ("127.0.0.1", port.number))
            _, address = received.get(timeout=5)
        last = Outgoing(False, 0, 1, b"")
        port.send(address, b"1")
        port.send(address, b"2")
        port.send(address, b"3", last)
        eventually(lambda last=last: last.sent_at is not None)
    with new_client() as client:
        client.sendto(b"still there?", ("127.0.0.1", port.number))
        assert received.get(timeout=5) == (b"still there?", client.getsockname())
    if sys.platform == "win32":
        assert port.errors > 0  # so the failure did happen


def test_an_oversized_datagram_does_not_stop_it(
    port: UdpPort, received: Received, client: socket.socket
) -> None:
    client.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 1 << 17)
    for size in (5000, 65507):
        client.sendto(bytes(size), ("127.0.0.1", port.number))
        assert len(received.get(timeout=5)[0]) == size
    client.sendto(b"small", ("127.0.0.1", port.number))
    assert received.get(timeout=5)[0] == b"small"


def test_a_failing_receiver_does_not_stop_it(
    client: socket.socket, received: Received, caplog: pytest.LogCaptureFixture
) -> None:
    def deliver(data: bytes, address: Address) -> None:
        received.put((data, address))
        raise RuntimeError("hunter2 secret")

    with closing(UdpPort("127.0.0.1", 0)) as port:
        port.start(deliver)
        for _ in range(7):
            client.sendto(b"hello", ("127.0.0.1", port.number))
            received.get(timeout=5)
    failed = caught(caplog, "port.receiver_failed")
    assert [event.error for event in failed] == ["RuntimeError"] * 5
    [left_out] = caught(caplog, "port.failures_left_out")
    assert left_out.fields["count"] == 2
    assert {event.fields["port"] for event in failed} == {port.number}
    assert "in deliver" in failed[0].trace
    assert "hunter2" not in caplog.text + "".join(event.trace for event in failed)


def test_43_paced_packets_take_at_least_80_ms_and_keep_their_order(
    port: UdpPort, client: socket.socket
) -> None:
    download = packets(43)
    start = time.perf_counter()
    port.send_paced(client.getsockname(), PLAYER, download)
    arrived = [client.recv(100) for _ in download]
    assert time.perf_counter() - start >= 0.080
    assert arrived == [data for data, _ in download]
    eventually(lambda: all(packet.sent_at is not None for _, packet in download))


def test_an_acknowledgement_passes_a_download(port: UdpPort, client: socket.socket) -> None:
    port.send_paced(client.getsockname(), PLAYER, packets(43))
    client.recv(100)
    port.send(client.getsockname(), b"ack")
    arrived = [client.recv(100) for _ in range(43)]
    assert arrived.index(b"ack") < 40


def test_what_goes_last_waits_for_the_rest_and_has_an_end(client: socket.socket) -> None:
    address = client.getsockname()
    with closing(UdpPort("127.0.0.1", 0)) as port:
        for number in range(2000):
            port.send_last(address, b"last %d" % number)
        for number in range(3):
            port.send(address, b"first %d" % number)
        port.send_paced(address, PLAYER, packets(2, b"paced"))
        port.start(lambda data, address: None)
        arrived = [client.recv(100) for _ in range(5 + 128)]
        client.settimeout(0.2)
        with pytest.raises(TimeoutError):
            client.recv(100)
    assert arrived[:4] == [b"first 0", b"first 1", b"first 2", b"paced\0"]
    assert arrived.index(b"paced\1") < 40
    last = [data for data in arrived if data.startswith(b"last")]
    assert last == [b"last %d" % number for number in range(128)]


def test_a_paced_message_can_go_last_too(client: socket.socket) -> None:
    address = client.getsockname()
    with closing(UdpPort("127.0.0.1", 0)) as port:
        port.send_paced(address, PLAYER, packets(20, b"last"), last=True)
        port.send_paced(address, TRACKING, packets(20, b"other"), last=True)
        port.send_paced(address, PLAYER, packets(3, b"paced"))
        assert port.drop(address, TRACKING) == 20
        port.start(lambda data, address: None)
        arrived = [client.recv(100) for _ in range(23)]
    for prefix, count in ((b"last", 20), (b"paced", 3)):
        assert [each for each in arrived if each.startswith(prefix)] == [
            data for data, _ in packets(count, prefix)
        ]
    assert arrived[:2] == [b"paced\0", b"last\0"]


def test_each_of_many_that_go_last_has_its_turn() -> None:
    paced = {
        (f"192.0.2.{number}", number): deque((PLAYER, data, packet) for data, packet in packets(2))
        for number in range(20)
    }
    rounds = [[address[1] for address, _, _ in udp._one_of_each(paced, 16, 4)] for _ in range(3)]
    assert rounds == [[*range(16)], [*range(16, 20), *range(12)], [*range(12, 20)]]
    assert not paced


@pytest.mark.parametrize(("last", "of_one"), [(False, 16), (True, 4)])
def test_many_ports_of_an_ip_address_do_not_hold_up_a_long_reply(last: bool, of_one: int) -> None:
    """With 600 ports of five addresses each packet of a newcomer's reply waited for 600 others."""
    with closing(UdpPort("127.0.0.1", 0)) as port:
        sent: list[tuple[Address, bytes]] = []

        def note(address: Address, data: bytes, packet: Outgoing | None) -> None:
            sent.append((address, data))

        port._transmit = note  # type: ignore[method-assign]
        for number in range(60):
            port.send_paced(("192.0.2.1", 1000 + number), PLAYER, packets(3), last=last)
        port.send_paced(("192.0.2.2", 3074), PLAYER, packets(8), last=last)
        port.start(lambda data, address: None)
        eventually(lambda: len(sent) == 60 * 3 + 8)
    places = [place for place, (address, _) in enumerate(sent) if address[0] == "192.0.2.2"]
    assert places == [of_one + number * (of_one + 1) for number in range(8)]
    # And the ports take turns.
    first = [address for address, _ in sent if address[0] == "192.0.2.1"][:60]
    assert len(set(first)) == 60


def test_a_packet_that_finds_no_room_at_the_end_is_sent_again() -> None:
    with closing(UdpPort("127.0.0.1", 0)) as port:
        kept, lost = Outgoing(False, 0, 1, b""), Outgoing(False, 0, 2, b"")
        for _ in range(127):
            port.send_last(("127.0.0.1", 9), b"")
        port.send_last(("127.0.0.1", 9), b"", kept)
        port.send_last(("127.0.0.1", 9), b"", lost)
        assert kept.sent_at is None
        assert lost.sent_at is not None  # what was never sent would never be late


def test_one_address_does_not_hold_up_what_others_get() -> None:
    """Also not what goes last, such as the answers to newcomers. An address is one without its
    port, which a client can choose."""
    with closing(UdpPort("127.0.0.1", 0)) as port:
        sent: list[bytes] = []
        port._transmit = lambda address, data, packet: sent.append(data)  # type: ignore[method-assign]
        for number in range(500):
            port.send(("192.0.2.1", 1000 + number % 60), b"busy %d" % number)
        for number in range(3):
            port.send(("192.0.2.2", 3074), b"other %d" % number)
        port.send_last(("192.0.2.3", 3074), b"last")
        port.start(lambda data, address: None)
        eventually(lambda: len(sent) == 504)
    assert [sent.index(b"other %d" % number) for number in range(3)] == [16, 17, 18]
    assert sent.index(b"last") == 19
    # What one address gets keeps its order.
    assert [each for each in sent if each.startswith(b"busy")] == [
        b"busy %d" % number for number in range(500)
    ]


def test_an_address_does_not_hold_up_what_others_get_last() -> None:
    """Five addresses filled the queue for the answers to newcomers, so that these got none."""
    with closing(UdpPort("127.0.0.1", 0)) as port:
        sent: list[bytes] = []
        port._transmit = lambda address, data, packet: sent.append(data)  # type: ignore[method-assign]
        for host in range(5):
            for number in range(600):
                port.send_last((f"192.0.2.{host}", 1000 + number), b"busy %d %d" % (host, number))
        for number in range(3):
            port.send_last(("192.0.2.100", 3074), b"newcomer %d" % number)
        port.start(lambda data, address: None)
        # 128, 128, 128, and half of what is left for each of the others.
        eventually(lambda: len(sent) == 128 * 3 + 64 + 32 + 3)
    assert [sent.index(b"newcomer %d" % number) for number in range(3)] == [5, 11, 17]
    first = [each for each in sent if each.startswith(b"busy 0 ")]
    assert first == [b"busy 0 %d" % number for number in range(128)]


def test_what_goes_at_once_has_an_end_for_an_address_and_for_all() -> None:
    def send(host: int, count: int) -> int:
        """How many found room."""
        packets = [Outgoing(False, 0, number, b"") for number in range(count)]
        for packet in packets:
            port.send((f"192.0.2.{host}", packet.sequence), b"", packet)
        # The others are late in time and are sent again: what was never sent would never be.
        found = [packet.sent_at is None for packet in packets]
        assert found == sorted(found, reverse=True)
        return sum(found)

    with closing(UdpPort("127.0.0.1", 0)) as port:
        assert send(1, 1500) == 1024
        assert [send(host, 1500) for host in (2, 3, 4, 5)] == [1024, 1024, 512, 256]
        assert send(6, 10) == 10  # so there is room for whoever has few
        assert sum(send(host, 200) for host in range(7, 100)) == 4096 - 3840 - 10


def test_an_error_does_not_end_the_sender(
    port: UdpPort, client: socket.socket, caplog: pytest.LogCaptureFixture
) -> None:
    packet = Outgoing(False, 0, 1, b"")
    for _ in range(50):
        port.send(("127.0.0.1", 70_000), b"", packet)  # no such port, an `OverflowError`
    port.send(client.getsockname(), b"next")
    assert client.recv(100) == b"next"
    assert packet.sent_at is not None
    port.close()
    failed = caught(caplog, "port.sender_failed")
    assert [event.error for event in failed] == ["OverflowError"] * 5
    [left_out] = caught(caplog, "port.failures_left_out")
    assert left_out.fields == {"port": port.number, "count": 45}


def test_two_addresses_download_side_by_side(port: UdpPort) -> None:
    order: list[str] = []

    def download(name: str, client: socket.socket) -> None:
        for _ in range(43):
            client.recv(100)
            order.append(name)

    with new_client() as one, new_client() as two:
        threads = [
            threading.Thread(target=download, args=args) for args in (("one", one), ("two", two))
        ]
        for thread in threads:
            thread.start()
        port.send_paced(one.getsockname(), PLAYER, packets(43))
        port.send_paced(two.getsockname(), PLAYER, packets(43))
        for thread in threads:
            thread.join(10)
    assert len(order) == 86
    # Each had its first packet long before the other had its last.
    assert max(order.index("one"), order.index("two")) < 43


def test_two_ports_of_one_address_take_turns_as_queued(
    port: UdpPort, client: socket.socket
) -> None:
    port.send_paced(client.getsockname(), PLAYER, packets(10, b"a"))
    port.send_paced(client.getsockname(), TRACKING, packets(10, b"b"))
    arrived = b"".join(client.recv(100)[:1] for _ in range(20))
    assert arrived == b"a" * 10 + b"b" * 10


def test_drop_forgets_what_is_queued(port: UdpPort, client: socket.socket) -> None:
    address = client.getsockname()
    with new_client() as other:
        port.send_paced(address, PLAYER, packets(200, b"a"))
        port.send_paced(address, TRACKING, packets(3, b"b"))
        port.send_paced(other.getsockname(), PLAYER, packets(3, b"c"))
        client.recv(100)
        dropped = port.drop(address, PLAYER)
        assert 0 < dropped < 200
        assert port.drop(address, PLAYER) == 0
        arrived = [client.recv(100)[:1] for _ in range(200 - dropped - 1 + 3)]
        assert arrived[-3:] == [b"b"] * 3
        assert b"b" not in arrived[:-3]
        assert [other.recv(100)[:1] for _ in range(3)] == [b"c"] * 3
        client.settimeout(0.05)
        with pytest.raises(TimeoutError):
            client.recv(100)


class FailingSocket(socket.socket):
    """Reports an error at every try, but for a datagram at the tries in `datagrams`."""

    error: OSError = OSError(errno.ENETDOWN, "network is down")

    def __init__(self, *datagrams: int) -> None:
        super().__init__(socket.AF_INET, socket.SOCK_DGRAM)
        self.bind(("127.0.0.1", 0))
        self.datagrams = datagrams
        self.tries: list[float] = []

    def recvfrom(self, *_: object) -> tuple[bytes, Address]:  # type: ignore[override]
        self.tries.append(time.perf_counter())
        if len(self.tries) in self.datagrams:
            return b"hello", ("192.0.2.1", 3074)
        raise self.error


@pytest.mark.parametrize(
    "error", [ConnectionResetError(), OSError(errno.ENETRESET, "time to live expired")]
)
def test_clients_that_are_gone_do_not_make_the_port_deaf(
    monkeypatch: pytest.MonkeyPatch, received: Received, error: OSError
) -> None:
    """Windows reports each packet that found nobody, and a client that vanished in a download gets
    hundreds of them."""
    monkeypatch.setattr(udp, "_PAUSE", 60.0)
    gone = FailingSocket(3000)
    gone.error = error
    monkeypatch.setattr(udp, "_bind", lambda host, port: gone)
    with closing(UdpPort("127.0.0.1", 0)) as port:
        port.start(lambda data, address: received.put((data, address)))
        assert received.get(timeout=5)[0] == b"hello"
        assert port.errors >= 2999


def test_a_socket_that_keeps_failing_does_not_spin(
    monkeypatch: pytest.MonkeyPatch, received: Received
) -> None:
    failing = FailingSocket(103)
    monkeypatch.setattr(udp, "_bind", lambda host, port: failing)
    with closing(UdpPort("127.0.0.1", 0)) as port:
        port.start(lambda data, address: received.put((data, address)))
        eventually(lambda: len(failing.tries) >= 205)
    assert received.get(timeout=5)[0] == b"hello"
    pauses = [later - earlier for earlier, later in zip(failing.tries, failing.tries[1:])]
    # The clocks of Windows are coarse, so a little less than 50 ms is allowed.
    long = [number for number, pause in enumerate(pauses[:204], 1) if pause >= 0.04]
    # Between try 100 and 101 and so on. Try 103 is the datagram, and 203 the 100th error after.
    assert set(long) >= {100, 101, 102, 203, 204}
    # The datagram reset the count. A busy machine may add a pause or two of its own.
    assert len(long) < 10


def test_a_receiver_that_pauses_holds_up_neither_sending_nor_closing(
    monkeypatch: pytest.MonkeyPatch, client: socket.socket
) -> None:
    monkeypatch.setattr(udp, "_PAUSE", 60.0)
    failing = FailingSocket()
    monkeypatch.setattr(udp, "_bind", lambda host, port: failing)
    port = UdpPort("127.0.0.1", 0)
    port.start(lambda data, address: None)
    eventually(lambda: port.errors >= 100)
    for i in range(3):
        time.sleep(0.02)  # both threads wait now
        port.send(client.getsockname(), bytes((i,)))
        assert client.recv(100) == bytes((i,))
    assert len(failing.tries) == 100
    start = time.perf_counter()
    port.close()
    assert time.perf_counter() - start < 5


@pytest.mark.parametrize("taken_by", ["127.0.0.1", "0.0.0.0", "::"])
def test_a_taken_port_raises_port_busy_with_its_number(
    hold_port: Callable[..., socket.socket], taken_by: str
) -> None:
    with hold_port(socket.SOCK_DGRAM, taken_by) as other:
        number = other.getsockname()[1]
        with pytest.raises(PortBusy, match=str(number)):
            UdpPort("127.0.0.1", number)
    UdpPort("127.0.0.1", number).close()


def test_a_reserved_port_is_busy_too(monkeypatch: pytest.MonkeyPatch) -> None:
    denied = PermissionError(errno.EACCES, "denied")
    monkeypatch.setattr(denied, "winerror", 10013, raising=False)

    def refuse(host: str, port: int) -> socket.socket:
        raise denied

    monkeypatch.setattr("acb.prudp.udp._bind_exclusively", refuse)
    with pytest.raises(PortBusy, match="UDP port 21030 is in use or reserved"):
        UdpPort("127.0.0.1", 21030)


def test_an_address_that_is_not_ours_is_another_error() -> None:
    with pytest.raises(OSError) as caught:
        UdpPort("192.0.2.1", 0)
    assert not isinstance(caught.value, PortBusy)


def test_close_ends_both_threads(client: socket.socket) -> None:
    before = set(threading.enumerate())
    port = UdpPort("127.0.0.1", 0)
    port.start(lambda data, address: None)
    started = set(threading.enumerate()) - before
    assert len(started) == 2
    port.send_paced(client.getsockname(), PLAYER, packets(200))
    start = time.perf_counter()
    port.close()
    assert time.perf_counter() - start < 1
    assert not any(thread.is_alive() for thread in started)
    port.close()
    # Late calls do no harm, and the number is free again.
    port.send(client.getsockname(), b"late")
    port.send_paced(client.getsockname(), PLAYER, packets(1))
    assert port.drop(client.getsockname(), PLAYER) == 0
    UdpPort("127.0.0.1", port.number).close()


@pytest.mark.parametrize("which", [1, 2])
def test_a_thread_that_cannot_start_leaves_nothing(
    monkeypatch: pytest.MonkeyPatch, which: int
) -> None:
    def start(thread: threading.Thread) -> None:
        started.append(thread)
        if len(started) == which:
            raise RuntimeError("can't start new thread")
        original(thread)

    before = set(threading.enumerate())
    started: list[threading.Thread] = []
    original = threading.Thread.start
    port = UdpPort("127.0.0.1", 0)
    with monkeypatch.context() as patch:
        patch.setattr(threading.Thread, "start", start)
        with pytest.raises(RuntimeError):
            port.start(lambda data, address: None)
    port.close()
    assert set(threading.enumerate()) == before
    UdpPort("127.0.0.1", port.number).close()


def test_without_ipv6_a_port_can_still_be_had(monkeypatch: pytest.MonkeyPatch) -> None:
    original = socket.socket

    def only_ipv4(family: int = socket.AF_INET, *rest: int) -> socket.socket:
        if family == socket.AF_INET6:
            raise OSError(errno.EAFNOSUPPORT, "not supported")
        return original(family, *rest)

    with new_client() as free:
        number = free.getsockname()[1]
    monkeypatch.setattr("acb.prudp.udp.socket.socket", only_ipv4)
    UdpPort("127.0.0.1", number).close()


def test_the_tap_sees_both_directions_and_may_fail(
    client: socket.socket, received: Received, caplog: pytest.LogCaptureFixture
) -> None:
    seen: list[tuple[bool, Address, bytes]] = []

    def tap(inbound: bool, address: Address, data: bytes) -> None:
        seen.append((inbound, address, data))
        if len(seen) == 2:
            raise OSError("the disk is full")

    with closing(UdpPort("127.0.0.1", 0, tap=tap)) as port:
        port.start(lambda data, address: received.put((data, address)))
        address = client.getsockname()
        client.sendto(b"in", ("127.0.0.1", port.number))
        received.get(timeout=5)
        port.send(address, b"out")
        assert client.recv(100) == b"out"
        port.send(address, b"more")
        assert client.recv(100) == b"more"
    assert seen == [(True, address, b"in"), (False, address, b"out")]
    [event] = caught(caplog)
    assert (event.name, event.error) == ("port.recording_ended", "OSError")
    assert "the disk is full" not in caplog.text + event.trace
