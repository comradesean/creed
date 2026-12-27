"""The number that the game gives a week."""

from collections.abc import Iterator
from datetime import date, timedelta

import pytest

from acb.game import game_week


def days(first: date, last: date) -> Iterator[date]:
    for number in range((last - first).days + 1):
        yield first + timedelta(number)


def iso_week(day: date) -> int:
    return day.isocalendar().week


def test_it_is_the_week_of_the_calendar_until_2030() -> None:
    different = [
        day for day in days(date(2026, 12, 26), date(2030, 1, 6)) if game_week(day) != iso_week(day)
    ]
    assert different == []


@pytest.mark.parametrize(
    ("year", "first", "last", "difference"),
    [
        # The first Monday begins no new week, and the rest of the year stays one behind.
        (2030, date(2030, 1, 7), date(2030, 12, 29), -1),
        (2031, date(2031, 1, 6), date(2031, 12, 28), -1),
        # The year begins with week 2, until its first Sunday.
        (2032, date(2032, 1, 1), date(2032, 1, 3), 1),
    ],
)
def test_it_differs_from_the_calendar(year: int, first: date, last: date, difference: int) -> None:
    differences = {
        day: game_week(day) - iso_week(day)
        for day in days(date(year, 1, 1), date(year, 12, 31))
        if game_week(day) != iso_week(day)
    }
    assert differences == dict.fromkeys(days(first, last), difference)


@pytest.mark.parametrize(
    ("day", "week"),
    [
        (date(2026, 1, 1), 2),
        (date(2026, 1, 4), 1),
        (date(2026, 12, 31), 53),
        (date(2027, 1, 3), 53),  # last year began on a Thursday
        (date(2027, 1, 4), 1),
        (date(2021, 1, 1), 53),  # last year was a leap year that began on a Wednesday
        (date(2028, 1, 1), 52),
        (date(2029, 12, 31), 1),
        (date(2030, 1, 7), 1),
        (date(2030, 12, 29), 51),
        (date(2030, 12, 30), 1),
    ],
)
def test_the_turn_of_the_year(day: date, week: int) -> None:
    assert game_week(day) == week
