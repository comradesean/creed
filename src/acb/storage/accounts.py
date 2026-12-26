"""The Ubisoft accounts, and which player is signed in to which.

An account is not a player: several may use one, and each uses one at a time.
"""

import time
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass, field, fields
from typing import Any

from acb.storage.connection import Connection
from acb.storage.passwords import hash_password
from acb.storage.row_count import RowCount

# What the form does not ask for. docs/accounts.md has the reasons.
_ACTIVE = 2  # the status of an account in good standing
_AVATAR = "9"
_GENDER = "M"
_BORN = 1980 << 26 | 1 << 22 | 1 << 17  # 1 January 1980, as the wire packs it

# With a password record as ?4, only while the account still has that one.
_LINK = """INSERT INTO account_links (principal, account, linked, last_sign_in)
    SELECT ?1, account, ?3, ?3 FROM accounts
    WHERE account = ?2 AND (?4 IS NULL OR password = ?4)
    ON CONFLICT (principal) DO UPDATE SET
        linked = iif(account = excluded.account, linked, excluded.linked),
        account = excluded.account,
        last_sign_in = excluded.last_sign_in
    RETURNING principal"""


class NameTaken(Exception):
    """Another account has this username, maybe in another spelling."""


class EmailTaken(Exception):
    """Another account has this e-mail address, maybe in another spelling."""


@dataclass(frozen=True)
class NewAccount:
    """What a player fills in, without the password. The repr has nothing of it."""

    username: str = field(repr=False)
    email: str = field(repr=False)
    date_of_birth: int = field(default=0, repr=False)  # the number of the wire; 0 is none
    country_code: str = field(default="", repr=False)
    language: str = field(default="", repr=False)
    opt_in: bool = field(default=False, repr=False)
    third_party_opt_in: bool = field(default=False, repr=False)


@dataclass(frozen=True)
class Account:
    """An account without its password. The repr has nothing personal."""

    account: int
    username: str = field(repr=False)
    email: str = field(repr=False)
    status: int
    date_of_birth: int = field(repr=False)  # the number of the wire
    country_code: str = field(repr=False)
    language: str = field(repr=False)
    opt_in: bool = field(repr=False)
    third_party_opt_in: bool = field(repr=False)
    # Both names and the quote are text as the overlay's `escape` made it: a space is `%20`.
    first_name: str = field(repr=False)
    last_name: str = field(repr=False)
    gender: str = field(repr=False)
    timezone: str = field(repr=False)
    avatar: str = field(repr=False)
    quote: str = field(repr=False)
    created: int
    updated: int
    locked: bool  # it has no password, so nobody can sign in to it


_NAMES = tuple(each.name for each in fields(Account))
# `locked` is no column.
_FIELDS = ", ".join(_NAMES[:-1]) + ", password IS NULL"
# They become a part of a statement.
_EDITABLE = frozenset(
    ("email", "first_name", "last_name", "gender", "date_of_birth", "avatar", "quote")
    + ("opt_in", "third_party_opt_in")
)


def spelling_key(text: str) -> str:
    """The one spelling in which names and e-mail addresses are compared.

    It is its own key. `casefold` takes a few Greek letters apart, and NFKC makes a space of
    some characters, so both the second NFKC and the trimming at the end are needed.
    """
    folded = unicodedata.normalize("NFKC", text).casefold()
    return unicodedata.normalize("NFKC", folded).strip()


