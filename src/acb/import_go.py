"""The `import-go` command: the players of the Go server's database, in a new one of this server.

The old file is the owner's only record of their players. It is copied as any other file is, and
only the copy is opened: SQLite can change a file and those beside it even to read it. The new
database has another name until it is complete, so that a half-filled one is never taken for it.
Whatever is not as expected stops the import, with nothing written.

`_TABLES` has every table that the Go server ever made (its store.go and the history of that).
"""

import hashlib
import shutil
import sqlite3
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import closing, contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from acb.admin import Say, shown, table
from acb.config import Config
from acb.formats.npticket import RPCN
from acb.messages.privileges import PrivilegeKey
from acb.own_command import own_command
from acb.startup import database_file
from acb.storage import Database, StorageError, spelling_key
from acb.storage.connection import Connection
from acb.storage.players import FIRST_PRINCIPAL

type _Row = dict[str, Any]
type _Tally = dict[int, tuple[int, ...]]

# What SQLite puts beside a database. All of them together are its contents.
_BESIDE = ("-wal", "-shm", "-journal")
# The note of the entry that the old server made of a wallet (its ubiprogress.go).
_CARRIED = "carried over from the console this account signed in from"
_NAMED = 10  # how many rows of a player the message of a stop names at most
_GUIDE = 'See "If the import stops" in docs/players-and-accounts.md'


class ImportFailed(Exception):
    """There is no new database, and the old one is as it was; the message says why, in one
    line."""


@dataclass(frozen=True)
class ImportedAccount:
    """A Ubisoft account, which is locked until it gets a password."""

    account: int
    username: str = field(repr=False)
    players: tuple[tuple[int, str], ...] = field(repr=False)  # who is signed in to it


@dataclass(frozen=True)
class ImportReport:
    """The keys are the names of the old tables."""

    counts: Mapping[str, tuple[int, int]]  # rows read, and rows written
    left_out: Mapping[str, int]
    already_there: Mapping[str, int]  # rows that the old server had moved to its newer tables
    profile: tuple[int, int] | None  # entries of an old kind of profile: taken over, and not
    accounts: tuple[ImportedAccount, ...]
    unknown_privileges: int
    next_principal: int


# What the old tables hold


@dataclass(frozen=True)
class _Kind:
    """What the values of a column are. The limits are those of the type in the Go code."""

    name: str
    type: type
    fits: Callable[[Any], bool] = lambda value: True
    may_be_null: bool = False


def _whole(lowest: int, highest: int, *, may_be_null: bool = False) -> _Kind:
    name = f"a whole number from {lowest} to {highest}"
    return _Kind(name, int, lambda value: lowest <= value <= highest, may_be_null)


def _is_unicode(text: str) -> bool:
    return not any("\ud800" <= character <= "\udfff" for character in text)


_I8 = _whole(-(1 << 7), (1 << 7) - 1)
_U8 = _whole(0, (1 << 8) - 1)
_I32 = _whole(-(1 << 31), (1 << 31) - 1)
_U32 = _whole(0, (1 << 32) - 1)
_I64 = _whole(-(1 << 63), (1 << 63) - 1)
_ID = _whole(1, (1 << 63) - 1)
_TIME = _whole(0, (1 << 62) - 1)
_BORN = _whole(0, (1 << 63) - 1)  # whatever 64 bits the client sent, if Go could store them
_UNITS = _whole(-(1 << 32) + 1, (1 << 32) - 1)
_FLAG = _whole(0, 1)
_PSN_ACCOUNT = _whole(-(1 << 63), (1 << 63) - 1, may_be_null=True)
_TEXT = _Kind("a text in UTF-8", str, _is_unicode)
_NAME = _Kind(
    "a text in UTF-8 that is not empty", str, lambda text: bool(text) and _is_unicode(text)
)
_REAL = _Kind("a number", float)
_LEDGER_KIND = _Kind("action, reward or grant", str, ("action", "reward", "grant").__contains__)


