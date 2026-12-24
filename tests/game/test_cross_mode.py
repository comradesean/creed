"""When a search may be answered with other game modes."""

import pytest

from acb.game import SearchStreaks

PLAYER, OTHER = 65536, 65537


@pytest.fixture
def streaks() -> SearchStreaks:
    return SearchStreaks()


def ladder(streaks: SearchStreaks, mode: int = 6) -> None:
    """The first two searches of Play Now, at 0 and 0.17 seconds. The second is widened."""
    assert not streaks.widened(PLAYER, mode, False, 0.0)
    assert streaks.widened(PLAYER, mode, False, 0.17)


def test_a_mode_that_was_chosen_is_kept(streaks: SearchStreaks) -> None:
    # Player Match searches once and then hosts.
    assert not streaks.widened(PLAYER, 4, False, 0.0)
    for number in range(4):
        assert not streaks.widened(PLAYER, 4, True, 20.0 + number * 13)


def test_play_now_is_widened_from_the_second_search(streaks: SearchStreaks) -> None:
    found = [streaks.widened(PLAYER, 6, False, number * 0.17) for number in range(4)]
    assert found == [False, True, True, True]
    # Two hosts who drew different modes have to find each other.
    assert streaks.widened(PLAYER, 6, True, 21.0)


def test_it_stays_widened_when_the_session_has_another_mode(streaks: SearchStreaks) -> None:
    # Whoever joins a session takes its mode over.
    ladder(streaks)
    assert streaks.widened(PLAYER, 12, True, 21.0)


@pytest.mark.parametrize("mode", [6, 12])
def test_a_search_after_a_session_starts_again(streaks: SearchStreaks, mode: int) -> None:
    ladder(streaks)
    assert streaks.widened(PLAYER, 6, True, 21.0)
    assert not streaks.widened(PLAYER, mode, False, 40.0)
    assert streaks.widened(PLAYER, mode, False, 40.2)


def test_another_mode_starts_again(streaks: SearchStreaks) -> None:
    ladder(streaks)
    assert not streaks.widened(PLAYER, 13, False, 0.34)
    assert streaks.widened(PLAYER, 13, False, 0.51)


@pytest.mark.parametrize("in_session", [False, True])
def test_silence_starts_again(streaks: SearchStreaks, in_session: bool) -> None:
    ladder(streaks)
    assert streaks.widened(PLAYER, 6, in_session, 30.0)  # each search counts from the last
    assert not streaks.widened(PLAYER, 6, in_session, 60.5)


def test_each_player_has_a_streak(streaks: SearchStreaks) -> None:
    assert not streaks.widened(PLAYER, 6, False, 0.0)
    assert not streaks.widened(OTHER, 4, False, 0.05)
    assert streaks.widened(PLAYER, 6, False, 0.17)
    assert not streaks.widened(OTHER, 4, True, 1.0)


def test_a_forgotten_player_starts_again(streaks: SearchStreaks) -> None:
    ladder(streaks)
    streaks.forget(PLAYER)
    streaks.forget(OTHER)  # it never searched
    assert not streaks.widened(PLAYER, 6, False, 0.34)
