"""The web service that the Uplay overlay asks for its menu, its history and its help, and where
it buys rewards and changes the profile.

Its paths begin with the setting `uplay_WebServiceBaseUrl` of the bootstrap reply and `XML/`. Who
asks is known only from the token: `UplayUserId` in a path is what the overlay writes for
everybody. docs/uplay.md describes it.
"""

import re
import threading
from collections.abc import Callable
from functools import partial

from acb.formats.catalog import PLATFORM, Catalog
from acb.game import OverlayTokens, account_id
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
from acb.web.overlay_events import (
    log_bought,
    log_credentials_changed,
    log_fields_left_out,
    log_opened,
    log_profile_changed,
    log_refused,
    log_storage_failed,
    log_unknown_call,
)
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


class _Refused(Exception):
    """A call that is not done. The overlay gets the `name` of a fault, the log the `reason`."""

    def __init__(self, name: str, status: int, reason: str, *, failed: bool = False) -> None:
        super().__init__(reason)
        self.name = name
        self.status = status
        self.reason = reason
        self.failed = failed  # see `Response.failed`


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
            log_refused(name, request, refused.reason)
            return refusal(refused.name, refused.status, failed=refused.failed)
        except LoopBusy:
            log_refused(name, request, _BUSY)
            return refusal("LspError", 503)
        except StorageError as error:
            log_storage_failed(name, error)
            return refusal("LspError", 503, failed=True)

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

        principal, holder, failed = 0, None, False
        try:
            principal, holder = self._on_loop.call(read)
        except LoopBusy:
            reason = _BUSY
        except StorageError as error:
            log_storage_failed("menu", error)
            reason = "the database failed"
            failed = True
        else:
            if not principal:
                reason = _NO_TOKEN
            elif holder is None:
                reason = _NO_ACCOUNT
            else:
                reason = "with a Ubisoft account"
        log_opened(request, principal, reason)
        menu = documents.menu(self._catalog, principal, holder, platform, game)
        return _xml(menu, failed=failed)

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
            log_bought(request, reward, balance, account)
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
            log_profile_changed(request, profile, number)
        if credentials:
            log_credentials_changed(request, credentials, number)
        if edit.left_out:
            log_fields_left_out(request, edit.left_out, number)
        return _xml(documents.done())

    def _hashed(self, account: int, password: str) -> str:
        """Refuses at once if too many are at it: one player could send any number."""
        with self._hashing_lock:
            if account in self._hashing or len(self._hashing) >= _MOST_HASHES:
                raise _Refused("LspError", 503, "too many new passwords at once")
            self._hashing.add(account)
        try:
            return hash_password(password)
        except MemoryError:
            reason = "not enough memory for the hash"
            raise _Refused("LspError", 503, reason, failed=True) from None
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


def refusal(name: str, status: int = 400, *, failed: bool = False) -> Response:
    """The overlay tells the player nothing about a refusal without a body."""
    return Response(status, documents.fault(name), _HEADERS, failed=failed)


def _xml(body: bytes, *, failed: bool = False) -> Response:
    return Response(200, body, _HEADERS, failed=failed)


def _is_user(part: str) -> bool:
    return part == _ANYBODY or _ACCOUNT_ID.fullmatch(part) is not None


def _are_codes(*parts: str) -> bool:
    """For the parts as they came: in small letters another character can become a plain one."""
    return all(_CODE.fullmatch(part) for part in parts)


def _number(text: str | None, otherwise: int) -> int:
    return int(text) if text and _PLAIN_NUMBER.fullmatch(text) else otherwise
