"""Replies are sent again until acknowledged, and an acknowledgement retires only its own."""

import random
import tracemalloc
from itertools import pairwise

import pytest

from acb.prudp import FRAGMENT_SIZE, Outbox, Outgoing

LATE = 0.3  # after the first time it was sent
LATEST = 3.3  # after the tenth time it was sent again


def leave(packets: list[Outgoing], now: float) -> None:
    """What the sender thread does when the packets really leave."""
    for packet in packets:
        packet.sent_at = now


def numbers(packets: list[Outgoing]) -> list[tuple[bool, int, int]]:
    return [(packet.reliable, packet.sequence, packet.part) for packet in packets]


@pytest.mark.parametrize(
    ("size", "parts"),
    [(962, [0]), (963, [0]), (964, [1, 0]), (1926, [1, 0]), (1927, [1, 2, 0])],
)
def test_parts(size: int, parts: list[int]) -> None:
    message = bytes(i % 251 for i in range(size))
    packets = Outbox().queue(message)
    assert [packet.part for packet in packets] == parts
    assert [packet.reliable for packet in packets] == [size >= 963] * len(parts)
    assert [packet.sequence for packet in packets] == list(range(1, len(parts) + 1))
    assert b"".join(packet.body for packet in packets) == message
    assert all(packet.sent_at is None and packet.attempts == 0 for packet in packets)


def test_each_kind_has_its_own_counter() -> None:
    outbox = Outbox()
    sizes = (10, 2000, 20, 963)
    packets = [packet for size in sizes for packet in outbox.queue(bytes(size))]
    assert numbers(packets) == [
        (False, 1, 0),
        (True, 1, 1),
        (True, 2, 2),
        (True, 3, 0),
        (False, 2, 0),
        (True, 4, 0),
    ]


@pytest.mark.parametrize("size", [10, 963])
def test_after_65535_comes_1(size: int) -> None:
    outbox = Outbox()
    for sequence in range(1, 65536):
        [packet] = outbox.queue(bytes(size))
        assert packet.sequence == sequence
        assert outbox.acknowledge(sequence, 0)
    assert outbox.queue(bytes(size))[0].sequence == 1


def test_fragment_256_is_numbered_0_and_the_message_goes_on() -> None:
    outbox = Outbox()
    packets = outbox.queue(bytes(258 * FRAGMENT_SIZE))
    assert [packet.part for packet in packets] == [*range(1, 256), 0, 1, 0]
    assert [packet.sequence for packet in packets] == list(range(1, 259))
    leave(packets, 0.0)
    assert outbox.acknowledge(256, 0)
    assert outbox.waiting == 257


def test_an_acknowledgement_retires_one_packet_once() -> None:
    outbox = Outbox()
    leave(outbox.queue(bytes(2000)), 0.0)
    assert outbox.acknowledge(2, 2)
    assert not outbox.acknowledge(2, 2)
    assert not outbox.acknowledge(9, 0)
    assert outbox.waiting == 2
    again, _ = outbox.due(LATE)
    assert numbers(again) == [(True, 1, 1), (True, 3, 0)]


def test_a_part_tells_a_fragment_from_a_small_reply() -> None:
    outbox = Outbox()
    [small] = outbox.queue(bytes(10))
    first, _ = outbox.queue(bytes(1000))
    assert small.sequence == first.sequence == 1
    leave([small, first], 0.0)
    assert outbox.acknowledge(1, 1)  # the fragment
    assert numbers(outbox.due(LATE)[0]) == [(False, 2, 0)]


def test_part_0_is_not_a_fragment_that_has_another_part() -> None:
    outbox = Outbox()
    outbox.queue(bytes(10))
    outbox.queue(bytes(1000))
    assert outbox.acknowledge(1, 0)  # the small reply
    assert not outbox.acknowledge(1, 0)
    assert outbox.waiting == 2