class Accounts:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection
        self._rows = RowCount(connection, "accounts", "account")

    def create(self, new: NewAccount, principal: int, record: str) -> Account:
        """Makes the account and links the player to it, both or nothing. `record` is what
        `hash_password` made of its password.

        Raises `NameTaken` or, if only that is taken, `EmailTaken`.
        """
        now = int(time.time())
        with self._connection.transaction():
            made = self._connection.execute(
                "INSERT INTO accounts (username, username_key, email, email_key, status,"
                " date_of_birth, country_code, language, opt_in, third_party_opt_in, gender,"
                " avatar, created, updated, password)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
                " ON CONFLICT DO NOTHING RETURNING account",
                (
                    new.username,
                    spelling_key(new.username),
                    new.email,
                    spelling_key(new.email),
                    _ACTIVE,
                    new.date_of_birth or _BORN,
                    new.country_code,
                    new.language,
                    new.opt_in,
                    new.third_party_opt_in,
                    _GENDER,
                    _AVATAR,
                    now,
                    now,
                    record,
                ),
            ).fetchall()
            if not made:
                raise NameTaken if self.username_taken(new.username) else EmailTaken
            [(account,)] = made
            self._link(principal, account)
            [row] = self._connection.execute(
                f"SELECT {_FIELDS} FROM accounts WHERE account = ?", (account,)
            ).fetchall()
            return _account(row)

    def of_player(self, principal: int) -> Account | None:
        """The account that the player is signed in to."""
        return self._find(
            "account = (SELECT account FROM account_links WHERE principal = ?)", principal
        )

    def record_for(self, login: str) -> tuple[int, str] | None:
        """The account with this e-mail or, if there is none, this username, and the record of its
        password. `None` if there is neither, or the account is locked."""
        account = self.by_email(login) or self.by_username(login)
        if account is None:
            return None
        [(record,)] = self._connection.execute(
            "SELECT password FROM accounts WHERE account = ?", (account.account,)
        ).fetchall()
        return None if record is None else (account.account, str(record))

    def link(self, account: int, record: str, principal: int) -> Account | None:
        """Links the player to the account, for who knew the password that `record` is from.

        `None` if the account has another record by now, or is locked: to check a password takes
        most of a second, in which it can be replaced.
        """
        return self.by_number(account) if self._link(principal, account, record) else None

    def by_number(self, account: int) -> Account | None:
        return self._find("account = ?", account)

    def by_email(self, email: str) -> Account | None:
        return self._find("email_key = ?", spelling_key(email))

    def by_username(self, username: str) -> Account | None:
        return self._find("username_key = ?", spelling_key(username))

    def username_taken(self, username: str) -> bool:
        return self.by_username(username) is not None

    def email_taken(self, email: str) -> bool:
        return self.by_email(email) is not None

    def set_password(
        self, account: int, password: str, *, sign_out: bool = False
    ) -> list[tuple[int, str]]:
        """Also unlocks a locked account. An empty password is a `ValueError`.

        Returns who was signed in to the account, as `signed_in` does. They stay so, unless
        `sign_out` ends their links.
        """
        record = hash_password(password)  # before the lock, as it takes most of a second
        with self._connection.transaction():
            self._connection.execute(
                "UPDATE accounts SET password = ?, updated = ? WHERE account = ?",
                (record, int(time.time()), account),
            )
            players = self.signed_in(account)
            if sign_out:
                self._connection.execute("DELETE FROM account_links WHERE account = ?", (account,))
        return players

    def edit(
        self,
        account: int,
        changes: Mapping[str, str | int | bool],
        password_record: str | None = None,
    ) -> None:
        """Stores all of it or nothing. `changes` has names of `Account`, and `password_record` is
        what `hash_password` made; it unlocks a locked account.

        Raises `EmailTaken`. An e-mail address in another spelling is no other address.
        """
        if unknown := changes.keys() - _EDITABLE:
            raise ValueError(f"cannot be edited: {', '.join(sorted(unknown))}")
        values = dict(changes)
        if password_record is not None:
            values["password"] = password_record
        if not values:
            return
        with self._connection.transaction():
            if "email" in values:
                email = str(values["email"])
                owner = self.by_email(email)
                if owner is not None and owner.account != account:
                    raise EmailTaken
                values["email_key"] = spelling_key(email)
            values["updated"] = int(time.time())
            columns = ", ".join(f"{name} = ?" for name in values)
            self._connection.execute(
                f"UPDATE accounts SET {columns} WHERE account = ?", (*values.values(), account)
            )

    def signed_in(self, account: int) -> list[tuple[int, str]]:
        """The number and the name of each player who is signed in to the account."""
        rows = self._connection.execute(
            "SELECT principal, name FROM account_links JOIN players USING (principal)"
            " WHERE account = ? ORDER BY principal",
            (account,),
        )
        return [(int(principal), str(name)) for principal, name in rows]

    def all(self) -> list[Account]:
        """Every account, the oldest first."""
        rows = self._connection.execute(f"SELECT {_FIELDS} FROM accounts ORDER BY account")
        return [_account(row) for row in rows]

    def count(self) -> int:
        """How many accounts there are. Only the first time that takes long with many."""
        return self._rows.read()

    def _link(self, principal: int, account: int, record: str | None = None) -> bool:
        """Whether that was done: with a `record`, not if the account has another by now."""
        values = (principal, account, int(time.time()), record)
        return bool(self._connection.execute(_LINK, values).fetchall())

    def _find(self, condition: str, value: str | int) -> Account | None:
        row = self._connection.execute(
            f"SELECT {_FIELDS} FROM accounts WHERE {condition}", (value,)
        ).fetchone()
        return None if row is None else _account(row)


def _account(row: tuple[Any, ...]) -> Account:
    values = dict(zip(_NAMES, row, strict=True))
    for name in "opt_in", "third_party_opt_in", "locked":
        values[name] = bool(values[name])
    return Account(**values)
