"""The rules of a connection, from SYN to the end, with a fake link and an explicit clock.

The cases of handshake_test.go, reap_test.go and principal_test.go are here where they apply.
"""

import logging
import math
import random
import struct
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from itertools import count

import pytest
from server_log import caught

from acb.log import Event, Who
from acb.prudp import (
    FALLBACK_KEY,
    Address,
    Connection,
    Flag,
    Login,
    Outbox,
    Outgoing,
    Packet,
    PacketType,
    Standing,
    TicketOffice,
    Transport,
    VPort,
    checksum,
    checksum_matches,
    encode_packet,
    open_ticket,
    seal_challenge,
    split,
    unseal,
)

ADDRESS: Address = ("192.0.2.1", 3074)
OTHER_ADDRESS: Address = ("192.0.2.2", 3074)
SERVER = VPort(3, 1)
PLAYER = VPort(3, 15)
TRACKING = VPort(3, 14)
SESSION = 0x66

#: What the client derives from the server's address, and offers in its CONNECT.
SIGNATURE = 21031 << 16 | 0xC000020A
GIVEN_UP = 22.0  # seconds, a little more than ten attempts take

_ASK = Flag.RELIABLE | Flag.NEED_ACK


@dataclass
class FakeLink:
    sent: list[tuple[Address, bytes, Outgoing | None]] = field(default_factory=list)
    paced: list[tuple[Address, VPort, bytes, Outgoing]] = field(default_factory=list)
    dropped: list[tuple[Address, VPort]] = field(default_factory=list)
    last: list[bytes] = field(default_factory=list)  # those of `sent` that may wait

    def send(self, address: Address, data: bytes, packet: Outgoing | None = None) -> None:
        self.sent.append((address, data, packet))

    def send_last(self, address: Address, data: bytes, packet: Outgoing | None = None) -> None:
        self.send(address, data, packet)
        self.last.append(data)

    def send_paced(
        self,
        address: Address,
        vport: VPort,
        packets: list[tuple[bytes, Outgoing]],
        *,
        last: bool = False,
    ) -> None:
        self.paced += [(address, vport, data, packet) for data, packet in packets]
        if last:
            self.last += [data for data, _ in packets]

    def drop(self, address: Address, vport: VPort) -> int:
        self.dropped.append((address, vport))
        kept = [item for item in self.paced if item[:2] != (address, vport)]
        count = len(self.paced) - len(kept)
        self.paced = kept
        return count

    def take(self) -> list[Packet]:
        """Everything sent since the last time, small packets first."""
        raws = [data for _, data, _ in self.sent] + [data for _, _, data, _ in self.paced]
        self.sent.clear()
        self.paced.clear()
        packets = []
        for raw in raws:
            [(packet, own)] = split(raw)
            assert checksum_matches(own)
            packets.append(packet)
        return packets

    def leave(self, now: float) -> None:
        """What the sender thread does when the packets leave the socket."""
        for packet in [p for _, _, p in self.sent] + [p for _, _, _, p in self.paced]:
            if packet and packet.sent_at is None:
                packet.sent_at = now


class FakeHandler:
    def __init__(self) -> None:
        self.events: list[str] = []
        self.opened_connections: list[Connection] = []
        self.messages: list[tuple[Connection, bytes]] = []
        self.closed_connections: list[Connection] = []
        self.reasons: list[str] = []
        self.reply: bytes | None = b"reply"
        self.error: Exception | None = None
        self.during_message: Callable[[Connection], object] | None = None

    def _note(self, event: str) -> None:
        self.events.append(event)
        if self.error:
            raise self.error

    def opened(self, connection: Connection) -> None:
        self.opened_connections.append(connection)
        self._note("opened")

    def identified(self, connection: Connection) -> None:
        self._note(f"identified {connection.principal} {connection.name}")

    def message(self, connection: Connection, data: bytes) -> bytes | None:
        self.messages.append((connection, data))
        self._note("message")
        if self.during_message:
            self.during_message(connection)
        return self.reply

    def closed(self, connection: Connection, reason: str) -> None:
        self.closed_connections.append(connection)
        self.reasons.append(reason)
        self._note("closed")


class Server:
    """A `Transport` with everything around it that a test looks at."""

    def __init__(
        self,
        enforce: bool = False,
        keeps_players: bool = True,
        shared_principal: int = 0,
        charge: Callable[[str, float, float], None] = lambda host, seconds, now: None,
    ) -> None:
        self.link = FakeLink()
        self.handler = FakeHandler()
        self.tickets = TicketOffice()
        self.now = 1000.0
        self.transport = Transport(
            self.handler,
            self.link,
            address="192.0.2.10",
            port=21031,
            tickets=self.tickets,
            enforce=enforce,
            numbers=count(1),
            keeps_players=keeps_players,
            shared_principal=shared_principal,
            charge=charge,
        )

    def give(self, *raws: bytes, address: Address = ADDRESS) -> list[Packet]:
        """The answers to one datagram that holds these packets."""
        self.transport.receive(b"".join(raws), address, self.now)
        return self.link.take()

    def connect(
        self, vport: VPort = PLAYER, payload: bytes = b"", address: Address = ADDRESS
    ) -> Connection:
        [answer] = self.give(syn(vport), address=address)
        offer = answer.connection_signature
        self.give(connect(vport, payload=payload, offer=offer), address=address)
        return self.handler.opened_connections[-1]

    def lets_in(self, address: Address = ADDRESS, vport: VPort = PLAYER) -> bool:
        """Whether a newcomer that follows the rules gets a connection."""
        before = len(self.handler.opened_connections)
        for answer in self.give(syn(vport), address=address):
            self.give(connect(vport, offer=answer.connection_signature), address=address)
        return len(self.handler.opened_connections) == before + 1

    def tick_until(self, end: float) -> None:
        """Every pass of 100 ms until then. Everything leaves at once and is lost."""
        while self.now < end:
            self.now += 0.1
            self.transport.tick(self.now)
            self.link.leave(self.now)


def syn(vport: VPort = PLAYER) -> bytes:
    return encode_packet(vport, SERVER, PacketType.SYN, Flag.NEED_ACK)


def connect(
    vport: VPort = PLAYER, signature: int = SIGNATURE, payload: bytes = b"", offer: int = 0
) -> bytes:
    """`offer` is what the answer to the SYN brought, and 0 is never one."""
    return encode_packet(
        vport,
        SERVER,
        PacketType.CONNECT,
        _ASK | Flag.HAS_SIZE,
        session_id=SESSION,
        signature=offer,
        sequence=1,
        connection_signature=signature,
        payload=payload,
    )


def framed(body: bytes) -> bytes:
    return struct.pack("<I", len(body)) + body


def data(
    sequence: int,
    payload: bytes | None = None,
    vport: VPort = PLAYER,
    part: int = 0,
    flags: Flag = _ASK,
) -> bytes:
    return encode_packet(
        vport,
        SERVER,
        PacketType.DATA,
        flags | Flag.HAS_SIZE,
        session_id=SESSION,
        sequence=sequence,
        part=part,
        payload=framed(b"call") if payload is None else payload,
    )


def plain(kind: PacketType, vport: VPort = PLAYER, sequence: int = 9) -> bytes:
    return encode_packet(
        vport, SERVER, kind, Flag.NEED_ACK | Flag.HAS_SIZE, session_id=SESSION, sequence=sequence
    )


def ack(sequence: int, part: int = 0, vport: VPort = PLAYER) -> bytes:
    return encode_packet(
        vport,
        SERVER,
        PacketType.DATA,
        Flag.ACK | Flag.HAS_SIZE,
        session_id=SESSION,
        sequence=sequence,
        part=part,
    )


def challenge(claimed: int, key: bytes = FALLBACK_KEY, body: bytes = b"") -> bytes:
    return seal_challenge(Login(claimed, "", key), body, connection_id=7, number=0xAABBCCDD)


def counts(event: Event) -> tuple[object, ...]:
    """The numbers of a `connection.closed`."""
    names = ("calls", "sent_again", "given_up", "still_waiting")
    return tuple(event.fields[name] for name in names)


def split_one(raw: bytes) -> Packet:
    [(packet, _)] = split(raw)
    return packet


def is_ack(packet: Packet) -> bool:
    return Flag.ACK in packet.flags


# The handshake


@pytest.mark.parametrize(
    ("captured", "port"),
    [("3f3120000000000000000000000024", 15), ("3e3120000000000000000000000023", 14)],
)
def test_a_real_syn_is_answered(captured: str, port: int) -> None:
    server = Server()
    [reply] = server.give(bytes.fromhex(captured))
    assert (reply.type, reply.flags) == (PacketType.SYN, Flag.ACK)
    assert (reply.source, reply.dest) == (SERVER, VPort(3, port))
    assert (reply.session_id, reply.sequence) == (0, 0)
    assert reply.signature == SIGNATURE
    assert 0 < reply.connection_signature < 0x80000000
    assert server.handler.events == []  # nobody knows yet whether the sender is real


def test_an_offer_is_for_one_address_and_some_time() -> None:
    def offer(address: Address = ADDRESS, vport: VPort = PLAYER) -> int:
        return server.give(syn(vport), address=address)[0].connection_signature

    server = Server()
    server.now = 1200.0
    first = offer()
    server.now += 119
    assert offer() == first  # the client repeats its SYN
    assert offer(vport=TRACKING) == first
    assert len({first, offer(OTHER_ADDRESS), offer((ADDRESS[0], 3075))}) == 3
    server.now += 1
    assert offer() != first
    other = Server()
    other.now = 1200.0
    assert other.give(syn())[0].connection_signature != first


def test_only_who_has_a_connection_is_known() -> None:
    server = Server()
    server.give(syn())
    assert server.transport.standing(ADDRESS) is Standing.NEWCOMER
    server.connect()
    server.connect(TRACKING)
    assert server.transport.standing(ADDRESS) is Standing.KNOWN
    assert server.transport.standing((ADDRESS[0], 3075)) is Standing.NEWCOMER
    server.give(plain(PacketType.DISCONNECT))
    assert server.transport.standing(ADDRESS) is Standing.KNOWN
    server.give(plain(PacketType.DISCONNECT, TRACKING))
    assert server.transport.standing(ADDRESS) is Standing.NEWCOMER


def test_a_syn_takes_no_place() -> None:
    server = Server()
    for number in range(3000):
        assert len(server.give(syn(), address=stranger(number))) == 1
    assert server.transport.connections == 0
    assert server.handler.events == []


