"""The web service that the Uplay overlay asks for its menu, its history and its help, and where
it buys rewards and changes the profile.

Its paths begin with the setting `uplay_WebServiceBaseUrl` of the bootstrap reply and `XML/`. Who
asks is known only from the token: `UplayUserId` in a path is what the overlay writes for
everybody. docs/uplay.md describes it.
"""

import logging
import re
import threading
import time
from collections.abc import Callable, Sequence
from functools import partial

from acb.formats.catalog import PLATFORM, Catalog, CatalogReward
from acb.game import OverlayTokens, account_id
from acb.log import EventLog, Limit, label
from acb.storage import (
    Account,
    AccountProblem,
    Database,
    EmailTaken,
    LedgerEntry,
    Purchase,
    StorageError,
    email_problems,
    hash_password,
    password_problems,
    spelling_key,
)
from acb.web import documents
from acb.web.documents import Holder
from acb.web.listener import Response, WebRequest
from acb.web.on_loop import LoopBusy, OnLoop
from acb.web.requests import BadRequest, Edit, read_edit, read_value

_PREFIX = "/uplayservices/uplayfacade/profileservicesfacaderestxml.svc/rest/xml/"
_HEADERS = {"Content-Type": "text/xml; charset=utf-8"}

_ANYBODY = "uplayuserid"
# A game or a platform. The menu repeats both in every entry, so a long one would make it huge.
_CODE = re.compile(r"[A-Za-z0-9_-]{1,16}")
_ACCOUNT_ID = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}")
_PLAIN_NUMBER = re.compile(r"[0-9]{1,9}")
_MOST_ENTRIES = 500  # of the history

_NO_TOKEN = "no valid token of this player"
_NO_ACCOUNT = "without a Ubisoft account"
_BUSY = "the server was too busy"

# Each takes most of a second and 16 MB. A player needs one now and then.
_MOST_HASHES = 2  # at once, and one for each account
_PASSWORD_FAULTS = {
    AccountProblem.PASSWORD_FORMAT: "PasswordWrongFormat",
    AccountProblem.NAME_IN_PASSWORD: "PasswordWithinUsername",
}

# In 10 seconds, as anybody can cause them.
_MOST_EVENTS = 20
_MOST_FAILURES = 5
# A name in the log ends at the first other character: a client may have escaped a `?`.
_PLAIN_NAME = re.compile(r"[\w./-]{0,100}", re.ASCII)
_PLAIN_FIELD = re.compile(r"[\w.-]{0,40}", re.ASCII)
_MOST_FIELDS = 10  # that one event names

_log = EventLog("overlay")


class _Refused(Exception):
    """A call that is not done. The overlay gets the `name` of a fault, the log the `reason`."""

    def __init__(self, name: str, status: int, reason: str) -> None:
        super().__init__(reason)
        self.name = name
        self.status = status
        self.reason = reason


