"""The calls of protocol 0x2A, from the bytes of the call to those of the reply."""

import logging
from dataclasses import replace

import pytest
from consoles import PROPERTIES, Console, Lobby, add, create, listed, match, messages
from server_log import caught

from acb.builds import GameBuild, v1_00
from acb.game import OnlinePlayer
from acb.messages import Moment, Url, game_session
from acb.messages.common import ResultRange, SessionKey
from acb.messages.game_session import (
    AbandonSession,
    AbandonSessionReply,
    AcceptInvitation,
    AcceptInvitationReply,
    AddParticipants,
    AddParticipantsReply,
    CreateSession,
    CreateSessionReply,
    GetInvitationsReceived,
    GetInvitationsReceivedReply,
    GetSession,
    GetSessionReply,
    Invitation,
    LeaveSession,
    LeaveSessionReply,
    MigrateSession,
    MigrateSessionReply,
    RegisterUrls,
    RegisterUrlsReply,
    RemoveParticipants,
    RemoveParticipantsReply,
    SearchSessions,
    SearchSessionsReply,
    SendInvitation,
    SendInvitationReply,
    SessionSearchResult,
    UpdateSession,
    UpdateSessionReply,
)
from acb.rmc import Reply, Request
from acb.services import Dispatcher, StorageFailures
from acb.services.game_session import GameSessionService

DENIED = 0x80010009
INVALID_KEY = 0x80120003
NO_PUBLIC_SLOT = 0x80120006
NO_PRIVATE_SLOT = 0x80120007
NOT_IN_SESSION = 0x8012000A

PRIVATE = {3: 0, 4: 2, 0x6E: 2}
SEARCH = {0x6B: 1, 0x6C: 4, 0x6D: 1, 0x6E: 1, 0x70: 0}
MISSING = SessionKey(type_id=1, session_id=99)
OTHER_BUILD = replace(v1_00.BUILD, name="other")
PUBLISHED = Url("prudp", {"address": "192.0.2.50", "port": "3658"})


def search(console: Console) -> list[SessionSearchResult]:
    request = SearchSessions(type_id=1, query_mode=1, parameters=listed(SEARCH))
    return console.ask(request, SearchSessionsReply).sessions


def values(result: SessionSearchResult) -> dict[int, int]:
    return {each.id: each.value for each in result.properties}


def test_every_game_session_call_has_a_handler(lobby: Lobby) -> None:
    assert len(game_session.CALLS) == 13
    for kind in game_session.CALLS:
        assert lobby.dispatcher.handles(kind), kind.__name__


def test_host_search_join(lobby: Lobby) -> None:
    key = create(lobby.host)
    add(lobby.host, key, lobby.host)
    published = RegisterUrls(urls=[PUBLISHED])
    assert lobby.host.ask(published, RegisterUrlsReply) == RegisterUrlsReply()
    [result] = search(lobby.guest)
    assert (result.key, result.host_principal, result.urls) == (
        key,
        lobby.host.principal,
        [PUBLISHED],
    )
    assert values(result) == PROPERTIES | {0x69: 0, 0x6A: 6, 5: 1, 6: 0}

    add(lobby.host, key, lobby.guest)
    [session] = lobby.matchmaking.sessions
    assert session.public == [lobby.host.principal, lobby.guest.principal]
    assert search(lobby.other) == []  # it is full


def test_a_new_session_has_the_registered_addresses(lobby: Lobby) -> None:
    create(lobby.host)
    [result] = search(lobby.guest)
    assert result.urls == [*lobby.host.player.urls, lobby.host.player.public_url]


# What is refused


@pytest.mark.parametrize(
    "request_",
    [
        GetSession(key=MISSING),
        UpdateSession(key=MISSING),
        MigrateSession(key=MISSING),
        AddParticipants(key=MISSING),
    ],
    ids=lambda request: type(request).__name__,
)
def test_an_unknown_session(lobby: Lobby, request_: Request) -> None:
    assert lobby.host.refusal(request_) == INVALID_KEY


