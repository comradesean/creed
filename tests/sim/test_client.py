"""The simulated client against a server that does exactly what a test says.

A client that forgives what the game does not would prove nothing, so each of the game's rules
has a test, and so has each fault of a server that must not go unnoticed.
"""

import asyncio
import socket
import threading
import time
from collections.abc import Awaitable, Callable
from contextlib import suppress

import pytest

from acb.messages import Url
from acb.messages.localization import SetLocaleCode, SetLocaleCodeReply
from acb.messages.nat_traversal import InitiateProbe, RequestProbeInitiation
from acb.messages.news import GetNumberOfNews, GetNumberOfNewsReply
from acb.messages.notification import RemoteLog
from acb.prudp import (
    Flag,
    Login,
    Packet,
    PacketType,
    TicketOffice,
    VPort,
    encode_packet,
    open_challenge,
    split,
    unseal,
)
from acb.rmc import ErrorEnvelope, ReplyEnvelope, Request, RequestEnvelope, decode_envelope
from acb.sim import client as client_module
from acb.sim.client import Refused, ScenarioFailed, SimulatedClient, Ticket
from acb.sim.link import LossyLink

GAME_WAIT = client_module._FIRST_WAIT
OFFERED = 0x01020304
RELIABLE = Flag.RELIABLE | Flag.NEED_ACK | Flag.HAS_SIZE
SMALL = Flag.NEED_ACK | Flag.HAS_SIZE


class Server:
    """Answers the handshake, and gives each new or repeated request to `on_request`."""

    def __init__(self, on_request: Callable[["Server", Packet], None], port: int = 0) -> None:
        self.on_request = on_request
        self.on_connect: Callable[[Packet], bytes] = lambda packet: b""
        self.silent_to: set[PacketType] = set()
        self.received: list[tuple[float, Packet, bytes]] = []
        self.client = ("", 0)
        self.socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.socket.bind(("127.0.0.1", port))
        self.port: int = self.socket.getsockname()[1]
        self.signature = self.port << 16 | 0x7F000001
        self.closed = False
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def close(self) -> None:
        self.closed = True
        with suppress(OSError):
            self.socket.shutdown(socket.SHUT_RDWR)
        self.socket.close()
        self.thread.join()

    def _run(self) -> None:
        while True:
            try:
                data, self.client = self.socket.recvfrom(65535)
            except ConnectionResetError:
                continue
            except OSError:
                return
            for packet, raw in split(data):
                self.received.append((time.monotonic(), packet, raw))
                if Flag.ACK in packet.flags or packet.type in self.silent_to:
                    continue
                if packet.type == PacketType.DATA:
                    self.on_request(self, packet)
                elif packet.type == PacketType.CONNECT:
                    self.acknowledge(packet, payload=self.on_connect(packet))
                else:
                    self.acknowledge(packet)

    def send(self, packet: bytes) -> None:
        try:
            self.socket.sendto(packet, self.client)
        except OSError:
            if not self.closed:  # else the test ended while this answered
                raise

    def acknowledge(self, packet: Packet, payload: bytes = b"", signature: int = 0) -> None:
        self.send(
            encode_packet(
                packet.dest,
                packet.source,
                packet.type,
                Flag.ACK,
                session_id=packet.session_id,
                signature=signature or self.signature,
                sequence=packet.sequence,
                connection_signature=OFFERED,
                part=packet.part,
                payload=payload,
            )
        )

    def data(
        self,
        request: Packet,
        sequence: int,
        payload: bytes,
        *,
        flags: Flag = SMALL,
        part: int = 0,
        signature: int = 0,
        session_id: int | None = None,
    ) -> bytes:
        return encode_packet(
            request.dest,
            request.source,
            PacketType.DATA,
            flags,
            session_id=request.session_id if session_id is None else session_id,
            signature=signature or self.signature,
            sequence=sequence,
            part=part,
            payload=payload,
        )

    def packets(self, kind: PacketType, *, ack: bool = False) -> list[Packet]:
        return [p for _, p, _ in self.received if p.type == kind and (Flag.ACK in p.flags) == ack]

    def acknowledged(self) -> list[tuple[int, int]]:
        """The number and the part of each acknowledgement of the client."""
        return [(p.sequence, p.part) for p in self.packets(PacketType.DATA, ack=True)]