@dataclass(frozen=True)
class _Table:
    #: The columns in the old table, with the name in the new one. "" is not in it as it is.
    columns: Mapping[str, tuple[str, _Kind]]
    #: What names a row, and the order in which the rows are read.
    key: tuple[str, ...]
    #: The new table. "" if the rows only have to be in others already.
    new: str = ""
    #: What is summed up for each owner to compare the tables, in the old one and the new one.
    sums: tuple[tuple[str, str], ...] = ()
    order: str = ""  # of the rows, if not by the key
    ignored: frozenset[str] = frozenset()  # columns that are not read
    later: frozenset[str] = frozenset()  # texts that older files do not have

    @property
    def owner(self) -> tuple[str, str]:
        """The column with the player or the account, in the old table and the new one."""
        old = next(name for name in ("principal", "account", "id") if name in self.columns)
        return old, self.columns[old][0]


_PROFILE = ("first_name", "last_name", "gender", "timezone", "avatar", "quote")
_EXPERIENCE = "iif({} = 1 AND part = 1, value, 0)"

_TABLES = {
    "accounts": _Table(
        {
            "principal": ("principal", _U32),
            "online_id": ("name", _NAME),
            "np_account": ("", _PSN_ACCOUNT),
            "first_seen": ("first_seen", _TIME),
            "last_seen": ("last_seen", _TIME),
        },
        key=("principal",),
        new="players",
    ),
    "statistics": _Table(
        {
            "principal": ("principal", _U32),
            "stat": ("statistic", _U32),
            "part": ("part", _U8),
            "value": ("value", _U32),
            "updated": ("updated", _TIME),
        },
        key=("principal", "stat", "part"),
        new="statistics",
        sums=(
            ("value", "value"),
            (_EXPERIENCE.format("stat"), _EXPERIENCE.format("statistic")),
        ),
    ),
    "sp_statistics": _Table(
        {
            "principal": ("principal", _U32),
            "board": ("board", _I32),
            "property": ("property", _I8),
            "value_int": ("value_int", _I32),
            "value_text": ("value_text", _TEXT),
            "value_real": ("value_real", _REAL),
            "type_value": ("type_value", _I8),
            "write_policy": ("write_policy", _I8),
            "updated": ("updated", _TIME),
        },
        key=("principal", "board", "property"),
        new="single_player_statistics",
        sums=(("value_int", "value_int"),),
    ),
    "privileges": _Table(
        {
            "principal": ("principal", _U32),
            "id": ("privilege", _U32),
            "granted_at": ("granted", _TIME),
        },
        key=("principal", "id"),
        new="privileges",
        sums=(("id", "privilege"),),
    ),
    "ubi_accounts": _Table(
        {
            "id": ("account", _ID),
            "username": ("username", _NAME),
            "email": ("email", _TEXT),
            "status": ("status", _U32),
            "date_of_birth": ("date_of_birth", _BORN),
            "country_code": ("country_code", _TEXT),
            "language": ("language", _TEXT),
            "opt_in": ("opt_in", _FLAG),
            "third_party_opt_in": ("third_party_opt_in", _FLAG),
            "created": ("created", _TIME),
            "updated": ("updated", _TIME),
        }
        | {name: (name, _TEXT) for name in _PROFILE},
        key=("id",),
        new="accounts",
        ignored=frozenset({"username_fold", "email_fold", "password"}),
        later=frozenset(_PROFILE),
    ),
    "ubi_links": _Table(
        {
            "principal": ("principal", _U32),
            "account": ("account", _ID),
            "linked_at": ("linked", _TIME),
            "last_signin": ("last_sign_in", _TIME),
        },
        key=("principal",),
        new="account_links",
        sums=(("account", "account"),),
    ),
    "ubi_ledger": _Table(
        {
            "id": ("entry", _ID),
            "account": ("account", _ID),
            "at": ("at", _TIME),
            "delta": ("delta", _UNITS),
            "kind": ("kind", _LEDGER_KIND),
            "code": ("code", _TEXT),
            "note": ("note", _TEXT),
        },
        key=("id",),
        new="ledger",
        sums=(("delta", "delta"),),
    ),
    "ubi_owned_rewards": _Table(
        {
            "account": ("account", _ID),
            "code": ("code", _TEXT),
            "platform_code": ("platform", _TEXT),
            "purchased_at": ("purchased", _TIME),
        },
        key=("account", "code", "platform_code"),
        new="owned_rewards",
    ),
    "ubi_done_actions": _Table(
        {
            "account": ("account", _ID),
            "code": ("code", _TEXT),
            "completed_at": ("completed", _TIME),
        },
        key=("account", "code"),
        new="done_actions",
    ),
    "leaderboard_submissions": _Table(
        {
            "id": ("", _I64),
            "principal": ("principal", _U32),
            "mission": ("mission", _U32),
            "time_ms": ("score", _U32),
            "friends": ("friends", _U32),
            "submitted": ("submitted", _TIME),
        },
        key=("id",),
        new="challenge_scores",
        sums=(("time_ms", "score"), ("mission", "mission")),
        # The new server numbers them again, and the lower number wins a tie.
        order="submitted, id",
        # Copies of what `accounts` and `ubi_links` have, for a while.
        ignored=frozenset({"np_account", "ubi_account"}),
    ),
    "virgin_sessions": _Table(
        {
            "principal": ("principal", _U32),
            "session_id": ("session", _I64),
            "begin_packed": ("begin", _I64),
            "end_packed": ("end", _I64),
            "host": ("host", _FLAG),
            "has_quit": ("has_quit", _FLAG),
            "unique_player_max": ("unique_player_max", _I32),
            "game_mode": ("game_mode", _I8),
            "platform": ("platform", _I8),
            "score": ("score", _I32),
            "kill_number": ("kill_number", _I32),
            "updated": ("updated", _TIME),
        },
        key=("principal", "session_id"),
        new="match_reports",
        sums=(("score", "score"), ("kill_number", "kill_number")),
    ),
    # What the old server kept for each player before there were accounts.
    "uplay_wallet": _Table(
        {"principal": ("", _U32), "tokens": ("", _U32), "updated": ("", _TIME)},
        key=("principal",),
    ),
    "uplay_rewards": _Table(
        {
            "principal": ("", _U32),
            "code": ("", _TEXT),
            "platform_code": ("", _TEXT),
            "purchased_at": ("", _TIME),
        },
        key=("principal", "code", "platform_code"),
    ),
    "uplay_actions": _Table(
        {"principal": ("", _U32), "code": ("", _TEXT), "completed_at": ("", _TIME)},
        key=("principal", "code"),
    ),
    "progression": _Table(
        {"principal": ("", _U32), "xp": ("", _U32), "updated": ("", _TIME)},
        key=("principal",),
    ),
}
_ALLOCATOR = _Table({"id": ("", _I64), "next": ("", _U32)}, key=("id",))
_SEQUENCE = _Table({"name": ("", _TEXT), "seq": ("", _I64)}, key=("name",))
# How older versions kept what `_PROFILE` has: a row for each, by the client's name for it.
_OLD_PROFILE = _Table(
    {
        "account": ("", _ID),
        "field": ("", _TEXT),
        "value": ("", _TEXT),
        "updated": ("", _TIME),
    },
    key=("account", "field"),
)
_KEYS = {name: each.key for name, each in _TABLES.items()} | {
    "allocator": _ALLOCATOR.key,
    "sqlite_sequence": _SEQUENCE.key,
    "ubi_profile": _OLD_PROFILE.key,
}