class OverlayApi:
    """Answers what is below `/UplayServices/`."""

    def __init__(
        self,
        database: Database,
        catalog: Catalog,
        tokens: OverlayTokens,
        on_loop: OnLoop,
        *,
        credential_edits: bool,
    ) -> None:
        self._database = database
        self._catalog = catalog
        self._rewards = {each.code: each for each in catalog.rewards}
        self._tokens = tokens
        self._on_loop = on_loop
        self._credential_edits = credential_edits
        self._hashing: set[int] = set()  # accounts
        self._hashing_lock = threading.Lock()

    def answer(self, request: WebRequest) -> Response:
        found = self._find(request)
        if found is None:
            log_unknown_call(request)
            return refusal("InvalidParameter", 404)
        name, call = found
        try:
            return call()
        except _Refused as refused:
            _log_refused(name, request, refused.reason)
            return refusal(refused.name, refused.status)
        except LoopBusy:
            _log_refused(name, request, _BUSY)
            return refusal("LspError", 503)
        except StorageError as error:
            _log_storage_failed(name, error)
            return refusal("LspError", 503)

    def _find(self, request: WebRequest) -> tuple[str, Callable[[], Response]] | None:
        """The name of the call, for the log, and what answers it."""
        if not request.path.lower().startswith(_PREFIX):
            return None
        parts = request.path[len(_PREFIX) :].removesuffix("/").split("/")
        if not all(part.strip() for part in parts):
            return None
        match [request.method, *(part.lower() for part in parts)]:
            case ["GET", "getsecureurl"]:
                url = request.query.get("url", "")
                return "GetSecureURL", lambda: _xml(documents.text_value(url))
            case ["GET", "gethelpsections", _, _, _] if _are_codes(*parts[1:3]):
                return "getHelpSections", lambda: _xml(documents.no_help())
            case ["GET", user, "history", _] if _is_user(user):
                return "History", partial(self._history, request, user)
            case ["GET", user, _, _, _] if _is_user(user) and _are_codes(*parts[1:3]):
                _, platform, game, _ = parts
                return "menu", partial(self._menu, request, user, platform, game)
            case ["POST", user, "rewards", platform] if _is_user(user) and _are_codes(parts[2]):
                return "BuyReward", partial(self._buy, request, user, platform)
            case ["POST", user, "profile"] if _is_user(user):
                return "Profile", partial(self._edit, request, user, "Profile")
            case ["POST", user, "userinfos"] if _is_user(user):
                return "UserInfos", partial(self._edit, request, user, "UserInfos")
        return None

    def _menu(self, request: WebRequest, user: str, platform: str, game: str) -> Response:
        """Always a whole document with the status 200: for any other the overlay has no handler
        and stays at its first picture."""

        def read() -> tuple[int, Holder | None]:
            principal = self._player(request, user)
            if principal is None:
                return 0, None
            return principal, self._holder(principal)

        principal, holder = 0, None
        try:
            principal, holder = self._on_loop.call(read)
        except LoopBusy:
            reason = _BUSY
        except StorageError as error:
            _log_storage_failed("menu", error)
            reason = "the database failed"
        else:
            if not principal:
                reason = _NO_TOKEN
            elif holder is None:
                reason = _NO_ACCOUNT
            else:
                reason = "with a Ubisoft account"
        if _log.enabled(logging.INFO) and _menus.allows(time.monotonic()):
            _log.info(
                "overlay.opened",
                "a Uplay overlay with the token {token_label} got its menu, player known: "
                "{player_known} ({reason})",
                token_label=label(request.token),
                player_known=principal != 0,
                reason=reason,
            )
        return _xml(documents.menu(self._catalog, principal, holder, platform, game))

    def _history(self, request: WebRequest, user: str) -> Response:
        """After a purchase the overlay replaces the history of the menu by this one. A refusal
        leaves it as it is, so who is unknown gets no empty one."""
        most = min(_number(request.query.get("max"), _MOST_ENTRIES), _MOST_ENTRIES)
        start = _number(request.query.get("start"), 0)

        def read() -> list[LedgerEntry]:
            principal = self._known_player(request, user)
            account = self._database.accounts.of_player(principal)
            if account is None:
                return []
            return self._database.units.entries(account.account, most, start)

        return _xml(documents.history(self._catalog, self._on_loop.call(read)))

    def _buy(self, request: WebRequest, user: str, platform: str) -> Response:
        """The answer is the new balance. The overlay sends a purchase again if it saw no answer,
        so one that was made before is answered in the same way, and costs nothing."""
        try:
            code = read_value(request.body, "rewardCode")
        except BadRequest as error:
            raise _Refused("InvalidParameter", 400, str(error)) from None
        if code is None:
            raise _Refused("InvalidParameter", 400, "no code of a reward")
        if platform.upper() != PLATFORM:
            raise _Refused("InvalidParameter", 404, "another platform")
        reward = self._rewards.get(code)
        if reward is None:
            raise _Refused("InvalidParameter", 404, "an unknown reward")

        def charge() -> tuple[int, Purchase, int]:
            principal = self._known_player(request, user)
            units = self._database.units
            # The new balance belongs to it: if that cannot be read, nothing is bought.
            with self._database.transaction():
                account = self._database.accounts.of_player(principal)
                if account is None:
                    raise _Refused("UbiAccountNotFound", 403, _NO_ACCOUNT)
                number = account.account
                purchase = units.buy(number, reward.code, PLATFORM, reward.price)
                return number, purchase, units.balance(number)

        account, purchase, balance = self._on_loop.call(charge)
        if purchase is Purchase.TOO_FEW:
            raise _Refused("InvalidParameter", 402, "too few units")
        if purchase is Purchase.BOUGHT:
            _log_bought(request, reward, balance, account)
        return _xml(documents.decimal_value(balance))

    def _edit(self, request: WebRequest, user: str, call: str) -> Response:
        """Stores all of a form or nothing. The page sends no old password, so none is checked."""
        try:
            edit = read_edit(request.body, call)
        except BadRequest as error:
            raise _Refused(error.fault, 400, str(error)) from None
        checked: int | None = None  # the account whose new password was hashed
        record: str | None = None

        def store() -> tuple[int, list[str]]:
            principal = self._known_player(request, user)
            with self._database.transaction():
                account = self._editable(principal, edit)
                number = account.account
                if checked not in (None, number):
                    raise _Refused("UbiAccountNotFound", 403, "signed in to another account since")
                changes = _changes(edit, account)
                self._database.accounts.edit(number, changes, record)
                return number, list(changes)

        try:
            if edit.password is not None:
                account = self._on_loop.call(
                    lambda: self._editable(self._known_player(request, user), edit)
                )
                checked = account.account
                if problems := password_problems(edit.password, account.username):
                    fault = _PASSWORD_FAULTS[problems[0]]
                    raise _Refused(fault, 400, "a password against the rules")
                record = self._hashed(checked, edit.password)
            # Again, as much may have changed during the hash.
            number, changed = self._on_loop.call(store)
        except EmailTaken:
            reason = "the e-mail address of another account"
            raise _Refused("EmailNotAvailable", 400, reason) from None
        credentials = [name for name in changed if name == "email"]
        if record is not None:
            credentials.append("password")
        if profile := [name for name in changed if name != "email"]:
            _log_profile_changed(request, profile, number)
        if credentials:
            _log_credentials_changed(request, credentials, number)
        if edit.left_out:
            _log_fields_left_out(request, edit.left_out, number)
        return _xml(documents.done())

    def _hashed(self, account: int, password: str) -> str:
        """Refuses at once if too many are at it: one player could send any number."""
        with self._hashing_lock:
            if account in self._hashing or len(self._hashing) >= _MOST_HASHES:
                raise _Refused("LspError", 503, "too many new passwords at once")
            self._hashing.add(account)
        try:
            return hash_password(password)
        finally:
            with self._hashing_lock:
                self._hashing.remove(account)

    # What follows runs on the event loop.

    def _editable(self, principal: int, edit: Edit) -> Account:
        """The account of the player, if it may be changed so. Raises `EmailTaken`, too."""
        accounts = self._database.accounts
        account = accounts.of_player(principal)
        if account is None:
            raise _Refused("UbiAccountNotFound", 403, _NO_ACCOUNT)
        email = _changes(edit, account).get("email")
        if email is None and edit.password is None:
            return account
        if not self._credential_edits:
            raise _Refused("NoPrivilege", 400, "uplay.credential_edits is false")
        if account.locked:
            # Otherwise anybody with the online ID of its player could take it over.
            raise _Refused("NoPrivilege", 400, "the account is locked")
        if email is not None:
            if email_problems(str(email)):
                raise _Refused("InvalidParameter", 400, "no e-mail address")
            if accounts.email_taken(str(email)):
                raise EmailTaken
        return account

    def _player(self, request: WebRequest, user: str) -> int | None:
        """Whose token it is, unless the path names another player."""
        principal = self._tokens.player(request.token)
        if principal is None or user not in (_ANYBODY, account_id(principal)):
            return None
        return principal

    def _known_player(self, request: WebRequest, user: str) -> int:
        principal = self._player(request, user)
        if principal is None:
            raise _Refused("UbiAccountNotFound", 403, _NO_TOKEN)
        return principal

    def _holder(self, principal: int) -> Holder | None:
        """`None` without a Ubisoft account."""
        account = self._database.accounts.of_player(principal)
        if account is None:
            return None
        units, number = self._database.units, account.account
        return Holder(
            account,
            balance=units.balance(number),
            completed=units.completed(number),
            owned={each.code for each in units.owned(number)},
            entries=units.entries(number),
        )


