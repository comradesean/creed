"""What the username, the password and the e-mail address of a Ubisoft account must be like.

They are the rules of the game's own form, and some more.
"""

from enum import Enum, auto

from acb.storage.accounts import spelling_key

_LONGEST_PASSWORD = 16  # where the field of the form ends
_LONGEST_EMAIL = 254  # the longest that mail can be sent to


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
    """What is wrong with a new password for the account of this name. Not for a sign-in: older
    ones can be longer."""
    problems = []
    digits = sum(each in "0123456789" for each in password)
    if digits in (0, len(password)) or len(password) > _LONGEST_PASSWORD:
        problems.append(AccountProblem.PASSWORD_FORMAT)
    name = spelling_key(username)
    if name and name in spelling_key(password):
        problems.append(AccountProblem.NAME_IN_PASSWORD)
    return problems


def email_problems(email: str) -> list[AccountProblem]:
    at, dot = email.rfind("@"), email.rfind(".")
    right = (
        5 <= len(email) <= _LONGEST_EMAIL
        and at >= 1
        and dot >= 4
        and dot > at
        and email.isprintable()
    )
    return [] if right else [AccountProblem.EMAIL_FORMAT]
