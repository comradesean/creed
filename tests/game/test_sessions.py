"""The life of sessions, without a network."""

import logging

import pytest

from acb.builds import v1_00
from acb.game import (
    Departure,
    GameSession,
    NotInSession,
    OnlinePlayer,
    OnlinePlayers,
    SessionFull,
    Sessions,
    UnknownSession,
)
from acb.messages import Url
from acb.messages.common import SessionAttribute, SessionKey, SessionProperty

HOST, GUEST, STRANGER = 65536, 65537, 65538
OFFLINE = 65539

#: What a host of a public session sends, but for the values that do not matter here.
PROPERTIES = {
    0x6E: 1,
    0x6C: 4,
    3: 8,
    4: 0,
    0x65: 7,
    0x66: 0,
    0x67: 1,
    0x6B: 1,
}


def url(last: int, port: int = 3658) -> Url:
    return Url("prudp", {"address": f"192.0.2.{last}", "port": str(port)})


def player(principal: int) -> OnlinePlayer:
    number = principal - HOST + 1
    return OnlinePlayer(
        principal,
        f"testplayer{number}",
        urls=[url(number)],
        public_url=url(number + 100),
        push=lambda probe: True,
    )


class Game:
    """Three players online, and the sessions."""

    def __init__(self) -> None:
        self.host, self.guest, self.stranger = player(HOST), player(GUEST), player(STRANGER)
        self.players = OnlinePlayers()
        for one in (self.host, self.guest, self.stranger):
            self.players.add(one)
        self.sessions = Sessions(self.players)

    def create(
        self, host: OnlinePlayer | None = None, properties: dict[int, int] | None = None
    ) -> GameSession:
        return self.sessions.create(
            host or self.host, v1_00.BUILD, 1, listed(properties or PROPERTIES)
        )

    def match(self) -> GameSession:
        """A session with its host and the guest in it."""
        session = self.create()
        self.sessions.add(session.key, HOST, [HOST], [])
        self.sessions.add(session.key, HOST, [GUEST], [])
        return session


@pytest.fixture
def game() -> Game:
    return Game()


def listed(properties: dict[int, int]) -> list[SessionProperty]:
    return [SessionProperty(id=key, value=value) for key, value in properties.items()]


def described(session: GameSession) -> list[tuple[int, int]]:
    return [(each.id, each.value) for each in session.result().properties]


def counts(session: GameSession) -> tuple[int, int]:
    found = dict(described(session))
    return found[5], found[6]


def warnings(caplog: pytest.LogCaptureFixture) -> int:
    return sum(record.levelno == logging.WARNING for record in caplog.records)


def test_the_life_of_a_match(game: Game) -> None:
    sessions, host, guest = game.sessions, game.host, game.guest
    session = game.create()
    key = session.key
    assert (session.host, counts(session)) == (HOST, (0, 0))
    assert session.urls == [*host.urls, host.public_url]

    sessions.add(key, HOST, [HOST], [])
    assert (session.host, counts(session)) == (HOST, (1, 0))

    assert sessions.publish(HOST, [url(50)]) is session
    assert (session.host, session.urls) == (HOST, [url(50)])

    sessions.add(key, HOST, [GUEST], [])
    assert (session.host, counts(session)) == (HOST, (2, 0))

    assert sessions.migrate(key, guest) == key
    assert (session.host, counts(session)) == (GUEST, (2, 0))
    assert session.urls == [*guest.urls, guest.public_url]

    assert sessions.publish(GUEST, [url(60)]) is session
    assert session.urls == [url(60)]

    sessions.remove(key, GUEST, [HOST])
    assert (session.host, counts(session)) == (GUEST, (1, 0))

    sessions.leave(key, HOST)
    assert (session.host, counts(session), session.urls) == (GUEST, (1, 0), [url(60)])
    assert list(sessions) == [session]

    sessions.leave(key, GUEST)
    assert list(sessions) == []


# Creating


def test_ids_count_up_and_the_type_is_the_request_s(game: Game) -> None:
    first = game.sessions.create(game.host, None, 1, [])
    second = game.sessions.create(game.guest, v1_00.BUILD, 9, [])
    assert first.key == SessionKey(type_id=1, session_id=1)
    assert second.key == SessionKey(type_id=9, session_id=2)
    assert (first.build, second.build) == (None, v1_00.BUILD)
    assert list(game.sessions) == [first, second]
    game.sessions.leave(second.key, GUEST)
    assert game.create(game.guest).key.session_id == 3