def test_an_ambiguous_acknowledgement_loses_neither() -> None:
    outbox = Outbox()
    for size in (10, 10):
        [settled] = outbox.queue(bytes(size))
        assert outbox.acknowledge(settled.sequence, 0)
    [small] = outbox.queue(bytes(10))
    first, second, last = outbox.queue(bytes(2000))
    leave([small, first, second, last], 0.0)
    assert outbox.acknowledge(1, 1)
    assert outbox.acknowledge(2, 2)
    assert (small.sequence, last.sequence, last.part) == (3, 3, 0)

    assert not outbox.acknowledge(3, 0)
    assert outbox.waiting == 2
    again, given_up = outbox.due(LATE)
    assert again == [small, last]
    assert given_up == []
    assert (small.sequence, last.sequence) == (4, 3)
    leave(again, LATE)

    # The small reply was sent only once as 3, so one of the two is the fragment's.
    assert outbox.acknowledge(3, 0)
    assert outbox.due(1.0) == ([small], [])
    assert outbox.acknowledge(4, 0)
    assert outbox.waiting == 0
    assert not outbox.acknowledge(3, 0)


def test_a_lost_small_reply_is_due_with_a_new_number() -> None:
    outbox = Outbox()
    [lost] = outbox.queue(b"reply")
    [other] = outbox.queue(b"other")
    leave([lost, other], 10.0)
    assert outbox.acknowledge(2, 0)
    assert outbox.due(10.29) == ([], [])
    assert outbox.due(10.0 + LATE) == ([lost], [])
    assert (lost.sequence, lost.body, lost.attempts, lost.sent_at) == (3, b"reply", 1, None)
    # The number is used up: the next reply does not get it too.
    assert outbox.queue(b"next")[0].sequence == 4


@pytest.mark.parametrize("sequence", [1, 2, 3])
def test_any_number_of_a_small_reply_acknowledges_it(sequence: int) -> None:
    outbox = Outbox()
    packets = outbox.queue(b"reply")
    for now, wait in ((1.0, LATE), (2.0, 2 * LATE)):
        leave(packets, now)
        packets, _ = outbox.due(now + wait)
    assert packets[0].sequence == 3
    assert outbox.acknowledge(sequence, 0)
    assert outbox.waiting == 0
    for old in (1, 2, 3):
        assert not outbox.acknowledge(old, 0)


def test_a_fragment_is_sent_again_with_the_same_number() -> None:
    outbox = Outbox()
    packets = outbox.queue(bytes(2000))
    leave(packets, 0.0)
    before = numbers(packets)
    again, _ = outbox.due(1.0)
    assert numbers(again) == before


def test_what_has_not_left_is_not_late() -> None:
    outbox = Outbox()
    first, _ = outbox.queue(bytes(1000))
    assert outbox.due(1000.0) == ([], [])
    leave([first], 0.0)
    assert outbox.due(1000.0) == ([first], [])
    # Queued a second time, and still in the sender's queue.
    assert outbox.due(2000.0) == ([], [])
    assert first.attempts == 1


def test_a_console_may_stand_still_while_it_loads() -> None:
    """One did for 3.8 s in live test 2, and acknowledged everything afterwards."""
    outbox = Outbox()
    [reply] = outbox.queue(b"reply")
    leave([reply], 0.0)
    sent = []
    for tenth in range(1, 151):
        again, given_up = outbox.due(tenth / 10)
        assert not given_up
        leave(again, tenth / 10)
        sent += [tenth / 10] * len(again)
    assert sent[0] == 0.3
    waits = [later - before for before, later in pairwise(sent)]
    assert waits == sorted(waits)  # each is as long as the one before, or longer
    assert outbox.acknowledge(1, 0)  # the first number of it, as the console received them all


@pytest.mark.parametrize("size", [10, 963])
def test_given_up_after_ten_attempts(size: int) -> None:
    outbox = Outbox()
    packets = outbox.queue(bytes(size))
    [packet] = packets
    now = 0.0
    for attempt in range(1, 11):
        leave(packets, now)
        now += LATEST
        assert outbox.due(now) == ([packet], [])
        assert packet.attempts == attempt
    leave(packets, now)
    assert outbox.due(now + LATEST - 0.1) == ([], [])  # the tenth may still be answered
    assert outbox.due(now + LATEST) == ([], [packet])
    assert outbox.waiting == 0
    assert outbox.due(now + 2 * LATEST) == ([], [])
    assert not outbox.acknowledge(packet.sequence, 0)