def _changes(edit: Edit, account: Account) -> dict[str, str | int | bool]:
    """Without the e-mail address that the account has already."""
    changes = dict(edit.changes)
    if spelling_key(str(changes.get("email", ""))) == spelling_key(account.email):
        changes.pop("email", None)
    return changes


def refusal(name: str, status: int = 400) -> Response:
    """The overlay tells the player nothing about a refusal without a body."""
    return Response(status, documents.fault(name), _HEADERS)


def _xml(body: bytes) -> Response:
    return Response(200, body, _HEADERS)


def _is_user(part: str) -> bool:
    return part == _ANYBODY or _ACCOUNT_ID.fullmatch(part) is not None


def _are_codes(*parts: str) -> bool:
    """For the parts as they came: in small letters another character can become a plain one."""
    return all(_CODE.fullmatch(part) for part in parts)


def _number(text: str | None, otherwise: int) -> int:
    return int(text) if text and _PLAIN_NUMBER.fullmatch(text) else otherwise


def _log_left_out(kind: str, count: int) -> None:
    _log.warning(
        "overlay.events_left_out",
        "{count} more {kind} left out",
        kind=kind,
        count=count,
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
_credentials = Limit(_MOST_EVENTS, partial(_log_left_out, "overlay.credentials_changed"))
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
    _credentials,
    _fields,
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


def _log_bought(request: WebRequest, reward: CatalogReward, balance: int, account: int) -> None:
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


def _log_profile_changed(request: WebRequest, fields: Sequence[str], account: int) -> None:
    if _log.enabled(logging.INFO) and _profiles.allows(time.monotonic()):
        _log.info(
            "overlay.profile_changed",
            "a Uplay overlay with the token {token_label} changed the profile of the Ubisoft "
            "account {account}: {fields}",
            token_label=label(request.token),
            account=account,
            fields=tuple(fields),
        )


def _log_credentials_changed(request: WebRequest, fields: Sequence[str], account: int) -> None:
    if _log.enabled(logging.WARNING) and _credentials.allows(time.monotonic()):
        _log.warning(
            "overlay.credentials_changed",
            "a Uplay overlay with the token {token_label} changed what the Ubisoft account "
            "{account} is signed in to with: {fields}",
            token_label=label(request.token),
            account=account,
            fields=tuple(fields),
        )


def _log_fields_left_out(request: WebRequest, names: Sequence[str], account: int) -> None:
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


def _log_refused(call: str, request: WebRequest, reason: str) -> None:
    if _log.enabled(logging.INFO) and _refusals.allows(time.monotonic()):
        _log.info(
            "overlay.refused",
            "{call} of a Uplay overlay with the token {token_label} was refused: {reason}",
            call=call,
            token_label=label(request.token),
            reason=reason,
        )


def _log_storage_failed(call: str, error: StorageError) -> None:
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


def close_overlay_events() -> None:
    """Tells it at once, for a server that stops. The next one begins anew."""
    for limit in _LIMITS:
        limit.close()
