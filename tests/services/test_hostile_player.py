"""A player who means harm. Whatever it repeats, the server keeps little of it, and the others
notice nothing."""

import logging

import pytest
from consoles import PROPERTIES, Lobby, add, create, listed, match

from acb.messages.game_session import (
    AddParticipants,
    AddParticipantsReply,
    LeaveSession,
    LeaveSessionReply,
    MigrateSession,
    MigrateSessionReply,
    RemoveParticipants,
    SearchSessions,
    SearchSessionsReply,
    SendInvitation,
    SendInvitationReply,
    UpdateSession,
)
from acb.rmc import ErrorEnvelope

DENIED = 0x80010009
NOT_IN_SESSION = 0x8012000A
OFFLINE = 70000


def test_many_properties(lobby: Lobby) -> None:
    key = create(lobby.host)
    refused = 0
    for number in range(100):
        first = 1000 + 40 * number
        many = listed({one: 1 for one in range(first, first + 40)})
        answer = lobby.host.envelope(UpdateSession(key=key, properties=many))
        refused += isinstance(answer, ErrorEnvelope)
    assert refused == 99
    search = SearchSessions(type_id=1, query_mode=1)
    [found] = lobby.guest.ask(search, SearchSessionsReply).sessions
    # Its own, the two level bands that it left out, one update and the two counts.
    assert len(found.properties) == len(PROPERTIES) + 2 + 40 + 2


def test_many_sessions_around_one_player(lobby: Lobby) -> None:
    for _ in range(50):
        key = create(lobby.host)
        add(lobby.host, key, lobby.host, lobby.guest)
    sessions = list(lobby.matchmaking.sessions)
    assert [session.host for session in sessions] == [None, lobby.host.principal]
    assert all(lobby.guest.principal in session for session in sessions)


def test_a_stranger_does_not_end_a_session(lobby: Lobby) -> None:
    """It joined by itself, took the session over and removed the others."""
    key = match(lobby)
    stranger, both = lobby.other, [lobby.host.principal, lobby.guest.principal]
    [session] = lobby.matchmaking.sessions
    join = AddParticipants(key=key, public_participants=[stranger.principal])
    assert stranger.refusal(join) == NOT_IN_SESSION
    stranger.ask(MigrateSession(key=key), MigrateSessionReply)
    assert stranger.refusal(RemoveParticipants(key=key, participants=both)) == NOT_IN_SESSION
    stranger.ask(LeaveSession(key=key), LeaveSessionReply)
    assert list(lobby.matchmaking.sessions) == [session]
    assert (session.host, session.public) == (lobby.host.principal, both)


@pytest.mark.parametrize("count", [64, 4000])
def test_many_offline_names(lobby: Lobby, caplog: pytest.LogCaptureFixture, count: int) -> None:
    key = match(lobby)
    caplog.set_level(logging.INFO, "acb")
    names = [OFFLINE + number for number in range(count)]
    requests = (
        (AddParticipants(key=key, public_participants=names), AddParticipantsReply),
        (AddParticipants(key=key, public_participants=[OFFLINE] * count), AddParticipantsReply),
        (SendInvitation(key=key, recipients=names, message="join"), SendInvitationReply),
    )
    for request, reply in requests:
        caplog.clear()
        if count > 64:
            assert lobby.host.refusal(request) == DENIED
        else:
            assert lobby.host.ask(request, reply) == reply()
        assert len(caplog.records) == 1
    [session] = lobby.matchmaking.sessions
    assert session.public == [lobby.host.principal, lobby.guest.principal]
