"""Introducing players to each other (protocol 0x03), and the addresses they are given."""

import logging

import pytest
from consoles import Console, Lobby, match, messages
from server_log import caught

from acb.messages import Url
from acb.messages.game_session import (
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


def url(last: int, port: int) -> Url:
    return Url("prudp", {"address": f"192.0.2.{last}", "port": str(port), "sid": "15", "odd": "1"})


def request(*principals: int) -> RequestProbeInitiation:
    return RequestProbeInitiation(
        target_urls=[Url("prudp", {"address": "192.0.2.9", "PID": str(one)}) for one in principals]
    )


def probe(console: Console, *principals: int) -> None:
    reply = console.ask(request(*principals), RequestProbeInitiationReply)
    assert reply == RequestProbeInitiationReply()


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
    [event] = caught(caplog)
    assert (event.name, event.who) == ("introduction.requested", lobby.host.caller.who)
    assert dict(event.fields) == {
        "introduced": (lobby.other.principal,),
        "offline": (OFFLINE,),
        "unreachable": (lobby.guest.principal,),
    }
    assert messages(caplog, logging.INFO) == [str(event)]
    assert "192.0.2.101" not in caplog.text + repr(event)  # what the caller registered


def test_an_introduction_of_many_is_one_event(
    lobby: Lobby, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, "acb")
    unknown = tuple(range(OFFLINE, OFFLINE + 16))
    probe(lobby.host, *unknown)
    [event] = caught(caplog)
    assert event.fields["offline"] == unknown


def test_who_names_nobody_else_leaves_no_introduction_in_the_log(
    lobby: Lobby, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG, "acb")
    probe(lobby.host)
    probe(lobby.host, 0, lobby.host.principal)
    assert caught(caplog, "introduction.requested") == []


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
    [event] = caught(caplog, "introduction.unregistered")
    assert messages(caplog, logging.WARNING) == [str(event)]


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

    match(lobby, {3: 8})  # with room for the one who searches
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
    match(lobby)
    [session] = lobby.matchmaking.sessions
    old = lobby.host.player
    caplog.clear()
    lobby.host.register(url(101, 3658))
    assert session.host is None
    assert session.public == [lobby.guest.principal]
    lobby.guest.register(url(102, 3658))
    assert list(lobby.matchmaking.sessions) == []
    left, ended = caught(caplog, "player.offline")
    assert messages(caplog, logging.WARNING) == [str(left), str(ended)]
    assert (left.who, ended.who) == (lobby.host.caller.who, lobby.guest.caller.who)
    assert dict(left.fields) == {"reason": "registered again", "ended": (), "left": (1,)}
    assert dict(ended.fields) == {"reason": "registered again", "ended": (1,), "left": ()}

    assert lobby.host.player is not old
    assert lobby.matchmaking.players.find(lobby.host.principal) is lobby.host.player


def test_a_connection_that_changes_its_player_leaves_no_session(
    lobby: Lobby, caplog: pytest.LogCaptureFixture
) -> None:
    match(lobby)
    before = lobby.host.caller.who
    [session] = lobby.matchmaking.sessions
    first = lobby.host.principal
    lobby.host.caller.principal = OFFLINE
    lobby.host.register(url(101, 3658))
    assert lobby.matchmaking.players.find(first) is None
    assert first not in session
    [event] = caught(caplog, "player.offline")
    assert event.who == before
    assert dict(event.fields) == {
        "reason": "its connection registered as somebody else",
        "ended": (),
        "left": (1,),
    }


def test_each_registration_begins_and_ends_once_in_the_log(
    lobby: Lobby, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, "acb.player")
    lobby.host.caller.connection = 1
    lobby.host.register()  # from here on it has the number
    caplog.clear()
    again = Console(lobby, 1, connection=2)
    lobby.host.register()  # and the first connection comes back
    again.caller.principal = OFFLINE
    again.register()  # the registration that it had is replaced already
    shown = [
        (e.name, e.who and (e.who.connection, e.who.principal), e.fields.get("reason"))
        for e in caught(caplog)
        if e.name != "player.registered"
    ]
    first, other = lobby.host.principal, "registered again on another connection"
    assert shown == [
        ("player.offline", (1, first), other),
        ("player.online", (2, first), None),
        ("player.offline", (2, first), other),
        ("player.online", (1, first), None),
        ("player.online", (2, OFFLINE), None),
    ]
    assert messages(caplog, logging.WARNING) == []  # it cost no session
