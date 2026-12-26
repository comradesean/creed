"""What a connection received becomes whole requests, whatever was lost, swapped or repeated."""

import itertools
import struct
import tracemalloc

import pytest

from acb.prudp import FRAGMENT_SIZE, MAX_REQUEST, Inbox
from acb.wire import DecodeError


def message(size: int) -> bytes:
    """A message of `size` bytes in all, whose bytes show their place."""
    body = bytes(i % 251 for i in range(size - 4))
    return struct.pack("<I", len(body)) + body


def fragments(data: bytes, first: int = 2) -> list[tuple[int, int, bytes]]:
    """Sequence, part and payload of each fragment, as the client cuts them."""
    pieces = [data[i : i + FRAGMENT_SIZE] for i in range(0, len(data), FRAGMENT_SIZE)]
    last = len(pieces) - 1
    return [(first + i, 0 if i == last else i + 1, piece) for i, piece in enumerate(pieces)]


def receive_all(inbox: Inbox, packets: list[tuple[int, int, bytes]]) -> list[bytes]:
    found = [inbox.receive(*packet) for packet in packets]
    return [data for data in found if data is not None]


def test_a_captured_request_of_two_fragments() -> None:
    """The shape of the largest request in 20260812-020939."""
    data = message(1033)
    packets = fragments(data)
    assert [(part, len(payload)) for _, part, payload in packets] == [(1, 963), (0, 70)]
    inbox = Inbox()
    assert inbox.receive(*packets[0]) is None
    assert inbox.receive(*packets[1]) == data


@pytest.mark.parametrize("order", list(itertools.permutations(range(3))))
def test_fragments_in_any_order(order: tuple[int, ...]) -> None:
    data = message(2 * FRAGMENT_SIZE + 5)
    packets = fragments(data)
    inbox = Inbox()
    results = [inbox.receive(*packets[i]) for i in order]
    assert results == [None, None, data]
    # A repeat of any of them does not bring it out again.
    assert receive_all(inbox, packets) == []


def test_a_lost_fragment_that_comes_later_completes_the_message() -> None:
    data, small = message(2 * FRAGMENT_SIZE + 5), message(20)
    first, lost, last = fragments(data)
    inbox = Inbox()
    assert receive_all(inbox, [first, last, (5, 0, small)]) == [small]
    assert inbox.receive(*lost) == data


def test_a_last_fragment_too_short_for_a_prefix() -> None:
    data = message(FRAGMENT_SIZE + 1)
    assert receive_all(Inbox(), fragments(data)) == [data]


def test_two_long_messages_mixed_with_each_other() -> None:
    one, two = message(1500), message(1600)
    a, b = fragments(one, first=2), fragments(two, first=4)
    assert receive_all(Inbox(), [a[0], b[1], b[0], a[1]]) == [two, one]


def test_a_long_message_across_the_wrap() -> None:
    data = message(2 * FRAGMENT_SIZE + 5)
    packets = [
        (sequence, part, payload)
        for sequence, (_, part, payload) in zip((65534, 65535, 1), fragments(data), strict=True)
    ]
    assert receive_all(Inbox(), [packets[2], packets[0], packets[1]]) == [data]


def test_a_whole_message_passes_a_gap() -> None:
    inbox = Inbox()
    assert inbox.receive(4, 0, message(10)) == message(10)
    assert inbox.receive(6, 0, message(30)) == message(30)  # 5 is missing
    assert inbox.receive(5, 0, message(20)) == message(20)


def test_a_prefix_alone_is_not_a_whole_message() -> None:
    assert Inbox().receive(2, 0, bytes(4)) is None


@pytest.mark.parametrize("order", [(0, 1), (1, 0)])
def test_a_request_that_ends_in_four_zero_bytes(order: tuple[int, int]) -> None:
    """Its last fragment is a prefix that says 0 and has nothing after it."""
    data = message(FRAGMENT_SIZE + 4)[:-4] + bytes(4)
    packets = fragments(data)
    inbox = Inbox()
    assert [inbox.receive(*packets[i]) for i in order] == [None, data]


