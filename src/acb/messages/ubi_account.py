"""Protocol 0x1D, UbiAccountManagement. Addresses are in the 1.0 multiplayer program unless
they name another; the overlay (UPlayBrowser.ppu.elf 1.0) sends all but `GetAccount`.

The multiplayer program decodes the whole account and tests none of it (docs/field-semantics.md).
The field names are not in the program: a name is `confirmed` only where something shows
what the value is.

Only `GetAccount` is captured. The requests of `CreateAccount`, `LinkAccount`, `GetTOS` and
`ValidateUsername` have logged bodies. Those of `ValidatePassword` and `ValidateEmail` were seen
live through our Go handlers, without a body; `GetCountryList` was never captured or logged.
Every reply but `GetAccountReply` rests on the overlay's decoder and our Go server, whose
method names (hypotheses) these are. An RMC error to `GetAccount` stops the client, and an
empty string in `GetTOSReply` crashes it: see research/notes/2026-12-24-message-port.md.
"""

from acb.rmc import Protocol, Reply, Request
from acb.wire import U8, U32, Bool, DateTime, List, Nested, Record, String

_ELEMENT = "decoder 0x13ead98, in the loop at 0x13eb484; EBOOT 1.0 0x767bd8"
_FORM = "internal/services/ubiaccount.go: a registration sent it as typed"
_BOXES = "docs/accounts.md: a box on the registration screen"
_DECODER = "UPlayBrowser.ppu.elf 1.0 decoder 0x2ff9b4"
_ACCOUNT_READER = "UPlayBrowser.ppu.elf 1.0 account reader 0x2fbbd4"
_REGISTER = "UPlayBrowser.ppu.elf 1.0 stub 0x2fe3e0; logged bodies"
_SIGNIN = "UPlayBrowser.ppu.elf 1.0 stub 0x2fdb04; logged bodies"
_TOS = "UPlayBrowser.ppu.elf 1.0 stub 0x2fd5c0; logged bodies"


class UbiAccountStatus(Record):
    basic_status = U32(evidence="0x13ead3c", meaning="hypothesis")
    missing_required_information = Bool(evidence="0x13ead50", meaning="hypothesis")
    recovering_password = Bool(evidence="0x13ead68", meaning="hypothesis")
    pending_deactivation = Bool(evidence="0x13ead78", meaning="hypothesis")


class ExternalAccount(Record):
    """A link to another platform's account. Every list captured was empty.

    Both game programs read this shape. The overlay's reader was not read: try one there first.
    """

    unknown_number = U32(evidence=_ELEMENT, meaning="unknown")
    unknown_first_text = String(evidence=_ELEMENT, meaning="unknown")
    unknown_second_text = String(evidence=_ELEMENT, meaning="unknown")


class UbiAccount(Record):
    """Decoded at 0x13eb1fc."""

    account_id = String(evidence="0x13eb24c", meaning="hypothesis")
    username = String(evidence=f"0x13eb264; {_FORM}")
    password = String(evidence=f"0x13eb27c; {_FORM}")
    status = Nested(UbiAccountStatus, evidence="0x13eb290, decoder 0x13ead10", meaning="hypothesis")
    email = String(evidence=f"0x13eb2a0; {_FORM}")
    date_of_birth = DateTime(evidence="0x13eb2bc", meaning="hypothesis")
    gender = U32(evidence="0x13eb2f4", meaning="hypothesis")
    #: Two letters. The console's form has no field for it, so the player does not type it.
    country_code = String(evidence="0x13eb308; two logged CreateAccount bodies")
    opt_in = Bool(evidence=f"0x13eb31c; {_BOXES}")
    third_party_opt_in = Bool(evidence=f"0x13eb330; {_BOXES}")
    first_name = String(evidence="0x13eb344", meaning="hypothesis")
    last_name = String(evidence="0x13eb35c", meaning="hypothesis")
    preferred_language = String(evidence="0x13eb36c", meaning="hypothesis")
    external_accounts = List(ExternalAccount, evidence="0x13eb3d4", meaning="hypothesis")


class UbiAccountProblem(Record):
    """One thing wrong with what the player typed. `code` picks the message: 0 or 9 username,
    2 password, 3 e-mail, 5 validation, 7 password holds name, 8 name taken, 10 e-mail taken."""

    code = U32(evidence="UPlayBrowser.ppu.elf 1.0 accessor 0x2faf7c, switch 0x13ad48")
    #: Read by nothing; only the destructor touches it.
    description = String(evidence=_DECODER, meaning="hypothesis")


class CountryEntry(Record):
    """An element of the country list: two strings, of which nothing more is known."""

    unknown_first_text = String(evidence=_DECODER, meaning="unknown")
    unknown_second_text = String(evidence=_DECODER, meaning="unknown")


