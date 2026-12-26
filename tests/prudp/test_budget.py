"""The budget of event-loop time for each address, with an explicit clock."""

import threading
from typing import Any

import pytest
from server_log import caught

from acb.prudp import Budget

HOST = "192.0.2.1"
OTHER = "192.0.2.2"


def test_a_new_address_has_the_reserve() -> None:
    budget = Budget()
    assert budget.allows(HOST, 100.0)
    budget.spend(HOST, 4.9, 100.0)
    assert budget.allows(HOST, 100.0)
    budget.spend(HOST, 0.1001, 100.0)
    assert not budget.allows(HOST, 100.0)


def test_it_refills() -> None:
    budget = Budget()
    budget.spend(HOST, 5.0, 100.0)
    # After a second 0.2 s are there again.
    budget.spend(HOST, 0.19, 101.0)
    assert budget.allows(HOST, 101.0)
    budget.spend(HOST, 0.02, 101.0)
    assert not budget.allows(HOST, 101.0)
    # However long it rests, there are never more than 5.
    budget.spend(HOST, 4.99, 10_000.0)
    assert budget.allows(HOST, 10_000.0)
    budget.spend(HOST, 0.02, 10_000.0)
    assert not budget.allows(HOST, 10_000.0)


def test_one_long_call_goes_below_zero() -> None:
    budget = Budget(reserve=0.1)
    assert budget.allows(HOST, 100.0)
    budget.spend(HOST, 1.0, 100.0)
    assert not budget.allows(HOST, 100.0)
    assert not budget.allows(HOST, 104.4)
    assert budget.allows(HOST, 104.6)


def test_addresses_do_not_share() -> None:
    budget = Budget()
    budget.spend(HOST, 50.0, 100.0)
    assert not budget.allows(HOST, 100.0)
    assert budget.allows(OTHER, 100.0)


def test_a_rested_address_is_forgotten() -> None:
    budget = Budget()
    budget.spend(HOST, 0.1, 100.0)
    budget.spend(OTHER, 1.0, 100.0)
    budget.tick(100.4)
    assert len(budget) == 2
    budget.tick(100.6)
    assert len(budget) == 1
    budget.tick(105.1)
    assert len(budget) == 0


def test_who_used_less_lately_is_told_apart() -> None:
    budget = Budget()
    assert budget.used(HOST) == budget.used(OTHER)  # nothing yet
    budget.spend(HOST, 0.3, 100.0)
    budget.spend(OTHER, 0.2, 100.0)
    assert budget.used("newcomer") < budget.used(OTHER) < budget.used(HOST)
    budget.spend(OTHER, 0.2, 100.0)
    assert budget.used(HOST) < budget.used(OTHER)
    # What was used long ago counts less.
    budget.spend(HOST, 0.2, 160.0)
    assert budget.used(OTHER) < budget.used(HOST)
    # It is remembered longer than the reserve needs, or a newcomer had no advantage over many busy
    # addresses that take turns.
    budget.tick(200.0)
    assert len(budget) == 0
    assert budget.used("newcomer") < budget.used(OTHER) < budget.used(HOST)
    budget.tick(700.0)
    assert budget.used("newcomer") == budget.used(OTHER) == budget.used(HOST)


def test_what_was_used_is_forgotten_of_those_who_used_least() -> None:
    budget = Budget()
    for number in range(20_000):
        budget.spend(f"address {number}", 0.001, 100.0 + number)
        budget.tick(100.0 + number) if number % 5 == 0 else None
        budget.spend(HOST, 0.001, 100.0 + number)
        assert len(budget._used) <= 10_000
    assert budget.used(HOST) > budget.used("address 19999") > budget.used("newcomer")


def test_who_only_asks_is_not_remembered() -> None:
    budget = Budget()
    assert budget.allows(HOST, 100.0)
    assert len(budget) == 0


def test_ten_thousand_addresses_and_one_more() -> None:
    budget = Budget()
    budget.spend(HOST, 6.0, 100.0)  # the poorest, and the first to come
    budget.spend("fullest", 0.5, 100.0)
    for number in range(9_998):
        budget.spend(f"address {number}", 1.0, 100.0)
    assert len(budget) == 10_000
    budget.spend(OTHER, 6.0, 100.0)
    assert len(budget) <= 10_000
    assert not budget.allows(HOST, 100.0)
    assert not budget.allows(OTHER, 100.0)
    # It has its whole reserve again, so it was one of those that went.
    budget.spend("fullest", 4.9, 100.0)
    assert budget.allows("fullest", 100.0)


