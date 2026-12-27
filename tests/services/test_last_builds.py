"""The version of a console that registers and does not ask for its settings archive, as one that
starts by accepting an invitation."""

import pytest
from consoles import Console, Lobby, create, listed

from acb.builds import GameBuild, v1_00, v1_05
from acb.messages.authentication import Login, LoginReply
from acb.messages.game_info import GetFileListOnGameStorage, GetFileListOnGameStorageReply
from acb.messages.game_session import SearchSessions, SearchSessionsReply
from acb.messages.persistent_store import GetItem
from acb.messages.secure import Register, RegisterEx, RegisterExReply, RegisterReply
from acb.services import Session
from acb.services.last_builds import LastBuilds

OLD, NEW = v1_00.BUILD, v1_05.BUILD
UNKNOWN_ARCHIVE = "gamesettings_C1_D2_S3.cxb"


def ask_for(console: Console, archive: str) -> None:
    """As the game does after a registration. The lobby has no archives, which does not matter."""
    request = GetFileListOnGameStorage(max_elements=50, name=archive)
    console.ask(request, GetFileListOnGameStorageReply)


def start(console: Console, archive: str | None = None) -> None:
    """The game starts, and signs in from a new port."""
    console.caller.session = Session()
    console.ask(RegisterEx(), RegisterExReply)
    if archive is not None:
        ask_for(console, archive)


def found(console: Console) -> list[int]:
    """The hosts of the sessions that it finds."""
    request = SearchSessions(type_id=1, query_mode=1, parameters=listed({0x6C: 4, 0x70: 0}))
    return [one.host_principal for one in console.ask(request, SearchSessionsReply).sessions]


def test_the_last_build_of_each_player() -> None:
    builds = LastBuilds()
    assert builds.of(65536) is None
    builds.remember(65536, OLD)
    builds.remember(65537, OLD)
    builds.remember(65536, NEW)
    assert (builds.of(65536), builds.of(65537), builds.of(65538)) == (NEW, OLD, None)


def test_the_one_remembered_longest_ago_goes_first() -> None:
    builds = LastBuilds()
    for principal in range(1, 1001):
        builds.remember(principal, OLD)
    builds.remember(1, OLD)  # again, so it is the newest
    builds.of(2)  # to ask changes nothing
    assert builds.of(1000) is OLD
    builds.remember(1001, NEW)
    assert builds.of(2) is None
    assert [builds.of(principal) for principal in (1, 3, 1001)] == [OLD, OLD, NEW]


@pytest.mark.parametrize("build", [OLD, NEW], ids=lambda build: build.name)
def test_who_asks_for_no_archive_plays_its_last_build(lobby: Lobby, build: GameBuild) -> None:
    host, guest, other = lobby.host, lobby.guest, lobby.other
    for console in (host, guest):
        start(console, build.settings_archive)
        start(console)
    start(other, (NEW if build is OLD else OLD).settings_archive)
    create(host)
    assert [session.build for session in lobby.matchmaking.sessions] == [build]
    assert found(guest) == [host.principal]
    assert found(other) == []


def test_both_kinds_of_registration_take_it(lobby: Lobby) -> None:
    start(lobby.host, NEW.settings_archive)
    lobby.host.ask(Register(), RegisterReply)
    assert lobby.host.caller.session.build is NEW


def test_the_build_belongs_to_the_player(lobby: Lobby) -> None:
    """Not to the connection, or to its address."""
    host = lobby.host
    start(host, NEW.settings_archive)
    host.ask(Login(username="testplayer9"), LoginReply)
    host.ask(RegisterEx(), RegisterExReply)
    assert host.caller.session.build is None
    host.ask(Login(username="testplayer1"), LoginReply)
    host.ask(RegisterEx(), RegisterExReply)
    assert host.caller.session.build is NEW


def test_without_a_last_build_nothing_is_found(lobby: Lobby) -> None:
    for console in (lobby.host, lobby.guest):
        start(console)
        assert console.caller.session.build is None
    create(lobby.host)
    assert found(lobby.guest) == []


def test_the_archive_wins_over_the_last_build(lobby: Lobby) -> None:
    host, guest = lobby.host, lobby.guest
    start(host, NEW.settings_archive)
    create(host)
    start(guest, OLD.settings_archive)
    assert found(guest) == []
    start(guest, NEW.settings_archive)
    assert found(guest) == [host.principal]
    start(guest)
    assert found(guest) == [host.principal]


def test_an_unknown_archive_does_not_replace_the_last_build(lobby: Lobby) -> None:
    host = lobby.host
    start(host, NEW.settings_archive)
    ask_for(host, UNKNOWN_ARCHIVE)
    assert host.caller.session.build is None
    start(host)
    assert host.caller.session.build is NEW


def test_the_download_alone_is_remembered(lobby: Lobby) -> None:
    start(lobby.host)
    lobby.host.refusal(GetItem(name=NEW.settings_archive))  # this server does not have it
    start(lobby.host)
    assert lobby.host.caller.session.build is NEW


def test_who_is_not_registered_is_not_remembered(lobby: Lobby) -> None:
    console = lobby.host
    console.caller.player, player = None, console.player
    ask_for(console, NEW.settings_archive)
    assert console.caller.session.build is NEW
    console.caller.player = player
    start(console)
    assert console.caller.session.build is None


def test_who_did_not_sign_in_has_no_last_build(lobby: Lobby) -> None:
    """Everybody who did not would share it."""
    console = lobby.host
    console.caller.principal, console.caller.name = 0, ""
    start(console, NEW.settings_archive)
    start(console)
    assert console.caller.session.build is None
