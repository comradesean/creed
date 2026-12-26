"""Ubisoft accounts of a test, made and signed in to with a password. The server does the same in
steps, as the hash is made on another thread."""

from acb.storage import Account, Accounts, NewAccount, hash_password, password_matches


def make_account(accounts: Accounts, new: NewAccount, principal: int, password: str) -> Account:
    return accounts.create(new, principal, hash_password(password))


def sign_in(accounts: Accounts, login: str, password: str, principal: int) -> Account | None:
    found = accounts.record_for(login)
    if found is None or not password_matches(password, found[1]):
        return None
    return accounts.link(*found, principal)
