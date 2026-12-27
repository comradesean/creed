"""The SQLite database and its schema."""

from contextlib import AbstractContextManager
from pathlib import Path

from acb.storage.accounts import Accounts
from acb.storage.connection import Connection, StorageError
from acb.storage.leaderboards import Leaderboards
from acb.storage.match_reports import MatchReports
from acb.storage.players import FIRST_PRINCIPAL, Players
from acb.storage.statistics import Statistics
from acb.storage.templar_weeks import GradeRules, TemplarWeeks
from acb.storage.units import Units

# The statements that lead from one `user_version` to the next. A release is never
# changed: a new one is added. All times are whole seconds since 1970, in UTC, and 0 is
# "not known".
_MIGRATIONS: tuple[tuple[str, ...], ...] = (
    (
        # AUTOINCREMENT: friends and sessions refer to a number, so none is used twice.
        """CREATE TABLE players (
            principal INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE
        )""",
        f"INSERT INTO sqlite_sequence (name, seq) VALUES ('players', {FIRST_PRINCIPAL - 1})",
        """CREATE TABLE statistics (
            principal INTEGER NOT NULL REFERENCES players(principal) ON DELETE CASCADE,
            statistic INTEGER NOT NULL,
            part INTEGER NOT NULL,
            value INTEGER NOT NULL,
            PRIMARY KEY (principal, statistic, part)
        ) WITHOUT ROWID""",
    ),
    (
        # The PSN account that a valid ticket proved. Its number has 64 unsigned bits, more than
        # an INTEGER holds, so it is a decimal text.
        "ALTER TABLE players ADD COLUMN psn_issuer TEXT",
        "ALTER TABLE players ADD COLUMN psn_account TEXT",
        "ALTER TABLE players ADD COLUMN first_seen INTEGER NOT NULL DEFAULT 0",
        "ALTER TABLE players ADD COLUMN last_seen INTEGER NOT NULL DEFAULT 0",
        "ALTER TABLE statistics ADD COLUMN updated INTEGER NOT NULL DEFAULT 0",
        """CREATE TABLE privileges (
            principal INTEGER NOT NULL REFERENCES players(principal) ON DELETE CASCADE,
            privilege INTEGER NOT NULL,
            granted INTEGER NOT NULL,
            PRIMARY KEY (principal, privilege)
        ) WITHOUT ROWID""",
        # Each value as it came: which of the three a property uses is not known.
        """CREATE TABLE single_player_statistics (
            principal INTEGER NOT NULL REFERENCES players(principal) ON DELETE CASCADE,
            board INTEGER NOT NULL,
            property INTEGER NOT NULL,
            value_int INTEGER NOT NULL,
            value_text TEXT NOT NULL,
            value_real REAL NOT NULL,
            type_value INTEGER NOT NULL,
            write_policy INTEGER NOT NULL,
            updated INTEGER NOT NULL,
            PRIMARY KEY (principal, board, property)
        ) WITHOUT ROWID""",
        # The Ubisoft account, which is not the player: several consoles may use one. The two
        # keys are the name and the address in the one spelling that is compared. Without a
        # password the account is locked. The date of birth is the number of the wire.
        """CREATE TABLE accounts (
            account INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL,
            username_key TEXT NOT NULL UNIQUE,
            email TEXT NOT NULL,
            email_key TEXT NOT NULL UNIQUE,
            password TEXT,
            status INTEGER NOT NULL,
            date_of_birth INTEGER NOT NULL DEFAULT 0,
            country_code TEXT NOT NULL DEFAULT '',
            language TEXT NOT NULL DEFAULT '',
            opt_in INTEGER NOT NULL DEFAULT 0,
            third_party_opt_in INTEGER NOT NULL DEFAULT 0,
            first_name TEXT NOT NULL DEFAULT '',
            last_name TEXT NOT NULL DEFAULT '',
            gender TEXT NOT NULL DEFAULT '',
            timezone TEXT NOT NULL DEFAULT '',
            avatar TEXT NOT NULL DEFAULT '',
            quote TEXT NOT NULL DEFAULT '',
            created INTEGER NOT NULL,
            updated INTEGER NOT NULL
        )""",
        """CREATE TABLE account_links (
            principal INTEGER PRIMARY KEY REFERENCES players(principal) ON DELETE CASCADE,
            account INTEGER NOT NULL REFERENCES accounts(account) ON DELETE CASCADE,
            linked INTEGER NOT NULL,
            last_sign_in INTEGER NOT NULL DEFAULT 0
        )""",
        # Every movement of units. The balance is their sum, and is kept nowhere else.
        """CREATE TABLE ledger (
            entry INTEGER PRIMARY KEY AUTOINCREMENT,
            account INTEGER NOT NULL REFERENCES accounts(account) ON DELETE CASCADE,
            at INTEGER NOT NULL,
            delta INTEGER NOT NULL,
            kind TEXT NOT NULL CHECK (kind IN ('action', 'reward', 'grant')),
            code TEXT NOT NULL DEFAULT '',
            note TEXT NOT NULL DEFAULT ''
        )""",
        """CREATE TABLE owned_rewards (
            account INTEGER NOT NULL REFERENCES accounts(account) ON DELETE CASCADE,
            code TEXT NOT NULL,
            platform TEXT NOT NULL,
            purchased INTEGER NOT NULL,
            PRIMARY KEY (account, code, platform)
        ) WITHOUT ROWID""",
        """CREATE TABLE done_actions (
            account INTEGER NOT NULL REFERENCES accounts(account) ON DELETE CASCADE,
            code TEXT NOT NULL,
            completed INTEGER NOT NULL,
            PRIMARY KEY (account, code)
        ) WITHOUT ROWID""",
        # Not only the best of a player: see `Leaderboards.submit`. `score` is a time or points, by
        # the mission: see `Leaderboards.challenge`. `friends` is only how many the client named.
        """CREATE TABLE challenge_scores (
            entry INTEGER PRIMARY KEY AUTOINCREMENT,
            principal INTEGER NOT NULL REFERENCES players(principal) ON DELETE CASCADE,
            mission INTEGER NOT NULL,
            score INTEGER NOT NULL,
            friends INTEGER NOT NULL,
            submitted INTEGER NOT NULL
        )""",
        "CREATE INDEX challenge_scores_board ON challenge_scores (mission, score)",
        # `begin` and `end` are the numbers of the wire. They and `session` have 64 unsigned
        # bits, of which the upper half is negative here. Session numbers start again with the
        # server, so `begin` is part of the key.
        """CREATE TABLE match_reports (
            principal INTEGER NOT NULL REFERENCES players(principal) ON DELETE CASCADE,
            session INTEGER NOT NULL,
            "begin" INTEGER NOT NULL,
            "end" INTEGER NOT NULL,
            host INTEGER NOT NULL,
            has_quit INTEGER NOT NULL,
            unique_player_max INTEGER NOT NULL,
            game_mode INTEGER NOT NULL,
            platform INTEGER NOT NULL,
            score INTEGER NOT NULL,
            kill_number INTEGER NOT NULL,
            updated INTEGER NOT NULL,
            PRIMARY KEY (principal, session, "begin")
        ) WITHOUT ROWID""",
    ),
    (
        # For the limit on the scores of a player. The other index would lead through those of
        # everybody. Within an index equal keys are ordered by `entry`.
        "CREATE INDEX challenge_scores_player ON challenge_scores (principal, mission)",
    ),
    (
        # What a player did in one week of version 1.05, by the statistic that the game counts it
        # in. `monday` is the day it began on, as 2026-12-28, so that a text sorts like the days.
        """CREATE TABLE templar_weeks (
            principal INTEGER NOT NULL REFERENCES players(principal) ON DELETE CASCADE,
            monday TEXT NOT NULL,
            statistic INTEGER NOT NULL,
            score INTEGER NOT NULL,
            sessions INTEGER NOT NULL,
            improved INTEGER NOT NULL,
            PRIMARY KEY (principal, monday, statistic)
        ) WITHOUT ROWID""",
        # The weeks after which the templar grades were made, and when.
        """CREATE TABLE templar_turns (
            monday TEXT PRIMARY KEY NOT NULL,
            turned INTEGER NOT NULL
        ) WITHOUT ROWID""",
    ),
)