# Who is online, whose an overlay is, and the key of the old server's own tickets. Then the players
# by address, which only older versions kept.
_LEFT_OUT = ("presence", "uplay_sessions", "server_keys", "console_players")


@dataclass(frozen=True)
class _Old:
    """All that is read from the copy, checked."""

    rows: Mapping[str, list[_Row]]  # of the `_TABLES`
    tallies: Mapping[str, _Tally]  # of those that have a new table
    left_out: Mapping[str, int]
    profile: list[_Row] | None  # `None` without the table
    next_principal: int
    highest: Mapping[str, int]  # the highest number ever given, by table


def import_go(source: Path, target: Path) -> ImportReport:
    """Makes the database `target` from the Go server's `source`. Raises `ImportFailed`."""
    _check_target(target)
    try:
        with TemporaryDirectory(prefix="import-go-") as folder:
            copy = Path(folder) / "old.sqlite"
            _copy(source, copy)
            with _reading(source):
                old = _read(copy)
        rows = _converted(old)
        profile = None if old.profile is None else _take_profile(old.profile, rows["ubi_accounts"])
        highest = {
            "players": max(old.next_principal, FIRST_PRINCIPAL) - 1,
            "accounts": old.highest.get("ubi_accounts", 0),
            "ledger": old.highest.get("ubi_ledger", 0),
        }
        target.parent.mkdir(parents=True, exist_ok=True)
        # On the same drive, so that the file only has to be renamed.
        with TemporaryDirectory(
            prefix="import-go-", dir=target.parent, ignore_cleanup_errors=True
        ) as folder:
            unfinished = Path(folder) / target.name
            counts, next_principal = _write(unfinished, rows, highest, old.tallies)
            _check_target(target)
            unfinished.rename(target)
    except StorageError as error:
        raise ImportFailed(f"the new database cannot be written: {error}") from None
    except OSError as error:
        place = f"{error.filename}: " if error.filename else ""
        raise ImportFailed(f"{place}{error.strerror or type(error).__name__}") from None
    names = {row["principal"]: row["online_id"] for row in old.rows["accounts"]}
    signed_in = defaultdict(list)
    for link in old.rows["ubi_links"]:
        signed_in[link["account"]].append((link["principal"], names[link["principal"]]))
    return ImportReport(
        counts=counts,
        left_out=old.left_out,
        already_there={name: len(old.rows[name]) for name, each in _TABLES.items() if not each.new},
        profile=profile,
        accounts=tuple(
            ImportedAccount(row["id"], row["username"], tuple(signed_in[row["id"]]))
            for row in old.rows["ubi_accounts"]
        ),
        unknown_privileges=sum(
            row["id"] not in set(PrivilegeKey) for row in old.rows["privileges"]
        ),
        next_principal=next_principal,
    )