def test_leaving_an_unknown_session_is_no_error(lobby: Lobby) -> None:
    for request, reply in (
        (LeaveSession(key=MISSING), LeaveSessionReply),
        (AbandonSession(key=MISSING), AbandonSessionReply),
        (RemoveParticipants(key=MISSING), RemoveParticipantsReply),
    ):
        assert lobby.host.ask(request, reply) == reply()


@pytest.mark.parametrize("private", [False, True])
def test_a_full_session(lobby: Lobby, private: bool) -> None:
    key = create(lobby.host, PRIVATE if private else None)
    both = (lobby.host, lobby.guest)
    if private:
        add(lobby.host, key, private=both)
    else:
        add(lobby.host, key, *both)
    code = NO_PRIVATE_SLOT if private else NO_PUBLIC_SLOT
    assert lobby.other.refusal(GetSession(key=key)) == code


def test_a_stranger_changes_nothing(lobby: Lobby) -> None:
    key = match(lobby)
    for request in (
        UpdateSession(key=key, properties=listed({0x65: 8})),
        AddParticipants(key=key, public_participants=[lobby.guest.principal]),
        AddParticipants(key=key, public_participants=[lobby.other.principal]),
        RemoveParticipants(key=key, participants=[lobby.guest.principal]),
    ):
        assert lobby.other.refusal(request) == NOT_IN_SESSION
    [session] = lobby.matchmaking.sessions
    assert session.properties[0x65] == 7
    assert session.public == [lobby.host.principal, lobby.guest.principal]


def test_who_is_not_registered_hosts_nothing(lobby: Lobby) -> None:
    key = match(lobby)
    lobby.matchmaking.players.remove(lobby.guest.player)  # its connection is still open
    assert lobby.guest.refusal(CreateSession(type_id=1, properties=listed(PROPERTIES))) == DENIED
    assert lobby.guest.refusal(MigrateSession(key=key)) == DENIED
    [session] = lobby.matchmaking.sessions
    assert session.host == lobby.host.principal


# The other calls


def test_one_session_is_described_as_in_a_search(lobby: Lobby) -> None:
    key = create(lobby.host)
    [found] = search(lobby.guest)
    assert lobby.guest.ask(GetSession(key=key), GetSessionReply).session == found


@pytest.mark.parametrize("full", [False, True])
@pytest.mark.parametrize("build", [OTHER_BUILD, None])
def test_a_session_of_another_build_is_not_described(
    lobby: Lobby, build: GameBuild | None, full: bool
) -> None:
    key = create(lobby.host, {3: 0} if full else None)
    [session] = lobby.matchmaking.sessions
    session.build = build
    assert lobby.guest.refusal(GetSession(key=key)) == INVALID_KEY
    assert search(lobby.guest) == []


def test_who_has_no_build_sees_no_session(lobby: Lobby) -> None:
    lobby.host.caller.session.build = lobby.guest.caller.session.build = None
    key = create(lobby.host)
    assert lobby.guest.refusal(GetSession(key=key)) == INVALID_KEY
    assert search(lobby.guest) == []


def test_an_update_is_seen_by_others(lobby: Lobby) -> None:
    key = create(lobby.host)
    request = UpdateSession(key=key, properties=listed({0x65: 8}))
    assert lobby.host.ask(request, UpdateSessionReply) == UpdateSessionReply()
    [result] = search(lobby.guest)
    assert values(result)[0x65] == 8


def test_a_player_is_removed(lobby: Lobby) -> None:
    key = match(lobby)
    request = RemoveParticipants(key=key, participants=[lobby.guest.principal])
    assert lobby.host.ask(request, RemoveParticipantsReply) == RemoveParticipantsReply()
    [session] = lobby.matchmaking.sessions
    assert session.public == [lobby.host.principal]


