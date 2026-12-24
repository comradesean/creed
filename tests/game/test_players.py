"""Who is online."""

from acb.game import OnlinePlayer, OnlinePlayers
from acb.messages import Url

PLAYER = 65536


def registration(principal: int = PLAYER) -> OnlinePlayer:
    url = Url("prudp", {"address": "192.0.2.1", "port": "3658"})
    return OnlinePlayer(principal, "testplayer1", [url], url, push=lambda probe: True)


def test_a_player_is_found_until_it_is_removed() -> None:
    players, player = OnlinePlayers(), registration()
    assert players.find(PLAYER) is None
    players.add(player)
    assert players.find(PLAYER) is player
    assert players.find(PLAYER + 1) is None
    assert players.remove(player) is True
    assert players.find(PLAYER) is None


def test_a_newer_registration_replaces_the_older_one() -> None:
    players, old, new = OnlinePlayers(), registration(), registration()
    players.add(old)
    players.add(new)
    assert players.find(PLAYER) is new
    assert players.remove(old) is False
    assert players.find(PLAYER) is new
    assert players.remove(new) is True
    assert players.find(PLAYER) is None


def test_the_older_registration_does_not_come_back() -> None:
    players, old, new = OnlinePlayers(), registration(), registration()
    players.add(old)
    players.add(new)
    assert players.remove(new) is True
    assert players.find(PLAYER) is None
    assert players.remove(old) is False


def test_a_registration_removed_twice_does_not_touch_another() -> None:
    players, old, new = OnlinePlayers(), registration(), registration()
    players.add(old)
    players.remove(old)
    players.add(new)
    assert players.remove(old) is False
    assert players.find(PLAYER) is new
