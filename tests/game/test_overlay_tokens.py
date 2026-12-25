"""Which player a token of the Uplay overlay stands for."""

import pytest

from acb.game import OverlayTokens


def test_a_token_names_its_player() -> None:
    tokens = OverlayTokens()
    one, two = tokens.give(1, 65536), tokens.give(2, 65537)
    assert one != two
    assert (tokens.player(one), tokens.player(two)) == (65536, 65537)
    assert len(one) == 32  # 24 bytes, as base64url


def test_a_token_ends_with_its_connection() -> None:
    tokens = OverlayTokens()
    one, two = tokens.give(1, 65536), tokens.give(2, 65536)
    tokens.end(1)
    tokens.end(1)
    tokens.end(3)  # it never had one
    assert tokens.player(one) is None
    assert tokens.player(two) == 65536


def test_a_second_token_replaces_the_first() -> None:
    tokens = OverlayTokens()
    first, second = tokens.give(1, 65536), tokens.give(1, 65537)
    assert tokens.player(first) is None
    assert tokens.player(second) == 65537
    tokens.end(1)
    assert tokens.player(second) is None


@pytest.mark.parametrize("token", ["", "x", "x" * 5000, "é"], ids=["empty", "x", "5 KB", "é"])
def test_an_unknown_token_names_nobody(token: str) -> None:
    tokens = OverlayTokens()
    assert tokens.player(token) is None
    tokens.give(1, 65536)
    assert tokens.player(token) is None


def test_the_token_itself_is_not_kept() -> None:
    tokens = OverlayTokens()
    token = tokens.give(1, 65536)
    assert token not in repr(vars(tokens))