def import_database(config: Config, source: Path, say: Say) -> None:
    """Imports into the database of the settings, and says what the owner has to know."""
    target = database_file(config)
    assert target is not None  # settings from a file, and the defaults, always have one
    report = import_go(source, target)
    rows = [("OLD TABLE", "READ", "WRITTEN")]
    rows += [(name, str(read), str(written)) for name, (read, written) in report.counts.items()]
    for line in table(rows):
        say(line)
    if report.unknown_privileges:
        say(
            f"Privileges with a number that is not known, kept as well: {report.unknown_privileges}"
        )
    say(
        "Rows that the old server had moved to these tables before: "
        f"{_listed(report.already_there)}"
    )
    if report.profile:
        taken, not_taken = report.profile
        say(
            f"Old profile entries taken over: {taken}, and not taken over: {not_taken}. Those are "
            "empty, or older than what the account has, or of a kind that is not kept."
        )
    say(f"Left out, as this server has no use for it: {_listed(report.left_out)}")
    say(f"The next new player gets the number {report.next_principal}.")
    if report.accounts:
        say(
            "Every Ubisoft account is locked, as the old passwords cannot be taken over. Whoever "
            "is signed in to one stays so and can play on, but nobody can sign in until you set a "
            f"password: {own_command('accounts set-password NUMBER', config.named)}"
        )
        accounts = [("NUMBER", "ACCOUNT", "SIGNED IN TO IT")]
        for account in report.accounts:
            players = (f"player {number} {shown(name)}" for number, name in account.players)
            number, username = str(account.account), shown(account.username)
            accounts.append((number, username, ", ".join(players) or "nobody"))
        for line in table(accounts):
            say(line)
    say(f"All of it is in {target}. The old database is as it was.")


