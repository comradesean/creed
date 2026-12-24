"""Protocol 0x1D: the Ubisoft account.

No accounts are kept yet. Every player is said to have one, and signing in to one or making one
is refused.

A call here without a reply stops the client, so every one has a handler.
"""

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
    ValidateEmail,
    ValidateEmailReply,
    ValidatePassword,
    ValidatePasswordReply,
    ValidateUsername,
    ValidateUsernameReply,
)
from acb.services.caller import Caller
from acb.services.dispatcher import CallRefused, Service, handles

#: The error that the sign-in screen takes for a refusal. It takes 0x80030064 and 0x80030065
#: for success (UPlayBrowser.ppu.elf 1.0, 0x13acd4).
_ACCOUNT_NOT_FOUND = 0x80090004

_NO_STATEMENT = "This server publishes no privacy statement."
_LONGEST_STATEMENT = 0xFFFF - 1  # a string's length has 16 bits and counts the closing zero


class AccountService(Service):
    def __init__(self, privacy: str) -> None:
        """`privacy` is the statement shown before an account is created, or empty."""
        # An empty string crashed the console, and to the client a zero ends the text.
        text = privacy.replace("\0", "").strip() or _NO_STATEMENT
        # The bytes of UTF-8 go out as they are, as the Go server sent them.
        self._privacy = text.encode().decode("latin-1")
        if len(self._privacy) > _LONGEST_STATEMENT:
            raise ValueError(f"a privacy statement of {len(self._privacy)} bytes is too long")

    @handles(GetAccount)
    def get_account(self, request: GetAccount, caller: Caller) -> GetAccountReply:
        """Says that an account is linked, with the player's name as its username.

        False sends the console to the link app, the overlay's sign-in screen (UPlayBrowser.ppu.elf
        1.0 0x13bb0c), and no overlay is served yet. Step 4 answers from the stored accounts.
        The id is made from the principal; the overlay gives it back in its web requests.
        """
        pid = caller.principal
        account = UbiAccount(
            account_id=f"{pid:08x}-0000-4000-8000-{pid:012x}", username=caller.name
        )
        return GetAccountReply(account=account, exists=True)

    @handles(LinkAccount)
    def link_account(self, request: LinkAccount, caller: Caller) -> LinkAccountReply:
        raise CallRefused(_ACCOUNT_NOT_FOUND)

    @handles(CreateAccount)
    def create_account(self, request: CreateAccount, caller: Caller) -> CreateAccountReply:
        problem = UbiAccountProblem(code=5, description="IGA_Error_failedvalidation5_5")
        return CreateAccountReply(account=UbiAccount(), problems=[problem])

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
        return ValidateUsernameReply()

    @handles(ValidatePassword)
    def validate_password(self, request: ValidatePassword, caller: Caller) -> ValidatePasswordReply:
        problems = []
        if request.username and request.username.lower() in request.password.lower():
            problems.append(UbiAccountProblem(code=7, description="PasswordWithinUsername"))
        return ValidatePasswordReply(problems=problems)

    @handles(ValidateEmail)
    def validate_email(self, request: ValidateEmail, caller: Caller) -> ValidateEmailReply:
        return ValidateEmailReply()

    @handles(GetCountryList)
    def get_country_list(self, request: GetCountryList, caller: Caller) -> GetCountryListReply:
        return GetCountryListReply()
