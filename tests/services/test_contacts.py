"""Which contacts are in a session (protocol 0x72)."""

import logging
from dataclasses import replace

import pytest
from consoles import Lobby
from server_log import caught

from acb.builds import GameBuild, v1_00
from acb.game import GameSession
from acb.messages.common import SessionProperty
from acb.messages.contacts import (
    ContactSession,
    RetrieveGameSessionFromContact,
    RetrieveGameSessionFromContactReply,
)

#: Private, with two slots, mode 4.
PROPERTIES = {3: 0, 4: 2, 0x65: 7, 0x66: 0, 0x67: 1, 0x6B: 1, 0x6C: 4, 0x6E: 2, 0x70: 0}


def host(
    lobby: Lobby, build: GameBuild | None = v1_00.BUILD, without: int | None = None
) -> GameSession:
    """A private session of the host, with the guest in it."""
    sessions = lobby.matchmaking.sessions
    session = sessions.create(
        lobby.host.player,
        build,
        1,
        [SessionProperty(id=k, value=v) for k, v in PROPERTIES.items() if k != without],
    )
    both = [lobby.host.principal, lobby.guest.principal]
    sessions.add(session.key, lobby.host.principal, [], both)
    return session


def ask(lobby: Lobby, *names: str) -> list[ContactSession]:
    request = RetrieveGameSessionFromContact(session_type=1, names=list(names))
    return lobby.other.ask(request, RetrieveGameSessionFromContactReply).contacts


def test_friends_in_a_private_session(lobby: Lobby) -> None:
    session = host(lobby)
    assert ask(lobby, "testplayer2", "nobody", "testplayer3", "testplayer1") == [
        ContactSession(
            name=console.caller.name,
            principal=console.principal,
            has_session=True,
            unknown_flag=True,
            session=session.result(),
        )
        for console in (lobby.guest, lobby.host)
    ]


def test_the_names_of_friends_are_not_logged(
    lobby: Lobby, caplog: pytest.LogCaptureFixture
) -> None:
    host(lobby)
    caplog.set_level(logging.DEBUG, "acb")
    ask(lobby, "testplayer1", "friend7", "friend8", "friend7")
    [event] = caught(caplog, "contacts.looked_up")
    assert event.who == lobby.other.caller.who
    assert dict(event.fields) == {"names": 3, "found": 1}  # each name once
    logged = caplog.text + "".join(repr(each) for each in caught(caplog))
    assert "friend" not in logged and "testplayer1" not in logged


def test_a_stranger_who_seats_a_host_does_not_hide_its_session(lobby: Lobby) -> None:
    sessions = lobby.matchmaking.sessions
    own = host(lobby)
    listed = [SessionProperty(id=k, value=v) for k, v in PROPERTIES.items()]
    other = sessions.create(lobby.other.player, v1_00.BUILD, 1, listed)
    sessions.add(other.key, lobby.other.principal, [], [lobby.host.principal])
    [found] = ask(lobby, "testplayer1")
    assert found.session.key == own.key


def test_a_name_asked_for_twice_is_answered_once(lobby: Lobby) -> None:
    host(lobby)
    assert len(ask(lobby, "testplayer1", "testplayer1")) == 1


@pytest.mark.parametrize("build", [replace(v1_00.BUILD, name="other"), None])
def test_a_friends_session_of_another_build_is_not_shown(
    lobby: Lobby, build: GameBuild | None
) -> None:
    host(lobby, build)
    assert ask(lobby, "testplayer1") == []


def test_who_has_no_build_is_shown_nothing(lobby: Lobby) -> None:
    host(lobby, None)
    lobby.other.caller.session.build = None
    assert ask(lobby, "testplayer1") == []


def test_a_session_that_is_not_complete_is_not_shown(lobby: Lobby) -> None:
    host(lobby, without=0x65)
    assert ask(lobby, "testplayer1") == []


def test_a_session_without_a_host_is_not_shown(lobby: Lobby) -> None:
    host(lobby)
    lobby.matchmaking.depart(lobby.host.player)
    assert ask(lobby, "testplayer1", "testplayer2") == []


def test_too_many_names_are_refused(lobby: Lobby) -> None:
    host(lobby)
    names = [f"player{number}" for number in range(255)]
    assert len(ask(lobby, *names, "testplayer1")) == 1
    request = RetrieveGameSessionFromContact(session_type=1, names=[*names, "a", "b"])
    assert lobby.other.refusal(request) == 0x80010009
