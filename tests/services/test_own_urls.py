"""The addresses that a player publishes never have the number of another player."""

import logging
import time

import pytest
from consoles import Console, Lobby, create
from server_log import caught

from acb.messages import Url
from acb.messages.game_session import (
    RegisterUrls,
    RegisterUrlsReply,
    SearchSessions,
    SearchSessionsReply,
)
from acb.messages.nat_traversal import RequestProbeInitiation, RequestProbeInitiationReply
from acb.messages.secure import Register, RegisterEx, RegisterExReply, RegisterReply


def url(**more: str) -> Url:
    return Url("prudp", {"address": "192.0.2.50", "port": "3074", **more, "sid": "15"})


def register_ex(console: Console, *urls: Url) -> Url:
    """The address in the reply."""
    return console.ask(RegisterEx(urls=list(urls)), RegisterExReply).public_url


def register(console: Console, *urls: Url) -> Url:
    return console.ask(Register(urls=list(urls)), RegisterReply).public_url


def published(lobby: Lobby) -> list[Url]:
    """What a player finds with the one session."""
    [session] = lobby.other.ask(SearchSessions(type_id=1), SearchSessionsReply).sessions
    return session.urls


@pytest.mark.parametrize("registers", [register_ex, register])
def test_a_registration_with_the_number_of_another(
    lobby: Lobby, caplog: pytest.LogCaptureFixture, registers: type[register_ex]
) -> None:
    host, victim = lobby.host, lobby.guest
    own, others = str(host.principal), str(victim.principal)
    public = registers(host, url(PID=others), url(), url(PID=others), url(PID=own))
    expected = [url(PID=own), url(), url(PID=own), url(PID=own)]
    assert host.player.urls == expected
    assert list(host.player.urls[0].params) == ["address", "port", "PID", "sid"]
    assert public == host.player.public_url
    assert public.params["PID"] == own

    # So a host is itself for whoever finds its session, and in an introduction.
    lobby.host.caller.session.build = lobby.other.caller.session.build
    create(host)
    assert published(lobby) == [*expected, public]
    probe = RequestProbeInitiation(target_urls=[Url("prudp", {"PID": others})])
    host.ask(probe, RequestProbeInitiationReply)
    assert [each.url for each in victim.pushed] == [url(PID=own)]  # type: ignore[attr-defined]

    [event] = caught(caplog, "addresses.of_another")
    assert event.who == host.caller.who
    assert dict(event.fields) == {
        "call": "RegisterEx" if registers is register_ex else "Register",
        "claimed": victim.principal,
        "count": 2,
    }


def test_a_host_that_publishes_the_number_of_another(
    lobby: Lobby, caplog: pytest.LogCaptureFixture
) -> None:
    own, others = str(lobby.host.principal), str(lobby.guest.principal)
    create(lobby.host)
    request = RegisterUrls(urls=[url(PID=others), url(PID=own), url()])
    assert lobby.host.ask(request, RegisterUrlsReply) == RegisterUrlsReply()
    assert published(lobby) == [url(PID=own), url(PID=own), url()]
    [event] = caught(caplog, "addresses.of_another")
    assert event.who == lobby.host.caller.who
    assert dict(event.fields) == {
        "call": "RegisterUrls",
        "claimed": lobby.guest.principal,
        "count": 1,
    }


@pytest.mark.parametrize("text", ["", "0", "none", "-1", "065536", "+65536", "65536 ", "9" * 5000])
def test_any_other_text_is_replaced_too(lobby: Lobby, text: str) -> None:
    """Who reads it may read it in another way than the server."""
    assert lobby.host.principal == 65536
    register_ex(lobby.host, url(PID=text))
    assert lobby.host.player.urls == [url(PID="65536")]


def test_the_players_own_addresses_stay_as_they_are(
    lobby: Lobby, caplog: pytest.LogCaptureFixture
) -> None:
    urls = [url(), url(PID=str(lobby.host.principal), odd="1")]
    register_ex(lobby.host, *urls)
    assert lobby.host.player.urls == urls
    assert "PID" not in lobby.host.player.public_url.params
    lobby.host.caller.session.build = lobby.other.caller.session.build
    create(lobby.host)
    lobby.host.ask(RegisterUrls(urls=urls), RegisterUrlsReply)
    assert published(lobby) == urls
    assert not caught(caplog, "addresses.of_another")


def test_the_warnings_are_limited(lobby: Lobby, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.WARNING, "acb")
    create(lobby.host)
    request = RegisterUrls(urls=[url(PID="5")] * 64)
    for _ in range(25):
        lobby.host.ask(request, RegisterUrlsReply)
        register_ex(lobby.guest, *request.urls)
    # Ten of each kind of service.
    assert len(caught(caplog, "addresses.of_another")) == 20
    caplog.clear()
    lobby.dispatcher.tick(time.monotonic() + 11)
    lobby.dispatcher.close()
    left_out = caught(caplog)
    assert [event.name for event in left_out] == ["addresses.of_another_left_out"] * 2
    assert [dict(event.fields) for event in left_out] == [{"count": 15}] * 2
