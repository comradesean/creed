"""Who has a place on a port and who gives way, without packets."""

import random

import pytest

from acb.prudp import Address, Standing, VPort
from acb.prudp.places import Placed, Places

PLAYER = VPort(3, 15)
TRACKING = VPort(3, 14)


def add(
    places: Places[Placed],
    number: int,
    vport: VPort = PLAYER,
    host: str = "",
    reached: bool = True,
) -> Placed:
    """One with an IP address of its own, if `host` names none."""
    one = Placed((host or f"10.0.{number >> 8}.{number & 255}", 2000 + number), vport, reached)
    places.add(one)
    return one


def limits(monkeypatch: pytest.MonkeyPatch, port: int, host: int = 128, player: int = 8) -> None:
    monkeypatch.setattr("acb.prudp.places._MOST_CONNECTIONS", port)
    monkeypatch.setattr("acb.prudp.places._MOST_OF_ONE_HOST", host)
    monkeypatch.setattr("acb.prudp.places._MOST_OF_ONE_PLAYER", player)


def all_to_go(places: Places[Placed], address: Address = ("192.0.2.1", 1)) -> list[Placed]:
    """In their order, while each is replaced by a player."""
    gone = []
    while one := places.first_to_go(address):
        assert not one.player
        places.remove(one)
        gone.append(one)
        new = add(places, 1000 + len(gone), host=address[0] if one.address[0] == address[0] else "")
        places.protect(new, 70000 + len(gone))
    return gone


def test_each_is_found_by_its_address_and_virtual_port() -> None:
    places: Places[Placed] = Places()
    one, two = add(places, 1), add(places, 1, TRACKING)
    three = add(places, 2)
    assert (len(places), list(places)) == (3, [one, two, three])
    assert places.get(one.address, TRACKING) is two
    assert places.get(three.address, TRACKING) is None
    assert list(places.at(one.address)) == [one, two]
    assert not places.at(("192.0.2.1", 1))
    assert [list(each) for each in places.by_address()] == [[one, two], [three]]
    places.remove(one)
    assert list(places) == list(places.at(one.address)) + [three] == [two, three]


def test_any_may_leave_while_one_goes_through_them() -> None:
    places: Places[Placed] = Places()
    for number in range(5):
        add(places, number)
    for one in places:
        places.remove(one)
    assert len(places) == 0
    for number in range(5):
        add(places, number)
    for [one] in places.by_address():
        places.remove(one)
    assert not places._by_address


def test_there_is_room_up_to_the_limits() -> None:
    places: Places[Placed] = Places()
    for number in range(128):
        assert places.limit_reached(("192.0.2.1", 1)) == 0
        add(places, number, host="192.0.2.1")
    assert places.limit_reached(("192.0.2.1", 1)) == 128
    for number in range(128, 2048):
        assert places.limit_reached(("192.0.2.2", 1)) == 0
        add(places, number)
    assert places.limit_reached(("192.0.2.2", 1)) == 2048
    assert places.limit_reached(("192.0.2.1", 1)) == 128


@pytest.mark.parametrize("host", ["", "192.0.2.1"])
def test_the_most_silent_goes_first(host: str, monkeypatch: pytest.MonkeyPatch) -> None:
    limits(monkeypatch, port=6, host=6)
    places: Places[Placed] = Places()
    ones = [add(places, number, host=host) for number in range(6)]
    places.called(ones[0])
    places.called(ones[3])
    places.protect(ones[4], 65536)
    places.heard(ones[1])
    # Three strangers are half of the places, and from then on the callers go first.
    assert all_to_go(places) == [ones[2], ones[0], ones[3], ones[5], ones[1]]


