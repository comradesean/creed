"""A player who means harm. Whatever it repeats, the server keeps little of it, and the others
notice nothing."""

import logging
import struct
from itertools import count

import pytest
from consoles import PROPERTIES, Lobby, add, create, listed, match

from acb.messages import Url
from acb.messages.game_session import (
    AddParticipants,
    AddParticipantsReply,
    LeaveSession,
    LeaveSessionReply,
    MigrateSession,
    MigrateSessionReply,
    RemoveParticipants,
    SearchSessions,
    SearchSessionsReply,
    SendInvitation,
    SendInvitationReply,
    UpdateSession,
)
from acb.messages.nat_traversal import RequestProbeInitiation, RequestProbeInitiationReply
from acb.prudp import (
    Address,
    Connection,
    Flag,
    Outgoing,
    Packet,
    PacketType,
    TicketOffice,
    Transport,
    VPort,
    encode_packet,
    split,
    unseal,
)
from acb.rmc import ErrorEnvelope, ServerRequest
from acb.services.dispatcher import encode_call

DENIED = 0x80010009
NOT_IN_SESSION = 0x8012000A
OFFLINE = 70000


class Victim:
    """A player's connection on a real transport. Everything leaves at once, and is lost."""

    _ADDRESS = ("192.0.2.2", 3074)

    def __init__(self) -> None:
        self.sent: list[Packet] = []  # without our acknowledgements
        self._now = 0.0
        self._transport = Transport(
            self,
            self,
            address="192.0.2.10",
            port=21031,
            tickets=TicketOffice(),
            enforce=False,
            numbers=count(1),
        )
        self._receive(PacketType.SYN, 0)
        self._receive(PacketType.CONNECT, 1)

    def push(self, request: ServerRequest) -> bool:
        return self._transport.push(self._connection, encode_call(request, 1))

    def call(self) -> None:
        self._receive(PacketType.DATA, 2, struct.pack("<I", 4) + b"call")

    def pass_time(self, seconds: float) -> None:
        self._now += seconds
        self._transport.tick(self._now)

    def _receive(self, kind: PacketType, sequence: int, payload: bytes = b"") -> None:
        flags = Flag.RELIABLE | Flag.NEED_ACK | Flag.HAS_SIZE
        packet = encode_packet(
            VPort(3, 15), VPort(3, 1), kind, flags, sequence=sequence, payload=payload
        )
        self._transport.receive(packet, self._ADDRESS, self._now)

    # What the transport tells

    def opened(self, connection: Connection) -> None:
        self._connection = connection

    def identified(self, connection: Connection) -> None: ...

    def message(self, connection: Connection, data: bytes) -> bytes | None:
        return b"reply"

    def closed(self, connection: Connection, reason: str) -> None: ...

    # Where it sends

    def send(self, address: Address, data: bytes, packet: Outgoing | None = None) -> None:
        if packet:
            packet.sent_at = self._now
            self.sent += [each for each, _ in split(data)]

    def send_last(self, address: Address, data: bytes, packet: Outgoing | None = None) -> None:
        self.send(address, data, packet)

    def send_paced(
        self,
        address: Address,
        vport: VPort,
        packets: list[tuple[bytes, Outgoing]],
        *,
        last: bool = False,
    ) -> None: ...

    def drop(self, address: Address, vport: VPort) -> int:
        return 0


def test_many_properties(lobby: Lobby) -> None:
    key = create(lobby.host)
    refused = 0
    for number in range(100):
        first = 1000 + 40 * number
        many = listed({one: 1 for one in range(first, first + 40)})
        answer = lobby.host.envelope(UpdateSession(key=key, properties=many))
        refused += isinstance(answer, ErrorEnvelope)
    assert refused == 99
    search = SearchSessions(type_id=1, query_mode=1)
    [found] = lobby.guest.ask(search, SearchSessionsReply).sessions
    # Its own, the two level bands that it left out, one update and the two counts.
    assert len(found.properties) == len(PROPERTIES) + 2 + 40 + 2


def test_many_sessions_around_one_player(lobby: Lobby) -> None:
    for _ in range(50):
        key = create(lobby.host)
        add(lobby.host, key, lobby.host, lobby.guest)
    sessions = list(lobby.matchmaking.sessions)
    assert [session.host for session in sessions] == [None, lobby.host.principal]
    assert all(lobby.guest.principal in session for session in sessions)


def test_many_sessions_that_an_accomplice_takes_over(lobby: Lobby) -> None:
    for _ in range(50):
        key = create(lobby.host, {3: 3})
        add(lobby.host, key, lobby.host, lobby.other, lobby.guest)
        lobby.other.ask(MigrateSession(key=key), MigrateSessionReply)
    sessions = list(lobby.matchmaking.sessions)
    assert [session.host for session in sessions] == [None, lobby.other.principal]


def test_a_stranger_does_not_end_a_session(lobby: Lobby) -> None:
    """It joined by itself, took the session over and removed the others."""
    key = match(lobby)
    stranger, both = lobby.other, [lobby.host.principal, lobby.guest.principal]
    [session] = lobby.matchmaking.sessions
    join = AddParticipants(key=key, public_participants=[stranger.principal])
    assert stranger.refusal(join) == NOT_IN_SESSION
    stranger.ask(MigrateSession(key=key), MigrateSessionReply)
    assert stranger.refusal(RemoveParticipants(key=key, participants=both)) == NOT_IN_SESSION
    stranger.ask(LeaveSession(key=key), LeaveSessionReply)
    assert list(lobby.matchmaking.sessions) == [session]
    assert (session.host, session.public) == (lobby.host.principal, both)


def test_many_introductions(lobby: Lobby) -> None:
    """To a player who acknowledges nothing."""
    victim = Victim()
    lobby.guest.caller.push = victim.push
    target = Url("prudp", {"PID": str(lobby.guest.principal)})
    for _ in range(1000):
        request = RequestProbeInitiation(target_urls=[target])
        lobby.host.ask(request, RequestProbeInitiationReply)
    assert len(victim.sent) == 16
    victim.call()  # its reply is lost too
    victim.sent.clear()
    victim.pass_time(0.3)
    assert unseal(victim.sent[0]) == b"reply"


@pytest.mark.parametrize("count", [64, 4000])
def test_many_offline_names(lobby: Lobby, caplog: pytest.LogCaptureFixture, count: int) -> None:
    key = match(lobby)
    caplog.set_level(logging.INFO, "acb")
    names = [OFFLINE + number for number in range(count)]
    requests = (
        (AddParticipants(key=key, public_participants=names), AddParticipantsReply),
        (AddParticipants(key=key, public_participants=[OFFLINE] * count), AddParticipantsReply),
        (SendInvitation(key=key, recipients=names, message="join"), SendInvitationReply),
    )
    for request, reply in requests:
        caplog.clear()
        if count > 64:
            assert lobby.host.refusal(request) == DENIED
        else:
            assert lobby.host.ask(request, reply) == reply()
        assert len(caplog.records) == 1
    [session] = lobby.matchmaking.sessions
    assert session.public == [lobby.host.principal, lobby.guest.principal]
