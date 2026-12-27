"""Protocol 0x1D: the Ubisoft account.

A call here without a reply stops the client, or leaves it behind a spinner for ever, so every one
has a handler, and none but `LinkAccount` is answered with an error. docs/accounts.md has the
reasons.

A text of the wire has one character for each byte, but what the player typed is UTF-8. It is
decoded before anything else is done with it, as trimming could cut a character in half.
"""

import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import ClassVar

from acb.game import account_id
from acb.log import EventLog
from acb.messages import Moment
from acb.messages.ubi_account import (
    CreateAccount,
    CreateAccountReply,
    GetAccount,
    GetAccountReply,
    GetCountryList,
    GetCountryListReply,
    GetTOS,
    GetTOSReply,
    LinkAccount,
    LinkAccountReply,
    UbiAccount,
    UbiAccountProblem,
    UbiAccountStatus,
    ValidateEmail,
    ValidateEmailReply,
    ValidatePassword,
    ValidatePasswordReply,
    ValidateUsername,
    ValidateUsernameReply,
)
from acb.rmc import Reply, Request
from acb.services.caller import Caller
from acb.services.dispatcher import (
    CallRefused,
    CallUnreadable,
    Service,
    handles,
)
from acb.services.later import Later
from acb.services.storage_failures import StorageFailures
from acb.services.wire_text import to_wire
from acb.storage import (
    Account,
    AccountProblem,
    Database,
    EmailTaken,
    NameTaken,
    NewAccount,
    StorageError,
    email_problems,
    hash_password,
    name_problems,
    password_matches,
    password_problems,
    record_of_nobody,
)

_log = EventLog("account")

#: The error that the sign-in screen takes for a refusal. It takes 0x80030064 and 0x80030065
#: for success (UPlayBrowser.ppu.elf 1.0, 0x13acd4).
_ACCOUNT_NOT_FOUND = 0x80090004

#: The codes of a `UbiAccountProblem`.
_NAME_FORMAT = 0
_FAILED = 1  # the screen has no message for it, and shows a general one
_PASSWORD_FORMAT = 2
_EMAIL_FORMAT = 3
_NAME_IN_PASSWORD = 7
_NAME_TAKEN = 8
_EMAIL_TAKEN = 10

_CODES = {
    AccountProblem.NAME_FORMAT: _NAME_FORMAT,
    AccountProblem.PASSWORD_FORMAT: _PASSWORD_FORMAT,
    AccountProblem.EMAIL_FORMAT: _EMAIL_FORMAT,
    AccountProblem.NAME_IN_PASSWORD: _NAME_IN_PASSWORD,
}

# The client reads only the code. These are the names of its messages.
_DESCRIPTIONS = {
    _NAME_FORMAT: "IGA_Creation_UsernameFormat",
    _FAILED: "InvalidParameter",
    _PASSWORD_FORMAT: "PasswordWrongFormat",
    _EMAIL_FORMAT: "EmailWrongFormat",
    _NAME_IN_PASSWORD: "PasswordWithinUsername",
    _NAME_TAKEN: "UsernameNotAvailable",
    _EMAIL_TAKEN: "EmailNotAvailable",
}

_NO_STATEMENT = "This server publishes no privacy statement."
_UNREADABLE = "The server could not read the request for its privacy statement."
_LONGEST_STATEMENT = 0xFFFF - 1  # a string's length has 16 bits and counts the closing zero

_REGISTRATION_BONUS = "registration bonus"  # the note of its entry, as in the Go server
_MOST_NEW_ACCOUNTS = 1000  # that are remembered

# Characters of the country and the language, which the game sends by itself. The two logged bodies
# have a country of two letters, and the longest code in its programs is like "en-US".
_LONGEST_CODE = 16

# Of sign-ins, and as many new accounts, for each IP address within `_ATTEMPT_SECONDS`. A match has
# up to 8 players, who can all be behind one router, and two of them may mistype.
_MOST_ATTEMPTS = 10
_ATTEMPT_SECONDS = 60.0
_MOST_ADDRESSES = 10_000  # that are remembered


def privacy_statement(text: str) -> str:
    """The statement as it goes out. `ValueError` if it is too long."""
    # An empty string crashed the console, and to the client a zero ends the text.
    statement = to_wire(text.replace("\0", "").strip() or _NO_STATEMENT)
    if len(statement) > _LONGEST_STATEMENT:
        raise ValueError(f"a privacy statement of {len(statement)} bytes is too long")
    return statement


