"""Protocol 0x19, AccountManagement: Quazal's own accounts, beside Ubisoft's (0x1D).

Never captured or logged. The DDL (docs/ddl/mp_scimitar_fin.ddl.md) declares 27 methods, and
the 1.0 programs hold writers for the six below. Their order was read from those writers and from
the reply decoder 0x140b578 of the multiplayer program. The names are the DDL's.
"""

from acb.rmc import Protocol, Reply, Request
from acb.wire import U32, AnyData, Bool, String

_DDL = "DDL, docs/ddl/mp_scimitar_fin.ddl.md"


class CreateAccount(Request, protocol=Protocol.ACCOUNT_MANAGEMENT, method=1):
    principal_name = String(evidence=f"written at 0x13fbcc8; {_DDL}")
    key = String(evidence=f"written at 0x13fbcd8; {_DDL}")
    groups = U32(evidence=f"written at 0x13fbcf0; {_DDL}")
    email = String(evidence=f"written at 0x13fbd00; {_DDL}")


class CreateAccountReply(Reply, to=CreateAccount):
    result = U32(evidence=f"0x140b788; {_DDL}")


class ChangePassword(Request, protocol=Protocol.ACCOUNT_MANAGEMENT, method=4):
    new_key = String(evidence=f"written at 0x13fb720; {_DDL}")


class ChangePasswordReply(Reply, to=ChangePassword):
    result = Bool(evidence=f"0x140b7b8; {_DDL}")


class CreateAccountWithCustomData(Request, protocol=Protocol.ACCOUNT_MANAGEMENT, method=21):
    principal_name = String(evidence=f"written at 0x13fe9d0; {_DDL}")
    key = String(evidence=f"written at 0x13fe9e0; {_DDL}")
    groups = U32(evidence=f"written at 0x13fe9f8; {_DDL}")
    email = String(evidence=f"written at 0x13fea08; {_DDL}")
    public_data = AnyData(evidence=f"written at 0x13fea3c; {_DDL}")
    private_data = AnyData(evidence=f"written at 0x13fea6c; {_DDL}")


class CreateAccountWithCustomDataReply(Reply, to=CreateAccountWithCustomData):
    pass


class UpdateAccount(Request, protocol=Protocol.ACCOUNT_MANAGEMENT, method=23):
    key = String(evidence=f"written at 0x1403340; {_DDL}")
    email = String(evidence=f"written at 0x1403350; {_DDL}")
    public_data = AnyData(evidence=f"written at 0x1403384; {_DDL}")
    private_data = AnyData(evidence=f"written at 0x14033b4; {_DDL}")


class UpdateAccountReply(Reply, to=UpdateAccount):
    pass


class ChangePasswordByGuest(Request, protocol=Protocol.ACCOUNT_MANAGEMENT, method=24):
    principal_name = String(evidence=f"written at 0x1402da4; {_DDL}")
    email = String(evidence=f"written at 0x1402db4; {_DDL}")
    key = String(evidence=f"written at 0x1402dc4; {_DDL}")


class ChangePasswordByGuestReply(Reply, to=ChangePasswordByGuest):
    pass


class CustomCreateAccount(Request, protocol=Protocol.ACCOUNT_MANAGEMENT, method=26):
    principal_name = String(evidence=f"written at 0x140366c; {_DDL}")
    key = String(evidence=f"written at 0x140367c; {_DDL}")
    groups = U32(evidence=f"written at 0x1403694; {_DDL}")
    email = String(evidence=f"written at 0x14036a4; {_DDL}")
    auth_data = AnyData(evidence=f"written at 0x14036d8; {_DDL}")


class CustomCreateAccountReply(Reply, to=CustomCreateAccount):
    pid = U32(evidence=f"0x140b8ac; {_DDL}")


CALLS = (
    CreateAccount,
    ChangePassword,
    CreateAccountWithCustomData,
    UpdateAccount,
    ChangePasswordByGuest,
    CustomCreateAccount,
)