def test_a_session_gets_the_properties_it_needs(game: Game) -> None:
    session = game.sessions.create(game.host, None, 1, listed({0: 2, 0x6C: 4, 5: 3, 6: 3}))
    assert session.properties == {0x6C: 4, 0x69: 0, 0x6A: 6, 3: 0, 4: 0}


def test_what_the_host_set_is_kept(game: Game) -> None:
    sent = {4: 8, 3: 2, 0x6A: 3, 0x69: 1}
    assert game.create(properties=sent).properties == sent


def test_a_new_session_ends_the_old_one(game: Game) -> None:
    old = game.create()
    game.sessions.add(old.key, HOST, [HOST], [])
    new = game.create()
    assert list(game.sessions) == [new]


def test_a_new_session_takes_its_host_out_of_the_one_it_had_joined(game: Game) -> None:
    joined = game.match()
    made = game.create(game.guest)
    assert list(game.sessions) == [joined, made]
    assert (joined.host, joined.public) == (HOST, [HOST])


# Describing


def test_a_result_has_the_properties_in_order_and_then_the_counts(game: Game) -> None:
    session = game.create()
    game.sessions.add(session.key, HOST, [HOST], [GUEST])
    result = session.result()
    assert (result.key, result.host_principal, result.urls) == (session.key, HOST, session.urls)
    assert described(session) == [*PROPERTIES.items(), (0x69, 0), (0x6A, 6), (5, 1), (6, 1)]


def test_a_session_without_a_host_has_no_result(game: Game) -> None:
    session = game.match()
    game.sessions.drop(HOST)
    with pytest.raises(ValueError, match="without a host"):
        session.result()


def test_the_counts_of_a_client_are_ignored(game: Game) -> None:
    session = game.create()
    game.sessions.add(session.key, HOST, [HOST], [])
    game.sessions.update(session.key, HOST, listed({5: 7, 6: 7}))
    assert counts(session) == (1, 0)


@pytest.mark.parametrize("missing", [0x65, 0x66, 0x67, 0x6B, 0x6C, 0x6E])
def test_a_session_with_a_missing_property_is_not_complete(game: Game, missing: int) -> None:
    assert game.create().complete
    session = game.create(properties={k: v for k, v in PROPERTIES.items() if k != missing})
    assert not session.complete
    with pytest.raises(UnknownSession):
        game.sessions.describe(session.key, v1_00.BUILD)
    game.sessions.update(session.key, HOST, listed({missing: 1}))
    assert session.complete


def test_a_session_without_a_url_is_not_complete(game: Game) -> None:
    session = game.create()
    game.sessions.publish(HOST, [])
    assert not session.complete


def test_describe_finds_a_session_with_room(game: Game) -> None:
    session = game.match()
    assert game.sessions.describe(session.key, v1_00.BUILD) is session


@pytest.mark.parametrize(
    ("slots", "public", "private", "is_private"),
    [
        ({3: 1, 4: 0}, [HOST], [], False),
        ({3: 0, 4: 1}, [], [HOST], True),
        ({3: 1, 4: 1}, [HOST], [GUEST], False),
        ({3: 0, 4: 0}, [], [], False),
    ],
)
def test_a_full_session_is_not_described(
    game: Game, slots: dict[int, int], public: list[int], private: list[int], is_private: bool
) -> None:
    session = game.create(properties=PROPERTIES | slots)
    game.sessions.add(session.key, HOST, public, private)
    with pytest.raises(SessionFull) as caught:
        game.sessions.describe(session.key, v1_00.BUILD)
    assert caught.value.private is is_private


def test_room_in_one_list_is_enough(game: Game) -> None:
    session = game.create(properties=PROPERTIES | {3: 1, 4: 1})
    game.sessions.add(session.key, HOST, [HOST], [])
    assert game.sessions.describe(session.key, v1_00.BUILD) is session


# Changing


def test_an_update_changes_what_it_names(game: Game) -> None:
    session = game.create()
    before = dict(session.properties)
    game.sessions.update(session.key, HOST, listed({0x65: 9, 0x6F: 3, 0: 2}))
    assert session.properties == before | {0x65: 9, 0x6F: 3}


