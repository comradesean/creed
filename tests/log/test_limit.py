"""The limits on events that anybody can cause."""

import threading

from acb.log import Limit, LimitByAddress


def test_the_first_are_let_through_and_the_rest_are_counted() -> None:
    told: list[int] = []
    limit = Limit(3, told.append)
    assert [limit.allows(100.0 + n) for n in range(5)] == [True] * 3 + [False] * 2
    limit.tick(109.9)
    assert told == []
    limit.tick(110.0)
    limit.tick(110.1)
    assert told == [2]


def test_the_next_event_after_the_time_tells_too_and_begins_anew() -> None:
    told: list[int] = []
    limit = Limit(1, told.append)
    assert [limit.allows(now) for now in (0.0, 1.0, 10.0, 19.9, 20.0)] == [
        True,
        False,
        True,
        False,
        True,
    ]
    assert told == [1, 1]


def test_the_time_begins_with_the_first_event() -> None:
    limit = Limit(1, lambda count: None)
    limit.tick(5.0)
    assert limit.allows(9.0)
    assert not limit.allows(18.9)
    assert limit.allows(19.0)


def test_nothing_is_told_if_nothing_was_left_out() -> None:
    told: list[int] = []
    limit = Limit(2, told.append)
    assert limit.allows(0.0) and limit.allows(0.0)
    limit.tick(50.0)
    limit.close()
    assert told == []


def test_the_end_tells_what_was_left_out_once() -> None:
    told: list[int] = []
    limit = Limit(1, told.append)
    for _ in range(4):
        limit.allows(0.0)
    limit.close()
    limit.close()
    limit.tick(50.0)
    assert told == [3]


def test_threads_that_share_a_limit() -> None:
    told: list[int] = []
    limit = Limit(100, told.append)
    allowed: list[bool] = []

    def ask() -> None:
        allowed.extend([limit.allows(0.0) for _ in range(1000)])

    threads = [threading.Thread(target=ask) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    limit.close()
    assert (sum(allowed), told) == (100, [3900])


def test_what_did_not_happen_does_not_count() -> None:
    limit = Limit(2, lambda count: None)
    assert limit.allows(0.0)
    limit.give_back()
    assert [limit.allows(0.0) for _ in range(3)] == [True, True, False]


def test_a_tick_beside_another_thread_ends_no_new_time() -> None:
    """Between its look at the clock and the end another thread may have begun the next time."""
    told: list[int] = []
    limit = Limit(1, told.append, seconds=10.0)
    limit.allows(0.0)
    limit.allows(0.0)
    with limit._lock:
        ticking = threading.Thread(target=limit.tick, args=(10.0,))
        ticking.start()
        ticking.join(0.2)
        assert ticking.is_alive()
        limit._end = 20.0  # as the other thread does
    ticking.join()
    assert told == []


# A limit for each address


def test_each_address_has_its_own_limit() -> None:
    told: list[tuple[str, int]] = []
    limits = LimitByAddress(2, lambda address, count: told.append((address, count)))
    assert [limits.allows("a", 100.0) for _ in range(5)] == [True] * 2 + [False] * 3
    assert limits.allows("b", 105.0)
    limits.tick(109.9)
    assert (told, len(limits)) == ([], 2)
    # Told without another event, and forgotten.
    limits.tick(110.0)
    assert (told, len(limits)) == ([("a", 3)], 1)
    assert limits.allows("a", 110.0)
    limits.tick(120.0)
    assert (told, len(limits)) == ([("a", 3)], 0)


def test_the_end_tells_what_was_left_out_of_each_address() -> None:
    told: list[tuple[str, int]] = []
    limits = LimitByAddress(1, lambda address, count: told.append((address, count)), 3600)
    for address in "aabbb":
        limits.allows(address, 0.0)
    limits.close()
    limits.close()
    assert told == [("a", 1), ("b", 2)]


def test_ever_new_addresses_share_one_limit_in_the_end() -> None:
    told: list[tuple[str, int]] = []
    limits = LimitByAddress(2, lambda address, count: told.append((address, count)))
    assert limits.allows("known", 0.0)
    allowed = [limits.allows(f"address {number}", 1.0) for number in range(20_000)]
    assert len(limits) == 1000
    assert allowed == [True] * 998 + [True] * 2 + [False] * 19_000
    # The flood took nothing from who was there before it.
    assert limits.allows("known", 1.0)
    limits.tick(11.0)
    assert (told, len(limits)) == ([("", 19_000)], 0)
    assert limits.allows("address 19999", 11.0)
