"""The events of the Uplay overlay's web requests, and how many of them are logged."""

import logging
import re
import threading
import time
from collections.abc import Sequence
from functools import partial

from acb.formats.catalog import CatalogReward
from acb.log import EventLog, Limit, LimitByAddress, label
from acb.storage import StorageError
from acb.web.listener import WebRequest

# In 10 seconds, as anybody can cause them.
_MOST_EVENTS = 20
_MOST_FAILURES = 5
_MOST_CREDENTIALS = 5  # for each account, with a new password and without
# A name in the log ends at the first other character: a client may have escaped a `?`.
_PLAIN_NAME = re.compile(r"[\w./-]{0,100}", re.ASCII)
_PLAIN_FIELD = re.compile(r"[\w.-]{0,40}", re.ASCII)
_MOST_FIELDS = 10  # that one event names

_log = EventLog("overlay")


def _log_left_out(kind: str, count: int) -> None:
    _log.warning(
        "overlay.events_left_out",
        "{count} more {kind} left out",
        kind=kind,
        count=count,
    )


def _log_credentials_left_out(field: str, account: str, count: int) -> None:
    """The `account` is "" for many together."""
    if not account:
        _log.warning(
            "overlay.events_left_out",
            "{count} more {kind} left out, each with a new {field}",
            kind="overlay.credentials_changed",
            count=count,
            field=field,
        )
        return
    _log.warning(
        "overlay.events_left_out",
        "{count} more {kind} left out, each with a new {field}, of the Ubisoft account {account}",
        kind="overlay.credentials_changed",
        count=count,
        field=field,
        account=int(account),
    )


def _log_expected_left_out(count: int) -> None:
    _log.debug(
        "overlay.events_left_out",
        "{count} more {kind} left out, of files that are normally missing",
        kind="overlay.content_missing",
        count=count,
    )


