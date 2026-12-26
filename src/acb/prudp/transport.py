"""The connections of one UDP port, from SYN to the end, without a socket or the time of day.

`Transport` is given datagrams and the time, and hands what it sends to a `Link`. All of it runs
on one thread. What the client does is in docs/transport.md; the addresses here are in the 1.0
multiplayer program.

The client tells us nothing when it discards a packet, and it waits forever for the answer to a
request that we acknowledged. So a connection that can no longer deliver every message is closed
and gets no more acknowledgements: the client then gives up after 20 attempts (0x146bb90) and
signs in again by itself, after about 40 seconds. For the same reason a request for which there is
no room is refused before it is acknowledged: the client sends it again. A call of the server's own
is different: nothing in the client waits for it, so one that is never acknowledged is only
forgotten.
"""

import logging
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from functools import partial
from ipaddress import IPv4Address
from itertools import islice
from operator import itemgetter
from time import perf_counter
from typing import Any, Protocol

from acb.log import EventLog, Limit, LimitByAddress, Who, address_text
from acb.prudp.inbox import Inbox
from acb.prudp.kept import Kept
from acb.prudp.offers import Offers
from acb.prudp.outbox import Outbox, Outgoing
from acb.prudp.packet import (
    FRAGMENT_SIZE,
    Flag,
    Packet,
    PacketType,
    VPort,
    checksum_matches,
    encode_packet,
    split,
    unseal,
)
from acb.prudp.places import Address, Placed, Places, Standing
from acb.prudp.tickets import (
    FALLBACK_KEY,
    Challenge,
    Login,
    TicketOffice,
    challenge_answer,
    open_challenge,
)
from acb.wire import DecodeError

# Our limits. The largest in our captures are 292 bytes and 1 packet.
_MAX_DATAGRAM = 4096
_MAX_PACKETS = 8

_RESEND_LIMIT = 8  # packets per pass and address: a burst overruns the client's socket buffer
_MAX_OPTIONAL = 16  # of the server's own calls that wait on a connection; other players cause them
_MAX_SILENCE = 60.0  # seconds; the longest that a live connection had in our captures is 20
_SILENCE_CHECK = 10.0  # seconds between two checks
# So long one pass may send again, and as long close what is silent. The rest has to wait for the
# next pass, which comes after 100 ms. To send one packet of a long reply takes 60 us, so 50
# consoles that each lost 8 of them are done in one. Everything else on the event loop waits
# meanwhile, and both ports have such passes: with 2,000 addresses one took 1.4 s.
_LONGEST_PASS = 0.03  # seconds

# Events in 10 s. The first is for each IP address, and for warnings: one console caused at most 43
# SYN packets in a minute. The other is for all connections together that are of no player we
# know, and for what is normal about them: anybody can open and close any number.
_MOST_WARNINGS = 200
_MOST_OF_STRANGERS = 100

_MAX_REPORTED = 1024  # unknown connections that are remembered as logged
_MAX_STRAY = 20  # events in 10 s about packets of no open connection, which anybody can send
# The same about those that found no place. Apart, so that damaged packets cannot hide it.
_MOST_NO_PLACE = 5

# While fewer connections than this are open, half of the places, a CONNECT gets one also without
# our offer. That is for a client whose SYN was answered before a restart of the server, or whose
# router has changed its port since. Beyond it only who received our answer gets a place, so that
# invented addresses cannot take them all. Below it, all that is for one without the offer comes
# after what is for the others.
_ROOM_WITHOUT_OFFER = 1024

_SERVER_VPORT = VPort(3, 1)  # in every capture

_log = EventLog("connection")


