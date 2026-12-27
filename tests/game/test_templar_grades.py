"""The weekly templar grades of version 1.05."""

import math
from collections import Counter

import pytest

from acb.game import Grade, ModeGroup, TemplarGrades, WeekResult

HIGHEST = 0xFFFFFFFF


@pytest.fixture
def grades() -> TemplarGrades:
    return TemplarGrades()


def ranked(grades: TemplarGrades, *scores: int) -> list[Grade]:
    """The grades of players with these scores, in the same order."""
    given = dict(enumerate(scores, 65536))
    made = grades.rank(given, {})
    return [made[principal] for principal in given]


def test_the_statistics_of_each_group() -> None:
    assert [(group.week_statistic, group.grade_statistic) for group in ModeGroup] == [
        (2, 3),
        (12, 13),
        (22, 23),
        (32, 33),
    ]
    assert ModeGroup.CO_OP.grade_statistic == 13
    assert ModeGroup.TEAM.grade_statistic == 23
    assert ModeGroup.ALL.grade_statistic == 33


@pytest.mark.parametrize(
    ("score", "week_score", "expected"),
    [
        (0, 0, 0),
        (1000, 0, 750),
        (750, 1000, 1562),  # a quarter is 187.5, and 188 go
        (1, 0, 1),
        (2, 0, 1),
        (HIGHEST, 0, HIGHEST - 0x40000000),
        (HIGHEST, HIGHEST, HIGHEST),
    ],
)
def test_the_next_score(grades: TemplarGrades, score: int, week_score: int, expected: int) -> None:
    assert grades.next_score(score, week_score) == expected


def test_the_quarter_is_rounded_as_in_the_game(grades: TemplarGrades) -> None:
    for score in range(200_001):
        assert grades.next_score(score, 0) == score - math.trunc(score * 0.25 + 0.5)


def test_the_same_score_every_week_comes_to_rest(grades: TemplarGrades) -> None:
    score = 0
    for _ in range(52):
        score = grades.next_score(score, 1000)
    assert score == grades.next_score(score, 1000) == 3998


@pytest.mark.parametrize(
    "expected",
    [[1], [1, 8], [1, 6, 9], [1, 5, 7, 8, 10], [1, 3, 5, 6, 7, 8, 8, 9, 10, 10]],
    ids=len,
)
def test_the_grades_of_few_players(grades: TemplarGrades, expected: list[int]) -> None:
    made = ranked(grades, *range(len(expected), 0, -1))
    assert [each.grade for each in made] == expected


def test_the_grades_of_a_hundred_players(grades: TemplarGrades) -> None:
    made = ranked(grades, *range(100, 0, -1))
    sizes = Counter(each.grade for each in made)
    assert [sizes[grade] for grade in range(1, 11)] == [2, 5, 6, 7, 8, 10, 12, 14, 16, 20]
    assert [each.position for each in made] == list(range(1, 101))
    assert all(each.in_pyramid == 100 and each.in_grade == sizes[each.grade] for each in made)
    third = made[2]  # the first of the second grade
    assert (third.grade, third.position_in_grade, third.in_grade) == (2, 1, 5)
    last = made[-1]
    assert (last.grade, last.position_in_grade, last.in_grade) == (10, 20, 20)


def test_equal_scores_share_everything(grades: TemplarGrades) -> None:
    made = ranked(grades, 500, 900, 500, 400, 500)
    places = [(each.position, each.grade, each.position_in_grade, each.in_grade) for each in made]
    # One of five is ahead of the three, which is 20 percent. Four are ahead of the last.
    shared = (2, 5, 1, 3)
    assert places == [shared, (1, 1, 1, 1), shared, (5, 10, 1, 1), shared]


def test_equal_scores_are_counted_in_the_grade(grades: TemplarGrades) -> None:
    # In a hundred, the second grade goes to those with 2 to 6 players ahead.
    made = ranked(grades, 900, 900, 800, 800, 800, 700, *range(94, 0, -1))
    assert [(each.grade, each.position_in_grade) for each in made[:7]] == [
        (1, 1),
        (1, 1),
        (2, 1),
        (2, 1),
        (2, 1),
        (2, 4),
        (2, 5),
    ]


def test_who_has_no_score_is_not_in_the_pyramid(grades: TemplarGrades) -> None:
    assert grades.rank({}, {}) == {}
    made = grades.rank({65536: 0, 65537: 10}, {65536: WeekResult(0, 3, 0)})
    assert list(made) == [65537]
    assert made[65537].in_pyramid == 1


def test_a_turn(grades: TemplarGrades) -> None:
    scores = {65536: 1000, 65537: 750, 65538: 0}
    week = {
        65537: WeekResult(score=1000, sessions=7, improved=4),
        65538: WeekResult(score=0, sessions=1, improved=0),
        65539: WeekResult(score=300, sessions=2, improved=1),
    }
    assert grades.turn(scores, week) == {
        65537: Grade(1, 1, 1, 1, 3, 1562, 7, 4),
        65536: Grade(2, 6, 1, 1, 3, 750, 0, 0),  # did not play
        65539: Grade(3, 9, 1, 1, 3, 300, 2, 1),  # had no score yet
    }


def test_all_modes_ranks_the_sums(grades: TemplarGrades) -> None:
    # Three times 2 would be 6, and a quarter of it 2. Each by itself gives 1, so the sum is 3.
    new = grades.next_score(2, 0)
    made = grades.rank({65536: 3 * new, 65537: 1}, {65536: WeekResult(9999, 5, 2)})
    assert made[65536] == Grade(1, 1, 1, 1, 2, 3, 5, 2)


def test_a_sum_stops_at_what_a_value_holds(grades: TemplarGrades) -> None:
    made = ranked(grades, 3 * HIGHEST, 2 * HIGHEST)
    assert [(each.score, each.position) for each in made] == [(HIGHEST, 1), (HIGHEST, 1)]


def test_the_order_of_the_players_does_not_matter(grades: TemplarGrades) -> None:
    scores = {65536 + number: number % 7 * 100 for number in range(30)}
    week = {65540 + number: WeekResult(number % 5 * 90, number, 1) for number in range(30)}
    backwards = grades.turn(
        dict(reversed(list(scores.items()))), dict(reversed(list(week.items())))
    )
    assert list(backwards.items()) == list(grades.turn(scores, week).items())
    assert list(grades.rank({65537: 5, 65536: 5, 65538: 9}, {})) == [65538, 65536, 65537]


def test_the_parts() -> None:
    grade = Grade(
        position=11,
        grade=2,
        position_in_grade=13,
        in_grade=14,
        in_pyramid=15,
        score=16,
        sessions=17,
        improved=18,
    )
    assert grade.parts() == {1: 11, 2: 2, 3: 13, 4: 14, 5: 15, 6: 16, 7: 17, 8: 18}
