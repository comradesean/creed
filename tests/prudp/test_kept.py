"""The limits for what waits for its acknowledgement, without packets."""

import pytest

from acb.prudp import VPort
from acb.prudp.kept import Kept
from acb.prudp.outbox import _PACKET_COST
from acb.prudp.packet import FRAGMENT_SIZE
from acb.prudp.places import Placed

KB = 1024


def one(host: int, port: int = 3074, reached: bool = True) -> Placed:
    return Placed((f"192.0.2.{host}", port), VPort(3, 15), reached)


def test_a_connection_has_its_limit() -> None:
    kept: Kept[Placed] = Kept()
    first, second = one(1), one(1, 3075)
    kept.note(first, 208 * KB - 1)
    assert not kept.full_for(first)
    kept.note(first, 220 * KB)
    assert kept.full_for(first) == 208 * KB
    assert not kept.full_for(second)
    kept.note(first, 0)
    assert not kept.full_for(first)
    assert (len(kept), kept._of, kept._by_host) == (0, {}, {})


def test_a_slow_console_has_room_for_128_kb_of_long_replies() -> None:
    """So much a console that acknowledges 2 s late has waiting, when it asks for six at once."""
    kept: Kept[Placed] = Kept()
    slow = one(1)
    packets = -(-128 * KB // FRAGMENT_SIZE) + 5  # each reply ends with a short one
    kept.note(slow, 128 * KB - 1 + packets * _PACKET_COST)
    assert not kept.full_for(slow)


def test_those_that_may_be_invented_share_one_limit() -> None:
    kept: Kept[Placed] = Kept()
    invented = [one(host, reached=False) for host in range(100)]
    for each in invented[:64]:
        assert not kept.full_for(each)
        kept.note(each, 48 * KB)
    assert kept.full_for(invented[99]) == 3 * KB * KB
    assert not kept.full_for(one(200))
    kept.note(invented[0], 47 * KB)
    assert not kept.full_for(invented[99])
    for each in invented:
        kept.note(each, 0)
    assert (kept._all_unproven, kept._unproven) == (0, {})


def test_who_goes_first(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("acb.prudp.kept._MOST_OF_ALL", 200)
    kept: Kept[Placed] = Kept()
    slow = one(1)
    kept.note(slow, 50)
    collector = [one(2, port) for port in range(4)]
    for number, each in enumerate(collector):
        kept.note(each, 20 + number)
    invented = [one(3, reached=False), one(4, reached=False)]
    kept.note(invented[0], 5)
    assert not kept.all_full()
    kept.note(invented[1], 60)
    assert kept.all_full() == 200
    order = []
    while len(kept):
        order.append(kept.first_to_go())
        kept.note(order[-1], 0)
    # Of the collector as long as it has more than the slow one at its address.
    assert order == [*invented[::-1], collector[3], collector[2], slow, collector[1], collector[0]]