def small_sent_as_3_and_4(outbox: Outbox) -> Outgoing:
    """A small reply that waits, and whose numbers 3 and 4 have both left."""
    for sequence in (1, 2):
        outbox.queue(b"settled")
        assert outbox.acknowledge(sequence, 0)
    [small] = outbox.queue(b"reply")
    assert small.sequence == 3
    leave([small], 0.0)
    assert outbox.due(LATE) == ([small], [])
    assert small.sequence == 4
    leave([small], LATE)
    return small


def fragment_3(outbox: Outbox) -> Outgoing:
    """The last fragment of a long reply, alone in waiting under number 3."""
    packets = outbox.queue(bytes(2000))
    leave(packets, LATE)
    assert outbox.acknowledge(1, 1)
    assert outbox.acknowledge(2, 2)
    assert (packets[2].sequence, packets[2].part) == (3, 0)
    return packets[2]


def test_a_late_acknowledgement_of_an_old_number_does_not_retire_the_fragment() -> None:
    outbox = Outbox()
    small_sent_as_3_and_4(outbox)
    fragment = fragment_3(outbox)
    assert outbox.acknowledge(4, 0)
    assert not outbox.acknowledge(3, 0)  # may be the small reply's, overtaken on the way
    assert outbox.due(1.0) == ([fragment], [])
    assert outbox.acknowledge(3, 0)
    assert outbox.waiting == 0


def test_the_same_when_the_fragment_is_queued_after_the_small_reply_was_settled() -> None:
    outbox = Outbox()
    small_sent_as_3_and_4(outbox)
    assert outbox.acknowledge(4, 0)
    fragment_3(outbox)
    assert not outbox.acknowledge(3, 0)
    assert outbox.waiting == 1
    assert outbox.acknowledge(3, 0)
    assert outbox.waiting == 0


def test_an_acknowledgement_that_came_already_is_not_awaited_again() -> None:
    outbox = Outbox()
    small_sent_as_3_and_4(outbox)
    fragment_3(outbox)
    assert not outbox.acknowledge(3, 0)  # fits both
    assert outbox.acknowledge(4, 0)
    assert outbox.acknowledge(3, 0)
    assert outbox.waiting == 0


def test_a_late_acknowledgement_before_the_fragment_exists_is_used_up() -> None:
    outbox = Outbox()
    small_sent_as_3_and_4(outbox)
    assert outbox.acknowledge(4, 0)
    assert not outbox.acknowledge(3, 0)
    fragment_3(outbox)
    assert outbox.acknowledge(3, 0)


def test_a_given_up_small_reply_may_still_be_acknowledged_late() -> None:
    outbox = Outbox()
    [small] = outbox.queue(b"reply")
    [long] = outbox.queue(bytes(963))
    small.attempts = 10
    leave([small, long], 0.0)
    assert outbox.due(LATEST) == ([long], [small])
    assert not outbox.acknowledge(1, 0)
    assert outbox.acknowledge(1, 0)
    assert outbox.waiting == 0


def test_an_optional_packet_that_is_forgotten_leaves_the_counters_right() -> None:
    outbox = Outbox()
    [call] = outbox.queue(b"call", optional=True)
    [fragment] = outbox.queue(bytes(963))
    assert (call.optional, fragment.optional) == (True, False)
    call.attempts = 10
    leave([call, fragment], 0.0)
    assert outbox.due(LATEST) == ([fragment], [call])
    assert outbox.waiting == 1
    # Its number is used up, and it may still be acknowledged late.
    [reply] = outbox.queue(b"reply")
    assert (reply.sequence, reply.optional) == (2, False)
    assert not outbox.acknowledge(1, 0)
    assert outbox.acknowledge(1, 0)
    assert outbox.acknowledge(2, 0)
    assert outbox.waiting == 0


def test_a_long_message_cannot_be_optional() -> None:
    """A fragment that is forgotten would leave a gap, which stops the connection."""
    outbox = Outbox()
    with pytest.raises(ValueError, match="963 bytes"):
        outbox.queue(bytes(963), optional=True)
    assert outbox.waiting == 0


