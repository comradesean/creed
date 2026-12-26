"""The places for the connections of one UDP port, and who gives way when all are taken.

This protects against floods of SYN packets, whose sender addresses can be invented. It knows
nothing of packets, of the time or of the log. docs/transport.md has the rules for whom runs the
server.
"""

from collections import OrderedDict
from collections.abc import Collection, Iterator
from enum import Enum, auto

from acb.prudp.packet import VPort

Address = tuple[str, int]

_MOST_CONNECTIONS = 2048
# Of them, those of one IP address. One console had at most 14 in a whole capture (122 captures), so
# this is enough for eight behind one router.
_MOST_OF_ONE_HOST = 128
# Of the connections of one player, those that never give way. A console has one or two at a time on
# the secure port, and after a restart its old ones stay for up to 60 seconds.
_MOST_OF_ONE_PLAYER = 8


class Standing(Enum):
    """What the connections of an address say about it."""

    KNOWN = auto()  # it received something from us
    NEWCOMER = auto()  # it has none
    UNPROVEN = auto()  # it has one, but never showed that it receives what we send


class Placed:
    """What can have a place: one address and one client virtual port."""

    def __init__(self, address: Address, vport: VPort, reached: bool = True) -> None:
        self.address = address
        self.vport = vport
        #: Whether its address received something from us. If not, it can be invented.
        self.reached = reached

        # For `Places` to set.
        self.has_called = False
        # The principal whose ticket it proved, for as long as it never gives way for that.
        self.player = 0
        self.turn = 0  # counts up: of two that can give way, the lower was silent longer


