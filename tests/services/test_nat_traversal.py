"""Introducing players to each other (protocol 0x03), and the addresses they are given."""

import logging

import pytest
from consoles import Console, Lobby

from acb.messages import Url
from acb.messages.common import SessionProperty
from acb.messages.game_session import (
    AddParticipants,
    AddParticipantsReply,
    CreateSession,
    CreateSessionReply,
    RegisterUrls,
    RegisterUrlsReply,
    SearchSessions,
    SearchSessionsReply,
)
from acb.messages.nat_traversal import (
    InitiateProbe,
    RequestProbeInitiation,
    RequestProbeInitiationExt,
    RequestProbeInitiationReply,
)
from acb.services import Caller, Session

DENIED = 0x80010009
OFFLINE = 65539

#: Public, with eight slots.
PROPERTIES = {3: 8, 4: 0, 0x65: 7, 0x66: 0, 0x67: 1, 0x6B: 1, 0x6C: 4, 0x6E: 1, 0x70: 0}


def url(last: int, port: int) -> Url:
    return Url("prudp", {"address": f"192.0.2.{last}", "port": str(port), "sid": "15", "odd": "1"})


def request(*principals: int) -> RequestProbeInitiation:
    return RequestProbeInitiation(
        target_urls=[Url("prudp", {"address": "192.0.2.9", "PID": str(one)}) for one in principals]
    )


def probe(console: Console, *principals: int) -> None:
    reply = console.ask(request(*principals), RequestProbeInitiationReply)
    assert reply == RequestProbeInitiationReply()


def create(lobby: Lobby) -> None:
    """A session of the host, with the guest in it too."""
    properties = [SessionProperty(id=key, value=value) for key, value in PROPERTIES.items()]
    key = lobby.host.ask(CreateSession(type_id=1, properties=properties), CreateSessionReply).key
    both = [lobby.host.principal, lobby.guest.principal]
    lobby.host.ask(AddParticipants(key=key, public_participants=both), AddParticipantsReply)


def messages(caplog: pytest.LogCaptureFixture, level: int) -> list[str]:
    return [record.getMessage() for record in caplog.records if record.levelno == level]


def test_a_probe_reaches_the_target(lobby: Lobby) -> None:
    lobby.host.register(url(101, 3658), url(102, 3658))
    probe(lobby.host, lobby.guest.principal)
    assert lobby.guest.pushed == [InitiateProbe(url=url(101, 3658))]
    assert lobby.host.pushed == lobby.other.pushed == []


def test_a_caller_without_an_address_is_reached_where_we_saw_it(lobby: Lobby) -> None:
    lobby.host.register()
    probe(lobby.host, lobby.guest.principal)
    assert lobby.guest.pushed == [InitiateProbe(url=lobby.host.player.public_url)]


def test_a_probe_skips_nobody_oneself_and_a_repeat(lobby: Lobby) -> None:
    guest = lobby.guest.principal
    probe(lobby.host, 0, lobby.host.principal, guest, guest, lobby.other.principal, guest)
    assert lobby.host.pushed == []
    assert len(lobby.guest.pushed) == len(lobby.other.pushed) == 1


def test_a_target_that_is_gone_does_not_stop_the_next(
    lobby: Lobby, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, "acb")
    lobby.guest.caller.push = lambda request: False
    probe(lobby.host, OFFLINE, lobby.guest.principal, lobby.other.principal)
    assert len(lobby.other.pushed) == 1
    offline, refused = messages(caplog, logging.INFO)[:2]
    assert str(OFFLINE) in offline
    assert str(lobby.guest.principal) in refused
    assert messages(caplog, logging.WARNING) == []
    assert "192.0.2.101" not in caplog.text  # what the caller registered


def test_nothing_can_be_pushed_to_a_caller_without_a_connection() -> None:
    assert Caller(("192.0.2.1", 3074), Session()).push(InitiateProbe()) is False


def test_a_probe_goes_to_the_newest_registration(lobby: Lobby) -> None:
    again = Console(lobby, 2)
    assert again.principal == lobby.guest.principal
    probe(lobby.host, again.principal)
    assert len(again.pushed) == 1
    assert lobby.guest.pushed == []


def test_who_is_not_registered_is_introduced_to_nobody(
    lobby: Lobby, caplog: pytest.LogCaptureFixture
) -> None:
    lobby.host.caller.player = None
    probe(lobby.host, lobby.guest.principal)
    assert lobby.guest.pushed == []
    assert len(messages(caplog, logging.WARNING)) == 1


def test_seventeen_targets_are_refused(lobby: Lobby) -> None:
    guest = lobby.guest.principal
    assert lobby.host.refusal(request(*[guest] * 17)) == DENIED
    assert lobby.guest.pushed == []
    probe(lobby.host, *[guest] * 16)
    assert len(lobby.guest.pushed) == 1


def test_the_other_way_to_ask_is_refused(lobby: Lobby) -> None:
    assert lobby.host.refusal(RequestProbeInitiationExt()) == DENIED


# The addresses


def ports(lobby: Lobby) -> list[str]:
    """Of the one session that a player finds who is not in it."""
    [session] = lobby.other.ask(SearchSessions(type_id=1), SearchSessionsReply).sessions
    return [url.params["port"] for url in session.urls]


@pytest.mark.parametrize(("remap", "port"), [(True, "3659"), (False, "3658")])
def test_the_port_other_players_get(lobby: Lobby, remap: bool, port: str) -> None:
    lobby.host.register(url(101, 3658), url(102, 3074))
    probe(lobby.host, lobby.guest.principal)
    assert lobby.guest.pushed == [InitiateProbe(url=url(101, int(port)))]

    create(lobby)
    assert ports(lobby) == [port, "3074", "3074"]  # the last is the public one
    urls = [url(102, 3074), url(101, 3658)]
    lobby.host.ask(RegisterUrls(urls=urls), RegisterUrlsReply)
    assert ports(lobby) == ["3074", port]

    lobby.host.register(*urls)
    probe(lobby.host, lobby.guest.principal)
    assert lobby.guest.pushed[1:] == [InitiateProbe(url=url(102, 3074))]


@pytest.mark.parametrize("remap", [True])
def test_the_port_we_saw_is_not_corrected(lobby: Lobby, remap: bool) -> None:
    lobby.host.caller.address = ("192.0.2.1", 3658)
    lobby.host.register(url(101, 3658))
    assert lobby.host.player.urls == [url(101, 3659)]
    assert lobby.host.player.public_url.port == 3658


# Registering again


def test_registering_again_ends_the_old_session(
    lobby: Lobby, caplog: pytest.LogCaptureFixture
) -> None:
    create(lobby)
    [session] = lobby.matchmaking.sessions
    old = lobby.host.player
    lobby.host.register(url(101, 3658))
    assert session.host is None
    assert session.public == [lobby.guest.principal]
    lobby.guest.register(url(102, 3658))
    assert list(lobby.matchmaking.sessions) == []
    left, ended = messages(caplog, logging.WARNING)
    assert str(lobby.host.principal) in left and "left [1]" in left
    assert str(lobby.guest.principal) in ended and "ended [1]" in ended

    # The old registration went with the new one, not only behind it.
    assert lobby.host.player is not old
    assert lobby.matchmaking.players.remove(lobby.host.player)


def test_a_connection_that_changes_its_player_leaves_no_session(lobby: Lobby) -> None:
    create(lobby)
    [session] = lobby.matchmaking.sessions
    first = lobby.host.principal
    lobby.host.caller.principal = OFFLINE
    lobby.host.register(url(101, 3658))
    assert lobby.matchmaking.players.find(first) is None
    assert first not in session
