"""What a simulated console of version 1.05 sends of its week."""

from datetime import date

import pytest

from acb.builds import v1_05
from acb.builds.all import ALL_BUILDS
from acb.sim.behaviour import Figure, Outcome, Policy, behaviour_of, without_content

SUNDAY, MONDAY = date(2026, 12, 27), date(2026, 12, 28)  # weeks 52 and 53
NEW = behaviour_of(v1_05.BUILD)


def held(**known: int) -> dict[Figure, int]:
    """What a server with these figures replies, such as `s4_1=52` for part 1 of statistic 4."""
    figures = {(query.statistic, part): 0 for query in NEW.queries for part in query.parts}
    for name, value in known.items():
        statistic, part = name.removeprefix("s").split("_")
        figures[int(statistic), int(part)] = value
    return figures


def sent(figures: dict[Figure, int], score: int, mode: int, day: date) -> dict[Figure, int]:
    result = NEW.result(NEW.held(figures, day), Outcome(100, score), mode, day)
    return {figure: value for figure, (value, _) in result.items()}


def test_every_version_has_its_behaviour() -> None:
    """By name, so that the versions in another order do not get each other's."""
    modes = {build.name: behaviour_of(build).looking.query_mode for build in ALL_BUILDS}
    assert modes == {"1.0": 1, "1.05": 3}


def test_the_twelve_statistics_in_the_order_of_the_game() -> None:
    asked = [query.statistic for query in NEW.queries]
    assert asked == [1, 10, 11, 2, 12, 22, 32, 3, 13, 23, 33, 4]


def test_what_is_added_and_what_is_replaced() -> None:
    result = NEW.result(held(), Outcome(100, 500), 4, SUNDAY)
    added = {figure for figure, (_, policy) in result.items() if policy is Policy.ADD}
    assert added == {(1, 1), (2, 2), (2, 3), (32, 2), (32, 3)}


@pytest.mark.parametrize(("mode", "week", "best"), [(4, 2, 2), (8, 12, 5), (7, 22, 8)])
def test_a_match_counts_for_the_group_of_its_mode(mode: int, week: int, best: int) -> None:
    result = sent(held(), 500, mode, SUNDAY)
    assert {statistic for statistic, _ in result} == {1, 11, week, 32, 4}
    assert [result[4, part] for part in range(1, 11)] == [
        52 if part == 1 else 500 if part == best else 0 for part in range(1, 11)
    ]


def test_a_better_match_replaces_the_lowest_of_three() -> None:
    before = held(s4_1=52, s4_2=300, s4_3=200, s4_4=400, s2_1=900, s32_1=1000)
    result = sent(before, 500, 4, SUNDAY)
    assert [result[4, part] for part in (2, 3, 4)] == [300, 500, 400]
    assert (result[2, 1], result[32, 1], result[2, 3]) == (1200, 1300, 1)


def test_after_a_match_that_is_no_better_only_the_counts_are_new() -> None:
    before = held(s4_1=52, s4_2=300, s4_3=200, s4_4=400, s2_1=900, s32_1=1000)
    result = sent(before, 200, 4, SUNDAY)
    assert (result[2, 1], result[2, 2], result[2, 3]) == (900, 1, 0)
    assert 4 not in {statistic for statistic, _ in result}


def test_another_week_begins_from_0() -> None:
    before = held(s4_1=52, s4_2=300, s2_1=300, s32_1=300, s2_2=7, s11_2=50)
    result = sent(before, 100, 4, MONDAY)
    assert (result[4, 1], result[4, 2], result[2, 1], result[32, 1]) == (53, 100, 100, 100)
    assert NEW.held(before, MONDAY)[2, 2] == 0
    assert result[11, 2] == 150  # no figure of a week


def test_without_content_only_the_content_differs() -> None:
    changed = without_content(NEW)
    assert (changed.session[0x70], changed.search[0x70]) == (0, 0)
    assert {**changed.session, 0x70: 4} == NEW.session
    assert {**changed.search, 0x70: 4} == NEW.search