@pytest.mark.parametrize(
    ("request_", "reply"),
    [(LeaveSession, LeaveSessionReply), (AbandonSession, AbandonSessionReply)],
)
def test_a_player_leaves(
    lobby: Lobby, request_: type[LeaveSession | AbandonSession], reply: type[Reply]
) -> None:
    key = match(lobby)
    [session] = lobby.matchmaking.sessions
    assert lobby.guest.ask(request_(key=key), reply) == reply()
    assert session.public == [lobby.host.principal]
    assert lobby.host.ask(request_(key=key), reply) == reply()
    assert list(lobby.matchmaking.sessions) == []


def test_the_successor_becomes_the_host(lobby: Lobby) -> None:
    key = match(lobby)
    assert lobby.guest.ask(MigrateSession(key=key), MigrateSessionReply).key == key
    lobby.host.ask(LeaveSession(key=key), LeaveSessionReply)
    [result] = search(lobby.other)
    assert result.host_principal == lobby.guest.principal
    assert result.urls == [*lobby.guest.player.urls, lobby.guest.player.public_url]


def test_each_published_address_is_corrected(lobby: Lobby) -> None:
    def correct(url: Url) -> Url:
        return Url(url.scheme, url.params | {"port": "3659"})

    lobby.dispatcher = Dispatcher(
        [GameSessionService(lobby.matchmaking, correct)], StorageFailures()
    )
    create(lobby.host)
    second = Url("prudp", {"address": "192.0.2.51", "port": "3658"})
    lobby.host.ask(RegisterUrls(urls=[PUBLISHED, second]), RegisterUrlsReply)
    [result] = search(lobby.guest)
    assert [(url.address, url.port) for url in result.urls] == [
        ("192.0.2.50", 3659),
        ("192.0.2.51", 3659),
    ]


def test_too_many_addresses_are_refused(lobby: Lobby) -> None:
    create(lobby.host)
    lobby.host.ask(RegisterUrls(urls=[PUBLISHED] * 64), RegisterUrlsReply)
    assert lobby.host.refusal(RegisterUrls(urls=[PUBLISHED] * 65)) == DENIED
    [session] = lobby.matchmaking.sessions
    assert session.urls == [PUBLISHED] * 64


