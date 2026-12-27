"""A client that keeps to the game's rules, one connection to one port of a server.

It is written from docs/transport.md and not from `Inbox` and `Outbox`: if both sides shared
that code, they would share its mistakes. It forgives nothing. What the game discards it
discards without a word, and where the game would wait forever a call fails.

What was not in the notes comes from our captures: the flags of each packet, and that a repeated
fragment is acknowledged again. So does the answer to a call of the server's own, an empty reply.
Two rules about such calls are our choice. One that comes twice is answered twice but counts once:
no captured one did. One in a reliable packet fails: all 772 captured ones were small packets, and
what the game does with another is not known.

What it leaves out:

- The keepalive. It sends no PING, so a server may close it after a minute without a call.
- The end after 5000 ms of silence (0x146b9e0). docs/field-semantics.md has it with medium
  confidence, and the 10 seconds between two PINGs in our captures speak against it.
- The compression of long requests, and adapting its waits to the measured round trip.

Addresses are in the 1.0 multiplayer program.
"""

import asyncio
import contextlib
import secrets
import socket
import threading
from collections import deque
from dataclasses import dataclass, field
from ipaddress import IPv4Address
from typing import Self

from acb.builds import GameBuild
from acb.prudp import (
    FRAGMENT_SIZE,
    Address,
    Flag,
    Login,
    Packet,
    PacketType,
    VPort,
    checksum_matches,
    encode_packet,
    open_ticket,
    seal_challenge,
    split,
    unseal,
)
from acb.rmc import (
    DecodeError,
    ErrorEnvelope,
    Reply,
    ReplyEnvelope,
    Request,
    RequestEnvelope,
    ServerRequest,
    decode_envelope,
)
from acb.sim.behaviour import USUAL_BUILD
from acb.sim.link import LossyLink

_WINDOW = 8  # 0x14544cc
_FIRST_WAIT = 0.25  # seconds, 0x1422d7c
_LATER_WAITS = 1.25  # times the first wait and the number of attempts, 0x146b3c0
_ATTEMPTS = 20  # 0x146bb90
# Ours: the game has no limit, and would wait forever.
_LIMIT = 15.0  # seconds

_SERVER_VPORT = VPort(3, 1)
_RELIABLE = Flag.RELIABLE | Flag.NEED_ACK


class ScenarioFailed(Exception):
    """The game would not have got further here; the message says where."""


class Refused(ScenarioFailed):
    """The server answered a call with an error."""

    def __init__(self, call: str, code: int) -> None:
        super().__init__(f"{call}: refused with {code:#010x}")
        self.code = code


@dataclass(frozen=True)
class Ticket:
    """A login ticket as the client holds it, opened."""

    principal: int
    session_key: bytes = field(repr=False)
    target: int
    body: bytes = field(repr=False)

    @classmethod
    def open(cls, ticket: bytes, principal: int) -> Self:
        try:
            session_key, target, body = open_ticket(ticket, principal)
        except DecodeError as error:
            raise ScenarioFailed(f"the login ticket cannot be opened: {error}") from None
        return cls(principal, session_key, target, body)


@dataclass
class _Message:
    """What we send in DATA packets: a request, or the answer to a call of the server."""

    name: str
    unacknowledged: int  # packets


@dataclass
class _Call(_Message):
    answer: asyncio.Future[ReplyEnvelope | ErrorEnvelope]


@dataclass
class _Listener:
    """Whoever waits for a call of the server."""

    kind: type[ServerRequest]
    call: asyncio.Future[ServerRequest]


@dataclass
class _Waiting:
    """A packet that was sent and is not acknowledged."""

    what: str
    data: bytes
    part: int
    attempts: int = 0
    timer: asyncio.TimerHandle | None = None
    answer: asyncio.Future[Packet] | None = None  # for the handshake
    message: _Message | None = None