class Connection(Placed):
    """One address and one client virtual port, from its CONNECT to the next SYN.

    14 and 15 are not roles: either can be the player. `principal`, `name` and `context` are
    for the handler to read and to set. `number` is its own in this run of the server.
    """

    def __init__(
        self,
        number: int,
        address: Address,
        vport: VPort,
        offered: int,
        now: float,
        *,
        reached: bool,
    ) -> None:
        super().__init__(address, vport, reached)
        self.number = number
        self.principal = 0  # until known
        self.name = ""
        self.context: Any = None

        self._who = Who(number, address_text(*address))
        self._offered = offered  # our signature
        self._opened = now
        self._heard = now
        self._inbox = Inbox()
        self._outbox = Outbox()
        self._session_id = 0  # of the last request, as the Go server echoes it
        # From the CONNECT. The client drops whatever does not carry its signature (0x146ca9c).
        self._signature: int | None = None
        self._connect: tuple[Packet, bytes] | None = None  # and our answer to it

        self._calls = 0
        self._sent_again = 0
        self._given_up = 0  # without the server's own calls
        # When it last sent packets again. A new one goes after those that wait already, or one that
        # always begins anew would keep the other of its address from ever sending again.
        self._served = now
        self._told_full = False  # whether it was logged that too much waits

    @property
    def who(self) -> Who:
        """For the log. Made anew only when the handler has set another principal or name."""
        who = self._who
        if who.principal != self.principal or who.player != self.name:
            who = self._who = Who(self.number, who.address, self.name, self.principal)
        return who


class Handler(Protocol):
    """What the transport tells the layer above.

    An exception is logged and goes no further. One from `message` also closes the connection.
    """

    def opened(self, connection: Connection) -> None:
        """After the first CONNECT, before `identified`. A SYN alone opens nothing."""

    def identified(self, connection: Connection) -> None:
        """After a CONNECT that gave the connection its principal."""

    def message(self, connection: Connection, data: bytes) -> bytes | None:
        """The reply to one request, or None for none, or for one that `Transport.reply` gets
        later. Called once for each request."""

    def closed(self, connection: Connection, reason: str) -> None:
        """Nothing more comes from this connection. A new one may already be on its way."""


class Link(Protocol):
    """Where datagrams go. Neither way of sending waits.

    It sets `Outgoing.sent_at`, by the clock of `Transport.tick`, when the packet leaves.
    """

    def send(self, address: Address, data: bytes, packet: Outgoing | None = None) -> None:
        """Send at once, in the order of the calls. Not at all if too many of these wait, and then
        `packet` counts as lost."""

    def send_last(self, address: Address, data: bytes, packet: Outgoing | None = None) -> None:
        """Send after everything else, or not at all if too many of these wait. For who may have
        invented the address: whoever floods the port must not hold up the players."""

    def send_paced(
        self,
        address: Address,
        vport: VPort,
        packets: list[tuple[bytes, Outgoing]],
        *,
        last: bool = False,
    ) -> None:
        """Send one after the other with a pause between them, after those that wait already."""

    def drop(self, address: Address, vport: VPort) -> int:
        """Forget the paced packets that still wait, and say how many. Only for a connection
        that is over: a gap in the numbers of a live one would stop it."""


_Key = tuple[Address, VPort]


