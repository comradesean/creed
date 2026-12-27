"""Puts invented results of last week into the copy of a database, for live test 5.

    python research/tools/invent_week.py FOLDER ONLINE_ID

The templar grades of version 1.05 are made from a week that is over, and one console cannot play
one. So this gives results of last week to the player ONLINE_ID and to players who do not exist,
called INVENTED_01 and so on. The player gets some of this week too, for the forecast of the
pyramid page. research/notes/live-test-5.md has the figures that the game should then show.

**It is for a test only, as nothing takes the results out again.** So it wants a folder made for
that, with a file called `THIS-IS-A-TEST` in it, and changes only `data/acb.sqlite` in there. It
refuses while the server of that folder runs.
"""

import sys
from collections.abc import Iterator, Mapping, Sequence
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path

from acb.game import ModeGroup, TemplarRules
from acb.storage import Database, StorageError
from acb.storage.connection import Connection

MARKER = "THIS-IS-A-TEST"
NAME = "INVENTED_{:02}"

_REPOSITORY = Path(__file__).resolve().parents[2]
_WEEK = timedelta(days=7)

#: The three best matches of a week for each group. A group that is missing was not played.
type Matches = Mapping[ModeGroup, tuple[int, int, int]]

# Where each group has its matches in statistic 4, whose part 1 is the number of the week.
_FIRST_PART = {ModeGroup.FREE_FOR_ALL: 2, ModeGroup.CO_OP: 5, ModeGroup.TEAM: 8}

LAST_WEEK: Matches = {
    ModeGroup.FREE_FOR_ALL: (4100, 3600, 3100),
    ModeGroup.CO_OP: (3000, 2400, 0),
    ModeGroup.TEAM: (2200, 0, 0),
}
#: Without team modes, as the page of a group without points should be locked before the grades.
THIS_WEEK: Matches = {
    ModeGroup.FREE_FOR_ALL: (1500, 1000, 0),
    ModeGroup.CO_OP: (800, 0, 0),
}


class Refused(Exception):
    """No results were written; the message says why."""


def invented_players() -> Iterator[tuple[str, Matches]]:
    """24 for free for all, of whom 20 played co-op too, and 10 team modes. All scores of a group
    differ, those of the player included."""
    for number in range(1, 25):
        matches = {ModeGroup.FREE_FOR_ALL: _matches(16_000 - 600 * number)}
        if number <= 20:
            matches[ModeGroup.CO_OP] = _matches(12_100 - 400 * number)
        if number <= 10:
            matches[ModeGroup.TEAM] = _matches(3_000 - 250 * number)
        yield NAME.format(number), matches


def _matches(score: int) -> tuple[int, int, int]:
    third = score // 3
    return score - 2 * third, third, third


def database_of(folder: Path) -> Path:
    """The database of a folder made for a test. Raises `Refused` for any other."""
    folder = folder.resolve()
    if not (folder / MARKER).is_file():
        raise Refused(f"{folder} has no file {MARKER}, so it is not a folder made for a test")
    if folder == _REPOSITORY or folder in _REPOSITORY.parents:
        raise Refused(f"{folder} holds the server itself, so it is not a folder made for a test")
    database = folder / "data" / "acb.sqlite"
    if not database.is_file():
        raise Refused(f"there is no {database}")
    # `data` could be a link to the folder of the real server, and the file one to the real file.
    if database.resolve() != database or database.stat().st_nlink > 1:
        raise Refused(f"{database} is a link to another place, and not a copy")
    return database


def check_unused(database: Path) -> None:
    """Raises `Refused` if another program has it open, such as a server."""
    with closing(Connection(str(database), create=False, wait=0)) as connection:
        try:
            # Only who is alone with a database can end its WAL mode, which `Database` begins again.
            # What a killed server left in the WAL goes into the file before (sqlite.org/wal.html).
            connection.execute("PRAGMA journal_mode = DELETE").fetchall()
        except StorageError as error:
            if "locked" not in str(error):
                raise
            raise Refused(
                f"another program has it open: {database}. Stop the server of the test first"
            ) from None


class InventedWeek:
    """What is written, all of it or nothing."""

    def __init__(self, database: Database, now: datetime) -> None:
        self._database = database
        self._now = now
        self._rules = TemplarRules()
        self._weeks = database.templar_weeks(self._rules)
        today = now.astimezone(UTC).date()
        self._this_monday = today - timedelta(today.weekday())
        self._last_monday = self._this_monday - _WEEK

    @property
    def ends(self) -> datetime:
        """When the week that contains `now` is over: last week is no longer the last one then."""
        return datetime.combine(self._this_monday + _WEEK, datetime.min.time(), UTC)

    def write(self, name: str) -> int:
        """Gives results to the player of this name and to the invented ones, whose number it
        returns."""
        players = self._database.players
        with self._database.transaction():
            principal = players.principal_of(name)
            if principal is None:
                raise Refused(
                    f'there is no player "{name}" in this database. The capitals count too'
                )
            invented = list(invented_players())
            if any(players.principal_of(each) is not None for each, _ in invented):
                raise Refused("the invented players are there already. Once is enough")
            last_turned = self._weeks.last_turned()
            if last_turned is None:
                self._weeks.begin(self._last_monday - _WEEK)
            # At its first start, version 1.05 takes last week as turned without making grades.
            elif last_turned >= self._last_monday and not self._weeks.begin_again(
                self._last_monday - _WEEK
            ):
                raise Refused(
                    "the grades after last week are made already in this database, so its results "
                    "would come too late. A new copy of the same data has them too. What helps is "
                    "a backup from before they were made"
                )
            for each, matches in invented:
                self._record(players.principal_for(each), matches, last_week=True)
            self._record(principal, LAST_WEEK, last_week=True)
            self._record(principal, THIS_WEEK, last_week=False)
        return len(invented)

    def _record(self, principal: int, matches: Matches, *, last_week: bool) -> None:
        """Stores them as if the game had sent them: see `PlayersService`."""
        monday = self._last_monday if last_week else self._this_monday
        values = {(4, 1): self._rules.week_number(monday)}
        played = 0
        for group, first in _FIRST_PART.items():
            best = matches.get(group, (0, 0, 0))
            values |= {(4, first + place): score for place, score in enumerate(best)}
            values |= _week_values(group, sum(best), sum(score > 0 for score in best))
            played += sum(score > 0 for score in best)
        total = sum(map(sum, matches.values()))
        values |= _week_values(ModeGroup.ALL, total, played)
        recorded = self._weeks.record(principal, values, self._now)
        self._database.statistics.record(principal, recorded.values)


def _week_values(group: ModeGroup, score: int, sessions: int) -> dict[tuple[int, int], int]:
    """The score of the week, its sessions, and those that made the score better: all of them."""
    statistic = group.week_statistic
    return {(statistic, 1): score, (statistic, 2): sessions, (statistic, 3): sessions}


def main(arguments: Sequence[str]) -> None:
    if len(arguments) != 2:
        sys.exit("usage: python research/tools/invent_week.py FOLDER ONLINE_ID")
    folder, name = arguments
    try:
        path = database_of(Path(folder))
        check_unused(path)
        with closing(Database(path)) as database:
            week = InventedWeek(database, datetime.now(UTC))
            number = week.write(name)
    except (Refused, StorageError) as error:
        sys.exit(f"error: {error}. No results were written")
    print(f"{number} invented players and {name} have results of last week now, in {path}")
    print(f"The grades have to be made before {week.ends.astimezone():%A %H:%M} by this PC's clock")


if __name__ == "__main__":
    main(sys.argv[1:])