def test_a_player_is_in_one_list_once(game: Game) -> None:
    session = game.create()
    game.sessions.add(session.key, HOST, [HOST, HOST], [])
    game.sessions.add(session.key, HOST, [HOST], [])
    assert (session.public, session.private) == ([HOST], [])
    game.sessions.add(session.key, HOST, [], [HOST])
    assert (session.public, session.private) == ([], [HOST])
    game.sessions.add(session.key, HOST, [HOST], [])
    assert (session.public, session.private) == ([HOST], [])


def test_a_player_named_for_both_lists_is_in_one(game: Game) -> None:
    session = game.create()
    game.sessions.add(session.key, HOST, [HOST, GUEST], [GUEST])
    assert (session.public, session.private) == ([HOST], [GUEST])
    assert counts(session) == (1, 1)


def test_a_player_who_is_offline_is_not_added(game: Game, caplog: pytest.LogCaptureFixture) -> None:
    session = game.create()
    game.sessions.add(session.key, HOST, [HOST, OFFLINE], [])
    assert session.public == [HOST]
    assert counts(session) == (1, 0)
    assert warnings(caplog) == 1


def test_a_stranger_who_is_offline_does_not_get_in(
    game: Game, caplog: pytest.LogCaptureFixture
) -> None:
    session = game.match()
    game.sessions.add(session.key, OFFLINE, [OFFLINE], [])
    assert OFFLINE not in session
    assert (session.public, session.private) == ([HOST, GUEST], [])
    assert warnings(caplog) == 1


def test_more_players_than_slots_are_accepted(game: Game, caplog: pytest.LogCaptureFixture) -> None:
    session = game.create(properties=PROPERTIES | {3: 1})
    game.sessions.add(session.key, HOST, [HOST], [])
    assert warnings(caplog) == 0
    game.sessions.add(session.key, HOST, [GUEST], [])
    assert session.public == [HOST, GUEST]
    assert warnings(caplog) == 1


def test_one_call_logs_one_line(game: Game, caplog: pytest.LogCaptureFixture) -> None:
    session = game.create(properties=PROPERTIES | {3: 0})
    game.sessions.add(session.key, HOST, [HOST, OFFLINE, OFFLINE + 1], [OFFLINE + 2])
    [record] = caplog.records
    assert "3 players are not online" in record.getMessage()
    assert "1 of 0 public, 0 of 0 private" in record.getMessage()


def test_a_stranger_changes_nothing(game: Game) -> None:
    sessions, session = game.sessions, game.match()
    before = dict(session.properties)
    with pytest.raises(NotInSession):
        sessions.update(session.key, STRANGER, listed({0x65: 9}))
    with pytest.raises(NotInSession):
        sessions.add(session.key, STRANGER, [STRANGER], [GUEST])
    with pytest.raises(NotInSession):
        sessions.add(session.key, STRANGER, [], [])
    with pytest.raises(NotInSession):
        sessions.remove(session.key, STRANGER, [GUEST])
    assert (session.properties, session.public, session.private) == (before, [HOST, GUEST], [])

    sessions.add(session.key, STRANGER, [STRANGER], [])
    assert session.public == [HOST, GUEST, STRANGER]


def test_a_guest_may_change_the_session(game: Game) -> None:
    session = game.match()
    game.sessions.update(session.key, GUEST, listed({0x65: 9}))
    game.sessions.add(session.key, GUEST, [STRANGER], [])
    game.sessions.remove(session.key, GUEST, [STRANGER])
    assert (session.properties[0x65], session.public) == (9, [HOST, GUEST])


@pytest.mark.parametrize("wrong", [{"session_id": 99}, {"type_id": 2}])
def test_a_key_that_is_not_there(game: Game, wrong: dict[str, int]) -> None:
    sessions, session = game.sessions, game.match()
    key = SessionKey(**({"type_id": 1, "session_id": 1} | wrong))
    with pytest.raises(UnknownSession):
        sessions.update(key, HOST, [])
    with pytest.raises(UnknownSession):
        sessions.add(key, HOST, [HOST], [])
    with pytest.raises(UnknownSession):
        sessions.migrate(key, game.guest)
    with pytest.raises(UnknownSession):
        sessions.describe(key, v1_00.BUILD)
    sessions.remove(key, HOST, [GUEST])
    sessions.leave(key, HOST)
    assert (session.host, session.public) == (HOST, [HOST, GUEST])