class Places[P: Placed]:
    """All connections of a port, by address too, so that nothing has to look at all of them.

    Who came with a ticket of ours is a player and never gives way: for a ticket somebody has to
    receive what we answer. But one ticket can be shown from any number of invented addresses, so
    that is true only for the newest few of each player. Of the others the one goes that was
    silent longest: first of those whose address can be invented, whatever they sent. Then of those
    that never made a call, but while these have less than half of
    the places, of those that did. A call is only one more packet. If it protected against
    everybody, a few callers could fill the port, and each newcomer, who has not called yet, would
    be the next to go.
    """

    def __init__(self) -> None:
        self._all: dict[tuple[Address, VPort], P] = {}
        # The same by address, and by IP address alone. Nothing in these or in `_players` is empty.
        self._by_address: dict[Address, dict[VPort, P]] = {}
        self._by_host: dict[str, dict[P, None]] = {}
        # How many of each address were reached. Nothing in it is 0.
        self._reached: dict[Address, int] = {}
        # Those that can give way: which were never reached, and of the others which never made a
        # call, and which did. In each the one that was silent longest comes first.
        self._unreached: OrderedDict[P, None] = OrderedDict()
        self._strangers: OrderedDict[P, None] = OrderedDict()
        self._callers: OrderedDict[P, None] = OrderedDict()
        # Those that never give way, by their player. The one that proved it last is the last.
        self._players: dict[int, dict[P, None]] = {}
        self._turns = 0

    def __len__(self) -> int:
        return len(self._all)

    def __iter__(self) -> Iterator[P]:
        """As they are now: any may leave meanwhile."""
        return iter(list(self._all.values()))

    def get(self, address: Address, vport: VPort) -> P | None:
        return self._all.get((address, vport))

    def at(self, address: Address) -> Collection[P]:
        """Those of one address."""
        return self._by_address.get(address, {}).values()

    def standing(self, address: Address) -> Standing:
        """Any thread may ask: it only looks into two dictionaries, and the answer may be old by a
        moment."""
        if address in self._reached:
            return Standing.KNOWN
        return Standing.UNPROVEN if address in self._by_address else Standing.NEWCOMER

    def by_address(self) -> Iterator[Collection[P]]:
        """Those of each address, as they are now."""
        return iter([each.values() for each in self._by_address.values()])

    def add(self, one: P) -> None:
        """One that never made a call. Nobody may have its address and virtual port."""
        self._all[one.address, one.vport] = one
        self._by_address.setdefault(one.address, {})[one.vport] = one
        self._by_host.setdefault(one.address[0], {})[one] = None
        if one.reached:
            self._reached[one.address] = self._reached.get(one.address, 0) + 1
        self._line_up(one)

    def remove(self, one: P) -> None:
        """Nobody becomes a player's protected one in its place. It still says what it was."""
        del self._all[one.address, one.vport]
        _remove(self._by_address, one.address, one.vport)
        _remove(self._by_host, one.address[0], one)
        if one.reached:
            self._reached[one.address] -= 1
            if not self._reached[one.address]:
                del self._reached[one.address]
        self._leave_line(one)

    def heard(self, one: P) -> None:
        """Something came from it, so it is the last of its kind to give way."""
        self._line_up(one)

    def called(self, one: P) -> None:
        """It made a call that got a reply, be it an error."""
        if one.has_called:
            return
        if not one.player:  # one that is keeps its age among those of its player
            self._leave_line(one)
        one.has_called = True
        self._line_up(one)

    def protect(self, one: P, player: int) -> None:
        """Makes it the newest of this player that never gives way, or with 0 one that can.

        The oldest above `_MOST_OF_ONE_PLAYER` then can, like one that made a call, and as if it
        had been heard just now. It stays so when a newer one is removed.
        """
        self._leave_line(one)
        one.player = player
        self._line_up(one)
        if player and len(self._players[player]) > _MOST_OF_ONE_PLAYER:
            oldest = next(iter(self._players[player]))
            self._leave_line(oldest)
            oldest.player = 0
            oldest.has_called = True
            self._line_up(oldest)

    def limit_reached(self, address: Address) -> int:
        """How many places are all taken, so that one more at this address needs another to give
        way: those of its IP address, or those of the port. 0 if there is room."""
        if len(self._by_host.get(address[0], {})) >= _MOST_OF_ONE_HOST:
            return _MOST_OF_ONE_HOST
        return _MOST_CONNECTIONS if len(self._all) >= _MOST_CONNECTIONS else 0

    def first_to_go(self, address: Address) -> P | None:
        """Who gives way to one more at this address when a limit is reached. None if only players
        are left."""
        of_host = self._by_host.get(address[0], {})
        if len(of_host) < _MOST_OF_ONE_HOST:
            return _first_to_go(self._unreached, self._strangers, self._callers, _MOST_CONNECTIONS)
        can_go = sorted((each for each in of_host if not each.player), key=lambda each: each.turn)
        unreached = [each for each in can_go if not each.reached]
        strangers = [each for each in can_go if each.reached and not each.has_called]
        callers = [each for each in can_go if each.reached and each.has_called]
        return _first_to_go(unreached, strangers, callers, _MOST_OF_ONE_HOST)

    def _line_up(self, one: P) -> None:
        self._turns += 1
        one.turn = self._turns
        if one.player:
            self._players.setdefault(one.player, {})[one] = None
            return
        line = self._line(one)
        line[one] = None
        line.move_to_end(one)

    def _leave_line(self, one: P) -> None:
        """Before its kind changes."""
        if one.player:
            _remove(self._players, one.player, one)
        else:
            del self._line(one)[one]

    def _line(self, one: P) -> OrderedDict[P, None]:
        """Of the three, that of one that can give way."""
        if not one.reached:
            return self._unreached
        return self._callers if one.has_called else self._strangers


def _remove[G, K, V](groups: dict[G, dict[K, V]], group: G, key: K) -> None:
    del groups[group][key]
    if not groups[group]:
        del groups[group]


def _first_to_go[P: Placed](
    unreached: Collection[P], strangers: Collection[P], callers: Collection[P], places: int
) -> P | None:
    """Of three kinds, in each of which the first is the one that was silent longest."""
    if unreached:
        return next(iter(unreached))
    few = len(strangers) < places // 2
    return next(iter(callers if callers and few else strangers), None)