def test_a_flood_of_new_addresses_seldom_looks_at_all(monkeypatch: pytest.MonkeyPatch) -> None:
    def looked(*args: Any, **kwargs: Any) -> list[str]:
        looks.append(None)
        return sorted(*args, **kwargs)

    looks: list[None] = []
    monkeypatch.setattr("acb.prudp.budget.sorted", looked, raising=False)
    budget = Budget()
    budget.spend(HOST, 6.0, 100.0)
    for number in range(20_000):
        budget.spend(f"address {number}", 0.0001, 100.0)
        assert len(budget) <= 10_000
    assert 2 <= len(looks) <= 22  # at both of what is remembered of an address
    assert not budget.allows(HOST, 100.0)


def test_refusals_are_counted() -> None:
    budget = Budget()
    budget.spend(HOST, 6.0, 100.0)
    for _ in range(3):
        budget.allows(HOST, 100.0)
    budget.allows(OTHER, 100.0)
    assert budget.tick(100.1) == 3
    assert budget.tick(100.2) == 0
    budget.allows(HOST, 100.3)
    assert budget.tick(100.4) == 1
    assert budget.refused == 4


def test_an_address_is_told_once_a_minute(caplog: pytest.LogCaptureFixture) -> None:
    budget = Budget()
    budget.spend(HOST, 50.0, 100.0)
    for now in (100.0, 100.1, 159.9):
        budget.allows(HOST, now)
        budget.tick(now)
    [event] = caught(caplog, "port.address_over_budget")
    assert event.who is not None
    assert event.who.address == HOST
    budget.allows(HOST, 160.1)
    assert len(caught(caplog, "port.address_over_budget")) == 2


def test_many_addresses_do_not_fill_the_log(caplog: pytest.LogCaptureFixture) -> None:
    budget = Budget()
    for number in range(8):
        budget.spend(f"192.0.2.{number}", 50.0, 100.0)
        for _ in range(10):
            budget.allows(f"192.0.2.{number}", 100.0)
    assert len(caught(caplog, "port.address_over_budget")) == 5
    budget.tick(109.9)
    assert not caught(caplog, "port.budget_events_left_out")
    budget.tick(110.1)
    [event] = caught(caplog, "port.budget_events_left_out")
    assert event.fields["count"] == 3  # addresses, not datagrams


def test_the_end_tells_what_was_left_out(caplog: pytest.LogCaptureFixture) -> None:
    budget = Budget()
    for number in range(6):
        budget.spend(f"192.0.2.{number}", 50.0, 100.0)
        budget.allows(f"192.0.2.{number}", 100.0)
    budget.close()
    [event] = caught(caplog, "port.budget_events_left_out")
    assert event.fields["count"] == 1


def test_the_share_of_the_queue_is_told_within_the_same_limit(
    caplog: pytest.LogCaptureFixture,
) -> None:
    budget = Budget()
    budget.spend(HOST, 50.0, 100.0)
    budget.allows(HOST, 100.0)
    for _ in range(3):
        budget.tell_share(HOST, 100.0)  # that it is over its budget does not hide this
    assert len(caught(caplog, "port.address_over_share")) == 1
    for number in range(10, 15):
        budget.tell_share(f"192.0.2.{number}", 100.0)
    assert len(caught(caplog, "port.address_over_share")) == 4
    budget.tick(110.1)
    [event] = caught(caplog, "port.budget_events_left_out")
    assert event.fields["count"] == 2
    budget.tell_share(HOST, 160.1)
    assert len(caught(caplog, "port.address_over_share")) == 5


def test_only_so_many_are_remembered_as_told() -> None:
    budget = Budget()
    for number in range(2000):
        budget.tell_share(f"address {number}", 100.0)
    assert len(budget._told) == 1024
    budget.tick(160.1)
    assert not budget._told


def test_refusals_on_two_threads_are_counted_right() -> None:
    def ask() -> None:
        for _ in range(20_000):
            budget.allows(HOST, 100.0)

    budget = Budget()
    budget.spend(HOST, 50.0, 100.0)
    threads = [threading.Thread(target=ask) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert budget.refused == 40_000
    assert budget.tick(100.1) == 40_000