@pytest.mark.parametrize("first", [2, 65535])
def test_a_last_fragment_that_looks_whole_goes_with_the_one_before_it(first: int) -> None:
    data = message(FRAGMENT_SIZE + 10)[:-10] + message(10)
    [one, last] = fragments(data)
    inbox = Inbox()
    assert inbox.receive(first, *one[1:]) is None
    assert inbox.receive(first % 65535 + 1, *last[1:]) == data


def test_a_repeat_is_recognised_across_the_wrap() -> None:
    inbox = Inbox()
    for sequence in (65535, 1):
        assert not inbox.is_repeat(sequence)
        assert not inbox.is_repeat(sequence)  # asking does not record it
        assert inbox.receive(sequence, 0, message(10)) == message(10)
    assert inbox.is_repeat(65535)
    assert inbox.is_repeat(1)
    assert inbox.receive(65535, 0, message(10)) is None


def test_the_last_128_numbers_are_remembered() -> None:
    inbox = Inbox()
    for sequence in range(1, 129):
        inbox.receive(sequence, 0, message(10))
    assert inbox.is_repeat(1)
    inbox.receive(129, 0, message(10))
    assert not inbox.is_repeat(1)
    assert inbox.is_repeat(2)


def test_a_fragment_is_forgotten_with_its_number() -> None:
    """Else it could become part of a message a whole round of numbers later."""
    data = message(1033)
    first, last = fragments(data, first=1)
    inbox = Inbox()
    inbox.receive(*first)
    for sequence in range(3, 3 + 128):
        inbox.receive(sequence, 0, message(10))
    assert inbox.receive(*last) is None


def test_a_length_of_4_billion_is_refused_without_allocating() -> None:
    payload = b"\xff" * FRAGMENT_SIZE
    tracemalloc.start()
    try:
        with pytest.raises(DecodeError):
            Inbox().receive(2, 1, payload)
        assert tracemalloc.get_traced_memory()[1] < 100_000
    finally:
        tracemalloc.stop()


def test_the_longest_message_is_taken_and_one_byte_more_is_not() -> None:
    data = message(MAX_REQUEST)
    assert receive_all(Inbox(), fragments(data)) == [data]
    with pytest.raises(DecodeError):
        Inbox().receive(*fragments(message(MAX_REQUEST + 1))[0])


def test_too_many_bytes_held_gives_everything_up() -> None:
    """Fragments whose first never comes, so that no prefix says how long they are."""
    inbox = Inbox()
    most = MAX_REQUEST // FRAGMENT_SIZE
    for i in range(most):
        assert inbox.receive(3 + i, 2 + i, bytes(FRAGMENT_SIZE)) is None
    with pytest.raises(DecodeError):
        inbox.receive(3 + most, 2 + most, bytes(FRAGMENT_SIZE))
    assert inbox.is_repeat(3 + most)
    # The next message is not touched by it.
    data = message(MAX_REQUEST)
    assert receive_all(inbox, fragments(data, first=100)) == [data]


def test_many_tiny_fragments_are_given_up() -> None:
    """Each takes far more memory than its bytes. A message has 18 fragments at most, and the client
    sends no more than 8 packets that are not acknowledged."""
    inbox = Inbox()
    for sequence in range(3, 3 + 32):
        assert inbox.receive(sequence, 5, b"") is None
    with pytest.raises(DecodeError):
        inbox.receive(35, 5, b"")
    data = message(MAX_REQUEST)
    assert receive_all(inbox, fragments(data, first=100)) == [data]


@pytest.mark.parametrize(
    "packets",
    [
        [(2, 1, message(1033)[:963]), (3, 0, bytes(71))],  # a byte too many
        [(2, 1, message(1033)[:963]), (3, 2, bytes(70))],  # all there, but not the last
    ],
    ids=["too long", "no end"],
)
def test_fragments_that_contradict_the_prefix_are_given_up(
    packets: list[tuple[int, int, bytes]],
) -> None:
    """The client was told that they arrived, so only an error can show that a call is lost."""
    inbox = Inbox()
    inbox.receive(*packets[0])
    with pytest.raises(DecodeError):
        inbox.receive(*packets[1])
    data = message(1033)
    assert receive_all(inbox, fragments(data, first=4)) == [data]