def _listed(counts: Mapping[str, int]) -> str:
    return ", ".join(f"{name} {count}" for name, count in counts.items()) or "nothing"


# The files


def _beside(file: Path) -> list[Path]:
    """What there is of the files that SQLite puts beside this one."""
    return [each for ending in _BESIDE if (each := Path(f"{file}{ending}")).exists()]


def _check_target(target: Path) -> None:
    if target.exists():
        raise ImportFailed(
            f"{target} is there already, and an import never adds to a database or replaces one"
        )
    if beside := _beside(target):
        raise ImportFailed(
            f"there is no {target}, but {beside[0]}: a server is using that database, or did when "
            "it was moved away. Move this file to it first"
        )


def _copy(source: Path, copy: Path) -> None:
    """Copies the old database in one state: none of its files changes from before the first is
    copied until after the last."""
    if not source.exists():
        raise ImportFailed(f"{source} does not exist")
    if not source.is_file():
        raise ImportFailed(f"{source} is not a file")
    files = [source, *_beside(source)]
    copies = [Path(f"{copy}{str(file).removeprefix(str(source))}") for file in files]
    try:
        before = [_digest(each) for each in files]
        for file, its_copy in zip(files, copies, strict=True):
            shutil.copyfile(file, its_copy)
        same = [source, *_beside(source)] == files
        same = same and before == [_digest(each) for each in copies]
        same = same and before == [_digest(each) for each in files]
    except FileNotFoundError:  # SQLite deletes those beside it when the last program closes it
        same = False
    except PermissionError as error:
        # So Windows says it if another program has locked a part of a file, as SQLite does while
        # it writes.
        raise ImportFailed(
            f"{source} cannot be read ({error.strerror}). The old server may still run, and be in "
            "the middle of a write. Stop it first"
        ) from None
    if not same:
        raise ImportFailed(f"{source} changed while it was copied. Stop the old server first")


def _digest(file: Path) -> bytes:
    with file.open("rb") as opened:
        return hashlib.file_digest(opened, "sha256").digest()


# Reading


@contextmanager
def _reading(source: Path) -> Iterator[None]:
    try:
        yield
    except sqlite3.Error as error:
        # The messages of SQLite name no values. Those of Python's module might.
        reason = str(error) if hasattr(error, "sqlite_errorname") else type(error).__name__
        raise ImportFailed(f"{source} cannot be read: {reason}") from None