def answer(request: Packet, count: int = 0) -> bytes:
    """The reply to a request, with a number to recognise it by."""
    call = decode_envelope(unseal(request))
    assert isinstance(call, RequestEnvelope)
    body = GetNumberOfNewsReply(count=count).encode()
    return ReplyEnvelope(call.protocol, call.call_id, call.method, body).encode()


def perfect() -> LossyLink:
    return LossyLink(0, 0, 0, seed=1)


def play(
    on_request: Callable[[Server, Packet], None],
    test: Callable[[Server, SimulatedClient], Awaitable[None]],
    *,
    connected: bool = True,
) -> None:
    async def run() -> None:
        client = SimulatedClient("127.0.0.1", server.port, perfect())
        try:
            async with asyncio.timeout(20):
                if connected:
                    await client.connect()
                await test(server, client)
        finally:
            client.vanish()

    server = Server(on_request)
    try:
        asyncio.run(run(), debug=False)
    finally:
        server.close()


async def until(condition: Callable[[], object]) -> None:
    async with asyncio.timeout(10):
        while not condition():
            await asyncio.sleep(0.005)


async def news(client: SimulatedClient) -> int:
    reply = await client.call(GetNumberOfNews())
    assert isinstance(reply, GetNumberOfNewsReply)
    count: int = reply.count
    return count


def ignore(server: Server, request: Packet) -> None:
    pass


@pytest.fixture(autouse=True)
def _nothing_twice(monkeypatch: pytest.MonkeyPatch) -> None:
    """No packet is sent again because this machine is slow. `resends` undoes it."""
    monkeypatch.setattr(client_module, "_FIRST_WAIT", 60.0)


