"""How a password is kept. Each hash takes most of a second, so there are few.

What is compared is never in an assertion that would print it.
"""

import base64

import pytest

from acb.storage import hash_password, password_matches
from acb.storage import passwords as module

PASSWORD = " invented 1é "


@pytest.fixture(scope="module")
def record() -> str:
    return hash_password(PASSWORD)


@pytest.fixture
def cheap(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(module, "_LOG_N", 4)


def test_the_record_says_how_it_was_made(record: str) -> None:
    kind, log_n, r, p, salt, key = record.split("$")
    assert (kind, log_n, r, p) == ("scrypt", "14", "8", "5")
    sizes = [len(base64.b64decode(each, validate=True)) for each in (salt, key)]
    assert sizes == [16, 32]


def test_only_the_same_password_matches(record: str) -> None:
    assert password_matches(PASSWORD, record) is True
    assert password_matches(PASSWORD.strip(), record) is False


def test_every_character_counts(cheap: None) -> None:
    made = hash_password(PASSWORD)
    for other in PASSWORD.upper(), PASSWORD[1:], PASSWORD + " ", PASSWORD.replace("é", "e"):
        assert password_matches(other, made) is False


def test_the_same_password_has_another_record_each_time(cheap: None) -> None:
    same = hash_password(PASSWORD) == hash_password(PASSWORD)
    assert not same


def test_a_record_made_with_other_costs_still_matches(monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in ("_LOG_N", 5), ("_R", 4), ("_P", 2):
        monkeypatch.setattr(module, name, value)
    made = hash_password(PASSWORD)
    monkeypatch.undo()
    assert password_matches(PASSWORD, made) is True


def test_an_empty_password_is_none(cheap: None) -> None:
    with pytest.raises(ValueError, match="must not be empty"):
        hash_password("")
    key = module._base64(module._derive("", b"salt", 4, 8, 5, 32))
    salt = module._base64(b"salt")
    assert password_matches("", f"scrypt$4$8$5${salt}${key}") is False


@pytest.mark.parametrize(
    "record",
    [
        "",
        "invented1",
        "scrypt$4$8$5$c2FsdA==",
        "scrypt$4$8$5$c2FsdA==$",
        "scrypt$4$8$5$*$c2FsdA==",
        "scrypt$x$8$5$c2FsdA==$c2FsdA==",
        "scrypt$-1$8$5$c2FsdA==$c2FsdA==",
        "scrypt$4$0$5$c2FsdA==$c2FsdA==",
        "argon2id$4$8$5$c2FsdA==$c2FsdA==",
    ],
)
def test_nothing_matches_a_record_that_cannot_be_read(record: str) -> None:
    assert password_matches("invented1", record) is False


def test_text_that_is_no_unicode_raises_nothing_that_quotes_it(cheap: None) -> None:
    """A command line can hold it."""
    assert password_matches("invented1\udcff", hash_password("invented1\udcff")) is True
