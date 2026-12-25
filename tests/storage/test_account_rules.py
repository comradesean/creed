"""The rules for the texts of a Ubisoft account. Everything is invented."""

import pytest

from acb.storage import AccountProblem, email_problems, name_problems, password_problems

NAME_FORMAT = AccountProblem.NAME_FORMAT
PASSWORD_FORMAT = AccountProblem.PASSWORD_FORMAT
EMAIL_FORMAT = AccountProblem.EMAIL_FORMAT
NAME_IN_PASSWORD = AccountProblem.NAME_IN_PASSWORD


@pytest.mark.parametrize(
    ("username", "problems"),
    [
        ("abc", []),
        ("a" * 15, []),
        ("éé", []),  # four bytes
        ("ab", [NAME_FORMAT]),
        ("a" * 16, [NAME_FORMAT]),
        ("é" * 8, [NAME_FORMAT]),  # sixteen
        ("test\u200bplayer", [NAME_FORMAT]),
        ("a@b", [NAME_FORMAT]),
        ("a\uff20b", [NAME_FORMAT]),  # a wide `@`
    ],
)
def test_a_username(username: str, problems: list[AccountProblem]) -> None:
    assert name_problems(username) == problems


@pytest.mark.parametrize(
    ("password", "problems"),
    [
        ("invented1", []),
        (" 1", []),
        ("1é", []),
        ("invented", [PASSWORD_FORMAT]),
        ("12345678", [PASSWORD_FORMAT]),
        ("invented²", [PASSWORD_FORMAT]),  # no digit of the form
        ("", [PASSWORD_FORMAT]),
        ("invented-secret1", []),  # sixteen
        ("invented-sécret1", []),  # characters, not bytes
        ("invented-secret12", [PASSWORD_FORMAT]),
        ("x" * 17, [PASSWORD_FORMAT]),  # told once
        ("my-TESTplayer1", [NAME_IN_PASSWORD]),
        ("Élodie", [PASSWORD_FORMAT]),
    ],
)
def test_a_password(password: str, problems: list[AccountProblem]) -> None:
    assert password_problems(password, "testplayer1") == problems


def test_a_password_can_have_both_problems() -> None:
    assert password_problems("Élodie", " élodie") == [PASSWORD_FORMAT, NAME_IN_PASSWORD]
    assert password_problems("invented1", "") == []


@pytest.mark.parametrize(
    ("email", "problems"),
    [
        ("player1@example.com", []),
        ("a@bc.", []),
        ("a" * 242 + "@example.com", []),  # 254
        ("a" * 243 + "@example.com", [EMAIL_FORMAT]),
        ("a@b.", [EMAIL_FORMAT]),
        ("@abc.de", [EMAIL_FORMAT]),
        ("abcdefg.de", [EMAIL_FORMAT]),
        ("ab.c@de", [EMAIL_FORMAT]),
        ("player1@example.com\n", [EMAIL_FORMAT]),
        ("player1\u200b@example.com", [EMAIL_FORMAT]),
        ("", [EMAIL_FORMAT]),
    ],
)
def test_an_email_address(email: str, problems: list[AccountProblem]) -> None:
    assert email_problems(email) == problems
