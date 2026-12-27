"""The number that the game gives a week."""

from datetime import date, timedelta

_WEDNESDAY, _THURSDAY = 2, 3  # as in date.weekday()


def game_week(day: date) -> int:
    """The number of the week that `day` is in, as version 1.05 counts it.

    This is 0x10e6e98 of the 01.05 multiplayer program. It is meant to be the ISO week, and is in
    most years. Two mistakes of the game are kept, as its clients go by its number:

    - A year that begins on a Tuesday, or on a Wednesday without being a leap year, is one behind
      from its first Monday to its last whole week. That Monday begins no new week.
    - A year with 53 weeks begins with week 2, until its first Sunday.

    From 2027 on they first show on 2030-01-07 and on 2032-01-01.
    """
    # A week belongs to the year that its Thursday is in.
    thursday = day + timedelta(_THURSDAY - day.weekday())
    if thursday.year > day.year:
        return 1
    if thursday.year < day.year:
        return 53 if _has_53_weeks(thursday.year) else 52

    new_year = date(day.year, 1, 1)
    # The weeks from Monday to Sunday that are complete with this day, and then the one begun.
    first_monday = new_year + timedelta(-new_year.weekday() % 7)
    week = max((day - first_monday).days + 1, 0) // 7
    if day.isoweekday() != 7:
        week += 1
    if _has_53_weeks(day.year):
        week += 1
    return max(week, 1)


def _has_53_weeks(year: int) -> bool:
    first = date(year, 1, 1).weekday()
    leap = date(year, 12, 31).timetuple().tm_yday == 366
    return first == _THURSDAY or (leap and first == _WEDNESDAY)