@pytest.mark.parametrize(
    ("fits", "more", "reason"),
    [
        (
            {str(number): "" for number in range(128)},
            {"PID": "1"},
            "129 parameters of addresses, at most 128",
        ),
        ({"x": "a" * 4090}, {"y": ""}, "4102 characters of addresses, at most 4096"),
    ],
    ids=["parameters", "characters"],
)
def test_addresses_with_too_much_in_them_are_refused(
    lobby: Lobby,
    fits: dict[str, str],
    more: dict[str, str],
    reason: str,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """One request with thousands of empty parameters took 600 KB for as long as its player was
    online."""
    create(lobby.host)
    large = Url("prudp", fits)
    lobby.host.ask(RegisterUrls(urls=[large]), RegisterUrlsReply)
    assert lobby.host.refusal(RegisterUrls(urls=[large, Url("prudp", more)])) == DENIED
    [event] = caught(caplog, "call.refused")
    assert event.fields["reason"] == reason
    [session] = lobby.matchmaking.sessions
    assert session.urls == [large]


def test_a_session_has_at_most_64_players(lobby: Lobby) -> None:
    key = create(lobby.host)
    [session] = lobby.matchmaking.sessions
    players = lobby.matchmaking.players
    mine = lobby.host.caller.principal
    crowd = list(range(70_000, 70_064))
    for principal in crowd:
        players.add(OnlinePlayer(principal, "", [], PUBLISHED, push=lambda probe: True))

    def add(public: list[int], private: list[int]) -> AddParticipants:
        return AddParticipants(key=key, public_participants=public, private_participants=private)

    lobby.host.ask(add([mine, *crowd[:62]], []), AddParticipantsReply)
    assert lobby.host.refusal(add([], crowd[62:])) == DENIED
    assert (len(session.public), len(session.private)) == (63, 0)
    lobby.host.ask(add([], crowd[61:63]), AddParticipantsReply)
    assert (len(session.public), len(session.private)) == (62, 2)
    # Who is in it already takes no place.
    lobby.host.ask(add([mine, *crowd[:10]], []), AddParticipantsReply)


def test_a_session_has_at_most_64_properties(lobby: Lobby) -> None:
    """The refused call leaves the session as it was."""
    key = create(lobby.host)
    [session] = lobby.matchmaking.sessions
    room = 64 - len(session.properties)
    more = {1000 + number: number for number in range(room + 1)}
    before = dict(session.properties)
    too_many = UpdateSession(key=key, properties=listed(more | {0x65: 8}))
    assert lobby.host.refusal(too_many) == DENIED
    assert session.properties == before

    del more[1000]
    lobby.host.ask(UpdateSession(key=key, properties=listed(more)), UpdateSessionReply)
    assert len(session.properties) == 64
    # A number that is there, that comes twice or that is never stored takes no place.
    again = [*listed({0x65: 9}) * 70, *listed({0: 1, 5: 1, 6: 1})]
    lobby.host.ask(UpdateSession(key=key, properties=again), UpdateSessionReply)
    assert (len(session.properties), session.properties[0x65]) == (64, 9)


def test_a_session_is_not_created_with_more_than_64_properties(
    lobby: Lobby, caplog: pytest.LogCaptureFixture
) -> None:
    """The host keeps the session that it has."""
    match(lobby)
    [old] = lobby.matchmaking.sessions
    # The two level bands are added to them. The marker would be another warning.
    many = PROPERTIES | {0x70: 4} | {1000 + n: 0 for n in range(63 - len(PROPERTIES))}
    caplog.clear()
    assert lobby.host.refusal(CreateSession(type_id=1, properties=listed(many))) == DENIED
    assert len(messages(caplog, logging.WARNING)) == 1
    assert list(lobby.matchmaking.sessions) == [old]
    assert old.public == [lobby.host.principal, lobby.guest.principal]

    del many[1000]
    lobby.host.ask(CreateSession(type_id=1, properties=listed(many)), CreateSessionReply)
    assert [len(one.properties) for one in lobby.matchmaking.sessions if one is not old] == [64]


def test_at_most_64_players_in_one_call(lobby: Lobby) -> None:
    key = match(lobby)
    [session] = lobby.matchmaking.sessions
    host, guest, other = (one.principal for one in (lobby.host, lobby.guest, lobby.other))
    for request in (
        AddParticipants(
            key=key, public_participants=[other] * 32, private_participants=[guest] * 33
        ),
        RemoveParticipants(key=key, participants=[guest] * 65),
        SendInvitation(key=key, recipients=[other] * 65, message="join"),
    ):
        assert lobby.host.refusal(request) == DENIED
    assert (session.public, session.private) == ([host, guest], [])
    assert received(lobby.other) == []

    invite = SendInvitation(key=key, recipients=[other] * 64, message="join")
    lobby.host.ask(invite, SendInvitationReply)
    assert len(received(lobby.other)) == 1
    remove = RemoveParticipants(key=key, participants=[guest] * 64)
    lobby.host.ask(remove, RemoveParticipantsReply)
    assert session.public == [host]
    both = AddParticipants(
        key=key, public_participants=[other] * 32, private_participants=[guest] * 32
    )
    lobby.host.ask(both, AddParticipantsReply)
    assert (session.public, session.private) == ([host, other], [guest])


def test_addresses_without_a_session(lobby: Lobby, caplog: pytest.LogCaptureFixture) -> None:
    match(lobby)
    reply = lobby.guest.ask(RegisterUrls(urls=[PUBLISHED]), RegisterUrlsReply)
    assert reply == RegisterUrlsReply()
    [event] = caught(caplog, "addresses.dropped")
    assert messages(caplog, logging.WARNING) == [str(event)]
    assert event.who == lobby.guest.caller.who
    assert "192.0.2.50" not in caplog.text + repr(event)
    [session] = lobby.matchmaking.sessions
    assert session.host == lobby.host.principal
    assert PUBLISHED not in session.urls


# Invitations


def received(
    console: Console, session_type: int = 0, offset: int = 0, size: int = 0
) -> list[Invitation]:
    request = GetInvitationsReceived(
        session_type=session_type, range=ResultRange(offset=offset, size=size)
    )
    return console.ask(request, GetInvitationsReceivedReply).invitations


def test_an_invitation_comes_back_and_goes_when_accepted(lobby: Lobby) -> None:
    key = create(lobby.host)
    request = SendInvitation(key=key, recipients=[lobby.guest.principal], message="join")
    assert lobby.host.ask(request, SendInvitationReply) == SendInvitationReply()
    [invitation] = received(lobby.guest)
    assert (invitation.key, invitation.sender_principal, invitation.message) == (
        key,
        lobby.host.principal,
        "join",
    )
    assert isinstance(invitation.created, Moment)
    assert invitation.created.to_datetime() is not None
    assert received(lobby.other) == []
    accept = AcceptInvitation(invitation=invitation)
    assert lobby.guest.ask(accept, AcceptInvitationReply) == AcceptInvitationReply()
    assert received(lobby.guest) == []


def test_an_invitation_with_too_long_a_text_is_refused(lobby: Lobby) -> None:
    key = create(lobby.host)
    invite = SendInvitation(key=key, recipients=[lobby.guest.principal], message="a" * 1025)
    assert lobby.host.refusal(invite) == DENIED
    assert received(lobby.guest) == []
    invite.message = "a" * 1024
    lobby.host.ask(invite, SendInvitationReply)
    assert [one.message for one in received(lobby.guest)] == [invite.message]


def test_a_page_of_the_invitations(lobby: Lobby) -> None:
    key = create(lobby.host)
    for text in ("first", "second", "third"):
        lobby.host.ask(
            SendInvitation(key=key, recipients=[lobby.guest.principal], message=text),
            SendInvitationReply,
        )
    assert [one.message for one in received(lobby.guest, 1, offset=1, size=1)] == ["second"]
    assert received(lobby.guest, session_type=2) == []


# The log


def test_the_life_of_a_session_is_logged(lobby: Lobby, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, "acb")
    key = match(lobby)
    lobby.guest.ask(MigrateSession(key=key), MigrateSessionReply)
    lobby.guest.ask(MigrateSession(key=key), MigrateSessionReply)  # it is the host already
    lobby.guest.ask(LeaveSession(key=key), LeaveSessionReply)
    lobby.host.ask(RegisterUrls(urls=[PUBLISHED]), RegisterUrlsReply)
    lobby.host.ask(LeaveSession(key=key), LeaveSessionReply)
    host, guest = lobby.host.principal, lobby.guest.principal
    shown = [(e.name, e.fields["session"], e.fields.get("principal")) for e in caught(caplog)]
    assert shown == [
        ("session.created", 1, host),
        ("session.joined", 1, host),
        ("session.taken_over", 1, guest),
        ("session.left", 1, guest),
        ("session.taken_over", 1, host),
        ("session.left", 1, host),
        ("session.ended", 1, None),
    ]
    named = [e for e in caught(caplog) if "mode" in e.fields]
    assert [(e.fields["mode"], e.fields["type"]) for e in named] == [(4, 1)] * 4
    assert messages(caplog, logging.WARNING) == []


def test_a_new_session_logs_the_end_of_the_old_one(
    lobby: Lobby, caplog: pytest.LogCaptureFixture
) -> None:
    create(lobby.host)
    caplog.set_level(logging.INFO, "acb")
    create(lobby.host, {0x6C: 12})
    assert messages(caplog, logging.WARNING) == []
    left, ended, created = caught(caplog)
    assert (left.name, left.fields["session"]) == ("session.left", 1)
    assert dict(ended.fields) == {
        "session": 1,
        "mode": 4,
        "type": 1,
        "reason": "its last player went",
    }
    assert ended.name == "session.ended"
    assert dict(created.fields) == {
        "principal": lobby.host.principal,
        "session": 2,
        "mode": 12,
        "type": 1,
    }
    assert created.name == "session.created"


def test_a_search_is_logged(lobby: Lobby, caplog: pytest.LogCaptureFixture) -> None:
    create(lobby.host)
    caplog.set_level(logging.DEBUG, "acb")
    search(lobby.guest)
    search(lobby.host)  # it does not find its own
    request = SearchSessions(type_id=1, query_mode=1, parameters=[])
    lobby.guest.ask(request, SearchSessionsReply)
    searched = caught(caplog, "session.searched")
    assert [dict(event.fields) for event in searched] == [
        {"mode": 4, "found": 1},
        {"mode": 4, "found": 0},
        {"mode": None, "found": 1},
    ]
    assert searched[0].who == lobby.guest.caller.who
    assert {r.levelno for r in caplog.records if r.msg in searched} == {logging.DEBUG}
    assert messages(caplog, logging.INFO) == []


@pytest.mark.parametrize(
    ("known", "marker", "warnings"), [(True, 0, 0), (True, 4, 1), (True, None, 1), (False, 0, 1)]
)
def test_a_session_that_others_may_not_find_is_a_warning(
    lobby: Lobby,
    caplog: pytest.LogCaptureFixture,
    known: bool,
    marker: int | None,
    warnings: int,
) -> None:
    if not known:
        lobby.host.caller.session.build = None
    properties = {key: value for key, value in PROPERTIES.items() if key != 0x70}
    if marker is not None:
        properties[0x70] = marker
    request = CreateSession(type_id=1, properties=listed(properties))
    lobby.host.ask(request, CreateSessionReply)
    assert len(messages(caplog, logging.WARNING)) == warnings
    name = "session.marker_unexpected" if known else "session.build_unknown"
    found = caught(caplog, name)
    assert len(found) == warnings
    for event in found:
        assert event.fields["session"] == 1
        assert event.who == lobby.host.caller.who
        if known:
            build = v1_00.BUILD
            assert event.fields["marker"] == marker
            assert (event.fields["build"], event.fields["expected"]) == (
                build.name,
                build.session_marker,
            )


def test_the_contents_of_calls_are_not_logged(
    lobby: Lobby, caplog: pytest.LogCaptureFixture
) -> None:
    """The values of properties, addresses, and what a player wrote."""
    caplog.set_level(logging.DEBUG, "acb")
    key = create(lobby.host, {0x64: 471101, 0x65: 471102})
    lobby.host.ask(UpdateSession(key=key, properties=listed({0x65: 471103})), UpdateSessionReply)
    parameters = listed(SEARCH | {0x64: 471104})
    request = SearchSessions(type_id=1, query_mode=1, parameters=parameters)
    lobby.guest.ask(request, SearchSessionsReply)
    lobby.host.ask(RegisterUrls(urls=[PUBLISHED]), RegisterUrlsReply)
    recipients = [lobby.guest.principal, 70000]
    invite = SendInvitation(key=key, recipients=recipients, message="hunter2")
    lobby.host.ask(invite, SendInvitationReply)
    names = {event.name for event in caught(caplog)}
    assert names >= {
        "session.created",
        "session.updated",
        "session.searched",
        "invitation.recipients_offline",
    }
    logged = caplog.text + "".join(repr(event) for event in caught(caplog))
    for private in ("4711", "192.0.2.50", "hunter2"):
        assert private not in logged