def _from_wire(text: str) -> str:
    try:
        return text.encode("latin-1").decode()
    except UnicodeDecodeError:
        raise CallUnreadable("a text that is no UTF-8") from None


def _problems(*codes: int) -> list[UbiAccountProblem]:
    return [UbiAccountProblem(code=code, description=_DESCRIPTIONS[code]) for code in codes]


def _refusal(*codes: int) -> CreateAccountReply:
    """With an empty account: a reply without one could not be decoded, which is fatal."""
    return CreateAccountReply(account=UbiAccount(), problems=_problems(*codes))


@dataclass
class _Recent:
    """The attempts of one address."""

    times: list[float] = field(default_factory=list)  # the oldest first
    told: bool = False  # since the last of them


class _Attempts:
    """Counts what costs a hash, by IP address. It forgets an address after a minute.

    Of too many addresses it forgets the oldest. That one can try again too early, but who can
    send from so many has as many attempts with each of them anyway.
    """

    def __init__(self, clock: Callable[[], float]) -> None:
        self._clock = clock
        self._recent: dict[str, _Recent] = {}  # the one with the oldest last attempt first

    def add(self, address: str) -> None:
        recent = self._of(address)
        recent.times.append(self._clock())
        recent.told = False
        self._recent.pop(address, None)
        self._recent[address] = recent
        if len(self._recent) > _MOST_ADDRESSES:
            del self._recent[next(iter(self._recent))]

    def too_many(self, address: str) -> bool:
        return len(self._of(address).times) >= _MOST_ATTEMPTS

    def tell(self, address: str) -> bool:
        """Whether this is the first refusal since the last attempt, so that it is logged once."""
        recent = self._of(address)
        first, recent.told = not recent.told, True
        return first

    def forget(self) -> float:
        """Forgets the addresses whose time is over, and returns when that began."""
        over = self._clock() - _ATTEMPT_SECONDS
        while self._recent:
            oldest = next(iter(self._recent))
            if self._recent[oldest].times[-1] > over:
                break
            del self._recent[oldest]
        return over

    def _of(self, address: str) -> _Recent:
        over = self.forget()
        recent = self._recent.get(address) or _Recent()
        recent.times = [each for each in recent.times if each > over]
        return recent


class NewAccounts:
    """The players who just made an account, until the game asks.

    It does so within seconds, and in the same way after a sign-in, so only the server can tell
    the two apart. After a restart nobody is new. If many never ask, the oldest are forgotten.
    """

    def __init__(self) -> None:
        self._principals: dict[int, None] = {}  # the oldest first

    def add(self, principal: int) -> None:
        self._principals.pop(principal, None)
        self._principals[principal] = None
        if len(self._principals) > _MOST_NEW_ACCOUNTS:
            del self._principals[next(iter(self._principals))]

    def take(self, principal: int) -> bool:
        """Whether the player is one of them, which is true only once."""
        if principal not in self._principals:
            return False
        del self._principals[principal]
        return True


