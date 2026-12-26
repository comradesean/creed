"""The players and the number, the principal, that each is known by, with their privileges
and their PSN accounts."""

import time

from acb.storage.connection import Connection
from acb.storage.row_count import RowCount
from acb.storage.statistics import Statistics

#: Quazal keeps the low numbers, and the pseudo-user of telemetry is 105.
FIRST_PRINCIPAL = 65536


class Players:
    def __init__(self, connection: Connection, statistics: Statistics) -> None:
        self._connection = connection
        self._statistics = statistics
        self._rows = RowCount(connection, "players", "principal")

    def principal_for(self, name: str, *, starting_xp: int = 0) -> int:
        """The player's number. A name seen for the first time gets the next one.

        Only then is anything written, `starting_xp` too, so a known player is found also while
        the file is locked or the disk full.
        """
        principal = self.principal_of(name)
        if principal is not None:
            return principal
        now = int(time.time())
        with self._connection.transaction():
            # Again, as another program may have been faster.
            principal = self.principal_of(name)
            if principal is not None:
                return principal
            [(principal,)] = self._connection.execute(
                "INSERT INTO players (name, first_seen, last_seen) VALUES (?, ?, ?)"
                " RETURNING principal",
                (name, now, now),
            ).fetchall()
            if starting_xp:
                self._statistics.start(principal, starting_xp, now)
            return int(principal)

    def record_sign_in(self, principal: int) -> None:
        """Keeps when the player was last seen."""
        self._connection.execute(
            "UPDATE players SET last_seen = ? WHERE principal = ?", (int(time.time()), principal)
        )

    def principal_of(self, name: str) -> int | None:
        """The number of a player who has one. Unlike `principal_for` it makes nobody up."""
        found = self._connection.execute(
            "SELECT principal FROM players WHERE name = ?", (name,)
        ).fetchone()
        return None if found is None else int(found[0])

    def name_of(self, principal: int) -> str | None:
        found = self._connection.execute(
            "SELECT name FROM players WHERE principal = ?", (principal,)
        ).fetchone()
        return None if found is None else str(found[0])

    def has(self, principal: int) -> bool:
        """Whether this is the number of a player."""
        return self.name_of(principal) is not None

    def psn_account(self, principal: int) -> tuple[str, str] | None:
        """The issuer and the number of the PSN account that the player is bound to."""
        found = self._connection.execute(
            "SELECT psn_issuer, psn_account FROM players WHERE principal = ?", (principal,)
        ).fetchone()
        if found is None or found[1] is None:
            return None
        return found[0] or "", str(found[1])

    def with_psn_account(self, issuer: str, account: str) -> int | None:
        """The player who is bound to this PSN account."""
        found = self._connection.execute(
            "SELECT principal FROM players WHERE psn_issuer = ? AND psn_account = ?",
            (issuer, account),
        ).fetchone()
        return None if found is None else int(found[0])

    def has_something(self, principal: int) -> bool:
        """Whether anything is stored for the player: a Ubisoft account, statistics, scores,
        match reports or privileges. The experience that everybody starts with does not count."""
        # It is stored in the same second as the player, and a match changes the time.
        [(found,)] = self._connection.execute(
            "SELECT EXISTS (SELECT 1 FROM account_links WHERE principal = ?1)"
            " OR EXISTS (SELECT 1 FROM privileges WHERE principal = ?1)"
            " OR EXISTS (SELECT 1 FROM single_player_statistics WHERE principal = ?1)"
            " OR EXISTS (SELECT 1 FROM challenge_scores WHERE principal = ?1)"
            " OR EXISTS (SELECT 1 FROM match_reports WHERE principal = ?1)"
            " OR EXISTS (SELECT 1 FROM statistics JOIN players USING (principal)"
            " WHERE principal = ?1 AND NOT (statistic = 1 AND part = 1 AND updated = first_seen))",
            (principal,),
        ).fetchall()
        return bool(found)

    def bind(self, principal: int, issuer: str, account: str) -> bool:
        """Binds the player to a PSN account for good. Whether that was done: not for one who is
        bound already, or is no player, and not if another player has the account."""
        # One statement, so that no other program can come in between.
        done = self._connection.execute(
            "UPDATE players SET psn_issuer = ?1, psn_account = ?2"
            " WHERE principal = ?3 AND psn_account IS NULL AND NOT EXISTS"
            " (SELECT 1 FROM players WHERE psn_issuer = ?1 AND psn_account = ?2)"
            " RETURNING principal",
            (issuer, account, principal),
        ).fetchall()
        return bool(done)

    def release(self, principal: int) -> str | None:
        """Ends the binding to a PSN account, so that the next valid ticket makes a new one. The
        issuer of the account, or `None` if the player was not bound."""
        with self._connection.transaction():
            bound = self.psn_account(principal)
            if bound is None:
                return None
            self._connection.execute(
                "UPDATE players SET psn_issuer = NULL, psn_account = NULL WHERE principal = ?",
                (principal,),
            )
        return bound[0]

    def privileges(self, principal: int) -> list[int]:
        """The numbers of what the player was granted, the lowest first."""
        rows = self._connection.execute(
            "SELECT privilege FROM privileges WHERE principal = ? ORDER BY privilege", (principal,)
        )
        return [int(privilege) for (privilege,) in rows]

    def grant(self, principal: int, privilege: int) -> bool:
        """Whether the player did not have it before."""
        new = self._connection.execute(
            "INSERT INTO privileges (principal, privilege, granted) VALUES (?, ?, ?)"
            " ON CONFLICT DO NOTHING RETURNING privilege",
            (principal, privilege, int(time.time())),
        ).fetchall()
        return bool(new)

    def all(self) -> list[tuple[int, str]]:
        """The number and the name of every player, the lowest number first."""
        rows = self._connection.execute("SELECT principal, name FROM players ORDER BY principal")
        return [(int(principal), str(name)) for principal, name in rows]

    def count(self) -> int:
        """How many players there are. Only the first time that takes long with many."""
        return self._rows.read()
