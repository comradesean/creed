"""The Uplay units of an account, the actions that earned them and the rewards they bought.

All of it belongs to the Ubisoft account, so several players can share it.
"""

import time
from dataclasses import dataclass, field
from enum import Enum, auto

from acb.storage.connection import Connection


class Purchase(Enum):
    """What came of an attempt to buy a reward."""

    BOUGHT = auto()
    OWNED = auto()  # already before, so nothing was charged
    TOO_FEW = auto()


@dataclass(frozen=True)
class OwnedReward:
    code: str
    platform: str


@dataclass(frozen=True)
class LedgerEntry:
    """One movement of units."""

    entry: int
    at: int  # seconds since 1970
    delta: int  # below 0 for what was spent
    kind: str  # action, reward or grant
    code: str  # of the action or the reward; a grant has none
    note: str = field(repr=False)


class Units:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    def balance(self, account: int) -> int:
        """What the account can spend: the sum of the ledger, or 0 if that is below."""
        return max(self.total(account), 0)

    def total(self, account: int) -> int:
        """The sum of the ledger, which is below 0 if more was taken than there was."""
        [(total,)] = self._connection.execute(
            "SELECT coalesce(sum(delta), 0) FROM ledger WHERE account = ?", (account,)
        ).fetchall()
        return int(total)

    def entries(self, account: int, limit: int = 500, start: int = 0) -> list[LedgerEntry]:
        """At most `limit` movements after the first `start`, the newest first."""
        rows = self._connection.execute(
            "SELECT entry, at, delta, kind, code, note FROM ledger WHERE account = ?"
            " ORDER BY at DESC, entry DESC LIMIT ? OFFSET ?",
            (account, limit, start),
        )
        return [LedgerEntry(*row) for row in rows]

    def credit(self, account: int, delta: int, note: str) -> None:
        """Gives units that nothing in the game earned, or takes some if `delta` is below 0."""
        self._enter(account, delta, "grant", note=note)

    def complete(self, account: int, code: str, award: int) -> bool:
        """Pays for an action, unless that was done before. Whether it was new."""
        with self._connection.transaction():
            new = self._connection.execute(
                "INSERT INTO done_actions (account, code, completed) VALUES (?, ?, ?)"
                " ON CONFLICT DO NOTHING RETURNING code",
                (account, code, int(time.time())),
            ).fetchall()
            if new and award:
                self._enter(account, award, "action", code=code)
        return bool(new)

    def buy(self, account: int, code: str, platform: str, price: int) -> Purchase:
        """Charges for a reward and keeps it, both or nothing.

        The overlay sends a purchase again if it saw no answer, so an owned reward costs nothing.
        For whatever platform it is owned, the overlay shows it as bought.
        """
        with self._connection.transaction():
            if any(each.code == code for each in self.owned(account)):
                return Purchase.OWNED
            if self.balance(account) < price:
                return Purchase.TOO_FEW
            self.give(account, code, platform)
            if price:
                self._enter(account, -price, "reward", code=code)
        return Purchase.BOUGHT

    def give(self, account: int, code: str, platform: str) -> bool:
        """Keeps a reward that costs nothing. Whether it was new."""
        new = self._connection.execute(
            "INSERT INTO owned_rewards (account, code, platform, purchased) VALUES (?, ?, ?, ?)"
            " ON CONFLICT DO NOTHING RETURNING code",
            (account, code, platform, int(time.time())),
        ).fetchall()
        return bool(new)

    def owned(self, account: int) -> list[OwnedReward]:
        rows = self._connection.execute(
            "SELECT code, platform FROM owned_rewards WHERE account = ? ORDER BY code, platform",
            (account,),
        )
        return [OwnedReward(code, platform) for code, platform in rows]

    def completed(self, account: int) -> set[str]:
        """The codes of the actions that were paid for."""
        rows = self._connection.execute(
            "SELECT code FROM done_actions WHERE account = ?", (account,)
        )
        return {code for (code,) in rows}

    def _enter(
        self, account: int, delta: int, kind: str, *, code: str = "", note: str = ""
    ) -> None:
        self._connection.execute(
            "INSERT INTO ledger (account, at, delta, kind, code, note) VALUES (?, ?, ?, ?, ?, ?)",
            (account, int(time.time()), delta, kind, code, note),
        )