class AccountService(Service):
    if_unreadable: ClassVar[Mapping[type[Request], Reply | CallRefused]] = {
        GetAccount: GetAccountReply(account=UbiAccount(), exists=True),
        LinkAccount: CallRefused(_ACCOUNT_NOT_FOUND),
        CreateAccount: _refusal(_FAILED),
        GetTOS: GetTOSReply(
            locale_code=_UNREADABLE, content=_UNREADABLE, storing_info_question=_UNREADABLE
        ),
        ValidateUsername: ValidateUsernameReply(problems=_problems(_FAILED)),
        ValidatePassword: ValidatePasswordReply(problems=_problems(_FAILED)),
        ValidateEmail: ValidateEmailReply(problems=_problems(_FAILED)),
        GetCountryList: GetCountryListReply(),
    }
    # At an error for one of these the game would stop. For a sign-in it takes any error for a
    # refusal, and the usual one would say that the password was wrong.
    if_handler_fails: ClassVar[Mapping[type[Request], Reply | CallRefused]] = {
        call: reply for call, reply in if_unreadable.items() if call is not LinkAccount
    }
    # That a name is free may be wrong then, but `CreateAccount` finds out.
    if_storage_fails: ClassVar[Mapping[type[Request], Reply | CallRefused]] = {
        LinkAccount: CallRefused(_ACCOUNT_NOT_FOUND),
        CreateAccount: _refusal(_FAILED),
        ValidateUsername: ValidateUsernameReply(),
        ValidateEmail: ValidateEmailReply(),
    }

    def __init__(
        self,
        database: Database,
        privacy: str,
        new_accounts: NewAccounts,
        failures: StorageFailures,
        *,
        sign_in_screen: bool,
        sign_up_units: int,
        granted_privileges: Sequence[int],
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        """`privacy` is the statement shown before an account is created, or empty.

        Without `sign_in_screen`, a player who has no account is said to have one. A new account
        gets the `sign_up_units`, and who made it the `granted_privileges`. The player is added to
        `new_accounts`.
        """
        self._database = database
        self._accounts = database.accounts
        self._players = database.players
        self._units = database.units
        self._privacy = privacy_statement(privacy)
        self._new_accounts = new_accounts
        self._failures = failures
        self._sign_in_screen = sign_in_screen
        self._sign_up_units = sign_up_units
        self._granted_privileges = tuple(granted_privileges)
        self._sign_ins = _Attempts(clock)
        self._creations = _Attempts(clock)
        self._record_of_nobody = record_of_nobody()

    def tick(self, now: float) -> None:
        self._sign_ins.forget()
        self._creations.forget()

    @handles(GetAccount)
    def get_account(self, request: GetAccount, caller: Caller) -> GetAccountReply:
        """Without an account, `exists` is false, and the console opens its sign-in screen
        (UPlayBrowser.ppu.elf 1.0 0x13bb0c). An error would stop it."""
        try:
            account = self._accounts.of_player(caller.principal)
        except StorageError as error:
            self._failures.log(GetAccount.__name__, caller, error)
        else:
            if account is not None:
                return GetAccountReply(account=_reported(account, caller), exists=True)
            if self._sign_in_screen:
                nobody = UbiAccount(account_id=account_id(caller.principal))
                return GetAccountReply(account=nobody, exists=False)
        made_up = UbiAccount(account_id=account_id(caller.principal), username=caller.name)
        return GetAccountReply(account=made_up, exists=True)

    @handles(LinkAccount)
    def link_account(self, request: LinkAccount, caller: Caller) -> Later[bool]:
        """Signs in. The refusal does not say why, and neither does the log. A login that nobody
        has costs a hash as well, or the time would tell which names there are."""
        address = caller.address[0]
        if self._sign_ins.too_many(address):
            self._log_too_many(self._sign_ins, LinkAccount, caller)
            raise CallRefused(_ACCOUNT_NOT_FOUND)
        # A right password costs a hash as well, so every attempt counts.
        self._sign_ins.add(address)
        login, password = _from_wire(request.login), _from_wire(request.password)
        # Tracking, and who never signed in to the game, can have no account.
        if not self._players.has(caller.principal):
            raise self._sign_in_refused(caller)
        found = self._accounts.record_for(login)
        record = found[1] if found else self._record_of_nobody

        def then(right: bool) -> LinkAccountReply:
            account = self._accounts.link(*found, caller.principal) if found and right else None
            if account is None:
                raise self._sign_in_refused(caller)
            _log.info(
                "account.signed_in",
                "signed in to the Ubisoft account {account}",
                who=caller.who,
                account=account.account,
            )
            return LinkAccountReply()

        return Later(lambda: password_matches(password, record), then)

    def _sign_in_refused(self, caller: Caller) -> CallRefused:
        _log.warning(
            "account.sign_in_refused",
            "could not sign in to a Ubisoft account",
            who=caller.who,
        )
        return CallRefused(_ACCOUNT_NOT_FOUND)

    @handles(CreateAccount)
    def create_account(
        self, request: CreateAccount, caller: Caller
    ) -> CreateAccountReply | Later[str]:
        """Makes an account and signs the player in to it at once: `GetAccount` follows within a
        second, and "no account" would then be an error on the screen."""
        form = request.account
        born: Moment = form.date_of_birth
        password = _from_wire(form.password)  # its spaces count
        new = NewAccount(
            username=_from_wire(form.username).strip(),
            email=_from_wire(form.email).strip(),
            date_of_birth=0 if born.to_datetime() is None else born.packed,
            country_code=_from_wire(form.country_code).strip(),
            language=_from_wire(form.preferred_language).strip(),
            opt_in=form.opt_in,
            third_party_opt_in=form.third_party_opt_in,
        )
        if wrong := _form_problems(new, password):
            return _refusal(*wrong)
        # The player does not type these, so no message of the screen fits.
        for code in new.country_code, new.language:
            if len(code) > _LONGEST_CODE or not code.isprintable():
                return _refusal(_FAILED)
        address = caller.address[0]
        if self._creations.too_many(address):
            self._log_too_many(self._creations, CreateAccount, caller)
            return _refusal(_FAILED)
        if not self._players.has(caller.principal):
            return _refusal(_FAILED)
        if self._accounts.username_taken(new.username):
            return _refusal(_NAME_TAKEN)
        if self._accounts.email_taken(new.email):
            return _refusal(_EMAIL_TAKEN)
        # Counted now and not when it is done, or any number could wait for their hash.
        self._creations.add(address)
        return Later(
            lambda: hash_password(password), lambda record: self._make_account(new, record, caller)
        )

    def _make_account(self, new: NewAccount, record: str, caller: Caller) -> CreateAccountReply:
        try:
            with self._database.transaction():
                account = self._accounts.create(new, caller.principal, record)
                if self._sign_up_units:
                    self._units.credit(account.account, self._sign_up_units, _REGISTRATION_BONUS)
                for privilege in self._granted_privileges:
                    self._players.grant(caller.principal, privilege)
        except NameTaken:  # since the look before the hash
            return _refusal(_NAME_TAKEN)
        except EmailTaken:
            return _refusal(_EMAIL_TAKEN)
        self._new_accounts.add(caller.principal)
        _log.info(
            "account.created",
            "made the Ubisoft account {account} and is signed in to it; it starts with {units} "
            "Uplay units",
            who=caller.who,
            account=account.account,
            units=self._sign_up_units,
            privileges=self._granted_privileges,
        )
        return CreateAccountReply(account=_reported(account, caller))

    def _log_too_many(self, attempts: _Attempts, call: type[Request], caller: Caller) -> None:
        if attempts.tell(caller.address[0]):
            _log.warning(
                "account.too_many_attempts",
                "{call} is refused unseen, as there were {count} within a minute from this address",
                who=caller.who,
                call=call.__name__,
                count=_MOST_ATTEMPTS,
            )

    @handles(GetTOS)
    def get_tos(self, request: GetTOS, caller: Caller) -> GetTOSReply:
        """The screen shows the second. The others are only known to be needed."""
        return GetTOSReply(
            locale_code=self._privacy,
            content=self._privacy,
            storing_info_question=self._privacy,
        )

    @handles(ValidateUsername)
    def validate_username(self, request: ValidateUsername, caller: Caller) -> ValidateUsernameReply:
        """Suggests nothing: the player did not ask for another name."""
        taken = self._accounts.username_taken(_from_wire(request.username))
        return ValidateUsernameReply(problems=_problems(_NAME_TAKEN) if taken else [])

    @handles(ValidatePassword)
    def validate_password(self, request: ValidatePassword, caller: Caller) -> ValidatePasswordReply:
        """Only whether it holds the name, as in the Go server. The screen checks the rest."""
        password, username = _from_wire(request.password), _from_wire(request.username)
        held = AccountProblem.NAME_IN_PASSWORD in password_problems(password, username)
        return ValidatePasswordReply(problems=_problems(_NAME_IN_PASSWORD) if held else [])

    @handles(ValidateEmail)
    def validate_email(self, request: ValidateEmail, caller: Caller) -> ValidateEmailReply:
        taken = self._accounts.email_taken(_from_wire(request.email))
        return ValidateEmailReply(problems=_problems(_EMAIL_TAKEN) if taken else [])

    @handles(GetCountryList)
    def get_country_list(self, request: GetCountryList, caller: Caller) -> GetCountryListReply:
        return GetCountryListReply()


def _form_problems(new: NewAccount, password: str) -> list[int]:
    found = name_problems(new.username) + email_problems(new.email)
    return [_CODES[each] for each in found + password_problems(password, new.username)]


def _reported(account: Account, caller: Caller) -> UbiAccount:
    """The gender stays 0: no mapping from the stored letter to the number is known."""
    return UbiAccount(
        account_id=account_id(caller.principal),
        username=to_wire(account.username),
        status=UbiAccountStatus(basic_status=account.status),
        email=to_wire(account.email),
        date_of_birth=Moment(account.date_of_birth),
        country_code=to_wire(account.country_code),
        opt_in=account.opt_in,
        third_party_opt_in=account.third_party_opt_in,
        first_name=to_wire(account.first_name),
        last_name=to_wire(account.last_name),
        preferred_language=to_wire(account.language),
    )
