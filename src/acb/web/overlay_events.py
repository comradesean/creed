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


# For the whole program, as a request for the overlay's files can be an unknown call, too. Each
# has its own limit, so that a flood of one does not hide the others.
_menus = Limit(_MOST_EVENTS, partial(_log_left_out, "overlay.opened"))
_unknown_calls = Limit(_MOST_EVENTS, partial(_log_left_out, "overlay.unknown_call"))
_failures = Limit(_MOST_FAILURES, partial(_log_left_out, "overlay.storage_failed"))
_missing_files = Limit(_MOST_EVENTS, partial(_log_left_out, "overlay.content_missing"))
_expected_missing = Limit(_MOST_EVENTS, _log_expected_left_out)
_purchases = Limit(_MOST_EVENTS, partial(_log_left_out, "overlay.reward_bought"))
_refusals = Limit(_MOST_EVENTS, partial(_log_left_out, "overlay.refused"))
_profiles = Limit(_MOST_EVENTS, partial(_log_left_out, "overlay.profile_changed"))
_fields = Limit(_MOST_EVENTS, partial(_log_left_out, "overlay.fields_left_out"))
_LIMITS = (
    _menus,
    _unknown_calls,
    _failures,
    _missing_files,
    _expected_missing,
    _purchases,
    _refusals,
    _profiles,
    _fields,
)
# By the number of the account, and none for all together: who takes over an account must not be
# able to hide it behind the changes of others, nor a new password behind new addresses.
_passwords = LimitByAddress(_MOST_CREDENTIALS, partial(_log_credentials_left_out, "password"))
_emails = LimitByAddress(_MOST_CREDENTIALS, partial(_log_credentials_left_out, "email"))
_credentials_lock = threading.Lock()  # as each request has its own thread


def _may_log_credentials(fields: Sequence[str], account: int) -> bool:
    limit = _passwords if "password" in fields else _emails
    with _credentials_lock:
        return limit.allows(str(account), time.monotonic())


def log_opened(request: WebRequest, principal: int, reason: str) -> None:
    """For a menu. The `principal` is 0 for one without a player."""
    if _log.enabled(logging.INFO) and _menus.allows(time.monotonic()):
        _log.info(
            "overlay.opened",
            "a Uplay overlay with the token {token_label} got its menu, player known: "
            "{player_known} ({reason})",
            token_label=label(request.token),
            player_known=principal != 0,
            reason=reason,
        )


def log_unknown_call(request: WebRequest) -> None:
    """For a request to the service of the overlay that nothing here answers."""
    if _log.enabled(logging.WARNING) and _unknown_calls.allows(time.monotonic()):
        _log.warning(
            "overlay.unknown_call",
            "a Uplay overlay sent an unknown {method} with {segments} parts in its path",
            method=request.method,
            segments=len([part for part in request.path.split("/") if part]),
        )


def log_missing_file(name: str, *, expected: bool) -> None:
    """For a file below `/u/Uplay/`. One that is expected to be missing is no warning."""
    level = logging.DEBUG if expected else logging.WARNING
    limit = _expected_missing if expected else _missing_files
    if _log.enabled(level) and limit.allows(time.monotonic()):
        found = _PLAIN_NAME.match(name)
        _log.log(
            level,
            "overlay.content_missing",
            "a Uplay overlay asked for {file}, which is not there",
            file=(found and found[0]) or "?",
        )


def log_bought(request: WebRequest, reward: CatalogReward, balance: int, account: int) -> None:
    if _log.enabled(logging.INFO) and _purchases.allows(time.monotonic()):
        _log.info(
            "overlay.reward_bought",
            "a Uplay overlay with the token {token_label} bought the reward {reward} for {price} "
            "units; the Ubisoft account {account} has {balance} left",
            token_label=label(request.token),
            reward=reward.code,
            price=reward.price,
            balance=balance,
            account=account,
        )


def log_profile_changed(request: WebRequest, fields: Sequence[str], account: int) -> None:
    if _log.enabled(logging.INFO) and _profiles.allows(time.monotonic()):
        _log.info(
            "overlay.profile_changed",
            "a Uplay overlay with the token {token_label} changed the profile of the Ubisoft "
            "account {account}: {fields}",
            token_label=label(request.token),
            account=account,
            fields=tuple(fields),
        )


def log_credentials_changed(request: WebRequest, fields: Sequence[str], account: int) -> None:
    if _log.enabled(logging.WARNING) and _may_log_credentials(fields, account):
        _log.warning(
            "overlay.credentials_changed",
            "a Uplay overlay with the token {token_label} changed what the Ubisoft account "
            "{account} is signed in to with: {fields}",
            token_label=label(request.token),
            account=account,
            fields=tuple(fields),
        )


def log_fields_left_out(request: WebRequest, names: Sequence[str], account: int) -> None:
    """The names come from the client."""
    if _log.enabled(logging.WARNING) and _fields.allows(time.monotonic()):
        found = [_PLAIN_FIELD.match(name) for name in names[:_MOST_FIELDS]]
        _log.warning(
            "overlay.fields_left_out",
            "a Uplay overlay with the token {token_label} sent {count} fields for the Ubisoft "
            "account {account} that are not known or cannot be read, and were not stored: {fields}",
            token_label=label(request.token),
            count=len(names),
            account=account,
            fields=tuple((each and each[0]) or "?" for each in found),
        )


def log_refused(call: str, request: WebRequest, reason: str) -> None:
    if _log.enabled(logging.INFO) and _refusals.allows(time.monotonic()):
        _log.info(
            "overlay.refused",
            "{call} of a Uplay overlay with the token {token_label} was refused: {reason}",
            call=call,
            token_label=label(request.token),
            reason=reason,
        )


def log_storage_failed(call: str, error: StorageError) -> None:
    if _log.enabled(logging.ERROR) and _failures.allows(time.monotonic()):
        _log.error(
            "overlay.storage_failed",
            "{call} of a Uplay overlay: the database cannot be used ({reason})",
            error=error,
            call=call,
            reason=str(error),
        )


def tick_overlay_events(now: float) -> None:
    """Tells how many events were not logged, when their time is over."""
    for limit in _LIMITS:
        limit.tick(now)
    with _credentials_lock:
        _passwords.tick(now)
        _emails.tick(now)


def close_overlay_events() -> None:
    """Tells it at once, for a server that stops. The next one begins anew."""
    for limit in _LIMITS:
        limit.close()
    with _credentials_lock:
        _passwords.close()
        _emails.close()