class CreateAccount(Request, protocol=Protocol.UBI_ACCOUNT_MANAGEMENT, method=1):
    """The whole account, although the overlay's writer 0x2fb54c was first read as taking the
    first six fields only: the logged bodies settle it."""

    account = Nested(UbiAccount, evidence=f"{_REGISTER}; writer 0x2fb54c")


class CreateAccountReply(Reply, to=CreateAccount):
    """A refusal still carries a whole account, zeroed: a short body fails the decode, which is
    fatal. Problems do not stop the screen from advancing."""

    account = Nested(UbiAccount, evidence=_ACCOUNT_READER)
    problems = List(UbiAccountProblem, evidence=_DECODER)


class LinkAccount(Request, protocol=Protocol.UBI_ACCOUNT_MANAGEMENT, method=4):
    """Signs in."""

    #: A username or an e-mail: the screen's field takes either.
    login = String(evidence=_SIGNIN)
    password = String(evidence=_SIGNIN)


class LinkAccountReply(Reply, to=LinkAccount):
    """Empty, and that is the success. Refuse with error 0x80090004: the client takes 0x80030064
    and 0x80030065 as success."""


class GetTOS(Request, protocol=Protocol.UBI_ACCOUNT_MANAGEMENT, method=5):
    """Asks for the privacy statement shown before an account is created."""

    country_code = String(evidence=_TOS)
    language = String(evidence=_TOS)
    #: Asks for HTML. Always 0 as logged, and no reader of it was found.
    html_version = U8(evidence=_TOS, meaning="hypothesis")


class GetTOSReply(Reply, to=GetTOS):
    """None of the three may be empty: three empty strings crashed a console."""

    locale_code = String(evidence=_DECODER, meaning="hypothesis")
    #: The one the screen shows.
    content = String(evidence=f"{_DECODER}; seen on screen, internal/services/ubiaccount.go")
    storing_info_question = String(evidence=_DECODER, meaning="hypothesis")


class ValidateUsername(Request, protocol=Protocol.UBI_ACCOUNT_MANAGEMENT, method=6):
    username = String(evidence="UPlayBrowser.ppu.elf 1.0 stub 0x2fe814; a logged body")


class ValidateUsernameReply(Reply, to=ValidateUsername):
    #: Shown only when a problem has code 8.
    suggestions = List(String, evidence=f"{_DECODER}; read at 0x13adb0")
    problems = List(UbiAccountProblem, evidence=_DECODER)


class ValidatePassword(Request, protocol=Protocol.UBI_ACCOUNT_MANAGEMENT, method=7):
    """The password comes first, against what the names suggest (seen live)."""

    password = String(
        evidence="UPlayBrowser.ppu.elf 1.0 stub 0x2fd0a4; internal/services/ubiaccount.go"
    )
    username = String(
        evidence="UPlayBrowser.ppu.elf 1.0 stub 0x2fd0a4; internal/services/ubiaccount.go"
    )


class ValidatePasswordReply(Reply, to=ValidatePassword):
    problems = List(UbiAccountProblem, evidence=_DECODER)


class ValidateEmail(Request, protocol=Protocol.UBI_ACCOUNT_MANAGEMENT, method=8):
    email = String(
        evidence="UPlayBrowser.ppu.elf 1.0 stub 0x2fcc20; internal/services/ubiaccount.go"
    )


class ValidateEmailReply(Reply, to=ValidateEmail):
    problems = List(UbiAccountProblem, evidence=_DECODER)


class GetCountryList(Request, protocol=Protocol.UBI_ACCOUNT_MANAGEMENT, method=9):
    """Never captured or logged. The console's create form has no country field
    (docs/discfeu-map.md, section 1.3), yet the logged `GetTOS` and `CreateAccount` bodies hold
    a two-letter code. docs/accounts.md, which lists country in the form, is wrong there."""

    unknown_text = String(
        evidence="UPlayBrowser.ppu.elf 1.0 stub 0x2fc79c, docs/auth-model.md",
        meaning="unknown",
    )


class GetCountryListReply(Reply, to=GetCountryList):
    countries = List(CountryEntry, evidence=_DECODER, meaning="hypothesis")


class GetAccount(Request, protocol=Protocol.UBI_ACCOUNT_MANAGEMENT, method=3):
    """An error in reply to this stops the client."""


class GetAccountReply(Reply, to=GetAccount):
    account = Nested(UbiAccount, evidence="dispatcher case 0x13ec950")
    #: Whether a Ubisoft account is linked. False is a normal reply, not an error: it is how
    #: the player reaches the sign-in screens.
    exists = Bool(evidence="read at 0x13ec950; UPlayBrowser.ppu.elf 1.0 0x13bb0c")


CALLS = (
    CreateAccount,
    GetAccount,
    LinkAccount,
    GetTOS,
    ValidateUsername,
    ValidatePassword,
    ValidateEmail,
    GetCountryList,
)