def _read(copy: Path) -> _Old:
    with closing(sqlite3.connect(copy, autocommit=True)) as old:
        # With this, bytes that are no valid text are found by `_is_unicode`.
        old.text_factory = lambda raw: raw.decode("utf-8", "surrogateescape")
        [(result,), *_] = old.execute("PRAGMA integrity_check(1)").fetchall()
        if result != "ok":
            raise ImportFailed("the old database is damaged, so nothing of it was imported")
        there = {
            name for (name,) in old.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        if not {"accounts", "allocator"} <= there:
            raise ImportFailed("this is not a database of the Go server")
        known = {*_TABLES, *_LEFT_OUT, "allocator", "ubi_profile"}
        for name in sorted(there - known):
            if not name.startswith("sqlite_") and (count := _count(old, name)):
                raise ImportFailed(
                    f"the table {shown(name)} is not known, and has rows: {count}. They would be "
                    "lost"
                )
        rows = {
            name: _rows(old, name, each) if name in there else [] for name, each in _TABLES.items()
        }
        _check_references(rows)
        allocator = _rows(old, "allocator", _ALLOCATOR)
        if len(allocator) != 1:
            raise ImportFailed(
                "the table allocator does not have its one row, the number of the next player. "
                "Start the old server once, which makes it"
            )
        given = _rows(old, "sqlite_sequence", _SEQUENCE) if "sqlite_sequence" in there else []
        return _Old(
            rows=rows,
            tallies={
                name: _tally(old.execute, name, each.owner[0], [sums for sums, _ in each.sums])
                for name, each in _TABLES.items()
                if each.new and name in there
            },
            left_out={name: _count(old, name) for name in _LEFT_OUT if name in there},
            profile=(
                _rows(old, "ubi_profile", _OLD_PROFILE, checked=False)
                if "ubi_profile" in there
                else None
            ),
            next_principal=allocator[0]["next"],
            highest={row["name"]: row["seq"] for row in given},
        )


def _count(old: sqlite3.Connection, name: str) -> int:
    quoted = name.replace('"', '""')
    [(count,)] = old.execute(f'SELECT count(*) FROM "{quoted}"')
    return int(count)


def _rows(old: sqlite3.Connection, name: str, each: _Table, *, checked: bool = True) -> list[_Row]:
    """The rows by the names of the old columns, with "" for the texts of later columns."""
    if not _count(old, name):
        return []
    there = {column for (column,) in old.execute("SELECT name FROM pragma_table_info(?)", (name,))}
    if missing := sorted(each.columns.keys() - each.later - there):
        raise ImportFailed(f"the table {name} has no column {missing[0]}")
    if unknown := sorted(there - each.columns.keys() - each.ignored):
        raise ImportFailed(
            f"the table {name} has a column that is not known, {shown(unknown[0])}. What is in it "
            "would be lost"
        )
    columns = [column for column in each.columns if column in there]
    found = old.execute(
        f"SELECT {', '.join(columns)} FROM {name} ORDER BY {each.order or ', '.join(each.key)}"
    ).fetchall()  # all at once: a statement that is not finished would keep the copy open
    rows = []
    for values in found:
        row = dict.fromkeys(each.columns, "") | dict(zip(columns, values, strict=True))
        for column in columns if checked else ():
            _check_value(name, each, row, column)
        rows.append(row)
    return rows


def _check_value(name: str, each: _Table, row: _Row, column: str) -> None:
    value, kind = row[column], each.columns[column][1]
    if value is None and kind.may_be_null:
        return
    if type(value) is not kind.type or not kind.fits(value):
        raise ImportFailed(f"{_named(name, row)}: {column} is not {kind.name}. {_GUIDE}")


def _named(name: str, row: _Row) -> str:
    """The row, by its key."""

    def text(value: object) -> str:
        if isinstance(value, str):
            return shown(value)
        return str(value) if isinstance(value, int) else f"of type {type(value).__name__}"

    return f"{name} ({', '.join(f'{column} {text(row[column])}' for column in _KEYS[name])})"


def _all_named(name: str, rows: list[_Row]) -> str:
    """The rows of one player. Whoever deletes them from a copy has to know of each."""
    first, *others = _KEYS[name]
    each = [
        ", ".join(f"{column} {shown(row[column])}" for column in others) for row in rows[:_NAMED]
    ]
    many = f" (the first {_NAMED} of {len(rows)})" if len(rows) > _NAMED else ""
    return f"{name} ({first} {rows[0][first]}): {'; '.join(each)}{many}"


def _check_references(rows: Mapping[str, list[_Row]]) -> None:
    """The old server had foreign keys, but not every tool that writes to its database has."""
    principals = {row["principal"] for row in rows["accounts"]}
    accounts = {row["id"] for row in rows["ubi_accounts"]}
    for name, some in rows.items():
        for row in some:
            if "principal" in row and row["principal"] not in principals:
                raise ImportFailed(f"{_named(name, row)}: there is no player {row['principal']}")
            if "account" in row and row["account"] not in accounts:
                raise ImportFailed(f"{_named(name, row)}: there is no account {row['account']}")


# From the old rows to the new ones


def _converted(old: _Old) -> dict[str, list[_Row]]:
    """The rows by the names of the old tables, with the names of the new columns."""
    _check_moved(old.rows)
    rows = {
        name: [
            {new: row[column] for column, (new, _) in each.columns.items() if new} for row in some
        ]
        for name, some in old.rows.items()
        if (each := _TABLES[name]).new
    }
    bound: dict[str, str] = {}
    for row, before in zip(rows["accounts"], old.rows["accounts"], strict=True):
        # The Go server kept the 64 bits as a signed number, and 0 for none. It could only check
        # the tickets of RPCN, and every ticket that we recorded with it is RPCN's.
        number = (before["np_account"] or 0) % (1 << 64)
        row["psn_issuer"], row["psn_account"] = (RPCN, str(number)) if number else (None, None)
        if number:
            player = f"{row['principal']} {shown(row['name'])}"
            _check_alone(bound, str(number), player, "the players", "PSN account")
    first_seen = {row["principal"]: row["first_seen"] for row in rows["accounts"]}
    for row in rows["statistics"]:
        # `Players.has_something` takes experience that is as old as the player for what everybody
        # starts with. Here it has to count, so that the owner hears of it when somebody comes
        # with a PSN account for a player who had none.
        if (row["statistic"], row["part"]) == (1, 1) and row["updated"] == first_seen[
            row["principal"]
        ]:
            row["updated"] += 1
    keys: dict[str, dict[str, str]] = {"username": {}, "email": {}}
    for row in rows["ubi_accounts"]:
        row["password"] = None
        account = f"{row['account']} {shown(row['username'])}"
        for column, what in ("username", "username"), ("email", "e-mail address"):
            key = row[f"{column}_key"] = spelling_key(row[column])
            _check_alone(keys[column], key, account, "the accounts", what)
    return rows


def _check_alone(found: dict[str, str], key: str, who: str, whose: str, what: str) -> None:
    if (other := found.setdefault(key, who)) != who:
        raise ImportFailed(
            f"{whose} {other} and {who} have the same {what}, which only one can have. {_GUIDE}"
        )


def _take_profile(entries: list[_Row], accounts: list[_Row]) -> tuple[int, int]:
    """Fills what the accounts do not have from the old kind of profile. How many entries were
    taken, and how many not. A date of birth is among those: there it is a text. Only an entry
    that is taken has to be readable."""
    columns = {name.replace("_", ""): name for name in _PROFILE}
    by_number = {row["account"]: row for row in accounts}
    taken = 0
    for entry in entries:
        account = by_number.get(entry["account"])
        column = columns.get(entry["field"].lower()) if isinstance(entry["field"], str) else None
        if account and column and entry["value"] and not account[column]:
            _check_value("ubi_profile", _OLD_PROFILE, entry, "value")
            account[column] = entry["value"]
            taken += 1
    return taken, len(entries) - taken


def _check_moved(rows: Mapping[str, list[_Row]]) -> None:
    """Whether what the oldest tables have is in the newer ones too. The old server moves it when
    it starts, and leaves it in the old ones as well."""
    account_of = {row["principal"]: row["account"] for row in rows["ubi_links"]}
    rewards = {
        (row["account"], row["code"], row["platform_code"]) for row in rows["ubi_owned_rewards"]
    }
    actions = {(row["account"], row["code"]) for row in rows["ubi_done_actions"]}
    # Each entry stands for one wallet. An account can have the players of several.
    carried = Counter(
        (row["account"], row["delta"]) for row in rows["ubi_ledger"] if row["note"] == _CARRIED
    )
    with_units = {row["account"] for row in rows["ubi_ledger"]}
    experience = {
        row["principal"]: row["value"]
        for row in rows["statistics"]
        if (row["stat"], row["part"]) == (1, 1)
    }

    def missing(name: str) -> Iterable[_Row]:
        for row in rows[name]:
            account = account_of.get(row["principal"])
            match name:
                case "uplay_rewards":
                    there = (account, row["code"], row["platform_code"]) in rewards
                case "uplay_actions":
                    there = (account, row["code"]) in actions
                case "uplay_wallet":
                    wallet = account, row["tokens"]
                    there = not row["tokens"] or carried[wallet] > 0
                    carried[wallet] -= 1
                case _:
                    there = row["xp"] <= experience.get(row["principal"], 0)
            if not there:
                yield row

    for name in "uplay_wallet", "uplay_rewards", "uplay_actions", "progression":
        by_player: dict[int, list[_Row]] = defaultdict(list)
        for row in missing(name):
            by_player[row["principal"]].append(row)
        for some in by_player.values():
            row = some[0]
            account = account_of.get(row["principal"])
            if name == "progression":
                advice = "The statistics have less experience, and the old server does not move it"
            elif account is None:
                advice = (
                    "The player is signed in to no Ubisoft account, so the old server cannot "
                    "move it"
                )
            elif name == "uplay_wallet" and account in with_units:
                advice = (
                    "The account had other units already, so the old server does not move these"
                )
            else:
                advice = "Start the old server once, which moves it, and stop it again"
            match name:
                case "uplay_wallet":
                    what = f"{_named(name, row)}, with {row['tokens']} units, is"
                case "progression":
                    what = f"{_named(name, row)}, with {row['xp']} experience, is"
                case _:
                    what = f"{_all_named(name, some)}, {'is' if len(some) == 1 else 'are'}"
            raise ImportFailed(f"{what} not in the newer tables. {advice}. {_GUIDE}")


# Writing


def _write(
    file: Path,
    rows: Mapping[str, list[_Row]],
    highest: Mapping[str, int],
    tallies: Mapping[str, _Tally],
) -> tuple[dict[str, tuple[int, int]], int]:
    """Makes the new database and compares it with the old one. How many rows of each table were
    read and written, and the number of the next new player."""
    Database(file).close()
    counts = {}
    with closing(Connection(str(file))) as new:
        new.execute("PRAGMA foreign_keys = ON")
        with new.transaction():
            for name in _parents_first(rows):
                for row in rows[name]:
                    columns = ", ".join(f'"{column}"' for column in row)
                    marks = ", ".join("?" * len(row))
                    new.execute(
                        f"INSERT INTO {_TABLES[name].new} ({columns}) VALUES ({marks})",
                        tuple(row.values()),
                    )
            for name, number in highest.items():
                _keep_highest(new, name, number)
        for name in rows:
            each = _TABLES[name]
            read = tallies.get(name, {})
            written = _tally(new.execute, each.new, each.owner[1], [sums for _, sums in each.sums])
            if read != written:
                raise ImportFailed(
                    f"the new table {each.new} differs from the old {name} after it was written"
                )
            counts[name] = _total(read), _total(written)
        [(last,)] = new.execute("SELECT seq FROM sqlite_sequence WHERE name = 'players'").fetchall()
    if beside := _beside(file):
        raise ImportFailed(f"SQLite did not finish the new database: it left {beside[0].name}")
    return counts, last + 1


def _parents_first(names: Iterable[str]) -> list[str]:
    """The others refer to the players and the accounts."""
    return sorted(names, key=lambda name: name not in ("accounts", "ubi_accounts"))


def _keep_highest(new: Connection, name: str, number: int) -> None:
    """Has the table give only numbers above this one, and above those that it holds."""
    [(last,)] = new.execute(
        "SELECT coalesce(max(seq), 0) FROM sqlite_sequence WHERE name = ?", (name,)
    ).fetchall()
    new.execute("DELETE FROM sqlite_sequence WHERE name = ?", (name,))
    new.execute("INSERT INTO sqlite_sequence (name, seq) VALUES (?, ?)", (name, max(last, number)))


def _tally(execute: Callable[[str], Any], name: str, owner: str, sums: Sequence[str]) -> _Tally:
    """How many rows each owner has, and their sums."""
    columns = ", ".join([owner, "count(*)", *(f"sum({each})" for each in sums)])
    return {row[0]: row[1:] for row in execute(f"SELECT {columns} FROM {name} GROUP BY {owner}")}


def _total(tally: _Tally) -> int:
    return sum(count for count, *_ in tally.values())
