"""A whole turn: the three groups, and all modes from their new scores."""

from datetime import date

from acb.game import ModeGroup, TemplarRules, game_week

GROUPS = [group for group in ModeGroup if group is not ModeGroup.ALL]


def test_all_modes_rank_the_sums_of_the_new_scores() -> None:
    # Each quarter of 2 is rounded up to 1. Of the sum, 6, it would be 2, which leaves 4.
    scores = {group.grade_statistic: {1: 2} for group in GROUPS} | {33: {1: 9999}}
    week = {2: {2: (1, 1, 1)}, 32: {2: (1, 3, 2), 3: (0, 1, 0)}}
    made = TemplarRules().turn(scores, week)
    assert made.keys() == {3, 13, 23, 33}
    assert {principal: parts[6] for principal, parts in made[33].items()} == {1: 3, 2: 1}
    assert made[33][2] == {1: 2, 2: 8, 3: 1, 4: 1, 5: 2, 6: 1, 7: 3, 8: 2}
    # Equal scores of free for all share the first place.
    assert [made[3][principal][1] for principal in (1, 2)] == [1, 1]
    assert made[13].keys() == made[23].keys() == {1}


def test_nobody_has_a_grade_without_scores() -> None:
    assert TemplarRules().turn({}, {}) == {3: {}, 13: {}, 23: {}, 33: {}}


def test_the_number_of_a_week_is_the_games() -> None:
    day = date(2030, 1, 7)
    assert TemplarRules().week_number(day) == game_week(day) != day.isocalendar().week
