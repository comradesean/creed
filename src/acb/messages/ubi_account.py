"""Protocol 0x1D, UbiAccountManagement. Addresses are in the 1.0 multiplayer program.

The multiplayer program decodes the whole account and tests none of it (docs/field-semantics.md).
The field names are not in the program.
"""

from acb.rmc import Protocol, Reply, Request
from acb.wire import U32, Bool, DateTime, List, Nested, Record, String

_ELEMENT = "element decoder 0x13ead98; never seen with an element"


class UbiAccountStatus(Record):
    basic_status = U32(evidence="0x13ead3c")
    missing_required_information = Bool(evidence="0x13ead50")
    recovering_password = Bool(evidence="0x13ead68")
    pending_deactivation = Bool(evidence="0x13ead78")


class ExternalAccount(Record):
    """A link to another platform's account."""

    unknown_number = U32(evidence=_ELEMENT, meaning="unknown")
    unknown_first_text = String(evidence=_ELEMENT, meaning="unknown")
    unknown_second_text = String(evidence=_ELEMENT, meaning="unknown")


class UbiAccount(Record):
    """Decoded at 0x13eb1fc."""

    account_id = String(evidence="0x13eb24c")
    username = String(evidence="0x13eb264")
    password = String(evidence="0x13eb27c")
    status = Nested(UbiAccountStatus, evidence="0x13eb290, decoder 0x13ead10")
    email = String(evidence="0x13eb2a0")
    date_of_birth = DateTime(evidence="0x13eb2bc")
    gender = U32(evidence="0x13eb2f4")
    country_code = String(evidence="0x13eb308")
    opt_in = Bool(evidence="0x13eb31c")
    third_party_opt_in = Bool(evidence="0x13eb330")
    first_name = String(evidence="0x13eb344")
    last_name = String(evidence="0x13eb35c")
    preferred_language = String(evidence="0x13eb36c")
    external_accounts = List(ExternalAccount, evidence="0x13eb3d4", meaning="hypothesis")


class GetAccount(Request, protocol=Protocol.UBI_ACCOUNT_MANAGEMENT, method=3):
    """An error in reply to this stops the client."""


class GetAccountReply(Reply, to=GetAccount):
    account = Nested(UbiAccount, evidence="dispatcher case 0x13ec950")
    #: Whether a Ubisoft account is linked. False sends the player to the sign-in screens.
    exists = Bool(evidence="read at 0x13ec950; UPlayBrowser.ppu.elf 0x13bb0c")


CALLS = (GetAccount,)
