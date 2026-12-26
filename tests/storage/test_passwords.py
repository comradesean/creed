"""How a password is kept. Each hash takes most of a second, so there are few.

What is compared is never in an assertion that would print it.
"""

import base64

import pytest

from acb.storage import hash_password, password_matches, record_of_nobody
from acb.storage import passwords as module

PASSWORD = " invented 1é "


@pytest.fixture(scope="module")
def record() -> str:
    return hash_password(PASSWORD)


@pytest.fixture
def cheap(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(module, "_LOG_N", 4)


def test_the_record_says_how_it_was_made(record: str) -> None:
    *costs, salt, key = record.split("$")
    assert costs == ["scrypt", "14", "8", "5"]
    sizes = [len(base64.b64decode(each, validate=True)) for each in (salt, key)]
    assert sizes == [16, 32]


def test_only_the_same_password_matches(record: str) -> None:
    same, trimmed = (password_matches(each, record) for each in (PASSWORD, PASSWORD.strip()))
    assert same
    assert not trimmed


def test_every_character_counts(cheap: None) -> None:
    made = hash_password(PASSWORD)
    for other in PASSWORD.upper(), PASSWORD[1:], PASSWORD + " ", PASSWORD.replace("é", "e"):
        matches = password_matches(other, made)
        assert not matches


def test_the_same_password_has_another_record_each_time(cheap: None) -> None:
    same = hash_password(PASSWORD) == hash_password(PASSWORD)
    assert not same


def test_a_record_made_with_other_costs_still_matches(monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in ("_LOG_N", 5), ("_R", 4), ("_P", 2):
        monkeypatch.setattr(module, name, value)
    made = hash_password(PASSWORD)
    monkeypatch.undo()
    matches = password_matches(PASSWORD, made)
    assert matches


def test_the_record_of_nobody_costs_as_much_as_a_new_one(
    record: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    made = record_of_nobody()
    assert made.split("$")[:4] == record.split("$")[:4]
    assert [len(each) for each in made.split("$")] == [len(each) for each in record.split("$")]
    assert made != record_of_nobody()
    hashed: list[tuple[object, ...]] = []
    derive = module._derive

    def counted(*values: object) -> bytes:
        hashed.append(values[2:])
        return derive(*values)  # type: ignore[arg-type]

    monkeypatch.setattr(module, "_derive", counted)
    for each in made, record:
        matches = password_matches("invented1", each)
        assert not matches
    assert hashed == [(14, 8, 5, 32)] * 2


def test_an_empty_password_is_none(cheap: None) -> None:
    with pytest.raises(ValueError, match="must not be empty"):
        hash_password("")
    key = module._base64(module._derive("", b"salt", 4, 8, 5, 32))
    salt = module._base64(b"salt")
    matches = password_matches("", f"scrypt$4$8$5${salt}${key}")
    assert not matches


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
    matches = password_matches("invented1", record)
    assert not matches


def test_text_that_is_no_unicode_raises_nothing_that_quotes_it(cheap: None) -> None:
    """A command line can hold it."""
    matches = password_matches("invented1\udcff", hash_password("invented1\udcff"))
    assert matches
