"""Whose datagram is next when the event loop has less time than all want, with invented times."""

from collections import defaultdict

import pytest

from acb.prudp import Address, Arrivals, Budget, Standing

KNOWN, NEWCOMER, UNPROVEN = Standing.KNOWN, Standing.NEWCOMER, Standing.UNPROVEN
PLAYER: Address = ("192.0.2.1", 3074)


def busy(number: int) -> Address:
    return f"198.51.{number >> 8}.{number & 255}", 3074


class Loop:
    """The event loop: takes one datagram after the other, each of which costs some time."""

    def __init__(self) -> None:
        self.budget = Budget()
        self.waiting = Arrivals(self.budget.used)
        self.now = 1000.0
        self.took: defaultdict[Standing, float] = defaultdict(float)

    def take(self, seconds: float) -> Address:
        taken = self.waiting.take()
        assert taken
        _, address, standing = taken
        self.waiting.spend(standing, seconds)
        self.budget.spend(address[0], seconds, self.now)
        self.now += seconds
        self.took[standing] += seconds
        return address


def fill(waiting: Arrivals, address: Address, standing: Standing, most: int = 10_000) -> int:
    """How many of these find a place."""
    return next(n for n in range(most + 1) if waiting.add(b"", address, standing) is not None)


def test_those_of_one_address_stay_in_their_order() -> None:
    loop = Loop()
    for number in range(20):
        assert loop.waiting.add(b"%d" % number, (PLAYER[0], number), KNOWN) is None
        loop.waiting.add(b"", busy(number % 3), KNOWN)
    order = []
    while taken := loop.waiting.take():
        loop.budget.spend(taken[1][0], 0.01, loop.now)
        if taken[1][0] == PLAYER[0]:
            order.append(taken[0])
    assert order == [b"%d" % number for number in range(20)]
    assert len(loop.waiting) == loop.waiting.held(PLAYER[0]) == 0