# How every SQLite file begins, and where its `user_version` is (sqlite.org/fileformat2.html).
_MAGIC = b"SQLite format 3\0"
_VERSION = slice(60, 64)


class Database:
    """The open database. Only the thread that opened it may use it."""

    def __init__(self, path: Path | None, *, create: bool = True, wait: float = 1) -> None:
        """Opens the file, or makes it with its folders. `None` keeps everything in memory.

        Without `create` it has to be there with the schema of this version, and is neither made
        nor updated. `wait` is how many seconds each statement waits for another program's lock.
        """
        name = ":memory:" if path is None else str(path)
        try:
            if path is not None and create:
                path.parent.mkdir(parents=True, exist_ok=True)
            elif path is not None and not path.exists():
                raise StorageError("it does not exist. To make it, start the server once")
            self._connection = Connection(name, create=create, wait=wait)
            try:
                self._prepare(create)
            except BaseException:
                self._connection.close()
                raise
        except (OSError, StorageError) as error:
            raise _unusable(name, error) from None
        self.statistics = Statistics(self._connection)
        self.players = Players(self._connection, self.statistics)
        self.accounts = Accounts(self._connection)
        self.units = Units(self._connection)
        self.leaderboards = Leaderboards(self._connection)
        self.match_reports = MatchReports(self._connection)

    def _prepare(self, update: bool) -> None:
        # Read first: a newer file must not be changed at all.
        version = self._version()
        _refuse_newer(version)
        if version < len(_MIGRATIONS) and not update:
            raise StorageError(
                f"it is of an older server (schema {version}, this one knows {len(_MIGRATIONS)})."
                " To update it, start the server once"
            )
        self._connection.execute("PRAGMA foreign_keys = ON")
        if not update:
            return
        self._connection.execute("PRAGMA journal_mode = WAL")  # in memory it stays as it is
        # Each change is on the disk before the game hears of it. NORMAL would be faster, but then a
        # power cut takes what the operating system had not written by itself yet. A change costs
        # 4 ms on the PC where we measured. FULL is the usual default, but whoever builds SQLite
        # can choose another.
        self._connection.execute("PRAGMA synchronous = FULL")
        if self._version() == len(_MIGRATIONS):
            return
        with self._connection.transaction():
            # Again, as another program may have been faster.
            version = self._version()
            _refuse_newer(version)
            for statements in _MIGRATIONS[version:]:
                for statement in statements:
                    self._connection.execute(statement)
            self._connection.execute(f"PRAGMA user_version = {len(_MIGRATIONS)}")

    def _version(self) -> int:
        (version,) = self._connection.execute("PRAGMA user_version").fetchone()
        return int(version)

    def templar_weeks(self, rules: GradeRules) -> TemplarWeeks:
        """The weeks of version 1.05, with the game's rules, which the storage does not know."""
        return TemplarWeeks(self._connection, rules)

    def transaction(self) -> AbstractContextManager[None]:
        """All that the repositories write inside is kept, or none of it.

        One inside another is a part of it: only the outermost decides. So whoever catches an
        error of an inner one must not go on in the outer, or what the inner one wrote before the
        error is kept.
        """
        return self._connection.transaction()

    def close(self) -> None:
        self._connection.close()


def try_database(path: Path) -> None:
    """Raises `StorageError` for a file that `Database` would refuse. It changes and makes
    nothing: SQLite itself would put files of its own beside it. No file is no error."""
    try:
        with path.open("r+b") as file:  # as the server has to write
            start = file.read(_VERSION.stop)
        if start and not start.startswith(_MAGIC):
            raise StorageError("file is not a database")
        _refuse_newer(int.from_bytes(start[_VERSION], "big", signed=True))
    except FileNotFoundError:
        return
    except (OSError, StorageError) as error:
        raise _unusable(str(path), error) from None


def _refuse_newer(version: int) -> None:
    known = len(_MIGRATIONS)
    if version > known:
        raise StorageError(
            f"it was made by a newer server (schema {version}, this one knows {known})"
        )


def _unusable(name: str, error: Exception) -> StorageError:
    reason = (isinstance(error, OSError) and error.strerror) or str(error)
    return StorageError(f"{name} cannot be used: {reason}")
