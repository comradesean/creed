"""What version 1.05 reports about each public match. Ranked and private ones should send no
report, which is inferred: see `acb.messages.virgin`. Nothing in the game reads it back."""

import time
from dataclasses import dataclass

from acb.storage.connection import Connection

# Who quits sends 0 players and the mode 4, which is Wanted, whatever was played: the game has left
# the match by then. So these two stay as the match began.
_RECORD = """INSERT INTO match_reports (principal, session, "begin", "end", host, has_quit,
        unique_player_max, game_mode, platform, score, kill_number, updated)
    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    ON CONFLICT (principal, session, "begin") DO UPDATE SET
        "end" = excluded."end",
        host = excluded.host,
        has_quit = excluded.has_quit,
        unique_player_max = iif(excluded.has_quit, unique_player_max, excluded.unique_player_max),
        game_mode = iif(excluded.has_quit, game_mode, excluded.game_mode),
        platform = excluded.platform,
        score = excluded.score,
        kill_number = excluded.kill_number,
        updated = excluded.updated"""

# Of one player. A report is looked at again only when the second one of the same match comes, so
# this is far more than is needed. 100 matches are several evenings.
_MOST_REPORTS = 100

# The one just stored comes first. Those of a clock that was ahead go before all others, or they
# would push out each new one but the last until the clock has caught up with them.
_FORGET = """DELETE FROM match_reports WHERE principal = ?1 AND (session, "begin") IN (
        SELECT session, "begin" FROM match_reports WHERE principal = ?1
        ORDER BY session = ?2 AND "begin" = ?3 DESC, updated > ?5, updated DESC, "begin" DESC
        LIMIT -1 OFFSET ?4
    )"""


@dataclass(frozen=True)
class MatchReport:
    """One report, with the numbers as they came."""

    session: int  # 64 unsigned bits, as `begin` and `end`
    begin: int
    end: int  # 0 in the report that a match begins with
    host: bool
    has_quit: bool
    unique_player_max: int
    game_mode: int
    platform: int  # always 0
    score: int
    kill_number: int


class MatchReports:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    def record(self, principal: int, report: MatchReport) -> None:
        """Keeps the report in the place of an earlier one about the same match.

        Session numbers start again with the server, so a match is known by its `begin` too. Both
        reports of each match in tests/fixtures/virgin_bodies.hex have the same.

        Only the newest `_MOST_REPORTS` of a player stay.
        """
        session, begin = _signed(report.session), _signed(report.begin)
        now = int(time.time())
        with self._connection.transaction():
            self._connection.execute(
                _RECORD,
                (
                    principal,
                    session,
                    begin,
                    _signed(report.end),
                    report.host,
                    report.has_quit,
                    report.unique_player_max,
                    report.game_mode,
                    report.platform,
                    report.score,
                    report.kill_number,
                    now,
                ),
            )
            self._connection.execute(_FORGET, (principal, session, begin, _MOST_REPORTS, now))


def _signed(number: int) -> int:
    """The same 64 bits as SQLite's INTEGER, which is signed. The Go server stored them so too."""
    return number - (1 << 64) if number >> 63 else number