class SimulatedClient:
    """One virtual port of a console. `beside` is another one, whose socket it then shares, as
    14 and 15 do in the game.

    After `connect` it can make calls, several at a time, and it answers those of the server. It can
    `connect` again, as the game does from the same address when it has given up.
    """

    def __init__(
        self,
        host: str,
        port: int,
        link: LossyLink,
        vport: int = 15,
        *,
        beside: "SimulatedClient | None" = None,
        build: GameBuild = USUAL_BUILD,
    ) -> None:
        if beside and vport in beside._console.clients:
            raise ValueError(f"virtual port {vport} is in use")
        self.build = build  # the version of the game, whose calls it knows
        self._vport = VPort(3, vport)
        self._console: _Console = beside._console if beside else _Console((host, port), link)
        if self._console.server != (host, port):
            raise ValueError("two connections share a socket only to the same port")
        self._console.clients[vport] = self
        self._call_id = 0
        self._session_id = secrets.randbelow(256)
        self._waiting: dict[tuple[PacketType, int], _Waiting] = {}
        self._calls: dict[int, _Call] = {}
        self._listeners: list[_Listener] = []
        self._start_again()
        self._problem: ScenarioFailed | None = ScenarioFailed("not connected")

    @property
    def address(self) -> Address:
        """Its own, as the system sees it."""
        return self._console.address

    @property
    def vport(self) -> int:
        return self._vport.port

    @property
    def not_handed_out(self) -> list[ServerRequest]:
        """The calls of the server that nobody asked for with `next_call`."""
        return list(self._not_handed_out)

    def _start_again(self) -> None:
        self._problem = None
        self._offered = 0  # the signature that the server wants to see
        self._sequence = 0  # the last one used
        self._unsent: deque[tuple[_Message, int, bytes]] = deque()  # with the part
        # What comes next, for each of the server's two counters.
        self._next_small = 1
        self._next_reliable = 1
        self._early: dict[int, Packet] = {}  # reliable packets ahead of a gap
        self._pieces: list[bytes] = []  # of the long reply that is on its way
        # The server's own calls, by the numbers it gave them, and those nobody asked for yet.
        self._server_calls: dict[int, RequestEnvelope] = {}
        self._not_handed_out: list[ServerRequest] = []

    # What a scenario does

    async def connect(self, ticket: Ticket | None = None) -> None:
        """SYN and CONNECT, with a ticket for the secure port."""
        self._end(ScenarioFailed("connected again"))
        self._start_again()
        answer = await self._ask(PacketType.SYN, Flag.NEED_ACK, 0)
        self._offered = answer.connection_signature
        self._session_id = self._session_id % 255 + 1  # another one than before, and never 0
        self._sequence = 1
        payload, number = b"", secrets.randbits(32)
        if ticket:
            login = Login(ticket.principal, "", ticket.session_key)
            payload = seal_challenge(login, ticket.body, connection_id=1, number=number)
        answer = await self._ask(PacketType.CONNECT, _RELIABLE, 1, payload)
        if ticket and self._unsealed(answer) != _proof(number):
            raise self._end(ScenarioFailed("CONNECT: a wrong answer to the challenge"))

    async def call(self, request: Request) -> Reply:
        """The reply to one call. Raises `Refused` for an error, `ScenarioFailed` for none."""
        name = type(request).__name__
        if self._problem:
            raise ScenarioFailed(f"{name}: {self._problem}")
        self._call_id += 1
        call_id = self._call_id
        message = RequestEnvelope(
            request.protocol, call_id, request.method, request.encode()
        ).encode()
        pieces = [message[at : at + FRAGMENT_SIZE] for at in range(0, len(message), FRAGMENT_SIZE)]
        call = _Call(name, len(pieces), asyncio.get_running_loop().create_future())
        self._calls[call_id] = call
        for part, piece in enumerate(pieces, 1):
            self._unsent.append((call, 0 if part == len(pieces) else part, piece))
        self._fill_window()
        try:
            async with asyncio.timeout(_LIMIT):
                envelope = await call.answer
        except TimeoutError:
            if any(waiting is call for waiting, _, _ in self._unsent):
                fate = "never sent, as an earlier one still waits for its acknowledgement"
            else:
                fate = "never acknowledged" if call.unacknowledged else "acknowledged"
            raise ScenarioFailed(
                f"{name}: no reply after {_LIMIT:g} seconds, and the request was {fate}"
            ) from None
        finally:
            self._calls.pop(call_id, None)
        return self._read(request, envelope)

    async def next_call[C: ServerRequest](self, kind: type[C]) -> C:
        """The next call of this kind that the server makes, or the oldest that was not handed out
        yet. Raises `ScenarioFailed` if none comes."""
        if self._problem:
            raise ScenarioFailed(f"{kind.__name__}: {self._problem}")
        for call in self._not_handed_out:
            if isinstance(call, kind):
                self._not_handed_out.remove(call)
                return call
        listener = _Listener(kind, asyncio.get_running_loop().create_future())
        self._listeners.append(listener)
        try:
            async with asyncio.timeout(_LIMIT):
                heard = await listener.call
        except TimeoutError:
            raise ScenarioFailed(
                f"{kind.__name__}: the server did not call within {_LIMIT:g} seconds"
            ) from None
        finally:
            if listener in self._listeners:
                self._listeners.remove(listener)
        assert isinstance(heard, kind)
        return heard

    async def close(self) -> None:
        """Say goodbye, as the game does when it is left."""
        try:
            await self._ask(PacketType.DISCONNECT, _RELIABLE, self._sequence + 1)
        finally:
            self.vanish()

    def vanish(self) -> None:
        """Be gone without a word, as after a crash. Safe to call twice."""
        self._end(ScenarioFailed("the client is gone"))
        self._console.leave(self._vport.port, self)

    # Sending

    async def _ask(
        self, kind: PacketType, flags: Flag, sequence: int, payload: bytes = b""
    ) -> Packet:
        """Send a packet that is not DATA, and wait for its acknowledgement."""
        if self._problem:
            raise ScenarioFailed(f"{kind.name}: {self._problem}")
        waiting = self._send(kind, flags, sequence, payload)
        waiting.answer = asyncio.get_running_loop().create_future()
        try:
            async with asyncio.timeout(_LIMIT):
                return await waiting.answer
        except TimeoutError:
            raise self._end(
                ScenarioFailed(f"{kind.name}: no answer after {_LIMIT:g} seconds")
            ) from None

    def _fill_window(self) -> None:
        while self._unsent:
            oldest = min((number for _, number in self._waiting), default=self._sequence + 1)
            if self._sequence + 1 - oldest >= _WINDOW:
                return
            message, part, piece = self._unsent.popleft()
            self._sequence += 1
            waiting = self._send(
                PacketType.DATA, _RELIABLE, self._sequence, piece, part, message.name
            )
            waiting.message = message

    def _send(
        self,
        kind: PacketType,
        flags: Flag,
        sequence: int,
        payload: bytes = b"",
        part: int = 0,
        what: str = "",
    ) -> _Waiting:
        """Send a packet, and send it again until it is acknowledged."""
        syn = kind == PacketType.SYN
        data = encode_packet(
            self._vport,
            _SERVER_VPORT,
            kind,
            flags,
            session_id=0 if syn else self._session_id,
            signature=self._offered,
            sequence=sequence,
            # The game computes what it will accept, and says so in its CONNECT.
            connection_signature=0 if syn else self._console.signature,
            part=part,
            payload=payload,
        )
        key = kind, sequence
        self._waiting[key] = waiting = _Waiting(what or kind.name, data, part)
        self._attempt(key, waiting)
        return waiting

    def _attempt(self, key: tuple[PacketType, int], waiting: _Waiting) -> None:
        if waiting.attempts == _ATTEMPTS:
            self._end(ScenarioFailed(f"{waiting.what}: given up after {_ATTEMPTS} attempts"))
            return
        waiting.attempts += 1
        wait = _FIRST_WAIT
        if waiting.attempts > 1:
            wait *= waiting.attempts * _LATER_WAITS
        loop = asyncio.get_running_loop()
        waiting.timer = loop.call_later(wait, self._attempt, key, waiting)
        self._console.send(waiting.data)

    def _acknowledge(self, packet: Packet) -> None:
        if Flag.NEED_ACK not in packet.flags:
            return
        self._console.send(
            encode_packet(
                self._vport,
                _SERVER_VPORT,
                packet.type,
                Flag.ACK,
                session_id=self._session_id,
                signature=self._offered,
                sequence=packet.sequence,
                part=packet.part,
            )
        )

    # Receiving

    def receive(self, packet: Packet) -> None:
        """Take one packet with a right checksum. The three gates are those of 0x146ca9c,
        0x146c3ac and 0x146c664 or 0x146c408; what fails one is dropped without a word."""
        if packet.type != PacketType.SYN and (
            packet.signature != self._console.signature or packet.session_id != self._session_id
        ):
            return
        if Flag.ACK in packet.flags:
            self._acknowledged(packet)
        elif self._problem:
            return
        elif packet.type != PacketType.DATA:
            self._end(ScenarioFailed(f"the server sent a {packet.type.name} packet"))
        elif Flag.RELIABLE in packet.flags:
            self._take_reliable(packet)
        elif packet.sequence >= self._next_small:
            self._next_small = packet.sequence + 1
            self._acknowledge(packet)
            self._take_message(self._unsealed(packet), reliable=False)

    def _acknowledged(self, packet: Packet) -> None:
        key = packet.type, packet.sequence
        waiting = self._waiting.get(key)
        if not waiting or waiting.part != packet.part:
            return
        del self._waiting[key]
        if waiting.timer:
            waiting.timer.cancel()
        if waiting.answer and not waiting.answer.done():
            waiting.answer.set_result(packet)
        if waiting.message:
            waiting.message.unacknowledged -= 1
            self._fill_window()

    def _take_reliable(self, packet: Packet) -> None:
        self._acknowledge(packet)  # a repeated one too
        if packet.sequence < self._next_reliable:
            return
        self._early.setdefault(packet.sequence, packet)
        while not self._problem and self._next_reliable in self._early:
            self._take_piece(self._early.pop(self._next_reliable))
            self._next_reliable += 1

    def _take_piece(self, packet: Packet) -> None:
        """The next reliable packet in order. Part 0 ends a message, so one of more than 255
        fragments, whose numbers start again, would fail here. The longest we send has 35."""
        expected = len(self._pieces) + 1
        if packet.part not in (0, expected):
            self._end(
                ScenarioFailed(f"a reply has part {packet.part} where part {expected} is due")
            )
            return
        self._pieces.append(self._unsealed(packet))
        if packet.part == 0:
            message = b"".join(self._pieces)
            self._pieces.clear()
            self._take_message(message, reliable=True)

    def _take_message(self, message: bytes, *, reliable: bool) -> None:
        try:
            envelope = decode_envelope(message)
        except DecodeError as error:
            self._end(ScenarioFailed(f"the server sent {len(message)} bytes, no reply: {error}"))
            return
        if isinstance(envelope, RequestEnvelope):
            if reliable:
                self._end(ScenarioFailed("the server made a call in a reliable packet"))
            else:
                self._take_call(envelope)
            return
        if not 0 < envelope.call_id <= self._call_id:
            self._end(ScenarioFailed("the server sent a message that answers no call"))
            return
        # A small reply comes again if our acknowledgement was lost, so there may be no call.
        call = self._calls.get(envelope.call_id)
        if call and not call.answer.done():
            call.answer.set_result(envelope)

    def _take_call(self, envelope: RequestEnvelope) -> None:
        """A call of the server's own. Its numbers have nothing to do with ours."""
        known = self._server_calls.setdefault(envelope.call_id, envelope)
        if known != envelope:
            self._end(ScenarioFailed("the server gave two of its calls the same number"))
            return
        try:
            call = self._read_call(envelope)
        except ScenarioFailed as problem:
            self._end(problem)
            return
        reply = ReplyEnvelope(envelope.protocol, envelope.call_id, envelope.method, b"")
        self._unsent.append(
            (_Message(f"the answer to {type(call).__name__}", 1), 0, reply.encode())
        )
        self._fill_window()
        if known is not envelope:
            return  # it comes again if our acknowledgement was lost
        for listener in self._listeners:
            if isinstance(call, listener.kind) and not listener.call.done():
                listener.call.set_result(call)
                return
        self._not_handed_out.append(call)

    def _read(self, request: Request, envelope: ReplyEnvelope | ErrorEnvelope) -> Reply:
        kind = type(request)
        if isinstance(envelope, ErrorEnvelope):
            raise Refused(kind.__name__, envelope.code)
        if (envelope.protocol, envelope.method) != (request.protocol, request.method):
            raise ScenarioFailed(f"{kind.__name__}: the reply is to another method")
        try:
            return self.build.calls.reply_to(kind).decode(envelope.body)
        except DecodeError as error:
            raise ScenarioFailed(f"{kind.__name__}: the reply cannot be read: {error}") from None

    def _read_call(self, envelope: RequestEnvelope) -> ServerRequest:
        numbers = f"protocol {envelope.protocol:#04x} method {envelope.method}"
        kind = self.build.calls.find(envelope.protocol, envelope.method)
        if kind is None or not issubclass(kind, ServerRequest):
            raise ScenarioFailed(f"the server made a call that the game does not know, {numbers}")
        try:
            return kind.decode(envelope.body)
        except DecodeError as error:
            raise ScenarioFailed(
                f"the server's call {kind.__name__} cannot be read, {numbers}: {error}"
            ) from None

    def _unsealed(self, packet: Packet) -> bytes:
        try:
            return unseal(packet)
        except DecodeError as error:
            self._end(ScenarioFailed(f"a {packet.type.name} payload cannot be read: {error}"))
            return b""

    def _end(self, problem: ScenarioFailed) -> ScenarioFailed:
        """Nothing more is sent, and whoever waits is told why."""
        if not self._problem:
            self._problem = problem
        for waiting in self._waiting.values():
            if waiting.timer:
                waiting.timer.cancel()
            if waiting.answer and not waiting.answer.done():
                waiting.answer.set_exception(problem)
        for call in self._calls.values():
            if not call.answer.done():
                call.answer.set_exception(ScenarioFailed(f"{call.name}: {problem}"))
        for listener in self._listeners:
            if not listener.call.done():
                name = listener.kind.__name__
                listener.call.set_exception(ScenarioFailed(f"{name}: {problem}"))
        self._waiting.clear()
        self._calls.clear()
        self._listeners.clear()
        self._unsent.clear()
        return problem