@pytest.mark.parametrize("host", ["", "192.0.2.1"])
def test_an_address_that_can_be_invented_goes_first(
    host: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    limits(monkeypatch, port=6, host=6)
    places: Places[Placed] = Places()
    ones = [add(places, number, host=host, reached=number % 2 == 0) for number in range(6)]
    places.called(ones[0])
    places.called(ones[1])  # a call can be invented too
    places.protect(ones[5], 65536)
    places.heard(ones[1])
    assert all_to_go(places) == [ones[3], ones[1], ones[0], ones[2], ones[4]]


def test_an_address_is_reached_while_one_of_it_is() -> None:
    places: Places[Placed] = Places()
    one, two = add(places, 1), add(places, 1, TRACKING)
    three = add(places, 2, reached=False)
    places.protect(three, 65536)  # a ticket can be shown from invented addresses too
    assert places.standing(three.address) is Standing.UNPROVEN
    places.remove(one)
    assert places.standing(one.address) is Standing.KNOWN
    places.remove(two)
    assert places.standing(one.address) is Standing.NEWCOMER


@pytest.mark.parametrize("host", ["", "192.0.2.1"])
def test_only_the_newest_of_a_player_stay(host: str, monkeypatch: pytest.MonkeyPatch) -> None:
    limits(monkeypatch, port=6, host=4, player=2)
    places: Places[Placed] = Places()
    own = [add(places, number, host=host) for number in range(4)]
    for one in own:
        places.protect(one, 65536)
    other = add(places, 5, host=host)
    places.protect(other, 65537)
    assert [each.player for each in own] == [0, 0, 65536, 65536]
    assert [each.has_called for each in own] == [True, True, False, False]
    # A packet, a call or the end of a newer one does not protect it again, but a new proof does.
    places.heard(own[1])
    places.called(own[1])
    places.remove(own[3])
    assert [each.player for each in own[:3]] == [0, 0, 65536]
    places.protect(own[0], 65536)
    places.protect(own[2], 65536)  # which makes this one the newest
    places.protect(own[1], 65536)
    assert [each.player for each in own[:3]] == [0, 65536, 65536]
    assert all_to_go(places) == [own[0]]


def test_a_call_does_not_make_a_connection_the_newest(monkeypatch: pytest.MonkeyPatch) -> None:
    limits(monkeypatch, port=6, player=2)
    places: Places[Placed] = Places()
    own = [add(places, number) for number in range(3)]
    places.protect(own[0], 65536)
    places.protect(own[1], 65536)
    places.called(own[0])
    places.protect(own[2], 65536)
    assert [each.player for each in own] == [0, 65536, 65536]


def test_who_proves_nothing_any_more_can_give_way(monkeypatch: pytest.MonkeyPatch) -> None:
    limits(monkeypatch, port=1)
    places: Places[Placed] = Places()
    one = add(places, 1)
    places.protect(one, 65536)
    assert places.first_to_go(("192.0.2.1", 1)) is None
    places.protect(one, 0)
    assert places.first_to_go(("192.0.2.1", 1)) is one


def test_against_a_list(monkeypatch: pytest.MonkeyPatch) -> None:
    """Random steps, next to the same rules in their plainest form."""
    limits(monkeypatch, port=8, host=4, player=2)
    chance = random.Random(6)
    places: Places[Placed] = Places()
    ones: list[Placed] = []  # the one that was silent longest first
    proofs: list[tuple[Placed, int]] = []  # the oldest first
    called: set[Placed] = set()

    def expected(address: Address) -> Placed | None:
        of_host = [each for each in ones if each.address[0] == address[0]]
        among, limit = (of_host, 4) if len(of_host) >= 4 else (ones, 8)
        can_go = [each for each in among if each not in dict(proofs)]
        if unreached := [each for each in can_go if not each.reached]:
            return unreached[0]
        strangers = [each for each in can_go if each not in called]
        callers = [each for each in can_go if each in called]
        first = callers if callers and len(strangers) < limit // 2 else strangers
        return first[0] if first else None

    def forget(one: Placed) -> None:
        proofs[:] = [each for each in proofs if each[0] is not one]

    refused, demoted = {4: 0, 8: 0}, 0
    for _ in range(6000):
        address = f"192.0.2.{chance.randrange(5)}", chance.randrange(8)
        vport = chance.choice((PLAYER, TRACKING))
        one = places.get(address, vport)
        assert one is next((e for e in ones if (e.address, e.vport) == (address, vport)), None)
        step = chance.choice(("remove", "unprotect", "heard", "called", *["protect"] * 8))
        if not one:
            if limit := places.limit_reached(address):
                goes = places.first_to_go(address)
                assert goes is expected(address)
                if not goes:
                    refused[limit] += 1
                    continue
                places.remove(goes)
                ones.remove(goes)
                forget(goes)
            one = Placed(address, vport, reached=chance.random() < 0.7)
            places.add(one)
            ones.append(one)
        elif step == "remove":
            places.remove(one)
            ones.remove(one)
            forget(one)
        else:
            ones.remove(one)
            ones.append(one)
            if step == "heard":
                places.heard(one)
            elif step == "called":
                places.heard(one)
                places.called(one)
                called.add(one)
            else:
                player = chance.randrange(65536, 65545) if step == "protect" else 0
                places.protect(one, player)
                forget(one)
                if player:
                    proofs.append((one, player))
                    own = [each for each, whose in proofs if whose == player]
                    if len(own) > 2:
                        demoted += 1
                        forget(own[0])
                        called.add(own[0])
                        ones.remove(own[0])
                        ones.append(own[0])
        assert {each: each.player for each in places if each.player} == dict(proofs)
        assert len(places) == len(ones) <= 8
        assert set(places._reached) == {each.address for each in ones if each.reached}
    assert min(*refused.values(), demoted) > 20, (refused, demoted)


def test_nothing_is_kept_of_who_left() -> None:
    places: Places[Placed] = Places()
    for number in range(40):
        one = add(places, number, reached=number % 5 != 0)
        if number % 2:
            places.called(one)
        if number % 3:
            places.protect(one, 65536 + number % 2)
    for one in places:
        places.remove(one)
    kept = (places._all, places._by_address, places._by_host, places._reached)
    lines = (places._unreached, places._strangers, places._callers)
    assert not any((*kept, *lines, places._players))