class OverlayEvents:
    """Logs the events of one server's overlays, and counts those that are too many.

    One for all that answers an overlay, as a request for its files can be an unknown call, too. Any
    thread may use it.
    """

    def __init__(self) -> None:
        # Each has its own limit, so that a flood of one does not hide the others.
        self._menus = Limit(_MOST_EVENTS, partial(_log_left_out, "overlay.opened"))
        self._unknown_calls = Limit(_MOST_EVENTS, partial(_log_left_out, "overlay.unknown_call"))
        self._failures = Limit(_MOST_FAILURES, partial(_log_left_out, "overlay.storage_failed"))
        self._missing_files = Limit(_MOST_EVENTS, partial(_log_left_out, "overlay.content_missing"))
        self._expected_missing = Limit(_MOST_EVENTS, _log_expected_left_out)
        self._purchases = Limit(_MOST_EVENTS, partial(_log_left_out, "overlay.reward_bought"))
        self._refusals = Limit(_MOST_EVENTS, partial(_log_left_out, "overlay.refused"))
        self._profiles = Limit(_MOST_EVENTS, partial(_log_left_out, "overlay.profile_changed"))
        self._fields = Limit(_MOST_EVENTS, partial(_log_left_out, "overlay.fields_left_out"))
        self._limits = (
            self._menus,
            self._unknown_calls,
            self._failures,
            self._missing_files,
            self._expected_missing,
            self._purchases,
            self._refusals,
            self._profiles,
            self._fields,
        )
        # By the number of the account, and none for all together: who takes over an account must
        # not be able to hide it behind the changes of others, nor a new password behind new
        # addresses.
        self._passwords = LimitByAddress(
            _MOST_CREDENTIALS, partial(_log_credentials_left_out, "password")
        )
        self._emails = LimitByAddress(
            _MOST_CREDENTIALS, partial(_log_credentials_left_out, "email")
        )
        self._credentials_lock = threading.Lock()  # as each request has its own thread

    def opened(self, request: WebRequest, principal: int, reason: str) -> None:
        """For a menu. The `principal` is 0 for one without a player."""
        if _log.enabled(logging.INFO) and self._menus.allows(time.monotonic()):
            _log.info(
                "overlay.opened",
                "a Uplay overlay with the token {token_label} got its menu, player known: "
                "{player_known} ({reason})",
                token_label=label(request.token),
                player_known=principal != 0,
                reason=reason,
            )

    def unknown_call(self, request: WebRequest) -> None:
        """For a request to the service of the overlay that nothing here answers."""
        if _log.enabled(logging.WARNING) and self._unknown_calls.allows(time.monotonic()):
            _log.warning(
                "overlay.unknown_call",
                "a Uplay overlay sent an unknown {method} with {segments} parts in its path",
                method=request.method,
                segments=len([part for part in request.path.split("/") if part]),
            )

    def missing_file(self, name: str, *, expected: bool) -> None:
        """For a file below `/u/Uplay/`. One that is expected to be missing is no warning."""
        level = logging.DEBUG if expected else logging.WARNING
        limit = self._expected_missing if expected else self._missing_files
        if _log.enabled(level) and limit.allows(time.monotonic()):
            found = _PLAIN_NAME.match(name)
            _log.log(
                level,
                "overlay.content_missing",
                "a Uplay overlay asked for {file}, which is not there",
                file=(found and found[0]) or "?",
            )

    def bought(
        self, request: WebRequest, reward: CatalogReward, balance: int, account: int
    ) -> None:
        if _log.enabled(logging.INFO) and self._purchases.allows(time.monotonic()):
            _log.info(
                "overlay.reward_bought",
                "a Uplay overlay with the token {token_label} bought the reward {reward} for "
                "{price} units; the Ubisoft account {account} has {balance} left",
                token_label=label(request.token),
                reward=reward.code,
                price=reward.price,
                balance=balance,
                account=account,
            )

    def profile_changed(self, request: WebRequest, fields: Sequence[str], account: int) -> None:
        if _log.enabled(logging.INFO) and self._profiles.allows(time.monotonic()):
            _log.info(
                "overlay.profile_changed",
                "a Uplay overlay with the token {token_label} changed the profile of the Ubisoft "
                "account {account}: {fields}",
                token_label=label(request.token),
                account=account,
                fields=tuple(fields),
            )

    def credentials_changed(self, request: WebRequest, fields: Sequence[str], account: int) -> None:
        if _log.enabled(logging.WARNING) and self._may_log_credentials(fields, account):
            _log.warning(
                "overlay.credentials_changed",
                "a Uplay overlay with the token {token_label} changed what the Ubisoft account "
                "{account} is signed in to with: {fields}",
                token_label=label(request.token),
                account=account,
                fields=tuple(fields),
            )

    def fields_left_out(self, request: WebRequest, names: Sequence[str], account: int) -> None:
        """The names come from the client."""
        if _log.enabled(logging.WARNING) and self._fields.allows(time.monotonic()):
            found = [_PLAIN_FIELD.match(name) for name in names[:_MOST_FIELDS]]
            _log.warning(
                "overlay.fields_left_out",
                "a Uplay overlay with the token {token_label} sent {count} fields for the Ubisoft "
                "account {account} that are not known or cannot be read, and were not stored: "
                "{fields}",
                token_label=label(request.token),
                count=len(names),
                account=account,
                fields=tuple((each and each[0]) or "?" for each in found),
            )

    def refused(self, call: str, request: WebRequest, reason: str) -> None:
        if _log.enabled(logging.INFO) and self._refusals.allows(time.monotonic()):
            _log.info(
                "overlay.refused",
                "{call} of a Uplay overlay with the token {token_label} was refused: {reason}",
                call=call,
                token_label=label(request.token),
                reason=reason,
            )

    def storage_failed(self, call: str, error: StorageError) -> None:
        if _log.enabled(logging.ERROR) and self._failures.allows(time.monotonic()):
            _log.error(
                "overlay.storage_failed",
                "{call} of a Uplay overlay: the database cannot be used ({reason})",
                error=error,
                call=call,
                reason=str(error),
            )

    def tick(self, now: float) -> None:
        """Tells how many events were not logged, when their time is over."""
        for limit in self._limits:
            limit.tick(now)
        with self._credentials_lock:
            self._passwords.tick(now)
            self._emails.tick(now)

    def close(self) -> None:
        """Tells it at once, for a server that stops."""
        for limit in self._limits:
            limit.close()
        with self._credentials_lock:
            self._passwords.close()
            self._emails.close()

    def _may_log_credentials(self, fields: Sequence[str], account: int) -> bool:
        limit = self._passwords if "password" in fields else self._emails
        with self._credentials_lock:
            return limit.allows(str(account), time.monotonic())
