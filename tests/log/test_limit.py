"""The limit on events that anybody can cause."""

import threading

from acb.log import Limit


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