# Another host


def test_a_stranger_does_not_take_a_session_over(
    game: Game, caplog: pytest.LogCaptureFixture
) -> None:
    session = game.match()
    before = list(session.urls)
    assert game.sessions.migrate(session.key, game.stranger) == session.key
    assert (session.host, session.urls) == (HOST, before)
    assert warnings(caplog) == 1


def test_a_host_that_goes_leaves_the_session_to_the_others(game: Game) -> None:
    sessions, guest, session = game.sessions, game.guest, game.match()
    sessions.drop(HOST)
    assert session.host is None and not session.complete
    with pytest.raises(UnknownSession):
        sessions.describe(session.key, v1_00.BUILD)
    sessions.migrate(session.key, guest)
    assert session.host == GUEST and session.urls == [*guest.urls, guest.public_url]
    assert session.complete


def test_a_guest_takes_over_by_publishing(game: Game) -> None:
    session = game.match()
    assert game.sessions.publish(GUEST, [url(60)]) is None  # there is a host
    game.sessions.leave(session.key, HOST)
    assert game.sessions.publish(STRANGER, [url(70)]) is None
    assert game.sessions.publish(GUEST, [url(60)]) is session
    assert (session.host, session.urls) == (GUEST, [url(60)])


def test_the_session_a_player_hosts_comes_before_one_without_a_host(game: Game) -> None:
    waiting, own = game.match(), game.create(game.stranger)
    game.sessions.add(waiting.key, HOST, [STRANGER], [])
    game.sessions.drop(HOST)
    assert game.sessions.publish(STRANGER, [url(70)]) is own
    assert waiting.host is None


# Going


def test_a_session_ends_with_its_last_player(game: Game) -> None:
    session = game.match()
    number = session.key.session_id
    assert game.sessions.drop(HOST) == Departure(ended=[], left=[number])
    assert list(game.sessions) == [session]
    assert game.sessions.drop(GUEST) == Departure(ended=[number], left=[])
    assert list(game.sessions) == []
    assert game.sessions.drop(GUEST) == Departure(ended=[], left=[])


def test_a_guest_that_goes_frees_its_place(game: Game) -> None:
    session = game.match()
    assert game.sessions.drop(GUEST) == Departure(ended=[], left=[session.key.session_id])
    assert (session.host, session.public) == (HOST, [HOST])


def test_nothing_is_kept_of_a_player_who_left(game: Game) -> None:
    session = game.match()
    game.sessions.drop(GUEST)
    assert list(session.joined) == [HOST]
    game.sessions.add(session.key, HOST, [GUEST], [])
    assert game.sessions.with_player(GUEST) is session


def test_a_host_that_never_joined_ends_its_session(game: Game) -> None:
    session = game.create()
    game.sessions.leave(session.key, HOST)
    assert list(game.sessions) == []


@pytest.mark.parametrize("way", ["leave", "remove"])
def test_a_host_leaves_or_is_removed_as_it_is_dropped(game: Game, way: str) -> None:
    session = game.match()
    if way == "leave":
        game.sessions.leave(session.key, HOST)
    else:
        game.sessions.remove(session.key, HOST, [HOST])
    assert (session.host, session.public, session.urls) == (None, [GUEST], [])
    game.sessions.remove(session.key, GUEST, [GUEST])
    assert list(game.sessions) == []


# Looking up


def test_the_session_a_player_joined_last(game: Game) -> None:
    sessions, first, second = game.sessions, game.create(), game.create(game.stranger)
    assert sessions.with_player(GUEST) is None
    assert sessions.with_player(HOST) is first
    sessions.add(second.key, STRANGER, [GUEST], [])
    sessions.add(first.key, HOST, [GUEST], [])
    assert sessions.with_player(GUEST) is first
    sessions.add(second.key, STRANGER, [GUEST], [])  # it is there already
    assert sessions.with_player(GUEST) is first
    sessions.leave(first.key, GUEST)
    assert sessions.with_player(GUEST) is second


def test_who_is_in_a_session(game: Game) -> None:
    session = game.create()
    assert HOST in session and GUEST not in session
    game.sessions.add(session.key, HOST, [], [GUEST])
    assert GUEST in session


def test_the_most_players_a_search_allows() -> None:
    assert SessionAttribute(0x6D) is SessionAttribute.MAX_CURRENT_SLOTS