class Transport:
    """`address` and `port` are those the game was told to use. `enforce` is for a client that
    names a principal without a ticket for it: true believes the ticket, false the client.
    `numbers` numbers the connections, and is one for all ports. `keeps_players` is false for the
    login port, on which nobody stays: see `_make_room`. `shared_principal` is one that many use
    at once, so that its ticket makes nobody a player. `charge` is told how many seconds went to
    an IP address without a datagram from it, and when.
    """

    def __init__(
        self,
        handler: Handler,
        link: Link,
        *,
        address: str,
        port: int,
        tickets: TicketOffice,
        enforce: bool,
        numbers: Iterator[int],
        keeps_players: bool = True,
        shared_principal: int = 0,
        charge: Callable[[str, float, float], None] = lambda host, seconds, now: None,
    ) -> None:
        self._handler = handler
        self._link = link
        self._tickets = tickets
        self._enforce = enforce
        self._numbers = numbers
        self._charge = charge
        # The addresses for which something waits, who has the next turn first. See `_send_late`.
        self._turns: dict[Address, None] = {}
        self._keeps_players = keeps_players
        self._shared_principal = shared_principal
        # What the client expects on everything we send. It computes this from the address that
        # a datagram came from (0x1422410), so we know it even without a CONNECT.
        self._signature = port << 16 | int(IPv4Address(address))
        self._places: Places[Connection] = Places()
        self._kept: Kept[Connection] = Kept()  # the bytes of every `_outbox`
        self._offers = Offers()
        self._next_check = 0.0
        self._now = 0.0  # the last time that we were told
        self._reported: dict[_Key, None] = {}  # the oldest first
        self._port = port
        self._stray = Limit(_MAX_STRAY, self._log_stray_left_out)
        self._no_place = Limit(_MOST_NO_PLACE, self._log_no_place_left_out)
        self._warnings = LimitByAddress(_MOST_WARNINGS, self._log_left_out)
        self._of_strangers = Limit(_MOST_OF_STRANGERS, partial(self._log_left_out, ""))
        self._limits = self._stray, self._no_place, self._warnings, self._of_strangers
        self._stopped = False

    @property
    def connections(self) -> int:
        """How many there are."""
        return len(self._places)

    def standing(self, address: Address) -> Standing:
        """Whether this address has a connection, and received our answer to its SYN. A CONNECT
        alone can come from an invented one. Any thread may ask."""
        return self._places.standing(address)

    def too_long(self, data: bytes, address: Address, now: float) -> bool:
        """Whether `receive` would drop this datagram for its length, which is logged. Any thread
        may ask, so that such a one need not be kept until its turn."""
        if len(data) <= _MAX_DATAGRAM:
            return False
        if _log.enabled(logging.WARNING) and self._stray.allows(now):
            _log.warning(
                "datagram.too_long",
                "sent a datagram of {size} bytes, dropped",
                who=Who(address=address_text(*address)),
                size=len(data),
            )
        return True

    def receive(self, data: bytes, address: Address, now: float) -> None:
        """Take one datagram."""
        if self._stopped:
            return
        self._now = now
        if self.too_long(data, address, now):
            return
        packets: list[tuple[Packet, bytes]] = []
        try:
            packets.extend(islice(split(data), _MAX_PACKETS))
        except DecodeError as error:
            if self._may_log_stray():
                _log.warning(
                    "packet.unreadable",
                    "sent a packet that cannot be read: {reason}",
                    who=Who(address=address_text(*address)),
                    reason=str(error),
                )
        else:
            if sum(len(raw) for _, raw in packets) < len(data) and self._may_log_stray():
                _log.warning(
                    "datagram.too_many_packets",
                    "sent more than {limit} packets at once, the rest is dropped",
                    who=Who(address=address_text(*address)),
                    limit=_MAX_PACKETS,
                )
        for packet, raw in packets:
            if checksum_matches(raw):
                self._take(packet, address, now)
            elif self._may_log_stray():
                _log.warning(
                    "packet.wrong_checksum",
                    "sent a packet with a wrong checksum",
                    who=Who(address=address_text(*address)),
                )

    def tick(self, now: float) -> None:
        """Send again what is late, and close what is silent. To be called every 100 ms."""
        self._now = now
        for limit in self._limits:
            limit.tick(now)
        if now >= self._next_check:
            self._close_silent(now)
        self._send_late(now)

    def _close_silent(self, now: float) -> None:
        end = perf_counter() + _LONGEST_PASS
        for connection in self._places:
            if now - connection._heard >= _MAX_SILENCE:
                self._close(connection, "silent")
                if perf_counter() >= end:
                    return  # and the next pass goes on
        self._next_check = now + _SILENCE_CHECK

    def _send_late(self, now: float) -> None:
        """The addresses take turns, so that everybody has one, however many there are. A turn is
        that of the address and not of its connections: one that begins them anew neither gets ahead
        nor loses it. The second of an IP address, which a client can have by using another port,
        comes after the first of all others."""
        waiting = {}
        for connections in self._places.by_address():
            if own := [each for each in connections if each._outbox.waiting]:
                waiting[own[0].address] = own
        self._turns = dict.fromkeys([*filter(waiting.__contains__, self._turns), *waiting])
        began = perf_counter()
        end = began + _LONGEST_PASS
        before: Counter[str] = Counter()  # of the same IP address
        order = []
        for address in self._turns:
            order.append((before[address[0]], address))
            before[address[0]] += 1
        for _, address in sorted(order, key=itemgetter(0)):
            own = waiting[address]
            if self._send_again(own, now):
                del self._turns[address]
                self._turns[address] = None
                after = perf_counter()
                self._charge(address[0], after - began, now)
                if after >= end:
                    return
                began = after

    def push(self, connection: Connection, message: bytes) -> bool:
        """Send a call of the server's own. Whether it was sent, not whether it arrives. It is
        not if the client has yet to acknowledge 16 others.

        It may be called from inside a handler, for any connection. The client's reply, if it
        sends one, comes to `Handler.message` like a request.
        """
        if len(message) >= FRAGMENT_SIZE:
            if self._may_log(connection, logging.WARNING):
                _log.warning(
                    "connection.call_too_long",
                    "port {vport}: a call of {size} bytes is too long to send",
                    who=connection.who,
                    vport=connection.vport.port,
                    size=len(message),
                )
            return False
        if not self._is_open(connection):
            return False
        if connection._outbox.optional_waiting >= _MAX_OPTIONAL:
            return False
        self._queue(connection, message, optional=True)
        return True

    def reply(self, connection: Connection, message: bytes) -> bool:
        """Send the reply to a request for which `Handler.message` had none yet. False if this
        very connection is over; one that came after it gets nothing."""
        if not self._is_open(connection):
            return False
        self._reply(connection, message)
        return True

    def close(self) -> None:
        """Close every connection, for a server that stops. The clients are told nothing, and
        what still comes is ignored."""
        self._stopped = True
        for connection in self._places:
            self._close(connection, "the server stopped")
        for limit in self._limits:
            limit.close()

    def _is_open(self, connection: Connection) -> bool:
        current = self._places.get(connection.address, connection.vport)
        return current is connection and bool(connection._connect) and not self._stopped

    def _take(self, packet: Packet, address: Address, now: float) -> None:
        connection = self._places.get(address, packet.source)
        if connection:
            connection._heard = now
            self._places.heard(connection)
        if Flag.ACK in packet.flags:
            # Only our DATA is waiting for one.
            if packet.type == PacketType.DATA and connection:
                connection._outbox.acknowledge(packet.sequence, packet.part)
                self._kept.note(connection, connection._outbox.size)
            return
        match packet.type:
            case PacketType.SYN:
                # The client uses its address again after a restart and numbers from 1 again, so
                # nothing of the old connection may stay. Its other port is not touched. The new
                # one begins with the CONNECT: the sender of a SYN can be invented.
                if connection:
                    self._close(connection, "restarted")
                elif not self._has_place(address, packet.source):
                    return  # no answer, so that it asks again
                self._answer(packet, address, None, offer=self._offers.make(address, now))
            case PacketType.CONNECT:
                opened = connection or self._open(packet, address, now)
                if opened:
                    self._connected(packet, opened)
            case PacketType.DISCONNECT:
                self._answer(packet, address, connection)
                if connection:
                    self._close(connection, "disconnected")
            case PacketType.DATA | PacketType.PING:
                if not connection:
                    self._report_unknown(packet, address)
                    return
                if packet.type == PacketType.DATA and not self._may_ask(packet, connection):
                    return  # not acknowledged, so that it comes again
                self._answer(packet, address, connection)
                if packet.type == PacketType.DATA:
                    self._request(packet, connection)
            case _:
                # A flood of others may not hide what an open connection sends.
                if connection:
                    logged = self._may_log(connection, logging.WARNING)
                else:
                    logged = self._may_log_stray()
                if not logged:
                    return
                _log.warning(
                    "packet.unexpected",
                    "port {vport} sent a {kind} packet of {size} bytes, dropped",
                    who=connection.who if connection else Who(address=address_text(*address)),
                    vport=packet.source.port,
                    kind=packet.type.name,
                    size=len(packet.raw_payload),
                )

    def _report_unknown(self, packet: Packet, address: Address) -> None:
        """Say once that a client talks about a connection that we do not have.

        It gets no acknowledgement. The client would stop repeating its request, which is what
        makes it give up and sign in again, and would wait forever.
        """
        key = address, packet.source
        if key in self._reported:
            return
        self._reported[key] = None
        if len(self._reported) > _MAX_REPORTED:
            del self._reported[next(iter(self._reported))]
        if not self._may_log_stray():
            return
        _log.warning(
            "connection.not_open",
            "port {vport} sent {kind} on a connection that is not open here, dropped. "
            "Either the server was restarted or closed the connection itself, see above. "
            "The game signs in again by itself",
            who=Who(address=address_text(*address)),
            vport=packet.source.port,
            kind=packet.type.name,
        )

    def _may_log_stray(self) -> bool:
        """Whether a warning about a packet of no open connection may be logged. To be asked
        before it is made. Whoever reaches the port could fill the log with them."""
        return _log.enabled(logging.WARNING) and self._stray.allows(self._now)

    def _may_log(self, connection: Connection, level: int) -> bool:
        """Whether an event of this level about a connection may be logged. To be asked before it
        is made."""
        if not _log.enabled(level):
            return False
        if level == logging.WARNING:
            return self._warnings.allows(connection.address[0], self._now)
        if level == logging.INFO and not (connection.player and connection.has_called):
            return self._of_strangers.allows(self._now)
        return True

    def _log_left_out(self, address: str, count: int) -> None:
        _log.warning(
            "connection.events_left_out",
            "UDP port {port}: {count} more events about connections left out",
            who=Who(address=address),
            port=self._port,
            count=count,
        )

    def _log_stray_left_out(self, count: int) -> None:
        _log.warning(
            "port.events_left_out",
            "UDP port {port}: {count} more warnings about packets of no open connection left out",
            port=self._port,
            count=count,
        )

    def _log_no_place_left_out(self, count: int) -> None:
        _log.warning(
            "connection.no_place_left_out",
            "UDP port {port}: {count} more times there was no place for a connection",
            port=self._port,
            count=count,
        )

    # The life of a connection

    def _open(self, packet: Packet, address: Address, now: float) -> Connection | None:
        """The connection for a CONNECT, or `None` if there is no place for it. Then the client may
        get no answer, so that it asks again."""
        vport = packet.source
        offered = packet.signature
        reached = self._offers.is_ours(offered, address, now)
        if not reached:
            if len(self._places) >= _ROOM_WITHOUT_OFFER:
                if self._may_log_stray():
                    _log.warning(
                        "connection.without_offer",
                        "port {vport} sent a CONNECT without the signature that the server offers "
                        "in its answer to a SYN, dropped, as {limit} connections are open. If it "
                        "is a game, the server was restarted or a router changed its port "
                        "meanwhile, and it signs in again by itself",
                        who=Who(address=address_text(*address)),
                        vport=vport.port,
                        limit=_ROOM_WITHOUT_OFFER,
                    )
                return None
            offered = self._offers.make(address, now)
        if not self._make_room(address, vport):
            return None
        number = next(self._numbers)
        connection = Connection(number, address, vport, offered, now, reached=reached)
        self._places.add(connection)
        self._reported.pop((address, vport), None)
        with _logged_errors(connection):
            self._handler.opened(connection)
        return connection

    def _make_room(self, address: Address, vport: VPort) -> bool:
        """Closes a connection if there is no place for one more. False if none can give way.

        `Places` has the rules. On the login port nobody needs a ticket, and a Login needs no
        password. So there every connection can give way. A console needs its own for seconds only,
        and while it goes on it is not the one that was silent longest.
        """
        if not self._has_place(address, vport):
            return False
        if self._places.limit_reached(address) and (first := self._places.first_to_go(address)):
            self._close(first, "gave way")
        return True

    def _has_place(self, address: Address, vport: VPort) -> bool:
        """Whether there is a place for one more, or a connection that can give way. If not, that
        is logged."""
        limit = self._places.limit_reached(address)
        if not limit or self._places.first_to_go(address):
            return True
        if _log.enabled(logging.WARNING) and self._no_place.allows(self._now):
            _log.warning(
                "connection.no_place",
                "port {vport} gets no connection, as players have all {limit} places. "
                "The game tries again by itself",
                who=Who(address=address_text(*address)),
                vport=vport.port,
                limit=limit,
            )
        return False

    def _close(self, connection: Connection, reason: str, problem: str = "") -> None:
        self._places.remove(connection)
        self._kept.note(connection, 0)
        self._link.drop(connection.address, connection.vport)
        if reason == "gave way":
            level = logging.INFO
        elif problem or connection._given_up or connection._outbox.reply_waiting:
            level = logging.WARNING
        else:
            level = logging.INFO
        if self._may_log(connection, level):
            _log.log(
                level,
                "connection.closed",
                "port {vport} closed, {reason}, after {seconds} s: {calls} calls, {sent_again} "
                "packets sent again, {given_up} given up, {still_waiting} still waiting",
                who=connection.who,
                vport=connection.vport.port,
                reason=f"{reason} ({problem})" if problem else reason,
                seconds=round(self._now - connection._opened, 1),
                calls=connection._calls,
                sent_again=connection._sent_again,
                given_up=connection._given_up,
                still_waiting=connection._outbox.waiting,
            )
        with _logged_errors(connection):
            self._handler.closed(connection, reason)

    def _connected(self, packet: Packet, connection: Connection) -> None:
        if connection._connect and connection._connect[0] == packet:
            self._send_small(connection.address, connection, connection._connect[1])
            return
        connection._signature = packet.connection_signature
        if packet.connection_signature != self._signature and self._may_log(
            connection, logging.WARNING
        ):
            _log.warning(
                "connection.other_signature",
                "port {vport} expects the signature {signature:#010x}, not the {expected:#010x} "
                "of the address in the settings. After a server restart it would discard our "
                "packets",
                who=connection.who,
                vport=connection.vport.port,
                signature=packet.connection_signature,
                expected=self._signature,
            )
        payload, principal, name, source = b"", 0, "", "no challenge"
        player = 0
        if packet.raw_payload:
            login: Login | None = None

            def key_for(body: bytes) -> bytes:
                nonlocal login
                login = self._tickets.find(body)
                return login.session_key if login else FALLBACK_KEY

            try:
                sealed = unseal(packet)
                challenge = open_challenge(sealed, key_for)
            except DecodeError as error:
                # It is answered all the same, as the Go server does.
                if self._may_log(connection, logging.WARNING):
                    _log.warning(
                        "connection.challenge_unreadable",
                        "port {vport} sent a CONNECT that could not be read: {reason}",
                        who=connection.who,
                        vport=connection.vport.port,
                        reason=str(error),
                    )
                source = "unreadable challenge"
            else:
                if not challenge.verified and self._may_log(connection, logging.WARNING):
                    _log.warning(
                        "connection.wrong_hmac",
                        "a CONNECT challenge of {size} bytes has a wrong HMAC",
                        who=connection.who,
                        size=len(sealed),
                    )
                payload = challenge_answer(challenge.number)
                principal, name, source = self._identify(connection, login, challenge)
                player = self._proven_player(login, challenge)
        answer = self._answer(packet, connection.address, connection, payload)
        connection._connect = packet, answer
        if principal:
            connection.principal, connection.name = principal, name
        self._places.protect(connection, player)
        if self._may_log(connection, logging.INFO):
            _log.info(
                "connection.opened",
                "port {vport} connected, {identity}",
                who=connection.who,
                vport=connection.vport.port,
                identity=source,
            )
        if principal:
            with _logged_errors(connection):
                self._handler.identified(connection)

    def _proven_player(self, login: Login | None, challenge: Challenge) -> int:
        """The principal of the player that a challenge proves, or 0. Only who got the ticket from
        us has its session key."""
        if not (self._keeps_players and login and challenge.verified and challenge.principal):
            return 0
        if login.principal == self._shared_principal:
            return 0
        return login.principal if self._enforce or login.principal == challenge.principal else 0

    def _identify(
        self, connection: Connection, login: Login | None, challenge: Challenge
    ) -> tuple[int, str, str]:
        """The principal and name after a challenge, and where they come from.

        A client that names nobody stays nobody, with a ticket too, as in the Go server.
        """
        claimed = challenge.principal
        if login and self._enforce and not challenge.verified:
            # The ticket body travels readable, so a copy of it proves nothing. The Go
            # server never checked.
            return 0, "", "not identified"
        if not claimed:
            return 0, "", "nobody named"
        if login and login.principal == claimed:
            return claimed, login.name, "identified by its ticket"
        logged = self._may_log(connection, logging.WARNING)
        if login:
            if logged:
                _log.warning(
                    "connection.ticket_of_another",
                    "port {vport} names principal {claimed} with a ticket for {ticket_for}, "
                    "and is taken for {taken_for}",
                    who=connection.who,
                    vport=connection.vport.port,
                    claimed=claimed,
                    ticket_for=login.principal,
                    taken_for=login.principal if self._enforce else claimed,
                )
            if self._enforce:
                return login.principal, login.name, "identified by its ticket"
        else:
            # The key that opened this is known to everybody.
            if self._enforce:
                if logged:
                    _log.warning(
                        "connection.ticket_unknown",
                        "port {vport} names principal {claimed} with an unknown or expired "
                        "ticket, and is taken for nobody",
                        who=connection.who,
                        vport=connection.vport.port,
                        claimed=claimed,
                        taken_for=0,
                    )
                return 0, "", "not identified"
            if logged:
                _log.warning(
                    "connection.ticket_unknown",
                    "port {vport} names principal {claimed} with an unknown or expired ticket, "
                    "and is taken for {taken_for}",
                    who=connection.who,
                    vport=connection.vport.port,
                    claimed=claimed,
                    taken_for=claimed,
                )
        return claimed, "", "identified by its own word"

    # Requests and replies

    def _answer(
        self,
        packet: Packet,
        address: Address,
        connection: Connection | None,
        payload: bytes = b"",
        offer: int = 0,
    ) -> bytes:
        """Acknowledge a packet: it is mirrored, but carries the signature the client expects. The
        `offer` is for one without a connection."""
        signature = connection._signature if connection else None
        data = encode_packet(
            packet.dest,
            packet.source,
            packet.type,
            Flag.ACK,
            session_id=packet.session_id,
            signature=self._signature if signature is None else signature,
            sequence=packet.sequence,
            connection_signature=connection._offered if connection else offer,
            part=packet.part,
            payload=payload,
        )
        self._send_small(address, connection, data)
        return data

    def _send_small(
        self,
        address: Address,
        connection: Connection | None,
        data: bytes,
        packet: Outgoing | None = None,
    ) -> None:
        """At once, but last to who has no connection or never received anything from us."""
        if connection and connection.reached:
            self._link.send(address, data, packet)
        else:
            self._link.send_last(address, data, packet)

    def _may_ask(self, packet: Packet, connection: Connection) -> bool:
        """Whether there is room for the reply to this, which is no question for what was taken
        before. If all connections together keep too much, one gives its own up: see `Kept`."""
        if Flag.RELIABLE in packet.flags and connection._inbox.is_repeat(packet.sequence):
            return True
        limit = self._kept.full_for(connection)
        while not limit and (of_all := self._kept.all_full()):
            first = self._kept.first_to_go()
            if connection.reached and first.address[0] != connection.address[0]:
                self._close(first, "too much waited for its acknowledgement")
            else:
                limit = of_all
        if limit and not connection._told_full and self._may_log(connection, logging.WARNING):
            connection._told_full = True
            _log.warning(
                "connection.too_much_waiting",
                "port {vport} asks for more while {waiting} bytes wait for its acknowledgement, "
                "and gets no answer until less than {limit} bytes wait. A game asks again by "
                "itself",
                who=connection.who,
                vport=connection.vport.port,
                waiting=connection._outbox.size,
                limit=limit,
            )
        return not limit

    def _request(self, packet: Packet, connection: Connection) -> None:
        """Run a request that was just acknowledged, once its last fragment is here."""
        connection._session_id = packet.session_id
        reliable = Flag.RELIABLE in packet.flags
        if reliable and connection._inbox.is_repeat(packet.sequence):
            return  # its reply is sent again from the outbox for as long as that is needed
        try:
            data: bytes | None = unseal(packet)
            if reliable:
                data = connection._inbox.receive(packet.sequence, packet.part, data or b"")
        except DecodeError as error:
            self._close(connection, "a request could not be read", str(error))
            return
        if data is None:
            return
        connection._calls += 1
        try:
            reply = self._handler.message(connection, data)
        except Exception as error:  # noqa: BLE001 - whatever the handler raises
            _log_error(connection, error)
            self._close(connection, "a request failed", type(error).__name__)
            return
        if reply is not None:
            self._reply(connection, reply)

    def _reply(self, connection: Connection, message: bytes) -> None:
        # Something that is no call gets no reply, so it does not count as one.
        self._places.called(connection)
        self._queue(connection, message)

    def _queue(self, connection: Connection, message: bytes, *, optional: bool = False) -> None:
        packets = connection._outbox.queue(message, optional=optional)
        self._kept.note(connection, connection._outbox.size)
        self._send(connection, packets)

    def _send(self, connection: Connection, packets: list[Outgoing]) -> None:
        """Send packets of the outbox, for the first time or again."""
        paced: list[tuple[bytes, Outgoing]] = []
        for packet in packets:
            data = self._encode(connection, packet)
            if packet.reliable:
                paced.append((data, packet))
            else:
                # Never paced: a newer small reply could overtake it, and the client drops an
                # unreliable number that is behind (0x146c664).
                self._send_small(connection.address, connection, data, packet)
        if paced:
            last = not connection.reached
            self._link.send_paced(connection.address, connection.vport, paced, last=last)

    def _encode(self, connection: Connection, packet: Outgoing) -> bytes:
        flags = Flag.NEED_ACK | Flag.HAS_SIZE
        return encode_packet(
            _SERVER_VPORT,
            connection.vport,
            PacketType.DATA,
            flags | Flag.RELIABLE if packet.reliable else flags,
            session_id=connection._session_id,
            signature=connection._signature or 0,
            sequence=packet.sequence,
            part=packet.part,
            payload=packet.body,
        )

    def _send_again(self, connections: list[Connection], now: float) -> bool:
        """One pass for the connections of one address, which share the limit. False if nothing was
        late."""
        room = _RESEND_LIMIT
        late = False
        # The one that waited longest goes first, or the other could take every pass.
        for connection in sorted(connections, key=lambda each: each._served):
            again, given_up = connection._outbox.due(now, room)
            late = late or bool(again or given_up)
            if given_up:
                self._kept.note(connection, connection._outbox.size)
            for packet in given_up:
                _log.debug(
                    "connection.given_up",
                    "packet {sequence} part {part} given up after attempt {attempt}",
                    who=connection.who,
                    sequence=packet.sequence,
                    part=packet.part,
                    reliable=packet.reliable,
                    attempt=packet.attempts,
                    optional=packet.optional,
                )
            replies = sum(not packet.optional for packet in given_up)
            forgotten = len(given_up) - replies
            if forgotten and self._may_log(connection, logging.INFO):
                _log.info(
                    "connection.calls_forgotten",
                    "port {vport}: {count} of the server's own calls never acknowledged, forgotten",
                    who=connection.who,
                    vport=connection.vport.port,
                    count=forgotten,
                )
            if replies:
                connection._given_up += replies
                self._close(connection, "a reply was never acknowledged")
            elif again:
                room -= len(again)
                connection._served = now
                connection._sent_again += len(again)
                for packet in again:
                    _log.debug(
                        "connection.resent",
                        "packet {sequence} part {part} sent again, attempt {attempt}",
                        who=connection.who,
                        sequence=packet.sequence,
                        part=packet.part,
                        reliable=packet.reliable,
                        attempt=packet.attempts,
                    )
                self._send(connection, again)
        return late


@contextmanager
def _logged_errors(connection: Connection) -> Iterator[None]:
    """Keep an exception of the handler away from the port."""
    try:
        yield
    except Exception as error:  # noqa: BLE001 - whatever the handler raises
        _log_error(connection, error)


def _log_error(connection: Connection, error: Exception) -> None:
    _log.error(
        "connection.handler_failed",
        "port {vport}: the handler failed",
        who=connection.who,
        error=error,
        vport=connection.vport.port,
    )