@pytest.mark.parametrize("addresses", [5, 60, 500])
def test_a_light_player_goes_before_any_number_of_heavy_ones(addresses: int) -> None:
    loop = Loop()
    heavy = [busy(number) for number in range(addresses)]
    for address in heavy * (2 + 100 // addresses):
        loop.waiting.add(b"", address, KNOWN)
    for _ in heavy:
        loop.take(0.012)
    # 60 calls, more than on the way to the menu, each after the answer to the one before.
    for _ in range(60):
        assert loop.take(0.012) in heavy
        loop.waiting.add(b"", PLAYER, KNOWN)
        assert loop.take(0.0001) == PLAYER


def test_who_used_as_much_as_the_others_has_no_advantage() -> None:
    loop = Loop()
    for number in [0, 1, 2] * 20:
        loop.waiting.add(b"", busy(number), KNOWN)
    for _ in range(30):
        loop.take(0.01)
    turns = []
    for _ in range(40):
        loop.waiting.add(b"", PLAYER, KNOWN)
        turns.append(loop.take(0.01))
    assert turns[:10] == [PLAYER] * 10  # until it has caught up
    assert 5 <= turns[10:].count(PLAYER) <= 9


def test_heavy_ones_share_what_is_left() -> None:
    loop = Loop()
    turns: defaultdict[Address, int] = defaultdict(int)
    for number in range(10):
        for _ in range(200):
            loop.waiting.add(b"", busy(number), KNOWN)
    for _ in range(1000):
        turns[loop.take(0.012)] += 1
    assert set(turns.values()) <= {99, 100, 101}


@pytest.mark.parametrize("cost", [0.00002, 0.012])
def test_a_flood_of_one_kind_leaves_the_others_their_part(cost: float) -> None:
    loop = Loop()
    for number in range(100_000):
        for kind, each in ((KNOWN, 0), (NEWCOMER, 1000), (UNPROVEN, 2000)):
            loop.waiting.add(b"", busy(each + number % 60), kind)
        loop.take(cost)
        if sum(loop.took.values()) > 2000 * cost:
            break
    parts = [loop.took[kind] / sum(loop.took.values()) for kind in (KNOWN, NEWCOMER, UNPROVEN)]
    assert parts == pytest.approx([0.7, 0.2, 0.1], abs=0.02)


def test_a_part_that_was_not_used_is_not_saved_up() -> None:
    loop = Loop()
    for _ in range(100):
        loop.waiting.add(b"", busy(1), NEWCOMER)
        loop.take(0.01)
    for _ in range(10):
        loop.waiting.add(b"", PLAYER, KNOWN)
        loop.waiting.add(b"", busy(1), NEWCOMER)
    first = [loop.take(0.01) for _ in range(10)]
    assert 1 <= first.count(busy(1)) <= 3


def test_known_ones_cannot_take_the_places_of_newcomers() -> None:
    waiting = Loop().waiting
    for number in range(4096):
        waiting.add(b"", busy(number), KNOWN)
    assert waiting.add(b"", PLAYER, KNOWN) == 4096
    assert waiting.add(b"", PLAYER, NEWCOMER) is None
    assert waiting.add(b"", PLAYER, UNPROVEN) is None


def test_an_address_leaves_as_many_places_as_it_has() -> None:
    waiting = Loop().waiting
    assert [fill(waiting, busy(number), KNOWN) for number in range(5)] == [
        1024,
        1024,
        1024,
        512,
        256,
    ]
    assert waiting.add(b"", busy(0), KNOWN) == 0  # its own fault, and not that all are taken
    assert waiting.add(b"", PLAYER, KNOWN) is None
    assert fill(waiting, busy(9), NEWCOMER) == 128
    assert waiting.add(b"", PLAYER, NEWCOMER) is None


def test_what_waits_is_counted_by_address() -> None:
    waiting = Loop().waiting
    waiting.add(b"1", PLAYER, KNOWN)
    waiting.add(b"2", (PLAYER[0], 1), NEWCOMER)
    waiting.add(b"3", busy(1), KNOWN)
    assert (len(waiting), waiting.held(PLAYER[0]), waiting.held(busy(1)[0])) == (3, 2, 1)
    waiting.clear()
    assert (len(waiting), waiting.held(PLAYER[0]), waiting.take()) == (0, 0, None)
    waiting.add(b"4", PLAYER, KNOWN)
    assert waiting.take() == (b"4", PLAYER, KNOWN)


@pytest.mark.parametrize(
    ("before", "after"),
    [
        (Standing.NEWCOMER, Standing.KNOWN),
        (Standing.KNOWN, Standing.NEWCOMER),
        (Standing.UNPROVEN, Standing.KNOWN),
    ],
)
def test_an_address_keeps_its_order_when_its_standing_changes(
    before: Standing, after: Standing
) -> None:
    """A console that starts again sends a SYN and more while what it sent before still waits."""
    arrivals = Arrivals(lambda host: 0.0)
    address, other = ("192.0.2.1", 3074), ("192.0.2.2", 3074)
    arrivals.add(b"1", address, before)
    arrivals.add(b"2", address, before)
    arrivals.add(b"3", address, after)
    arrivals.add(b"other", other, after)
    taken = []
    while found := arrivals.take():
        data, _, standing = found
        taken.append((data, standing))
        arrivals.spend(standing, 0.001)
    assert [each for each in taken if each[0] != b"other"] == [
        (b"1", before),
        (b"2", before),
        (b"3", before),
    ]
    assert (b"other", after) in taken
    # With nothing of it left it is where it belongs.
    arrivals.add(b"4", address, after)
    assert arrivals.take() == (b"4", address, after)
    arrivals.add(b"5", address, before)
    arrivals.clear()
    arrivals.add(b"6", address, after)
    assert arrivals.take() == (b"6", address, after)
    assert not arrivals._waits_in
