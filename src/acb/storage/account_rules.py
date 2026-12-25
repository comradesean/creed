"""What the username, the password and the e-mail address of a Ubisoft account must be like.

They are the rules of the game's own form, and some more.
"""

from enum import Enum, auto

from acb.storage.accounts import spelling_key


class AccountProblem(Enum):
    NAME_FORMAT = auto()
    PASSWORD_FORMAT = auto()
    EMAIL_FORMAT = auto()
    NAME_IN_PASSWORD = auto()


def name_problems(username: str) -> list[AccountProblem]:
    """A name with something invisible in it would look like that of another account. One with an
    `@`, in any spelling, could be the e-mail address of another, which goes first in a sign-in."""
    right = (
        3 <= len(username.encode()) <= 15
        and username.isprintable()
        and "@" not in spelling_key(username)
    )
    return [] if right else [AccountProblem.NAME_FORMAT]


def password_problems(password: str, username: str) -> list[AccountProblem]:
    """What is wrong with a password for the account of this name."""
    problems = []
    digits = sum(each in "0123456789" for each in password)
    if digits in (0, len(password)):
        problems.append(AccountProblem.PASSWORD_FORMAT)
    name = spelling_key(username)
    if name and name in spelling_key(password):
        problems.append(AccountProblem.NAME_IN_PASSWORD)
    return problems


def email_problems(email: str) -> list[AccountProblem]:
    at, dot = email.rfind("@"), email.rfind(".")
    wrong = len(email) < 5 or at < 1 or dot < 4 or dot < at or not email.isprintable()
    return [AccountProblem.EMAIL_FORMAT] if wrong else []
