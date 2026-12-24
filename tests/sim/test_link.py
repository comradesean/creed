"""The network that loses, doubles and swaps."""

import asyncio
from itertools import pairwise

import pytest

from acb.sim import link as link_module
from acb.sim.link import LossyLink


def carried(link: LossyLink, count: int, *, in_time: bool = False) -> list[int]:
    """What arrives of `count` numbered datagrams that are sent at once."""

    async def run() -> list[int]:
        arrived: list[int] = []
        lane = link.lane(lambda data: arrived.append(int.from_bytes(data)))
        for number in range(count):
            lane.carry(number.to_bytes(4), in_time=in_time)
        await asyncio.sleep(3 * link_module._LONGEST_HOLD)
        return arrived

    return asyncio.run(run())


def test_a_perfect_link_changes_nothing() -> None:
    assert carried(LossyLink(0, 0, 0, seed=1), 100) == list(range(100))


def test_each_fault_comes_as_often_as_asked() -> None:
    lost = carried(LossyLink(0.2, 0, 0, seed=1), 10_000)
    assert 7_800 < len(lost) < 8_200
    assert lost == sorted(set(lost))
    doubled = carried(LossyLink(0, 0.05, 0, seed=1), 10_000)
    assert 10_400 < len(doubled) < 10_600
    assert doubled == sorted(doubled)
    swapped = carried(LossyLink(0, 0, 0.1, seed=1), 10_000)
    assert sorted(swapped) == list(range(10_000))
    behind = sum(b < a for a, b in pairwise(swapped))
    assert 800 < behind < 1_050


def test_what_happens_depends_on_the_seed_only() -> None:
    def run(seed: int) -> list[int]:
        return carried(LossyLink(0.2, 0.05, 0.1, seed), 200)

    assert run(1) == run(1) != run(2)


def test_two_lanes_do_not_share_their_luck() -> None:
    link = LossyLink(0.5, 0, 0, seed=1)
    assert carried(link, 200) != carried(link, 200)


def test_the_last_datagram_is_not_held_forever() -> None:
    assert carried(LossyLink(0, 0, 1, seed=1), 1) == [0]


def test_what_has_to_be_in_time_is_not_swapped() -> None:
    assert carried(LossyLink(0, 0, 1, seed=1), 100, in_time=True) == list(range(100))
    assert carried(LossyLink(0, 1, 1, seed=1), 2, in_time=True) == [0, 0, 1, 1]


def test_a_closed_lane_delivers_nothing_more() -> None:
    async def run() -> None:
        lane = LossyLink(0, 0, 1, seed=1).lane(arrived.append)
        lane.carry(b"a")
        lane.close()
        await asyncio.sleep(3 * link_module._LONGEST_HOLD)

    arrived: list[bytes] = []
    asyncio.run(run())
    assert arrived == []


def test_the_faults_are_counted() -> None:
    link = LossyLink(0.2, 0, 0, seed=1)
    arrived = carried(link, 100)
    assert (link.carried, link.lost) == (100, 100 - len(arrived))


@pytest.mark.parametrize("chance", [-0.1, 1.1])
def test_a_chance_is_from_0_to_1(chance: float) -> None:
    with pytest.raises(ValueError, match="from 0 to 1"):
        LossyLink(chance, 0, 0, seed=1)