def _proof(number: int) -> bytes:
    """What shows that the server could open our ticket, 0x13f3290."""
    return (4).to_bytes(4, "little") + ((number + 1) & 0xFFFFFFFF).to_bytes(4, "little")


class _Console:
    """The UDP socket of a console, and the network it is on.

    A thread receives, as in `acb.prudp.udp` and for its reason: on Windows asyncio's endpoint is
    deaf after a server that was gone, and a client has to outlive its server's restart.
    """

    def __init__(self, server: Address, link: LossyLink) -> None:
        self.server = server
        self.clients: dict[int, SimulatedClient] = {}
        #: The one the game accepts: it computes it from the server's address, 0x1422410.
        self.signature = server[1] << 16 | int(IPv4Address(server[0]))
        self._loop = asyncio.get_running_loop()
        self._socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            self._socket.connect(server)  # so nobody else's datagrams arrive
        except OSError as error:
            self._socket.close()
            raise ScenarioFailed(f"no way to {server[0]}:{server[1]}: {error.strerror}") from error
        self.address: Address = self._socket.getsockname()
        self._to_server = link.lane(self._transmit)
        self._from_server = link.lane(self._hand_out)
        self._closing = False
        self._receiver = threading.Thread(target=self._receive, name="sim-in", daemon=True)
        self._receiver.start()

    def send(self, data: bytes) -> None:
        if not self._closing:
            self._to_server.carry(data, in_time=_is_syn(data))

    def leave(self, vport: int, client: SimulatedClient) -> None:
        """The socket is closed with its last connection."""
        if self.clients.get(vport) is client:
            del self.clients[vport]
        if self.clients or self._closing:
            return
        self._closing = True
        self._to_server.close()
        self._from_server.close()
        with contextlib.suppress(OSError):
            self._socket.shutdown(socket.SHUT_RDWR)  # on Linux this wakes the thread
        self._socket.close()
        self._receiver.join()

    def _transmit(self, data: bytes) -> None:
        with contextlib.suppress(OSError):  # the server is gone
            self._socket.send(data)

    def _receive(self) -> None:
        while True:
            try:
                data = self._socket.recv(65535)
            except OSError:
                # On Windows also the news that an earlier datagram found nobody.
                if self._closing:
                    return
                continue
            if self._closing:
                return
            with contextlib.suppress(RuntimeError):  # the event loop has ended
                self._loop.call_soon_threadsafe(self._arrived, data)

    def _arrived(self, data: bytes) -> None:
        # A SYN's answer that comes late looks like that to another SYN, also to the game.
        if not self._closing:
            self._from_server.carry(data, in_time=_is_syn(data))

    def _hand_out(self, data: bytes) -> None:
        with contextlib.suppress(DecodeError):
            for packet, raw in split(data):
                client = self.clients.get(packet.dest.port)
                right_place = packet.source == _SERVER_VPORT and packet.dest.stream == 3
                if client and right_place and checksum_matches(raw):
                    client.receive(packet)


def _is_syn(datagram: bytes) -> bool:
    """Whether it holds a SYN, which neither side puts beside another packet."""
    return len(datagram) > 2 and datagram[2] & 0x07 == PacketType.SYN