@pytest.fixture
def resends(_nothing_twice: None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(client_module, "_FIRST_WAIT", GAME_WAIT)


@pytest.fixture
def short_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(client_module, "_LIMIT", 1.5)


# The handshake


def test_the_handshake_is_the_games() -> None:
    def reply(server: Server, request: Packet) -> None:
        server.acknowledge(request)
        server.send(server.data(request, 1, answer(request, 5)))

    async def test(server: Server, client: SimulatedClient) -> None:
        assert await news(client) == 5
        await client.close()
        [syn] = server.packets(PacketType.SYN)
        [connect] = server.packets(PacketType.CONNECT)
        [data] = server.packets(PacketType.DATA)
        [disconnect] = server.packets(PacketType.DISCONNECT)
        assert (syn.sequence, syn.session_id, syn.signature) == (0, 0, 0)
        assert syn.flags == Flag.NEED_ACK
        assert [p.sequence for p in (connect, data, disconnect)] == [1, 2, 3]
        for packet in connect, data, disconnect:
            assert packet.flags == Flag.RELIABLE | Flag.NEED_ACK
            assert packet.signature == OFFERED
            assert packet.session_id == connect.session_id != 0
        assert connect.connection_signature == server.signature
        assert connect.raw_payload == b""
        assert (data.source, data.dest, data.part) == (VPort(3, 15), VPort(3, 1), 0)

    play(reply, test)


@pytest.mark.parametrize("wrong", [False, True])
def test_the_answer_to_the_challenge_is_checked(wrong: bool) -> None:
    office = TicketOffice()
    ticket = Ticket.open(office.issue(65536, "testplayer1", 4096), 65536)

    def prove(packet: Packet) -> bytes:
        def key(body: bytes) -> bytes:
            login = office.find(body)
            assert login == Login(65536, "testplayer1", ticket.session_key)
            return login.session_key

        challenge = open_challenge(unseal(packet), key)
        assert challenge.verified
        assert challenge.principal == 65536
        number = (challenge.number + (2 if wrong else 1)) & 0xFFFFFFFF
        return (4).to_bytes(4, "little") + number.to_bytes(4, "little")

    async def test(server: Server, client: SimulatedClient) -> None:
        server.on_connect = prove
        if wrong:
            with pytest.raises(ScenarioFailed, match="challenge"):
                await client.connect(ticket)
        else:
            await client.connect(ticket)

    play(ignore, test, connected=False)


@pytest.mark.parametrize("kind", [PacketType.SYN, PacketType.CONNECT])
def test_a_handshake_without_an_answer_fails(
    kind: PacketType, short_limit: None, resends: None
) -> None:
    async def test(server: Server, client: SimulatedClient) -> None:
        server.silent_to = {kind}
        with pytest.raises(ScenarioFailed, match=kind.name):
            await client.connect()
        assert len(server.packets(kind)) >= 2

    play(ignore, test, connected=False)


# What it drops and what it delivers


@pytest.mark.parametrize("wrong", ["signature", "session_id", "checksum"])
@pytest.mark.parametrize("flags", [SMALL, RELIABLE])
def test_a_packet_with_a_wrong_header_is_dropped_without_a_word(wrong: str, flags: Flag) -> None:
    def reply(server: Server, request: Packet) -> None:
        server.acknowledge(request)
        bad = answer(request, 1)
        if wrong == "signature":
            # What we were offered, sent back: the mistake that looks like a loop.
            data = server.data(request, 1, bad, flags=flags, signature=request.signature)
        elif wrong == "session_id":
            data = server.data(request, 1, bad, flags=flags, session_id=request.session_id ^ 1)
        else:
            data = server.data(request, 1, bad, flags=flags)
            data = data[:-1] + bytes((data[-1] ^ 1,))
        server.send(data)
        server.send(server.data(request, 1, answer(request, 2), flags=flags))

    async def test(server: Server, client: SimulatedClient) -> None:
        assert await news(client) == 2
        await until(server.acknowledged)
        await asyncio.sleep(0.05)
        assert server.acknowledged() == [(1, 0)]

    play(reply, test)


def test_an_unreliable_packet_behind_the_expected_one_is_dropped_without_a_word() -> None:
    def reply(server: Server, request: Packet) -> None:
        requests.append(request)
        server.acknowledge(request)
        if len(requests) == 2:
            first, second = requests
            server.send(server.data(second, 3, answer(second, 2)))  # a gap is no matter
            for behind in 3, 2, 1:
                server.send(server.data(first, behind, answer(first, 1)))
            server.send(server.data(first, 4, answer(first, 4)))

    requests: list[Packet] = []

    async def test(server: Server, client: SimulatedClient) -> None:
        assert list(await asyncio.gather(news(client), news(client))) == [4, 2]
        await until(lambda: len(server.acknowledged()) >= 2)
        await asyncio.sleep(0.05)
        assert server.acknowledged() == [(3, 0), (4, 0)]

    play(reply, test)


def fragments(server: Server, request: Packet, count: int, first: int = 1) -> list[bytes]:
    """A reply in three reliable packets."""
    whole = answer(request, count)
    pieces = [whole[:6], whole[6:12], whole[12:]]
    return [
        server.data(request, first + i, piece, flags=RELIABLE, part=(i + 1) % 3)
        for i, piece in enumerate(pieces)
    ]


def test_a_reliable_packet_ahead_of_a_gap_waits_until_it_closes() -> None:
    late: list[bytes] = []

    def reply(server: Server, request: Packet) -> None:
        server.acknowledge(request)
        first, second, third = fragments(server, request, 7)
        server.send(third)
        server.send(second)
        late.append(first)

    async def test(server: Server, client: SimulatedClient) -> None:
        call = asyncio.create_task(news(client))
        await until(lambda: len(server.acknowledged()) == 2)
        await asyncio.sleep(0.05)
        assert not call.done()
        server.send(late[0])
        assert await call == 7
        await until(lambda: len(server.acknowledged()) == 3)
        assert server.acknowledged() == [(3, 0), (2, 2), (1, 1)]

    play(reply, test)


def test_a_whole_reliable_message_ahead_of_a_gap_waits_too() -> None:
    def reply(server: Server, request: Packet) -> None:
        server.acknowledge(request)
        server.send(server.data(request, 2, answer(request), flags=RELIABLE))

    async def test(server: Server, client: SimulatedClient) -> None:
        call = asyncio.create_task(news(client))
        await until(server.acknowledged)
        await asyncio.sleep(0.05)
        assert not call.done()
        call.cancel()

    play(reply, test)


def test_a_repeated_reliable_packet_is_acknowledged_again_and_not_delivered_again() -> None:
    def reply(server: Server, request: Packet) -> None:
        server.acknowledge(request)
        first, second, third = fragments(server, request, 7)
        for packet in (first, third, first, third, second, second, third):
            server.send(packet)

    def next_reply(server: Server, request: Packet) -> None:
        server.acknowledge(request)
        for packet in fragments(server, request, 8, first=4):
            server.send(packet)

    async def test(server: Server, client: SimulatedClient) -> None:
        assert await news(client) == 7
        await until(lambda: len(server.acknowledged()) == 7)
        assert server.acknowledged() == [(1, 1), (3, 0), (1, 1), (3, 0), (2, 2), (2, 2), (3, 0)]
        for packet in server.packets(PacketType.DATA, ack=True):
            assert (packet.flags, packet.signature) == (Flag.ACK, OFFERED)
        # Nothing of them is left over for the next reply.
        server.on_request = next_reply
        assert await news(client) == 8

    play(reply, test)


def test_a_second_answer_to_a_call_changes_nothing() -> None:
    def reply(server: Server, request: Packet) -> None:
        server.acknowledge(request)
        for number in 1, 2:
            numbers.append(len(numbers) + 1)
            server.send(server.data(request, numbers[-1], answer(request, number)))

    numbers: list[int] = []

    async def test(server: Server, client: SimulatedClient) -> None:
        assert [await news(client), await news(client)] == [1, 1]
        await until(lambda: len(server.acknowledged()) == 4)

    play(reply, test)


def test_an_error_names_the_call() -> None:
    def refuse(server: Server, request: Packet) -> None:
        server.acknowledge(request)
        call = decode_envelope(unseal(request))
        error = ErrorEnvelope(call.protocol, call.call_id, 0x80010009)
        server.send(server.data(request, 1, error.encode()))

    async def test(server: Server, client: SimulatedClient) -> None:
        with pytest.raises(Refused, match="GetNumberOfNews.*0x80010009") as caught:
            await news(client)
        assert caught.value.code == 0x80010009

    play(refuse, test)


# What it sends again


def test_eight_requests_wait_at_most() -> None:
    requests: list[Packet] = []

    async def test(server: Server, client: SimulatedClient) -> None:
        calls = [asyncio.create_task(news(client)) for _ in range(10)]
        try:
            await until(lambda: len(requests) >= 8)
            await asyncio.sleep(0.05)
            assert sorted({p.sequence for p in requests}) == list(range(2, 10))
            # The window starts at the oldest that waits, as at 0x14544cc.
            server.acknowledge(next(p for p in requests if p.sequence == 5))
            await asyncio.sleep(0.05)
            assert max(p.sequence for p in requests) == 9
            server.acknowledge(next(p for p in requests if p.sequence == 2))
            await until(lambda: max(p.sequence for p in requests) == 10)
            await asyncio.sleep(0.05)
            assert max(p.sequence for p in requests) == 10
        finally:
            for call in calls:
                call.cancel()

    play(lambda server, request: requests.append(request), test)


def test_a_request_that_finds_no_room_says_so(short_limit: None) -> None:
    """With bad luck one lost acknowledgement after the other holds up all that comes later."""

    async def test(server: Server, client: SimulatedClient) -> None:
        *_, last = await asyncio.gather(*(news(client) for _ in range(9)), return_exceptions=True)
        assert isinstance(last, ScenarioFailed)
        assert "never sent" in str(last)

    play(ignore, test)


def test_a_request_is_sent_again_until_it_is_acknowledged_and_never_after(resends: None) -> None:
    def reply(server: Server, request: Packet) -> None:
        times.append(server.received[-1][0])
        if len(times) == 3:
            server.acknowledge(request)

    times: list[float] = []

    async def test(server: Server, client: SimulatedClient) -> None:
        call = asyncio.create_task(news(client))
        await until(lambda: len(times) == 3)
        # After 0.25 and 0.625 seconds. An arrival may be late, so both can look shorter.
        assert times[1] - times[0] >= 0.1
        assert times[2] - times[1] >= 0.35
        await asyncio.sleep(1.3)  # the next would have come after 0.94
        assert len(times) == 3
        raws = {raw for _, p, raw in server.received if p.type == PacketType.DATA}
        assert len(raws) == 1
        assert not call.done()
        call.cancel()

    play(reply, test)


def test_it_gives_up_after_twenty_attempts(monkeypatch: pytest.MonkeyPatch) -> None:
    async def test(server: Server, client: SimulatedClient) -> None:
        monkeypatch.setattr(client_module, "_FIRST_WAIT", 0.002)
        with pytest.raises(ScenarioFailed, match="GetNumberOfNews.*20 attempts"):
            await news(client)
        await until(lambda: len(server.packets(PacketType.DATA)) == 20)
        await asyncio.sleep(0.1)
        assert len(server.packets(PacketType.DATA)) == 20
        with pytest.raises(ScenarioFailed):
            await client.call(SetLocaleCode())

    play(ignore, test)


def test_a_long_request_is_sent_in_fragments() -> None:
    def reply(server: Server, request: Packet) -> None:
        parts.append(request)
        server.acknowledge(request)
        if request.part == 0:
            data = b"".join(unseal(part) for part in parts)
            call = decode_envelope(data)
            assert isinstance(call, RequestEnvelope)
            texts.append(SetLocaleCode.decode(call.body).locale_code)
            body = SetLocaleCodeReply().encode()
            envelope = ReplyEnvelope(call.protocol, call.call_id, call.method, body)
            server.send(server.data(request, 1, envelope.encode()))

    parts: list[Packet] = []
    texts: list[str] = []

    async def test(server: Server, client: SimulatedClient) -> None:
        await client.call(SetLocaleCode(locale_code="x" * 2000))
        assert [(p.sequence, p.part) for p in parts] == [(2, 1), (3, 2), (4, 0)]
        assert texts == ["x" * 2000]

    play(reply, test)


# Calls of the server's own


def probe(number: int) -> InitiateProbe:
    return InitiateProbe(url=Url("prudp", {"address": f"192.0.2.{number}", "port": "3074"}))


def push(
    server: Server,
    sequence: int,
    call_id: int,
    request: Request,
    *,
    body: bytes | None = None,
    method: int | None = None,
    flags: Flag = SMALL,
) -> None:
    """Send a call to the client, which has connected."""
    connect = server.packets(PacketType.CONNECT)[-1]
    envelope = RequestEnvelope(
        request.protocol,
        call_id,
        request.method if method is None else method,
        request.encode() if body is None else body,
    )
    server.send(server.data(connect, sequence, envelope.encode(), flags=flags))


def acknowledge(server: Server, packet: Packet) -> None:
    server.acknowledge(packet)


def test_a_call_of_the_server_is_acknowledged_answered_and_handed_out() -> None:
    async def test(server: Server, client: SimulatedClient) -> None:
        early = asyncio.create_task(client.next_call(InitiateProbe))
        await asyncio.sleep(0)
        for number in 1, 2, 3:
            push(server, number, number, probe(number))
        assert await early == probe(1)
        # Those that nobody waited for are kept, in their order.
        await until(lambda: len(server.packets(PacketType.DATA)) == 3)
        assert client.not_handed_out == [probe(2), probe(3)]
        assert [await client.next_call(InitiateProbe) for _ in range(2)] == [probe(2), probe(3)]
        assert server.acknowledged() == [(1, 0), (2, 0), (3, 0)]
        replies = server.packets(PacketType.DATA)
        assert [decode_envelope(unseal(reply)) for reply in replies] == [
            ReplyEnvelope(InitiateProbe.protocol, number, InitiateProbe.method, b"")
            for number in (1, 2, 3)
        ]
        assert client.not_handed_out == []
        # They share the counter of the requests, as in the captures.
        assert [reply.sequence for reply in replies] == [2, 3, 4]
        assert {reply.flags for reply in replies} == {Flag.RELIABLE | Flag.NEED_ACK}

    play(acknowledge, test)


def test_a_call_that_comes_twice_is_handed_out_once(short_limit: None) -> None:
    """The server sends it again with a new number if our acknowledgement was lost."""

    async def test(server: Server, client: SimulatedClient) -> None:
        for sequence in 1, 1, 2, 3:
            push(server, sequence, 1, probe(1))
        assert await client.next_call(InitiateProbe) == probe(1)
        with pytest.raises(ScenarioFailed, match="InitiateProbe.*1.5 seconds"):
            await client.next_call(InitiateProbe)
        # The first number came twice, and the second time it was dropped without a word.
        assert server.acknowledged() == [(1, 0), (2, 0), (3, 0)]
        assert len(server.packets(PacketType.DATA)) == 3
        push(server, 4, 2, probe(2))
        assert await client.next_call(InitiateProbe) == probe(2)

    play(acknowledge, test)


def test_a_call_of_another_kind_waits_for_its_own_turn() -> None:
    async def test(server: Server, client: SimulatedClient) -> None:
        push(server, 1, 1, RemoteLog(line="invented"))
        push(server, 2, 2, probe(1))
        assert await client.next_call(InitiateProbe) == probe(1)
        assert await client.next_call(RemoteLog) == RemoteLog(line="invented")

    play(acknowledge, test)


def test_the_answer_to_a_call_is_sent_until_it_is_acknowledged(resends: None) -> None:
    def second_time(server: Server, packet: Packet) -> None:
        answers.append(packet)
        if len(answers) == 2:
            server.acknowledge(packet)

    answers: list[Packet] = []

    async def test(server: Server, client: SimulatedClient) -> None:
        push(server, 1, 1, probe(1))
        await until(lambda: len(answers) == 2)
        await asyncio.sleep(1.0)  # the next would have come after 0.94
        assert len(answers) == 2
        assert answers[0] == answers[1]

    play(second_time, test)


def test_a_call_is_not_taken_for_an_answer() -> None:
    """Both sides count their own calls from 1."""

    def reply(server: Server, packet: Packet) -> None:
        server.acknowledge(packet)
        if isinstance(decode_envelope(unseal(packet)), RequestEnvelope):
            push(server, 1, 1, probe(1))
            server.send(server.data(packet, 2, answer(packet, 6)))

    async def test(server: Server, client: SimulatedClient) -> None:
        assert await news(client) == 6
        assert await client.next_call(InitiateProbe) == probe(1)

    play(reply, test)


@pytest.mark.parametrize(
    "fault", ["cut off", "too long", "unknown", "a client's", "same number", "reliable"]
)
def test_a_call_that_the_game_could_not_read_fails(fault: str) -> None:
    async def test(server: Server, client: SimulatedClient) -> None:
        whole = probe(1).encode()
        waiting = asyncio.create_task(client.next_call(InitiateProbe))
        await asyncio.sleep(0)
        match fault:
            case "cut off":
                push(server, 1, 1, probe(1), body=whole[:-1])
            case "too long":
                push(server, 1, 1, probe(1), body=whole + b"\0")
            case "unknown":
                push(server, 1, 1, probe(1), method=99)
            case "a client's":
                push(server, 1, 1, RequestProbeInitiation(target_urls=[]))
            case "reliable":
                push(server, 1, 1, probe(1), flags=RELIABLE)
            case _:
                push(server, 1, 1, probe(1))
                assert await waiting == probe(1)
                push(server, 2, 1, probe(2))
                waiting = asyncio.create_task(client.next_call(InitiateProbe))
        with pytest.raises(ScenarioFailed, match="InitiateProbe: .*server.*call") as caught:
            await waiting
        assert "192.0.2" not in str(caught.value)
        # The connection is over, as after any other fault.
        with pytest.raises(ScenarioFailed):
            await news(client)

    play(acknowledge, test)


def test_whoever_waits_for_a_call_is_told_of_the_end() -> None:
    async def test(server: Server, client: SimulatedClient) -> None:
        waiting = asyncio.create_task(client.next_call(InitiateProbe))
        await asyncio.sleep(0)
        client.vanish()
        with pytest.raises(ScenarioFailed, match="InitiateProbe: the client is gone"):
            await waiting
        with pytest.raises(ScenarioFailed, match="InitiateProbe: the client is gone"):
            await client.next_call(InitiateProbe)

    play(ignore, test)


def test_a_new_connection_counts_the_calls_anew() -> None:
    async def test(server: Server, client: SimulatedClient) -> None:
        push(server, 1, 1, probe(1))
        await until(lambda: server.packets(PacketType.DATA))
        await client.connect()
        push(server, 1, 1, probe(2))
        assert await client.next_call(InitiateProbe) == probe(2)

    play(acknowledge, test)


# Two connections, and a server that goes away


def test_two_connections_of_one_console_are_apart() -> None:
    def reply(server: Server, request: Packet) -> None:
        server.acknowledge(request)
        sequence = request.sequence - 1  # as many as there were requests
        server.send(server.data(request, sequence, answer(request, request.source.port)))

    async def test(server: Server, client: SimulatedClient) -> None:
        other = SimulatedClient("127.0.0.1", server.port, perfect(), 14, beside=client)
        assert other.address == client.address
        await other.connect()
        assert list(await asyncio.gather(news(client), news(other))) == [15, 14]
        other.vanish()
        with pytest.raises(ScenarioFailed):
            await news(other)
        with pytest.raises(ValueError, match="15"):
            SimulatedClient("127.0.0.1", server.port, perfect(), 15, beside=client)
        assert await news(client) == 15

    play(reply, test)


def test_it_still_receives_after_the_server_was_gone(resends: None) -> None:
    """On Windows the socket then reports an error, after which asyncio's endpoint is deaf."""

    def reply(server: Server, request: Packet) -> None:
        server.acknowledge(request)
        server.send(server.data(request, 1, answer(request, 9)))

    async def test(server: Server, client: SimulatedClient) -> None:
        server.close()
        call = asyncio.create_task(news(client))
        await asyncio.sleep(0.4)  # two attempts that find nobody
        again = Server(reply, server.port)
        try:
            assert await call == 9
            await client.connect()  # the game keeps its address too
            assert await news(client) == 9
        finally:
            again.close()

    play(ignore, test)


# A server with a fault does not get through


def test_a_server_with_a_wrong_signature_fails(short_limit: None) -> None:
    def reply(server: Server, request: Packet) -> None:
        server.acknowledge(request, signature=request.signature)
        server.send(server.data(request, 1, answer(request), signature=request.signature))

    async def test(server: Server, client: SimulatedClient) -> None:
        with pytest.raises(ScenarioFailed, match="GetNumberOfNews.*never acknowledged"):
            await news(client)

    play(reply, test)


def test_a_server_that_mixes_the_two_counters_fails(short_limit: None) -> None:
    """The long reply is numbered on from the small one."""

    def reply(server: Server, request: Packet) -> None:
        server.acknowledge(request)
        if request.sequence == 2:
            server.send(server.data(request, 1, answer(request, 1)))
        else:
            for packet in fragments(server, request, 2, first=2):
                server.send(packet)

    async def test(server: Server, client: SimulatedClient) -> None:
        assert await news(client) == 1
        with pytest.raises(ScenarioFailed, match="GetNumberOfNews.*no reply"):
            await news(client)

    play(reply, test)


def test_a_server_that_acknowledges_and_never_replies_fails(short_limit: None) -> None:
    async def test(server: Server, client: SimulatedClient) -> None:
        with pytest.raises(ScenarioFailed, match="GetNumberOfNews.*no reply.*was acknowledged"):
            await news(client)
        assert len(server.packets(PacketType.DATA)) == 1

    play(lambda server, request: server.acknowledge(request), test)


def test_a_server_that_mixes_two_replies_fails() -> None:
    def reply(server: Server, request: Packet) -> None:
        server.acknowledge(request)
        whole = answer(request)
        for number, part in enumerate((1, 1, 2, 2, 0, 0), 1):
            server.send(server.data(request, number, whole[:6], flags=RELIABLE, part=part))

    async def test(server: Server, client: SimulatedClient) -> None:
        with pytest.raises(ScenarioFailed, match="part 1 where part 2"):
            await news(client)

    play(reply, test)


@pytest.mark.parametrize("fault", ["another method", "cut off", "too long", "unknown call"])
def test_a_reply_that_the_game_could_not_read_fails(fault: str) -> None:
    def reply(server: Server, request: Packet) -> None:
        server.acknowledge(request)
        call = decode_envelope(unseal(request))
        assert isinstance(call, RequestEnvelope)
        method, call_id, body = call.method, call.call_id, bytes(4)
        match fault:
            case "another method":
                method += 1
            case "cut off":
                body = bytes(3)
            case "too long":
                body = bytes(5)
            case _:
                call_id += 1
        envelope = ReplyEnvelope(call.protocol, call_id, method, body)
        server.send(server.data(request, 1, envelope.encode()))

    async def test(server: Server, client: SimulatedClient) -> None:
        with pytest.raises(ScenarioFailed):
            await news(client)

    play(reply, test)
