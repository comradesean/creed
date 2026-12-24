"""Protocol 0x1D, UbiAccountManagement. Addresses are in the 1.0 multiplayer program.

The multiplayer program decodes the whole account and tests none of it (docs/field-semantics.md).
The field names are not in the program: a name is `confirmed` only where something shows
what the value is.
"""

from acb.rmc import Protocol, Reply, Request
from acb.wire import U32, Bool, DateTime, List, Nested, Record, String

_ELEMENT = "element decoder 0x13ead98; never seen with an element"
_FORM = "internal/services/ubiaccount.go: a registration sent it as typed"
_BOXES = "docs/accounts.md: a box on the registration screen"


class UbiAccountStatus(Record):
    basic_status = U32(evidence="0x13ead3c", meaning="hypothesis")
    missing_required_information = Bool(evidence="0x13ead50", meaning="hypothesis")
    recovering_password = Bool(evidence="0x13ead68", meaning="hypothesis")
    pending_deactivation = Bool(evidence="0x13ead78", meaning="hypothesis")


class ExternalAccount(Record):
    """A link to another platform's account.

    Do not send one before its shape is settled: the sources disagree.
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
    country_code = String(evidence=f"0x13eb308; {_FORM}")
    opt_in = Bool(evidence=f"0x13eb31c; {_BOXES}")
    third_party_opt_in = Bool(evidence=f"0x13eb330; {_BOXES}")
    first_name = String(evidence="0x13eb344", meaning="hypothesis")
    last_name = String(evidence="0x13eb35c", meaning="hypothesis")
    preferred_language = String(evidence="0x13eb36c", meaning="hypothesis")
    external_accounts = List(ExternalAccount, evidence="0x13eb3d4", meaning="hypothesis")


class GetAccount(Request, protocol=Protocol.UBI_ACCOUNT_MANAGEMENT, method=3):
    """An error in reply to this stops the client."""


class GetAccountReply(Reply, to=GetAccount):
    account = Nested(UbiAccount, evidence="dispatcher case 0x13ec950")
    #: Whether a Ubisoft account is linked. False is a normal reply, not an error: it is how
    #: the player reaches the sign-in screens.
    exists = Bool(evidence="read at 0x13ec950; UPlayBrowser.ppu.elf 1.0 0x13bb0c")


CALLS = (GetAccount,)