@pytest.mark.parametrize(
    ("offered_to", "later", "gets_in"),
    [
        (ADDRESS, 0, True),
        (ADDRESS, 70, True),  # the client's last attempt, with the period over meanwhile
        (ADDRESS, 240, False),
        (OTHER_ADDRESS, 0, False),
        (None, 0, False),
    ],
)
def test_only_who_got_our_answer_takes_one_of_the_last_places(
    offered_to: Address | None,
    later: float,
    gets_in: bool,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setattr("acb.prudp.transport._ROOM_WITHOUT_OFFER", 2)
    server = Server()
    server.now = 1200.0 + 119
    server.connect(address=stranger(1))
    server.connect(address=stranger(2))
    offer = 0
    if offered_to:
        offer = server.give(syn(), address=offered_to)[0].connection_signature
    server.now += later
    answers = server.give(connect(offer=offer))
    assert len(answers) == gets_in
    assert server.transport.connections == 2 + gets_in
    if gets_in:
        assert answers[0].connection_signature == offer
        assert not caplog.records
    else:
        [event] = caught(caplog)
        assert event.name == "connection.without_offer"
        assert event.who == Who(address="192.0.2.1:3074")
        assert dict(event.fields) == {"vport": 15, "limit": 2}


def test_invented_addresses_leave_half_of_the_places(caplog: pytest.LogCaptureFixture) -> None:
    server = Server()
    for number in range(3000):
        server.give(syn(), address=stranger(number))
        server.give(connect(), address=stranger(number))
    assert server.transport.connections == 1024
    assert not server.handler.reasons
    assert server.lets_in()
    # Whoever pushes harder does not fill the log.
    assert len(caught(caplog, "connection.without_offer")) == 20


@pytest.mark.parametrize("offered", [True, False])
def test_who_may_have_invented_the_address_comes_after_the_others(offered: bool) -> None:
    server = Server()
    offer = server.give(syn())[0].connection_signature if offered else 0
    server.link.last.clear()
    again = connect(offer=offer)
    answers = server.give(again) + server.give(again)
    answers += server.give(plain(PacketType.PING), data(2))
    server.handler.reply = bytes(2000)  # in three fragments, which are paced
    answers += server.give(data(3))
    assert len(answers) == 2 + 3 + 4  # it is served all the same
    assert len(server.link.last) == (0 if offered else len(answers))
    standing = Standing.KNOWN if offered else Standing.UNPROVEN
    assert server.transport.standing(ADDRESS) is standing
    # Its next SYN brings it the offer.
    server.connect()
    server.link.last.clear()
    server.give(data(2))
    assert server.transport.standing(ADDRESS) is Standing.KNOWN
    assert not server.link.last


def test_a_ticket_does_not_show_that_an_address_is_real() -> None:
    """Who has one can show it from any number of invented addresses."""
    server = Server()
    server.give(connect(payload=ticket(server)))
    [connection] = server.handler.opened_connections
    assert connection.player
    assert server.transport.standing(ADDRESS) is Standing.UNPROVEN


def test_a_connect_without_a_payload_has_no_challenge() -> None:
    server = Server()
    offer = server.give(syn())[0].connection_signature
    [reply] = server.give(connect(offer=offer))
    assert (reply.type, reply.flags) == (PacketType.CONNECT, Flag.ACK)
    assert (reply.source, reply.dest) == (SERVER, PLAYER)
    assert (reply.session_id, reply.sequence) == (SESSION, 1)
    assert reply.signature == SIGNATURE
    assert reply.connection_signature == offer
    assert reply.raw_payload == b""
    assert server.handler.events == ["opened"]


@pytest.mark.parametrize("port", [14, 15])
def test_both_ports_can_be_the_player(port: int) -> None:
    server = Server()
    connection = server.connect(VPort(3, port), challenge(0x1234))
    assert connection.principal == 0x1234
    assert connection.vport == VPort(3, port)


def test_the_challenge_is_answered() -> None:
    server = Server()
    server.give(syn())
    [reply] = server.give(connect(payload=challenge(0x1234)))
    assert unseal(reply) == struct.pack("<II", 4, 0xAABBCCDE)


@pytest.mark.parametrize("payload", [b"\xff\xff\xff\xff\x01", b"\x00"])
def test_an_unreadable_connect_is_still_answered(
    payload: bytes, caplog: pytest.LogCaptureFixture
) -> None:
    server = Server()
    server.give(syn())
    [reply] = server.give(connect(payload=payload))
    assert (reply.type, reply.raw_payload) == (PacketType.CONNECT, b"")
    [event] = caught(caplog, "connection.challenge_unreadable")
    assert "could not be read" in str(event)
    assert event.fields["reason"]
    assert [is_ack(packet) for packet in server.give(data(2))] == [True, False]


def test_a_connect_for_an_unknown_connection_opens_one() -> None:
    server = Server()
    [reply] = server.give(connect())
    assert reply.connection_signature == server.give(syn(TRACKING))[0].connection_signature
    assert server.handler.events == ["opened"]
    assert len(server.give(data(2))) == 2


def test_a_repeated_connect_does_not_reset() -> None:
    server = Server()
    connection = server.connect(payload=challenge(105))
    connection.principal, connection.name = 65536, "testplayer1"
    server.give(data(2))
    before = list(server.handler.events)
    again = connect(payload=challenge(105), offer=connection._offered)
    server.transport.receive(again, ADDRESS, server.now)
    server.transport.receive(again, ADDRESS, server.now)
    assert server.link.sent[0] == server.link.sent[1]
    assert all(unseal(reply) == struct.pack("<II", 4, 0xAABBCCDE) for reply in server.link.take())
    assert server.handler.events == before
    assert (connection.principal, connection.name) == (65536, "testplayer1")
    # Request 2 is still known, and the next reply is number 2.
    assert len(server.give(data(2))) == 1
    assert server.give(data(3))[1].sequence == 2


@pytest.mark.parametrize(
    ("address", "port", "expected"),
    [
        ("127.0.0.1", 21030, 0x7F260001),  # captured
        ("127.0.0.1", 21031, 0x7F270001),  # captured
        ("192.0.2.10", 21031, SIGNATURE),
    ],
)
def test_the_signature_is_derived_from_our_address(
    address: str, port: int, expected: int, caplog: pytest.LogCaptureFixture
) -> None:
    link = FakeLink()
    transport = Transport(
        FakeHandler(),
        link,
        address=address,
        port=port,
        tickets=TicketOffice(),
        enforce=False,
        numbers=count(1),
    )
    transport.receive(syn(), ADDRESS, 0.0)
    assert link.take()[0].signature == expected
    transport.receive(connect(signature=expected), ADDRESS, 0.0)
    assert not caplog.records


def test_another_signature_is_used_and_logged(caplog: pytest.LogCaptureFixture) -> None:
    server = Server()
    server.give(syn())
    [reply] = server.give(connect(signature=0x11223344))
    assert reply.signature == 0x11223344
    assert [record.levelno for record in caplog.records] == [logging.WARNING]
    [event] = caught(caplog, "connection.other_signature")
    assert (event.fields["signature"], event.fields["expected"]) == (0x11223344, SIGNATURE)
    assert "0x11223344" in str(event)
    assert {packet.signature for packet in server.give(data(2))} == {0x11223344}


# Identity


@pytest.mark.parametrize(
    ("enforce", "ticket", "claimed", "expected"),
    [
        (False, True, 65537, (65537, "testplayer1")),
        (True, True, 65537, (65537, "testplayer1")),
        (False, True, 70000, (70000, "")),
        (True, True, 70000, (65537, "testplayer1")),
        (False, False, 70000, (70000, "")),
        (True, False, 70000, (0, "")),
        # As in Go, a client that names nobody is nobody, and no warning is due.
        (True, True, 0, (0, "")),
        (True, False, 0, (0, "")),
    ],
)
def test_identity(
    enforce: bool,
    ticket: bool,
    claimed: int,
    expected: tuple[int, str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    server = Server(enforce)
    key, body = FALLBACK_KEY, bytes(32)
    if ticket:
        key, _, body = open_ticket(server.tickets.issue(65537, "testplayer1", 4096), 65537)
    server.give(syn())
    [reply] = server.give(connect(payload=challenge(claimed, key, body)))
    assert unseal(reply) == struct.pack("<II", 4, 0xAABBCCDE)
    [connection] = server.handler.opened_connections
    assert (connection.principal, connection.name) == expected
    identified = [f"identified {expected[0]} {expected[1]}"] if expected[0] else []
    assert server.handler.events == ["opened", *identified]
    agrees = claimed == 0 or (ticket and claimed == 65537)
    assert [r.levelno for r in caplog.records] == ([] if agrees else [logging.WARNING])


@pytest.mark.parametrize("claimed", [65537, 70000])
@pytest.mark.parametrize("enforce", [False, True])
def test_a_copied_ticket_body_is_not_enough_with_enforce(
    enforce: bool, claimed: int, caplog: pytest.LogCaptureFixture
) -> None:
    server = Server(enforce)
    key, _, body = open_ticket(server.tickets.issue(65537, "testplayer1", 4096), 65537)
    payload = challenge(claimed, key, body)
    server.give(syn())
    # The body travels readable. Without the session key nobody can make the HMAC at the end.
    [reply] = server.give(connect(payload=payload[:-1] + bytes((payload[-1] ^ 1,))))
    assert unseal(reply) == struct.pack("<II", 4, 0xAABBCCDE)
    [connection] = server.handler.opened_connections
    name = "testplayer1" if claimed == 65537 else ""
    expected = (0, "") if enforce else (claimed, name)
    assert (connection.principal, connection.name) == expected
    identified = [] if enforce else [f"identified {claimed} {name}"]
    assert server.handler.events == ["opened", *identified]
    [event] = caught(caplog, "connection.wrong_hmac")
    assert event.who == Who(1, "192.0.2.1:3074")
    assert len(server.give(data(2))) == 2


def test_tracking_and_player_at_one_address_keep_their_own_names() -> None:
    server = Server()
    tracking = server.connect(TRACKING)
    player = server.connect(PLAYER)
    # As the handler of a Login does.
    tracking.principal, tracking.name, tracking.context = 105, "Tracking", "a"
    player.principal, player.name, player.context = 65536, "testplayer1", "b"
    server.give(data(2, vport=TRACKING))
    server.give(data(2, vport=PLAYER))
    seen = [(c.principal, c.name, c.context) for c, _ in server.handler.messages]
    assert seen == [(105, "Tracking", "a"), (65536, "testplayer1", "b")]


# Requests and replies


def test_a_request_is_acknowledged_then_answered() -> None:
    server = Server()
    connection = server.connect()
    first, reply = server.give(data(2))
    assert (first.type, first.flags) == (PacketType.DATA, Flag.ACK)
    assert (first.sequence, first.part, first.raw_payload) == (2, 0, b"")
    assert (reply.type, reply.flags) == (PacketType.DATA, Flag.NEED_ACK | Flag.HAS_SIZE)
    assert (reply.sequence, reply.part, unseal(reply)) == (1, 0, b"reply")
    for packet in (first, reply):
        assert (packet.source, packet.dest) == (SERVER, PLAYER)
        assert (packet.session_id, packet.signature) == (SESSION, SIGNATURE)
    assert server.handler.messages == [(connection, framed(b"call"))]


def test_a_long_reply_is_paced() -> None:
    server = Server()
    server.connect()
    server.handler.reply = bytes(2000)
    server.transport.receive(data(2), ADDRESS, server.now)
    assert len(server.link.sent) == 1
    assert {(address, vport) for address, vport, _, _ in server.link.paced} == {(ADDRESS, PLAYER)}
    fragments = server.link.take()[1:]
    assert [(p.sequence, p.part) for p in fragments] == [(1, 1), (2, 2), (3, 0)]
    assert {p.flags for p in fragments} == {Flag.RELIABLE | Flag.NEED_ACK | Flag.HAS_SIZE}
    assert b"".join(unseal(p) for p in fragments) == bytes(2000)


def test_no_reply_is_only_an_acknowledgement() -> None:
    server = Server()
    server.connect()
    server.handler.reply = None
    assert [is_ack(packet) for packet in server.give(data(2))] == [True]


def test_a_repeated_request_runs_once() -> None:
    server = Server()
    server.connect()
    assert len(server.give(data(2))) == 2
    [again] = server.give(data(2))
    assert (is_ack(again), again.sequence) == (True, 2)
    assert len(server.handler.messages) == 1


def test_an_acknowledgement_repeats_the_part() -> None:
    server = Server()
    server.connect()
    request = framed(bytes(1000))
    [first] = server.give(data(2, request[:963], part=1))
    assert (is_ack(first), first.sequence, first.part) == (True, 2, 1)
    assert not server.handler.messages
    [last, _] = server.give(data(3, request[963:]))
    assert (last.sequence, last.part) == (3, 0)
    assert [message for _, message in server.handler.messages] == [request]


def test_an_unreliable_request_does_not_use_up_a_reliable_number() -> None:
    server = Server()
    server.connect()
    server.give(data(2, framed(b"small"), flags=Flag.NEED_ACK))
    server.give(data(2, framed(b"other")))
    assert [m for _, m in server.handler.messages] == [framed(b"small"), framed(b"other")]


def test_an_acknowledgement_is_never_answered() -> None:
    server = Server()
    acknowledgements = [
        encode_packet(PLAYER, SERVER, kind, Flag.ACK | Flag.HAS_SIZE) for kind in PacketType
    ]
    for raw in acknowledgements:
        assert server.give(raw) == []
    assert not server.handler.events
    server.connect()
    for raw in acknowledgements:
        assert server.give(raw) == []


def test_only_an_acknowledgement_of_data_retires_a_reply() -> None:
    server = Server()
    server.connect()
    server.transport.receive(data(2), ADDRESS, server.now)
    server.link.leave(server.now)
    server.link.take()
    server.give(encode_packet(PLAYER, SERVER, PacketType.PING, Flag.ACK, sequence=1))
    server.now += 0.3
    server.transport.tick(server.now)
    assert len(server.link.take()) == 1


def test_a_late_acknowledgement_of_the_last_session_does_not_count() -> None:
    server = Server()
    server.connect()
    server.give(syn())
    server.give(ack(1))
    server.give(connect())
    server.transport.receive(data(2), ADDRESS, server.now)
    server.link.leave(server.now)
    server.link.take()
    server.now += 0.3
    server.transport.tick(server.now)
    assert len(server.link.take()) == 1


def test_a_reply_goes_out_again_without_running_the_request() -> None:
    server = Server()
    server.connect()
    server.transport.receive(data(2), ADDRESS, server.now)
    server.link.leave(server.now)
    server.link.take()
    server.now += 0.2
    server.transport.tick(server.now)
    assert server.link.take() == []
    server.now += 0.2
    server.transport.tick(server.now)
    # Ruling 5: through `send`, or a newer small reply could overtake it.
    assert not server.link.paced
    assert server.link.sent[0][2] is not None
    [again] = server.link.take()
    assert (unseal(again), again.sequence) == (b"reply", 2)
    assert (again.session_id, again.signature) == (SESSION, SIGNATURE)
    assert len(server.handler.messages) == 1
    # It has not left yet, so it cannot be late.
    server.now += 5
    server.transport.tick(server.now)
    assert server.link.take() == []


def test_a_request_without_room_for_its_reply_is_not_acknowledged(
    caplog: pytest.LogCaptureFixture,
) -> None:
    server = Server()
    connection = server.connect()
    server.handler.reply = bytes(50_000)  # 52 packets
    for number in (2, 3, 4):
        assert is_ack(server.give(data(number))[0])
    assert not server.give(data(5))
    assert not server.give(data(5))  # as the client does until there is room
    assert len(server.handler.messages) == 3
    assert is_ack(server.give(data(4))[0])  # its reply is on the way, so nothing is wrong with it
    assert is_ack(server.give(plain(PacketType.PING))[0])
    server.handler.reply = b"reply"
    server.connect(address=OTHER_ADDRESS)
    assert is_ack(server.give(data(2), address=OTHER_ADDRESS)[0])
    [event] = caught(caplog, "connection.too_much_waiting")
    assert event.who is not None
    assert event.who.connection == connection.number
    assert dict(event.fields) == {"vport": 15, "waiting": 150_000 + 156 * 512, "limit": 208 * 1024}
    # The first reply arrives, so there is room.
    for number in range(1, 53):
        server.give(ack(number, 0 if number == 52 else number))
    assert is_ack(server.give(data(5))[0])
    assert len(server.handler.messages) == 5


def test_no_reply_is_too_long_for_a_connection_that_waits_for_nothing() -> None:
    """The archive of an earlier server had 511 KB in our captures."""
    server = Server()
    server.connect()
    server.handler.reply = bytes(511_000)
    assert len(server.give(data(2))) == 1 + 531


def test_many_tiny_replies_have_a_limit() -> None:
    """Each takes far more memory than its few bytes."""
    server = Server()
    server.connect()
    answered = 0
    for number in range(2, 1002):
        answered += bool(server.give(data(number)))
    assert answered == len(server.handler.messages) == 412


def test_eight_consoles_at_one_address_are_served_at_once(caplog: pytest.LogCaptureFixture) -> None:
    """Each asks for the settings and for the longest list of statistics."""
    server = Server()
    for port in range(8):
        address = ADDRESS[0], 3074 + port
        server.connect(address=address)
        for number, size in ((2, 33_600), (3, 49_000)):
            server.handler.reply = bytes(size)
            assert is_ack(server.give(data(number), address=address)[0])
    assert not caught(caplog)


def test_who_may_be_invented_cannot_fill_the_memory() -> None:
    server = Server()
    server.connect()
    server.handler.reply = bytes(33_600)
    for number in range(900):
        server.give(connect(), address=stranger(number))
    for sequence in range(2, 5):
        for number in range(900):
            server.give(data(sequence), address=stranger(number))
    limit = 3 * 1024 * 1024
    assert limit <= len(server.transport._kept) < limit + 33_600 + 35 * 512
    assert is_ack(server.give(data(2))[0])  # a player is served all the same
    assert not server.handler.reasons


def test_all_together_have_a_limit_and_a_slow_console_keeps_its_download(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr("acb.prudp.kept._MOST_OF_ALL", 1_000_000)
    server = Server()
    server.handler.reply = bytes(33_600)
    slow = server.connect()
    server.give(data(2))
    invented = OTHER_ADDRESS
    server.give(connect(), address=invented)
    server.give(data(2), address=invented)
    for port in range(20):  # one address with many connections
        collector = "192.0.2.3", port
        server.connect(address=collector)
        for number in (2, 3, 4, 5):
            server.give(data(number), address=collector)
    assert len(server.transport._kept) < 1_000_000 + 33_600
    [first] = server.handler.closed_connections  # the others were refused
    assert first.address == invented
    assert "too much waited" in server.handler.reasons[0]
    # Whoever comes now is served, and one of the collector gives up what it has.
    for number in range(5):
        server.connect(address=stranger(number))
        assert is_ack(server.give(data(2), address=stranger(number))[0])
    gone = server.handler.closed_connections[1:]
    assert gone
    assert {each.address[0] for each in gone} == {"192.0.2.3"}
    assert slow not in server.handler.closed_connections
    # Who is not proven is refused, and nobody has to go for it.
    server.give(connect(), address=invented)
    for port in range(20, 25):
        server.connect(address=("192.0.2.3", port))
        server.give(data(2), address=("192.0.2.3", port))
    assert server.transport._kept.all_full()
    before = len(server.handler.closed_connections)
    assert not server.give(data(2), address=invented)
    assert len(server.handler.closed_connections) == before


def test_an_acknowledged_reply_is_not_sent_again() -> None:
    server = Server()
    server.connect()
    server.transport.receive(data(2), ADDRESS, server.now)
    server.link.leave(server.now)
    server.link.take()
    server.give(ack(1))
    server.tick_until(server.now + 1)
    assert server.link.take() == []


def test_an_acknowledgement_is_for_its_own_port() -> None:
    server = Server()
    server.connect(TRACKING)
    server.connect(PLAYER)
    server.transport.receive(data(2), ADDRESS, server.now)
    server.link.leave(server.now)
    server.link.take()
    server.give(ack(1, vport=TRACKING))
    server.now += 0.3
    server.transport.tick(server.now)
    assert [packet.dest for packet in server.link.take()] == [PLAYER]


def test_a_lost_fragment_goes_out_again_paced_and_unchanged() -> None:
    server = Server()
    server.connect()
    server.handler.reply = bytes(2000)
    server.transport.receive(data(2), ADDRESS, server.now)
    server.link.leave(server.now)
    second = server.link.paced[1][2]
    server.link.take()
    server.give(ack(1, 1))
    server.give(ack(3, 0))
    server.now += 0.3
    server.transport.tick(server.now)
    assert not server.link.sent
    assert [item[:3] for item in server.link.paced] == [(ADDRESS, PLAYER, second)]


def test_eight_packets_per_pass_are_shared_by_an_address() -> None:
    server = Server()
    server.handler.reply = bytes(963 * 20)
    for vport, address in [(TRACKING, ADDRESS), (PLAYER, ADDRESS), (PLAYER, OTHER_ADDRESS)]:
        server.connect(vport, address=address)
        server.transport.receive(data(2, vport=vport), address, server.now)
        server.link.leave(server.now)
        server.link.take()
    server.now += 0.3
    seen = []
    for _ in range(2):
        server.transport.tick(server.now)
        paced = [(address, vport) for address, vport, _, _ in server.link.paced]
        assert paced.count((OTHER_ADDRESS, PLAYER)) == 8
        seen.append([vport for address, vport in paced if address == ADDRESS])
        server.link.take()
        server.now += 0.1
    # Neither port takes every pass.
    assert seen == [[TRACKING] * 8, [PLAYER] * 8]


# Restarts and the end of a connection


class SlowClock:
    """Each look at it takes 10 ms, as if everything between two looks took so long."""

    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        self.now += 0.01
        return self.now


def wait_for_reply(server: Server, address: Address) -> None:
    """It asks, and the reply is lost on its way."""
    server.connect(address=address)
    server.transport.receive(data(2), address, server.now)
    server.link.leave(server.now)
    server.link.take()


def test_a_pass_that_takes_long_ends_and_the_next_one_goes_on(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("acb.prudp.transport.perf_counter", SlowClock())
    server = Server()
    for number in range(12):
        wait_for_reply(server, stranger(number))
    rounds = []
    for _ in range(12):
        server.now += 0.4  # so that all are late at each pass
        server.transport.tick(server.now)
        rounds.append([address for address, _, _ in server.link.sent])
        server.link.leave(server.now)
        server.link.take()
    assert all(0 < len(served) < 6 for served in rounds)
    # Everybody has as many turns.
    turns = Counter(address for served in rounds for address in served)
    assert len(turns) == 12
    assert max(turns.values()) - min(turns.values()) <= 1


def test_connections_that_begin_anew_do_not_take_the_turns_of_others(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Five addresses whose connections did so kept a player who had lost packets from ever having
    a second turn."""
    monkeypatch.setattr("acb.prudp.transport.perf_counter", SlowClock())
    server = Server()
    wait_for_reply(server, ADDRESS)
    turns = 0
    for _ in range(24):
        for number in range(12):
            wait_for_reply(server, stranger(number))
        server.now += 0.4  # so that all are late at each pass
        server.transport.tick(server.now)
        served = [address for address, _, _ in server.link.sent]
        assert 0 < len(served) < 6
        turns += served.count(ADDRESS)
        server.link.leave(server.now)
        server.link.take()
    assert turns >= 24 * 3 // 13


def test_an_ip_address_has_no_more_turns_for_having_more_ports(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("acb.prudp.transport.perf_counter", SlowClock())
    server = Server()
    many = [("192.0.2.200", 1000 + number) for number in range(20)]
    for address in [*many, ADDRESS]:
        wait_for_reply(server, address)
    served: Counter[Address] = Counter()
    for _ in range(10):
        server.now += 4.0  # longer than any wait
        server.transport.tick(server.now)
        served.update(address for address, _, _ in server.link.sent)
        server.link.leave(server.now)
        server.link.take()
    assert served[ADDRESS] == 10  # one in each pass
    # And those of one IP address take turns.
    assert max(served[each] for each in many) - min(served[each] for each in many) <= 1


def test_a_console_keeps_its_turn_when_one_of_its_connections_begins_anew(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("acb.prudp.transport.perf_counter", SlowClock())
    server = Server()
    server.handler.reply = bytes(963 * 40)
    for number in range(12):
        wait_for_reply(server, stranger(number))
    wait_for_reply(server, ADDRESS)
    served: Counter[tuple[Address, VPort]] = Counter()
    for _ in range(24):
        server.connect(TRACKING)
        server.transport.receive(data(2, vport=TRACKING), ADDRESS, server.now)
        server.link.leave(server.now)
        server.link.take()
        server.now += 0.4
        server.transport.tick(server.now)
        served.update({(address, vport) for address, vport, _, _ in server.link.paced})
        server.link.leave(server.now)
        server.link.take()
    others = [served[stranger(number), PLAYER] for number in range(12)]
    # The connection that goes on gets every turn, as the other one is always newer.
    assert served[ADDRESS, PLAYER] >= min(others) > 0
    assert not served[ADDRESS, TRACKING]


def test_sending_again_is_charged_to_its_address() -> None:
    charged: list[tuple[str, float, float]] = []
    server = Server(charge=lambda *what: charged.append(what))
    wait_for_reply(server, ADDRESS)
    wait_for_reply(server, OTHER_ADDRESS)
    server.give(ack(1), address=OTHER_ADDRESS)
    server.transport.tick(server.now)
    assert not charged  # nothing is late
    server.tick_until(server.now + 0.5)
    [(host, seconds, now)] = charged
    assert host == ADDRESS[0]
    assert seconds > 0
    assert 1000 < now < server.now + 0.1


def test_many_silent_connections_are_closed_in_several_passes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("acb.prudp.transport.perf_counter", SlowClock())
    server = Server()
    for number in range(20):
        server.connect(address=stranger(number))
    server.now += 60
    closed = [0]
    while closed[-1] < 20:
        server.transport.tick(server.now)
        closed.append(len(server.handler.reasons))
        assert 0 < closed[-1] - closed[-2] < 6
        server.now += 0.1
    assert set(server.handler.reasons) == {"silent"}


def test_a_syn_resets_only_its_own_port() -> None:
    server = Server()
    old = server.connect(TRACKING)
    server.connect(PLAYER)
    server.handler.reply = bytes(1000)
    for vport in (TRACKING, PLAYER):
        server.transport.receive(data(2, vport=vport), ADDRESS, server.now)
    server.give(syn(TRACKING))
    server.give(connect(TRACKING))
    assert server.link.dropped == [(ADDRESS, TRACKING)]
    assert server.handler.reasons == ["restarted"]
    new = server.handler.opened_connections[-1]
    assert (new is old, new.vport, new.principal, new.context) == (False, TRACKING, 0, None)

    server.handler.reply = b"reply"
    # 14 starts again: request 2 is a new one, and its reply has number 1.
    assert [packet.sequence for packet in server.give(data(2, vport=TRACKING))] == [2, 1]
    # 15 keeps what it knew: request 2 is a repeat, and reliable numbers go on from 2.
    assert len(server.give(data(2))) == 1
    server.handler.reply = bytes(1000)
    assert [packet.sequence for packet in server.give(data(3))] == [3, 3, 4]


def test_a_restart_is_told_once(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    server = Server()
    server.connect()
    server.give(syn())
    server.give(syn())  # sent again: there is nothing left to reset
    [record] = [r for r in caplog.records if r.msg in caught(caplog, "connection.closed")]
    assert record.levelno == logging.INFO
    assert "restarted" in record.getMessage()
    assert server.handler.events == ["opened", "closed"]
    server.give(connect())
    assert server.handler.events == ["opened", "closed", "opened"]


@pytest.mark.parametrize("kind", [PacketType.DATA, PacketType.PING])
@pytest.mark.parametrize("after_syn", [False, True])
def test_an_unknown_connection_is_never_acknowledged(
    kind: PacketType, after_syn: bool, caplog: pytest.LogCaptureFixture
) -> None:
    server = Server()
    if after_syn:
        server.give(syn())
    raw = data(5) if kind == PacketType.DATA else plain(kind)
    for _ in range(20):
        assert server.give(raw) == []
    assert not server.handler.messages
    assert [record.levelno for record in caplog.records] == [logging.WARNING]
    [event] = caught(caplog, "connection.not_open")
    assert "the server was restarted or closed the connection" in str(event)
    assert dict(event.fields) == {"vport": 15, "kind": kind.name}
    assert event.who == Who(address="192.0.2.1:3074")
    server.give(plain(PacketType.PING, TRACKING))
    assert len(caplog.records) == 2


def test_a_ping_is_answered() -> None:
    server = Server()
    server.connect()
    [reply] = server.give(plain(PacketType.PING))
    assert (reply.type, reply.flags) == (PacketType.PING, Flag.ACK)
    assert (reply.session_id, reply.sequence, reply.signature) == (SESSION, 9, SIGNATURE)


def test_a_disconnect_is_answered_and_closes_only_its_port() -> None:
    server = Server()
    server.connect(TRACKING)
    server.connect(PLAYER)
    [reply] = server.give(plain(PacketType.DISCONNECT))
    assert (reply.type, reply.flags) == (PacketType.DISCONNECT, Flag.ACK)
    assert (reply.session_id, reply.sequence, reply.signature) == (SESSION, 9, SIGNATURE)
    assert server.handler.reasons == ["disconnected"]
    assert server.link.dropped == [(ADDRESS, PLAYER)]
    assert server.give(data(2)) == []
    assert len(server.give(data(2, vport=TRACKING))) == 2


def test_an_unknown_disconnect_is_answered() -> None:
    server = Server()
    [reply] = server.give(plain(PacketType.DISCONNECT))
    assert (reply.type, reply.signature) == (PacketType.DISCONNECT, SIGNATURE)
    assert not server.handler.events


def test_only_answers_without_a_connection_go_last() -> None:
    server = Server()
    server.connect()
    server.give(data(2), plain(PacketType.PING), plain(PacketType.DISCONNECT))
    server.give(plain(PacketType.DISCONNECT))
    kinds = [split_one(raw).type for raw in server.link.last]
    assert kinds == [PacketType.SYN, PacketType.DISCONNECT]


def test_what_follows_a_disconnect_does_no_harm() -> None:
    server = Server()
    server.connect()
    server.transport.receive(data(2), ADDRESS, server.now)
    server.link.leave(server.now)
    server.link.take()
    server.give(plain(PacketType.DISCONNECT), data(3), ack(1))
    server.tick_until(server.now + 5)
    assert server.link.take() == []
    assert len(server.handler.messages) == 1


def test_silence_closes_a_connection(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)
    server = Server()
    server.transport.tick(server.now)
    server.connect(TRACKING)
    server.connect(PLAYER)
    server.now += 20  # the longest silence that a live connection had in our captures
    server.transport.tick(server.now)
    server.give(plain(PacketType.PING))
    server.now += 39.9
    server.transport.tick(server.now)
    assert not server.handler.reasons
    server.now += 0.1
    server.transport.tick(server.now)
    assert not server.handler.reasons  # the next check is due 10 s after the last
    server.now += 10
    caplog.clear()
    server.transport.tick(server.now)
    assert server.handler.reasons == ["silent"]
    assert server.link.dropped == [(ADDRESS, TRACKING)]
    assert [record.levelno for record in caplog.records] == [logging.INFO]
    assert len(server.give(plain(PacketType.PING))) == 1


@pytest.mark.parametrize("size", [5, 2000])
def test_a_packet_that_is_given_up_closes_its_connection(
    size: int, caplog: pytest.LogCaptureFixture
) -> None:
    server = Server()
    server.connect(TRACKING)
    server.connect(PLAYER)
    server.handler.reply = bytes(size)
    server.transport.receive(data(2), ADDRESS, server.now)
    server.link.leave(server.now)
    server.tick_until(server.now + GIVEN_UP)
    assert server.handler.reasons == ["a reply was never acknowledged"]
    assert server.link.dropped == [(ADDRESS, PLAYER)]
    [record] = caplog.records
    assert record.levelno == logging.WARNING
    given_up = 1 if size == 5 else 3
    [event] = caught(caplog, "connection.closed")
    assert counts(event) == (1, 10 * given_up, given_up, 0)
    assert f"1 calls, {10 * given_up} packets sent again, {given_up} given up" in str(event)
    server.link.take()
    assert server.give(data(3)) == []
    assert len(server.give(plain(PacketType.PING, TRACKING))) == 1


@pytest.mark.parametrize(
    "request_", [framed(bytes(5)) + b"x", b"\xff\xff\xff\x7f" + bytes(20)], ids=["long", "huge"]
)
def test_a_request_that_cannot_be_put_together_closes_its_connection(
    request_: bytes, caplog: pytest.LogCaptureFixture
) -> None:
    server = Server()
    server.connect()
    [only] = server.give(data(2, request_, part=1))
    assert is_ack(only)
    assert server.handler.reasons == ["a request could not be read"]
    assert server.link.dropped == [(ADDRESS, PLAYER)]
    assert [record.levelno for record in caplog.records] == [logging.WARNING]
    [event] = caught(caplog, "connection.closed")
    assert str(event.fields["reason"]).startswith("a request could not be read (")
    assert server.give(data(3)) == []


def test_a_payload_that_cannot_be_unsealed_closes_its_connection() -> None:
    server = Server()
    server.connect()
    raw = bytearray(data(2, b"nonsense"))
    # The first byte of the body then says that it is compressed, which it is not.
    raw[-1 - len(b"\0nonsense")] ^= 1
    raw[-1] = checksum(bytes(raw[:-1]))
    [only] = server.give(bytes(raw))
    assert is_ack(only)
    assert server.handler.reasons == ["a request could not be read"]


def test_a_reply_still_waiting_makes_the_last_line_a_warning(
    caplog: pytest.LogCaptureFixture,
) -> None:
    server = Server()
    server.connect()
    server.give(data(2))
    server.give(plain(PacketType.DISCONNECT))
    [record] = caplog.records
    assert record.levelno == logging.WARNING
    [event] = caught(caplog, "connection.closed")
    assert counts(event) == (1, 0, 0, 1)
    assert "1 calls, 0 packets sent again, 0 given up, 1 still waiting" in str(event)


def test_closing_the_transport_closes_every_connection_once(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    server = Server()
    server.connect(TRACKING)
    server.connect(PLAYER)
    server.connect(address=OTHER_ADDRESS)
    server.give(data(2))  # its reply is never acknowledged
    server.link.dropped.clear()
    caplog.clear()
    server.transport.close()
    server.transport.close()
    assert server.handler.reasons == ["the server stopped"] * 3
    assert server.link.dropped == [(ADDRESS, TRACKING), (ADDRESS, PLAYER), (OTHER_ADDRESS, PLAYER)]
    assert server.link.take() == []
    levels = [record.levelno for record in caplog.records]
    assert levels == [logging.INFO, logging.WARNING, logging.INFO]
    closed = caught(caplog, "connection.closed")
    assert {event.fields["reason"] for event in closed} == {"the server stopped"}
    assert [(event.who, event.fields["vport"], *counts(event)) for event in closed] == [
        (Who(1, "192.0.2.1:3074"), 14, 0, 0, 0, 0),
        (Who(2, "192.0.2.1:3074"), 15, 1, 0, 0, 1),
        (Who(3, "192.0.2.2:3074"), 15, 0, 0, 0, 0),
    ]


def test_a_closed_transport_opens_and_sends_nothing(caplog: pytest.LogCaptureFixture) -> None:
    server = Server()
    server.connect()
    server.give(data(2))
    server.transport.close()
    server.handler.events.clear()
    caplog.clear()
    assert server.give(syn()) == []
    assert server.give(connect(TRACKING)) == []
    assert server.give(data(3), plain(PacketType.PING), plain(PacketType.DISCONNECT)) == []
    server.tick_until(server.now + 70)
    assert server.link.take() == []
    assert server.handler.events == []
    assert not caplog.records


def test_a_handler_that_fails_does_not_keep_the_others_from_closing() -> None:
    server = Server()
    server.connect(TRACKING)
    server.connect(PLAYER)
    server.handler.error = RuntimeError("no")
    server.transport.close()
    assert server.handler.reasons == ["the server stopped"] * 2


# The server's own calls


@pytest.mark.parametrize("vport", [PLAYER, TRACKING])
def test_a_push_is_framed_as_in_the_captures(vport: VPort) -> None:
    server = Server()
    connection = server.connect(vport)
    assert server.give(data(2, vport=vport))[1].sequence == 1
    assert server.transport.push(connection, b"call") is True
    assert not server.link.paced
    [(address, _, _)] = server.link.sent
    assert address == ADDRESS
    [push] = server.link.take()
    assert (push.type, push.flags) == (PacketType.DATA, Flag.NEED_ACK | Flag.HAS_SIZE)
    assert (push.source, push.dest) == (VPort(3, 1), vport)
    assert (push.session_id, push.signature) == (SESSION, SIGNATURE)
    assert (push.sequence, push.part, unseal(push)) == (2, 0, b"call")
    assert server.give(data(3, vport=vport))[1].sequence == 3


def test_a_push_is_sent_again_until_acknowledged() -> None:
    server = Server()
    connection = server.connect()
    server.transport.push(connection, b"call")
    server.link.leave(server.now)
    server.link.take()
    for sequence, wait in ((2, 0.3), (3, 0.6)):
        server.now += wait
        server.transport.tick(server.now)
        server.link.leave(server.now)
        [again] = server.link.take()
        assert (again.sequence, unseal(again)) == (sequence, b"call")
    server.give(ack(3))
    server.tick_until(server.now + 5)
    assert server.link.take() == []


def test_a_push_that_nobody_acknowledges_does_not_close_the_connection(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    server = Server()
    connection = server.connect()
    caplog.clear()
    server.transport.push(connection, b"hunter2")
    server.link.leave(server.now)
    server.tick_until(server.now + GIVEN_UP)
    assert len(server.link.take()) == 1 + 10
    assert not server.handler.reasons
    [record] = caplog.records
    assert record.levelno == logging.INFO
    [event] = caught(caplog, "connection.calls_forgotten")
    assert event.fields["count"] == 1
    assert "never acknowledged" in str(event)
    assert "hunter2" not in caplog.text
    assert [is_ack(packet) for packet in server.give(data(2))] == [True, False]
    server.give(ack(12))
    caplog.clear()
    server.give(plain(PacketType.DISCONNECT))
    [record] = caplog.records
    assert record.levelno == logging.INFO
    [event] = caught(caplog, "connection.closed")
    assert counts(event) == (1, 10, 0, 0)


@pytest.mark.parametrize(("replies", "level"), [(0, logging.INFO), (1, logging.WARNING)])
def test_only_a_waiting_reply_makes_the_end_a_warning(
    caplog: pytest.LogCaptureFixture, replies: int, level: int
) -> None:
    """Nothing in the game waits for a push, so the connection ended well without it."""
    caplog.set_level(logging.INFO)
    server = Server()
    connection = server.connect()
    server.transport.push(connection, b"call")
    for number in range(replies):
        server.give(data(2 + number))
    caplog.clear()
    server.transport.close()
    [record] = caplog.records
    assert record.levelno == level
    [event] = caught(caplog, "connection.closed")
    assert event.fields["still_waiting"] == 1 + replies


def test_a_reply_that_nobody_acknowledges_still_closes_it(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Also when a push is given up in the same pass, which is not counted with it."""
    server = Server()
    connection = server.connect()
    server.transport.push(connection, b"call")
    server.transport.receive(data(2), ADDRESS, server.now)
    server.link.leave(server.now)
    server.tick_until(server.now + GIVEN_UP)
    assert server.handler.reasons == ["a reply was never acknowledged"]
    [event] = caught(caplog, "connection.closed")
    assert counts(event) == (1, 20, 1, 0)
    assert server.transport.push(connection, b"call") is False


def test_a_reply_that_is_late_when_a_push_is_forgotten_is_sent_again() -> None:
    server = Server()
    connection = server.connect()
    server.transport.push(connection, b"call")
    server.link.leave(server.now)
    [(_, _, push)] = server.link.sent
    assert push
    push.attempts = 10
    server.transport.receive(data(2), ADDRESS, server.now)
    server.link.leave(server.now)
    server.link.take()
    server.now += 0.3
    server.transport.tick(server.now)
    assert [unseal(packet) for packet in server.link.take()] == [b"reply"]
    assert not server.handler.reasons


def test_at_most_16_pushes_wait() -> None:
    server = Server()
    connection, other = server.connect(), server.connect(address=OTHER_ADDRESS)
    server.transport.receive(data(2), ADDRESS, server.now)  # a reply does not count
    assert [server.transport.push(connection, b"call") for _ in range(18)] == [True] * 16 + [
        False
    ] * 2
    assert server.transport.push(other, b"call") is True
    server.link.leave(server.now)
    server.give(ack(5))
    assert server.transport.push(connection, b"call") is True
    assert server.transport.push(connection, b"call") is False
    # They are forgotten in the end, and there is room again. The reply is acknowledged.
    server.give(ack(1))
    server.link.leave(server.now)
    server.tick_until(server.now + GIVEN_UP)
    assert server.transport.push(connection, b"call") is True
    assert not server.handler.reasons


def test_a_lost_reply_does_not_wait_for_the_pushes_before_it() -> None:
    server = Server()
    connection = server.connect()
    for _ in range(16):
        server.transport.push(connection, b"call")
    server.transport.receive(data(2), ADDRESS, server.now)
    server.link.leave(server.now)
    server.link.take()
    server.now += 0.3
    server.transport.tick(server.now)
    assert [unseal(packet) for packet in server.link.take()] == [b"reply"] + [b"call"] * 7


@pytest.mark.parametrize("state", ["closed", "restarted", "only a SYN", "stopped"])
def test_no_push_without_a_connection(state: str) -> None:
    server = Server()
    connection = server.connect()
    if state == "closed":
        server.give(plain(PacketType.DISCONNECT))
    elif state == "restarted":
        server.connect()  # the new one is open, and gets nothing that was meant for the old
    elif state == "only a SYN":
        server.give(syn())
    elif state == "stopped":
        server.transport.close()
    assert server.transport.push(connection, b"x") is False
    server.tick_until(server.now + 1)
    assert server.link.take() == []


def test_a_push_of_963_bytes_is_refused(caplog: pytest.LogCaptureFixture) -> None:
    server = Server()
    connection = server.connect()
    assert server.transport.push(connection, bytes(963)) is False
    assert server.link.take() == []
    [record] = caplog.records
    assert record.levelno == logging.WARNING
    [event] = caught(caplog, "connection.call_too_long")
    assert event.fields["size"] == 963
    assert server.transport.push(connection, bytes(962)) is True
    [push] = server.link.take()
    assert (push.sequence, unseal(push)) == (1, bytes(962))


def test_a_push_from_inside_a_handler() -> None:
    server = Server()
    other = server.connect(address=OTHER_ADDRESS)
    server.connect()
    pushed: list[bool] = []
    server.handler.during_message = lambda _: pushed.append(server.transport.push(other, b"call"))
    server.transport.receive(data(2), ADDRESS, server.now)
    assert pushed == [True]
    addresses = [address for address, _, _ in server.link.sent]
    assert addresses == [ADDRESS, OTHER_ADDRESS, ADDRESS]
    acknowledged, push, reply = server.link.take()
    assert is_ack(acknowledged)
    assert (push.sequence, unseal(push)) == (1, b"call")
    assert (reply.sequence, unseal(reply)) == (1, b"reply")


def test_a_push_from_inside_closed_reaches_only_the_others() -> None:
    """As when the server stops, or a player's end is told to the rest."""
    server = Server()
    other = server.connect(address=OTHER_ADDRESS)
    leaving = server.connect()
    pushed: list[bool] = []

    def closed(connection: Connection, reason: str) -> None:
        pushed.extend(server.transport.push(each, b"call") for each in (leaving, other))

    server.handler.closed = closed  # type: ignore[method-assign]
    _, push = server.give(plain(PacketType.DISCONNECT))
    assert pushed == [False, True]
    assert unseal(push) == b"call"


# Replies that come later


def test_a_reply_that_comes_later_is_resent_like_any_other() -> None:
    server = Server()
    connection = server.connect()
    server.handler.reply = None
    assert [is_ack(packet) for packet in server.give(data(2))] == [True]
    assert [is_ack(packet) for packet in server.give(data(2))] == [True]  # which runs nothing
    assert server.transport.reply(connection, b"later") is True
    server.link.leave(server.now)
    [reply] = server.link.take()
    assert (reply.source, reply.dest, reply.session_id) == (SERVER, PLAYER, SESSION)
    assert (reply.sequence, unseal(reply)) == (1, b"later")
    for sequence, wait in ((2, 0.3), (3, 0.6)):
        server.now += wait
        server.transport.tick(server.now)
        server.link.leave(server.now)
        [again] = server.link.take()
        assert (again.sequence, unseal(again)) == (sequence, b"later")
    server.give(ack(3))
    server.tick_until(server.now + 5)
    assert server.link.take() == []
    assert len(server.handler.messages) == 1


def test_a_long_reply_can_come_later() -> None:
    server = Server()
    connection = server.connect()
    assert server.transport.reply(connection, bytes(2000)) is True
    assert [packet.part for packet in server.link.take()] == [1, 2, 0]


def test_a_reply_that_is_never_acknowledged_closes_the_connection() -> None:
    server = Server()
    server.transport.reply(server.connect(), b"later")
    server.tick_until(server.now + GIVEN_UP)
    assert server.handler.reasons == ["a reply was never acknowledged"]


@pytest.mark.parametrize("state", ["closed", "restarted", "only a SYN", "stopped"])
def test_no_reply_without_its_connection(state: str) -> None:
    server = Server()
    connection = server.connect()
    if state == "closed":
        server.give(plain(PacketType.DISCONNECT))
    elif state == "restarted":
        server.connect()  # at the same address, for the same player
    elif state == "only a SYN":
        server.give(syn())
    elif state == "stopped":
        server.transport.close()
    assert server.transport.reply(connection, b"later") is False
    server.tick_until(server.now + 1)
    assert server.link.take() == []


def test_no_reply_from_inside_the_end_of_its_connection() -> None:
    server = Server()
    connection = server.connect()
    sent: list[bool] = []

    def closed(connection: Connection, reason: str) -> None:
        sent.append(server.transport.reply(connection, b"later"))

    server.handler.closed = closed  # type: ignore[method-assign]
    assert len(server.give(plain(PacketType.DISCONNECT))) == 1
    assert sent == [False]
    assert not server.transport._places.get(connection.address, connection.vport)


def test_a_call_that_is_answered_later_counts_as_one() -> None:
    server = Server()
    connection = server.connect()
    server.handler.reply = None
    server.give(data(2))
    assert not connection.has_called
    server.transport.reply(connection, b"later")
    assert connection.has_called


# Datagrams


def test_a_datagram_of_nine_packets_runs_eight() -> None:
    server = Server()
    server.connect()
    server.handler.reply = None
    replies = server.give(*(data(2 + i) for i in range(9)))
    assert [packet.sequence for packet in replies] == list(range(2, 10))
    assert len(server.handler.messages) == 8


@pytest.mark.parametrize(("size", "answers"), [(4096, 1), (4097, 0)])
def test_a_datagram_above_4096_bytes_is_dropped(size: int, answers: int) -> None:
    server = Server()
    raw = encode_packet(PLAYER, SERVER, PacketType.SYN, Flag.NEED_ACK | Flag.HAS_SIZE)
    # What follows it cannot be read.
    assert len(server.give(raw, b"\xff" * (size - len(raw)))) == answers


def test_the_good_packets_before_a_bad_one_count() -> None:
    server = Server()
    server.connect()
    server.handler.reply = None
    assert len(server.give(data(2), data(3), b"\x3f\x31")) == 2


@pytest.mark.parametrize("raw", [b"", b"\x3f", bytes(9), b"\xff" * 40])
def test_nonsense_is_dropped(raw: bytes) -> None:
    server = Server()
    assert server.give(raw) == []
    assert not server.handler.events


def test_a_wrong_checksum_drops_only_that_packet() -> None:
    server = Server()
    server.connect()
    server.handler.reply = None
    bad = data(2)
    bad = bad[:-1] + bytes((bad[-1] ^ 1,))
    assert [packet.sequence for packet in server.give(bad, data(3))] == [3]
    assert [packet.sequence for packet in server.give(data(2))] == [2]
    assert len(server.handler.messages) == 2


@pytest.mark.parametrize("kind", [PacketType.USER, PacketType.ROUTE, PacketType.RAW])
def test_other_types_are_dropped_and_logged(
    kind: PacketType, caplog: pytest.LogCaptureFixture
) -> None:
    server = Server()
    server.connect()
    assert server.give(plain(kind)) == []
    [event] = caught(caplog, "packet.unexpected")
    assert (event.fields["kind"], event.fields["size"]) == (kind.name, 0)
    assert event.who == Who(1, "192.0.2.1:3074")
    assert kind.name in str(event)


# The handler


def test_an_exception_from_the_handler_does_not_stop_the_port(
    caplog: pytest.LogCaptureFixture,
) -> None:
    server = Server()
    server.connect(TRACKING)
    server.handler.events.clear()
    server.handler.error = RuntimeError("hunter2 secret")
    server.connect(payload=challenge(105))
    assert not server.handler.reasons  # `opened` and `identified` failed, and it is still open
    assert [is_ack(packet) for packet in server.give(data(2))] == [True]
    assert server.handler.events == ["opened", "identified 105 ", "message", "closed"]
    # The request was acknowledged, so without this the client would wait for its reply forever.
    assert server.handler.reasons == ["a request failed"]
    assert server.link.dropped == [(ADDRESS, PLAYER)]
    [closed] = caught(caplog, "connection.closed")
    [last] = [r for r in caplog.records if r.msg is closed]
    assert last.levelno == logging.WARNING
    assert closed.fields["reason"] == "a request failed (RuntimeError)"
    assert server.give(data(2)) == []
    assert server.give(plain(PacketType.PING)) == []
    errors = [record for record in caplog.records if record.levelno == logging.ERROR]
    failed = caught(caplog, "connection.handler_failed")
    assert len(errors) == len(failed) == 4
    assert {event.error for event in failed} == {"RuntimeError"}
    assert all("in _note" in event.trace for event in failed)  # where it happened
    assert "hunter2" not in caplog.text + "".join(event.trace for event in failed)
    server.handler.error = None
    assert len(server.give(data(2, vport=TRACKING))) == 2
    server.connect()
    assert len(server.give(data(2))) == 2


def test_nothing_secret_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    server = Server()
    key, _, body = open_ticket(server.tickets.issue(65537, "testplayer1", 4096), 65537)
    server.connect(payload=challenge(70000, key, body))
    server.give(data(2, framed(b"hunter2 secret")))
    server.give(data(3, b"hunter2 secret", part=1))
    assert caplog.records
    for secret in (b"hunter2", key, body):
        assert repr(secret)[2:-1] not in caplog.text
        assert secret.hex() not in caplog.text


# What the log knows of a connection


def test_each_connection_has_its_own_number(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, "acb")
    server = Server()
    first, second = server.connect(TRACKING), server.connect(PLAYER)
    again = server.connect(PLAYER)
    assert (first.number, second.number, again.number) == (1, 2, 3)
    shown = [(event.name, event.who and event.who.connection) for event in caught(caplog)]
    opened, closed = "connection.opened", "connection.closed"
    assert shown == [(opened, 1), (opened, 2), (closed, 2), (opened, 3)]


def test_later_events_show_a_name_that_became_known(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, "acb")
    server = Server()
    connection = server.connect()
    before = connection.who
    assert before == Who(1, "192.0.2.1:3074")
    assert connection.who is before  # so that nothing is made for each packet
    connection.principal, connection.name = 65536, "testplayer1"  # as after a Login
    server.give(plain(PacketType.DISCONNECT))
    [closed] = caught(caplog, "connection.closed")
    assert closed.who == Who(1, "192.0.2.1:3074", "testplayer1", 65536)


def test_a_ticket_names_the_connection_when_it_opens(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, "acb")
    server = Server()
    key, _, body = open_ticket(server.tickets.issue(65537, "testplayer1", 4096), 65537)
    server.connect(payload=challenge(65537, key, body))
    [event] = caught(caplog)
    assert (event.name, event.who) == (
        "connection.opened",
        Who(1, "192.0.2.1:3074", "testplayer1", 65537),
    )
    assert str(event) == "port 15 connected, identified by its ticket"


def test_the_end_tells_how_long_it_was_open(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, "acb")
    server = Server()
    server.connect()
    server.now += 12.34
    server.transport.tick(server.now)
    server.transport.close()
    [event] = caught(caplog, "connection.closed")
    assert event.fields["seconds"] == 12.3
    assert "after 12.3 s" in str(event)


@pytest.mark.parametrize("pushed", [False, True])
def test_what_is_sent_again_and_given_up_is_followed(
    caplog: pytest.LogCaptureFixture, pushed: bool
) -> None:
    server = Server()
    connection = server.connect()
    caplog.set_level(logging.DEBUG, "acb")
    if pushed:
        server.transport.push(connection, b"hunter2")
    else:
        server.transport.receive(data(2), ADDRESS, server.now)
    server.link.leave(server.now)
    server.tick_until(server.now + GIVEN_UP)
    again = caught(caplog, "connection.resent")
    # A small packet gets a new number each time.
    assert [(event.fields["sequence"], event.fields["attempt"]) for event in again] == [
        (attempt + 1, attempt) for attempt in range(1, 11)
    ]
    [given_up] = caught(caplog, "connection.given_up")
    assert dict(given_up.fields) == {
        "sequence": 11,
        "part": 0,
        "reliable": False,
        "attempt": 10,
        "optional": pushed,
    }
    assert {event.who for event in (*again, given_up)} == {connection.who}
    levels = {record.levelno for record in caplog.records if record.msg in (*again, given_up)}
    assert levels == {logging.DEBUG}


BAD = bytearray(data(2))
BAD[-1] ^= 1


@pytest.mark.parametrize(
    ("raw", "name", "text"),
    [
        (bytes(4097), "datagram.too_long", "sent a datagram of 4097 bytes, dropped"),
        (b"\x3f", "packet.unreadable", "sent a packet that cannot be read: "),
        (bytes(BAD), "packet.wrong_checksum", "sent a packet with a wrong checksum"),
        (
            encode_packet(PLAYER, SERVER, PacketType.PING, Flag.ACK | Flag.HAS_SIZE) * 9,
            "datagram.too_many_packets",
            "sent more than 8 packets at once, the rest is dropped",
        ),
        (plain(PacketType.PING), "connection.not_open", "port 15 sent PING on a connection"),
    ],
    ids=lambda value: value if isinstance(value, str) and "." in value else "",
)
def test_what_belongs_to_no_connection_has_the_address(
    caplog: pytest.LogCaptureFixture, raw: bytes, name: str, text: str
) -> None:
    server = Server()
    server.give(raw)
    [event] = caught(caplog)
    assert (event.name, event.who) == (name, Who(address="192.0.2.1:3074"))
    assert str(event).startswith(text)


# The limit on what anybody can cause


def test_many_bad_packets_leave_few_events_and_their_number(
    caplog: pytest.LogCaptureFixture,
) -> None:
    server, other = Server(), Server()
    connection = server.connect()
    caplog.clear()
    bad = (bytes(4097), b"\x3f", bytes(BAD), plain(PacketType.RAW))
    for number in range(400):
        # Each from a port of its own, so that nothing is told only once.
        server.give(bad[number % 4], address=("192.0.2.9", 2000 + number))
    for number in range(100):
        server.give(plain(PacketType.PING), address=("192.0.2.9", 5000 + number))
    assert len(caplog.records) == 20

    # Neither an open connection nor another port has a part in it.
    caplog.clear()
    assert server.give(data(2))
    server.give(plain(PacketType.USER))
    [event] = caught(caplog)
    assert (event.name, event.who) == ("packet.unexpected", connection.who)
    caplog.clear()
    other.give(bytes(BAD))
    assert [event.name for event in caught(caplog)] == ["packet.wrong_checksum"]

    # No other packet comes, and the time alone brings the number.
    caplog.clear()
    server.transport.tick(server.now + 9.9)
    assert not caplog.records
    server.transport.tick(server.now + 10)
    [record] = caplog.records
    [event] = caught(caplog, "port.events_left_out")
    assert record.levelno == logging.WARNING
    assert dict(event.fields) == {"port": 21031, "count": 480}
    caplog.clear()
    server.now += 11
    server.give(bytes(BAD))
    assert [event.name for event in caught(caplog)] == ["packet.wrong_checksum"]


def test_the_stop_tells_how_many_events_were_left_out(caplog: pytest.LogCaptureFixture) -> None:
    server = Server()
    for _ in range(50):
        server.give(bytes(BAD))
    caplog.clear()
    server.transport.close()
    [event] = caught(caplog)
    assert (event.name, event.fields["count"]) == ("port.events_left_out", 30)


def test_events_that_are_off_are_not_counted_as_left_out(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.ERROR, "acb.connection")
    server = Server()
    for _ in range(50):
        server.give(bytes(BAD))
    caplog.set_level(logging.DEBUG, "acb.connection")
    server.transport.close()
    assert not caplog.records


def stranger(number: int) -> Address:
    """Each has an IP address of its own."""
    return f"10.{number >> 16}.{number >> 8 & 255}.{number & 255}", 3074


def ticket(server: Server) -> bytes:
    """The payload of a CONNECT that proves who testplayer1 is."""
    key, _, body = open_ticket(server.tickets.issue(65537, "testplayer1", 4096), 65537)
    return challenge(65537, key, body)


def ticket_of(server: Server, principal: int) -> bytes:
    """The same for any principal, without the time that the key of a real ticket takes."""
    login, body = Login(principal, "testplayer2", bytes(16)), principal.to_bytes(32, "big")
    server.tickets._logins[body] = login, math.inf, ""
    return challenge(principal, login.session_key, body)


def closed(server: Server) -> list[Connection]:
    """Those of the connections that are over."""
    still = set(server.transport._places)
    return [each for each in server.handler.opened_connections if each not in still]


# What one address can log about its connections


def test_warnings_of_one_address_are_limited(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.WARNING, "acb")
    server = Server()
    for number in range(300):
        address = "192.0.2.9", 2000 + number  # the port makes no difference
        server.give(connect(signature=5), address=address)
        server.give(plain(PacketType.DISCONNECT), address=address)
    assert len(caught(caplog, "connection.other_signature")) == 200
    server.give(connect(signature=5))
    assert len(caught(caplog, "connection.other_signature")) == 201
    caplog.clear()
    server.transport.tick(server.now + 9.9)
    assert not caplog.records
    server.transport.tick(server.now + 10)
    [event] = caught(caplog)
    assert (event.name, event.who) == ("connection.events_left_out", Who(address="192.0.2.9"))
    assert dict(event.fields) == {"port": 21031, "count": 100}


@pytest.mark.parametrize(
    ("raws", "name"),
    [
        ((connect(payload=b"\0"),), "connection.challenge_unreadable"),
        ((connect(payload=challenge(5)),), "connection.ticket_unknown"),
        ((connect(), data(2, b"\xff" * 9, part=1)), "connection.closed"),
        ((connect(), plain(PacketType.USER)), "packet.unexpected"),
    ],
    ids=lambda value: value if isinstance(value, str) else "",
)
def test_every_warning_about_a_connection_counts(
    caplog: pytest.LogCaptureFixture, raws: tuple[bytes, ...], name: str
) -> None:
    caplog.set_level(logging.WARNING, "acb")
    server = Server()
    server.give(*raws)
    assert [event.name for event in caught(caplog)] == [name]
    for _ in range(199):
        server.give(connect(TRACKING, signature=5))
        server.give(syn(TRACKING))
    caplog.clear()
    server.give(syn())
    server.give(*raws)
    assert not caplog.records
    server.transport.close()
    [event] = caught(caplog)
    assert (event.name, event.fields["count"]) == ("connection.events_left_out", 1)


def test_connections_that_come_and_go_leave_few_events(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, "acb")
    server = Server()
    player = server.connect(payload=ticket(server))
    server.give(data(2))
    for number in range(300):
        server.give(connect(), address=stranger(number))
        if number % 2:  # a call alone makes nobody a player
            server.give(data(2), ack(1), address=stranger(number))
        server.give(plain(PacketType.DISCONNECT), address=stranger(number))
    # The player's own was the first: nothing was known of it yet.
    assert len(caplog.records) == 100
    caplog.clear()
    server.give(plain(PacketType.DISCONNECT))
    [event] = caught(caplog)
    assert (event.name, event.who) == ("connection.closed", player.who)
    caplog.clear()
    server.transport.tick(server.now + 10)
    [event] = caught(caplog)
    assert (event.name, event.who) == ("connection.events_left_out", Who())
    assert event.fields["count"] == 501


# Places for connections


def test_a_handshake_does_not_look_at_other_addresses(monkeypatch: pytest.MonkeyPatch) -> None:
    def watch(name: str) -> None:
        def read(connection: Connection) -> object:
            looked_at.add(connection)
            return vars(connection)[name]

        def write(connection: Connection, value: object) -> None:
            vars(connection)[name] = value

        monkeypatch.setattr(Connection, name, property(read, write), raising=False)

    server = Server()
    for number in range(2000):
        server.connect(address=stranger(number))
    opened = server.handler.opened_connections
    looked_at: set[Connection] = set()
    watch("address")
    watch("_offered")
    assert server.lets_in()
    assert looked_at == {opened[2000]}
    looked_at.clear()
    assert server.lets_in(stranger(7), TRACKING)
    assert looked_at == {opened[2001]}
    # Both connections of an address were offered the same.
    assert opened[2001]._offered == opened[7]._offered != opened[2000]._offered


def test_a_pass_looks_only_where_something_waits(monkeypatch: pytest.MonkeyPatch) -> None:
    def due(outbox: Outbox, now: float, limit: int) -> tuple[list[Outgoing], list[Outgoing]]:
        asked.append(outbox)
        return original(outbox, now, limit)

    server = Server()
    for number in range(2047):
        server.connect(address=stranger(number))
    busy = server.connect()
    server.give(data(2))
    asked: list[Outbox] = []
    original = Outbox.due
    monkeypatch.setattr(Outbox, "due", due)
    server.transport.tick(server.now)
    assert asked == [busy._outbox]
    server.give(ack(1))
    asked.clear()
    server.transport.tick(server.now)
    assert not asked


def test_a_full_port_lets_the_most_silent_stranger_go(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, "acb")
    server = Server()
    for number in range(2048):
        server.now += 0.001
        server.connect(address=stranger(number))
    opened = list(server.handler.opened_connections)
    server.give(data(2), address=stranger(0))  # it made a call
    server.give(plain(PacketType.PING), address=stranger(1))  # and this was heard of again
    server.transport.tick(server.now + 10)  # so that the log has room again
    server.now += 10
    caplog.clear()
    assert len(server.give(syn())) == 1  # which takes no place yet
    assert not closed(server)
    assert server.lets_in()
    assert closed(server) == [opened[2]]
    assert server.handler.reasons == ["gave way"]
    assert server.link.dropped == [(stranger(2), PLAYER)]
    [event] = caught(caplog, "connection.closed")
    assert event.fields["reason"] == "gave way"
    assert len(server.transport._places) == 2048


def test_strangers_do_not_push_out_who_called(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("acb.prudp.places._MOST_CONNECTIONS", 6)
    server = Server()
    player = server.connect(payload=ticket(server))
    caller = server.connect(address=OTHER_ADDRESS)
    server.give(data(2), address=OTHER_ADDRESS)
    for number in range(20):
        server.now += 1
        assert server.lets_in(stranger(number))
    assert [address for address, _ in server.link.dropped] == [stranger(n) for n in range(16)]
    assert not {player, caller} & set(closed(server))


def test_who_only_called_does_not_keep_newcomers_out(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("acb.prudp.places._MOST_CONNECTIONS", 6)
    server = Server()
    player = server.connect(payload=ticket(server))

    def call_from(number: int) -> None:
        server.now += 1
        connection = server.connect(address=stranger(number))
        # As the handler of a Login does, which on the login port is no proof.
        connection.principal, connection.name = 65536, "testplayer1"
        server.give(data(2), address=stranger(number))

    for number in range(5):
        call_from(number)
    server.give(plain(PacketType.PING), address=stranger(0))
    assert server.lets_in(OTHER_ADDRESS)
    newcomer = server.handler.opened_connections[-1]
    for number in range(5, 25):  # the flood goes on, and the newcomer is slow
        call_from(number)
    assert not {player, newcomer} & set(closed(server))
    # Of those that called, the most silent went first.
    order = [1, 2, 3, 4, 0, *range(5, 21)]
    assert [address for address, _ in server.link.dropped] == [stranger(n) for n in order]


def test_giving_way_is_no_warning(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr("acb.prudp.places._MOST_CONNECTIONS", 2)
    server = Server()
    for number in range(2):
        server.connect(address=stranger(number))
        server.give(data(2), address=stranger(number))  # and nobody waits for the reply
    assert server.lets_in()
    assert server.handler.reasons == ["gave way"]
    assert not caplog.records


def test_a_port_that_nobody_stays_on_keeps_no_player(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("acb.prudp.places._MOST_CONNECTIONS", 1)
    server = Server(keeps_players=False)
    server.connect(payload=ticket(server))
    assert server.lets_in(OTHER_ADDRESS)
    assert server.handler.reasons == ["gave way"]


def test_something_that_is_no_call_does_not_count_as_one(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("acb.prudp.places._MOST_CONNECTIONS", 2)
    server = Server()
    server.connect(address=stranger(1))
    server.give(data(2), address=stranger(1))
    server.now += 1
    talker = server.connect(address=stranger(2))
    server.handler.reply = None
    server.give(data(2), address=stranger(2))
    assert server.lets_in()
    assert closed(server) == [talker]


def test_a_player_never_gives_way(caplog: pytest.LogCaptureFixture) -> None:
    server = Server()
    offer = server.give(syn())[0].connection_signature
    for number in range(2048):
        server.connect(payload=ticket_of(server, 65536 + number), address=stranger(number))
    assert server.give(syn()) == []
    assert server.give(connect(offer=offer)) == []
    assert not server.handler.reasons
    assert len(server.transport._places) == 2048
    events = caught(caplog)
    assert [event.name for event in events] == ["connection.no_place"] * 2
    assert events[0].who == Who(address="192.0.2.1:3074")
    assert dict(events[0].fields) == {"vport": 15, "limit": 2048}
    # The first to leave makes room.
    server.give(plain(PacketType.DISCONNECT), address=stranger(9))
    assert server.lets_in()


def test_one_ticket_does_not_keep_newcomers_out() -> None:
    server = Server()
    other = server.connect(payload=ticket_of(server, 65538), address=OTHER_ADDRESS)
    proof = ticket(server)
    for number in range(2048):
        server.now += 0.001
        server.connect(payload=proof, address=stranger(number))
    assert server.lets_in()
    newcomer = server.handler.opened_connections[-1]
    for number in range(2048, 2148):  # and it goes on
        server.now += 0.001
        server.connect(payload=proof, address=stranger(number))
    assert not {other, newcomer} & set(closed(server))
    assert [address for address, _ in server.link.dropped] == [stranger(n) for n in range(102)]


@pytest.mark.parametrize("ends", [False, True])
def test_only_the_newest_of_a_player_are_kept(ends: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("acb.prudp.places._MOST_CONNECTIONS", 10)
    server = Server()
    proof = ticket(server)
    own = [server.connect(payload=proof, address=stranger(number)) for number in range(10)]
    if ends:  # nothing takes the place of a protected one
        server.give(plain(PacketType.DISCONNECT), address=stranger(9))
        server.connect(payload=ticket_of(server, 65538))
    # A packet does not protect the old ones again.
    server.give(plain(PacketType.PING), address=stranger(0))
    for number in range(2):
        address = stranger(100 + number)
        server.connect(payload=ticket_of(server, 65539 + number), address=address)
    assert server.link.dropped[-2:] == [(stranger(1), PLAYER), (stranger(0), PLAYER)]
    assert server.give(syn(), address=stranger(200)) == []
    assert not set(own[2:9]) & set(closed(server))


def test_a_new_proof_makes_a_connection_the_newest(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("acb.prudp.places._MOST_CONNECTIONS", 9)
    server = Server()
    proof = ticket(server)
    own = [server.connect(payload=proof, address=stranger(number)) for number in range(9)]
    assert server.give(connect(payload=proof, signature=5), address=stranger(0))
    assert server.lets_in()
    assert closed(server) == [own[1]]


def test_the_principal_that_all_consoles_share_is_no_player(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("acb.prudp.places._MOST_CONNECTIONS", 2)
    server = Server(shared_principal=105)
    player = server.connect(payload=ticket(server))
    shared = server.connect(payload=ticket_of(server, 105), address=OTHER_ADDRESS)
    assert shared.principal == 105
    assert server.lets_in(stranger(1))
    assert closed(server) == [shared]
    assert player not in closed(server)


def test_damaged_packets_do_not_hide_that_there_is_no_place(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.WARNING, "acb")
    monkeypatch.setattr("acb.prudp.places._MOST_CONNECTIONS", 1)
    server = Server()
    server.connect(payload=ticket(server))
    for _ in range(30):
        server.give(syn()[:-1] + b"\0", address=OTHER_ADDRESS)
    caplog.clear()
    for number in range(8):
        server.give(syn(), address=stranger(number))
    assert [event.name for event in caught(caplog)] == ["connection.no_place"] * 5
    caplog.clear()
    server.transport.tick(server.now + 10)
    left_out = {event.name: event.fields for event in caught(caplog)}
    assert left_out["connection.no_place_left_out"] == {"port": 21031, "count": 3}
    assert left_out["port.events_left_out"]["count"] == 10


@pytest.mark.parametrize("claimed", ["nobody", "itself", "copied", "another"])
def test_who_proves_nothing_is_no_player(claimed: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("acb.prudp.places._MOST_CONNECTIONS", 1)
    server = Server()
    proof = ticket(server)
    key, _, body = open_ticket(server.tickets.issue(65537, "testplayer1", 4096), 65537)
    payloads = {
        "nobody": b"",
        "itself": challenge(65537),
        "copied": proof[:-1] + bytes((proof[-1] ^ 1,)),
        "another": challenge(70000, key, body),
    }
    server.connect(payload=payloads[claimed])
    assert server.lets_in(OTHER_ADDRESS)
    assert server.handler.reasons == ["gave way"]


def test_a_connection_that_no_longer_shows_a_ticket_can_give_way(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("acb.prudp.places._MOST_CONNECTIONS", 1)
    server = Server()
    server.connect(payload=ticket(server))
    assert server.give(syn(), address=OTHER_ADDRESS) == []
    server.give(connect())
    assert server.lets_in(OTHER_ADDRESS)


def test_one_address_cannot_take_all_places() -> None:
    server = Server()
    others = [server.connect(address=stranger(number)) for number in range(3)]
    server.now += 1
    for number in range(129):
        server.now += 0.001
        server.connect(address=("192.0.2.9", 2000 + number))
    first = server.handler.opened_connections[3]
    assert closed(server) == [first]
    assert not set(others) & set(closed(server))
    assert len(server.transport._places._by_host["192.0.2.9"]) == 128


def test_within_an_address_players_stay_too(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("acb.prudp.places._MOST_OF_ONE_HOST", 3)
    server = Server()
    host = ADDRESS[0]
    player = server.connect(payload=ticket(server), address=(host, 1))
    caller = server.connect(address=(host, 2))
    server.give(data(2), address=(host, 2))
    server.now += 1
    silent = server.connect(address=(host, 3))
    server.connect(payload=ticket(server), address=(host, 4))
    assert closed(server) == [silent]
    server.connect(payload=ticket(server), address=(host, 5))
    assert closed(server) == [caller, silent]
    assert server.give(syn(), address=(host, 6)) == []
    assert player not in closed(server)
    # There is room for others.
    assert server.lets_in(OTHER_ADDRESS)


@pytest.mark.parametrize("limit", ["_MOST_CONNECTIONS", "_MOST_OF_ONE_HOST"])
def test_the_same_address_after_a_restart_of_the_game(
    limit: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(f"acb.prudp.places.{limit}", 2)
    server = Server()
    other = server.connect(TRACKING, ticket(server))
    server.connect(PLAYER, ticket(server))
    assert server.lets_in()
    assert server.handler.opened_connections[-1]._offered == other._offered
    assert server.handler.reasons == ["restarted"]
    assert other not in closed(server)


def test_nothing_is_kept_of_connections_that_are_over() -> None:
    server = Server()
    for number in range(5):
        server.connect(address=stranger(number))
        server.give(data(2), ack(1), address=stranger(number))
        server.connect(TRACKING, address=stranger(number))
    server.connect(payload=ticket(server))
    server.now += 100
    server.transport.tick(server.now)
    assert len(server.handler.reasons) == 11
    places = server.transport._places
    waiting = server.transport._kept
    assert not len(waiting)
    assert not any((waiting._of, waiting._by_host, waiting._unproven, waiting._all_unproven))
    kept = (places._all, places._by_address, places._by_host)
    lines = (places._unreached, places._strangers, places._callers)
    assert not any((*kept, *lines, places._players, places._reached))


def assert_in_step(server: Server) -> None:
    """Each open connection is where it belongs in every index, and nothing else is."""
    places = server.transport._places
    open_ones = set(places)
    assert open_ones == set(server.handler.opened_connections) - set(
        server.handler.closed_connections
    )
    assert places._all == {(each.address, each.vport): each for each in open_ones}
    for index in (places._by_address, places._by_host, places._players):
        assert all(index.values())
    assert {
        (address, vport): each
        for address, own in places._by_address.items()
        for vport, each in own.items()
    } == places._all
    of_host = [(host, each) for host, own in places._by_host.items() for each in own]
    assert len(of_host) == len(open_ones)
    assert set(of_host) == {(each.address[0], each) for each in open_ones}
    of_player = [(player, each) for player, own in places._players.items() for each in own]
    assert len(of_player) == len(set(of_player))
    assert set(of_player) == {(each.player, each) for each in open_ones if each.player}
    assert set(places._reached) == {each.address for each in open_ones if each.reached}
    can_go = {each for each in open_ones if not each.player}
    assert set(places._unreached) == {each for each in can_go if not each.reached}
    can_go = {each for each in can_go if each.reached}
    assert set(places._callers) == {each for each in can_go if each.has_called}
    assert set(places._strangers) == {each for each in can_go if not each.has_called}
    kept = server.transport._kept
    sizes = {each: sum(512 + len(p.body) for p in each._outbox._waiting) for each in open_ones}
    assert all(each._outbox.size == size for each, size in sizes.items())
    assert kept._of == {each: size for each, size in sizes.items() if size}
    assert len(kept) == sum(sizes.values()) == sum(kept._by_host.values())
    assert set(kept._unproven) == {each for each in kept._of if not each.reached}
    assert kept._all_unproven == sum(kept._of[each] for each in kept._unproven)
    for line in (places._unreached, places._callers, places._strangers):
        turns = [each.turn for each in line]
        assert turns == sorted(turns)


def test_the_places_stay_in_step_whatever_the_handler_raises(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.CRITICAL, "acb")
    for name, most in (("CONNECTIONS", 12), ("OF_ONE_HOST", 5), ("OF_ONE_PLAYER", 2)):
        monkeypatch.setattr(f"acb.prudp.places._MOST_{name}", most)
    for name, most in (("ONE", 10), ("UNPROVEN", 10), ("ALL", 20)):
        monkeypatch.setattr(f"acb.prudp.kept._MOST_OF_{name}", most)
    chance = random.Random(6)
    server = Server()
    proofs = [ticket_of(server, 65536 + number) for number in range(4)]
    raised = set()
    for _ in range(3000):
        server.now += chance.choice((0.1, 1, 1, 5))
        server.handler.error = chance.choice((None, None, ValueError("test")))
        server.handler.reply = chance.choice((None, b"reply"))
        address = f"192.0.2.{chance.randrange(4)}", chance.randrange(4)
        vport = chance.choice((PLAYER, TRACKING))
        before = len(server.handler.events)
        offer = chance.choice((0, server.transport._offers.make(address, server.now)))
        packet = chance.choice(
            (
                syn(vport),
                connect(vport, offer=offer),
                connect(vport, payload=chance.choice(proofs), offer=offer),
                connect(vport, payload=chance.choice(proofs)),
                data(chance.randrange(2, 4), vport=vport),
                data(chance.randrange(2, 4), vport=vport),
                plain(PacketType.PING, vport),
                plain(PacketType.DISCONNECT, vport),
                b"",
            )
        )
        if packet:
            server.give(packet, address=address)
        else:
            server.transport.tick(server.now)
            server.link.leave(server.now)
        if server.handler.error:
            raised |= {event.split()[0] for event in server.handler.events[before:]}
        assert_in_step(server)
    assert raised == {"opened", "identified", "message", "closed"}
    reasons = {reason.split(" (")[0] for reason in server.handler.reasons}
    assert reasons >= {"gave way", "restarted", "disconnected", "silent", "a request failed"}
    assert "too much waited for its acknowledgement" in reasons
    server.transport.close()
    assert_in_step(server)
    assert not len(server.transport._places)