def test_a_second_acknowledgement_of_a_resent_fragment_does_not_retire_a_small_reply() -> None:
    outbox = Outbox()
    [fragment] = outbox.queue(bytes(963))
    leave([fragment], 0.0)
    leave(outbox.due(LATE)[0], LATE)
    assert outbox.acknowledge(1, 0)
    [small] = outbox.queue(b"reply")  # lost
    leave([small], LATE)
    assert not outbox.acknowledge(1, 0)  # may be the fragment's second
    assert outbox.due(1.0) == ([small], [])
    assert outbox.acknowledge(2, 0)
    assert outbox.waiting == 0


def test_two_acknowledgements_of_two_packets_retire_both() -> None:
    outbox = Outbox()
    leave(outbox.queue(b"reply") + outbox.queue(bytes(963)), 0.0)
    assert not outbox.acknowledge(1, 0)
    assert outbox.acknowledge(1, 0)
    assert outbox.waiting == 0


def test_a_fragment_sent_once_and_acknowledged_costs_a_small_reply_nothing() -> None:
    outbox = Outbox()
    outbox.queue(bytes(963))
    assert outbox.acknowledge(1, 0)
    outbox.queue(b"reply")
    assert outbox.acknowledge(1, 0)
    assert outbox.waiting == 0


def test_a_new_small_reply_takes_over_a_number_with_what_it_was_owed() -> None:
    outbox = Outbox()
    small_sent_as_3_and_4(outbox)
    assert outbox.acknowledge(4, 0)
    for sequence in [*range(5, 65536), 1, 2, 3]:  # 3 comes round again
        outbox.queue(b"reply")
        assert outbox.acknowledge(sequence, 0)
    fragment_3(outbox)
    assert outbox.acknowledge(3, 0)


def test_at_most_eight_per_pass_and_only_those_count_as_attempts() -> None:
    outbox = Outbox()
    packets = outbox.queue(bytes(20 * FRAGMENT_SIZE))
    leave(packets, 0.0)
    again, _ = outbox.due(1.0)
    assert again == packets[:8]
    assert [packet.attempts for packet in packets] == [1] * 8 + [0] * 12
    assert outbox.due(1.1)[0] == packets[8:16]
    assert outbox.due(1.2, limit=3)[0] == packets[16:19]


def test_giving_up_is_not_limited() -> None:
    outbox = Outbox()
    packets = outbox.queue(bytes(20 * FRAGMENT_SIZE))
    leave(packets, 0.0)
    for packet in packets[8:]:
        packet.attempts = 10
    assert outbox.due(LATEST) == (packets[:8], packets[8:])


def test_what_has_waited_longest_goes_first() -> None:
    """Else the first packets of a long reply would take every pass, and the rest none."""
    outbox = Outbox()
    packets = outbox.queue(bytes(10 * FRAGMENT_SIZE))
    leave(packets, 0.0)
    leave(outbox.due(1.0)[0], 1.0)
    again, _ = outbox.due(2.0)
    assert again == packets[8:] + packets[:6]


def test_replies_go_before_what_is_optional() -> None:
    """And each kind by how long it waited, also when an optional packet waited longest."""
    outbox = Outbox()
    calls = [packet for _ in range(9) for packet in outbox.queue(b"call", optional=True)]
    leave(calls, 0.0)
    replies = [packet for size in (10, 963, 20) for packet in outbox.queue(bytes(size))]
    for packet, now in zip(replies, (0.3, 0.1, 0.2), strict=True):
        leave([packet], now)
    in_order = [replies[1], replies[2], replies[0]]
    again, _ = outbox.due(1.0)
    assert again == in_order + calls[:5]
    assert [packet.sequence for packet in again if not packet.reliable] == list(range(12, 19))
    assert outbox.due(1.0)[0] == calls[5:]


def test_what_is_optional_and_waits_is_counted() -> None:
    outbox = Outbox()
    outbox.queue(b"reply")
    outbox.queue(b"call", optional=True)
    outbox.queue(b"call", optional=True)
    assert (outbox.waiting, outbox.optional_waiting) == (3, 2)
    assert outbox.acknowledge(2, 0)
    assert (outbox.waiting, outbox.optional_waiting) == (2, 1)


def test_a_second_long_reply_is_numbered_after_the_first_and_drops_nothing() -> None:
    outbox = Outbox()
    first = outbox.queue(bytes(2000))
    second = outbox.queue(bytes(1000))
    assert numbers(first) == [(True, 1, 1), (True, 2, 2), (True, 3, 0)]
    assert numbers(second) == [(True, 4, 1), (True, 5, 0)]
    assert outbox.waiting == 5
    leave(first + second, 0.0)
    assert outbox.due(1.0) == (first + second, [])


def test_a_repr_holds_no_contents() -> None:
    [packet] = Outbox().queue(b"testplayer1")
    assert "testplayer1" not in repr(packet)


@pytest.mark.parametrize("seed", range(200))
def test_nothing_is_retired_that_never_arrived(seed: int) -> None:
    """Both ways a tenth is lost, and the rest takes up to 0.5 s, so that much is swapped."""
    chance = random.Random(seed)
    outbox = Outbox()
    # When it gets there, whether it is an acknowledgement, and the packet as it was sent.
    on_the_way: list[tuple[float, bool, Outgoing, int]] = []
    replies = [chance.choice([10, 10, 963, 1000, 2000]) for _ in range(25)]
    packets: list[Outgoing] = []
    arrived: set[Outgoing] = set()

    def travel(now: float, is_answer: bool, packet: Outgoing, sequence: int) -> None:
        if chance.random() > 0.1:
            on_the_way.append((now + chance.uniform(0, 0.5), is_answer, packet, sequence))

    for step in range(200):
        now = step / 10
        leaving, given_up = outbox.due(now)
        assert not given_up
        if replies and chance.random() < 0.5:
            new = outbox.queue(bytes(replies.pop()))
            packets += new
            leaving += new
        leave(leaving, now)
        for packet in leaving:
            travel(now, False, packet, packet.sequence)
        there = sorted((item for item in on_the_way if item[0] <= now), key=lambda item: item[0])
        for item in there:
            on_the_way.remove(item)
            _, is_answer, packet, sequence = item
            if is_answer:
                outbox.acknowledge(sequence, packet.part)
            else:
                arrived.add(packet)
                travel(now, True, packet, sequence)
        # What is neither waiting nor given up was retired.
        assert outbox.waiting >= len(packets) - len(arrived)
    assert not replies
    assert outbox.waiting == 0
    assert arrived == set(packets)


def test_what_waits_counts_with_what_a_packet_takes_in_memory() -> None:
    outbox = Outbox()
    assert outbox.size == 0
    outbox.queue(bytes(10))
    assert outbox.size == 10 + 512
    outbox.queue(bytes(2000))  # 3 packets
    assert outbox.size == 2010 + 4 * 512
    outbox.acknowledge(1, 0)
    assert outbox.size == 2000 + 3 * 512
    for number, part in ((1, 1), (2, 2), (3, 0)):
        outbox.acknowledge(number, part)
    assert outbox.size == 0


def test_little_is_remembered_of_what_is_over() -> None:
    """One who asks and acknowledges for hours costs no more than who does it for a minute."""
    outbox = Outbox()
    tracemalloc.start()
    try:
        for size in (10, 963):
            for sequence in range(1, 65536):
                outbox.queue(bytes(size))
                assert outbox.acknowledge(sequence, 0)
        kept, _ = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert kept < 200_000


def test_an_acknowledgement_of_a_number_that_was_never_sent_is_forgotten() -> None:
    outbox = Outbox()
    for number in (1, 2, 65535, 0):
        assert not outbox.acknowledge(number, 0)
        assert not outbox.acknowledge(number, 7)
    [small] = outbox.queue(b"small")
    fragments = outbox.queue(bytes(963))
    # Number 1 is of both. The first acknowledgement may be for either, so nothing is retired.
    assert not outbox.acknowledge(1, 0)
    assert outbox.waiting == 2
    assert outbox.acknowledge(1, 0)
    assert outbox.waiting == 0
    assert small not in fragments


def test_any_number_of_acknowledgements_of_one_number_does_no_harm() -> None:
    outbox = Outbox()
    outbox.queue(b"small")
    for _ in range(1000):
        outbox.acknowledge(1, 0)
    assert outbox.waiting == 0
    [fragment] = outbox.queue(bytes(963))
    outbox.acknowledge(1, 0)
    assert fragment.sequence == 1
    assert outbox.waiting == 0
