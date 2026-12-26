"""The life of sessions, without a network."""

import logging
from dataclasses import replace

import pytest
from server_log import caught

from acb.builds import v1_00
from acb.game import (
    Departure,
    GameSession,
    NotInSession,
    OnlinePlayer,
    OnlinePlayers,
    SessionFull,
    Sessions,
    TooManyProperties,
    UnknownSession,
)
from acb.log import Event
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
    """Three players online, the sessions, and a clock that stands still."""

    def __init__(self) -> None:
        self.now = 1000.0
        self.host, self.guest, self.stranger = player(HOST), player(GUEST), player(STRANGER)
        self.players = OnlinePlayers()
        for one in (self.host, self.guest, self.stranger):
            self.players.add(one)
        self.sessions = Sessions(self.players, clock=lambda: self.now)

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


def told(event: Event, *names: str) -> tuple[object, ...]:
    return tuple(event.fields[name] for name in names)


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


def test_who_may_be_told_of_a_session(game: Game) -> None:
    session = game.match()
    other = replace(v1_00.BUILD, name="other")
    assert session.may_be_told_to(v1_00.BUILD)
    assert not session.may_be_told_to(other)
    assert not session.may_be_told_to(None)
    session.build = None
    assert not session.may_be_told_to(None)
    session.build = v1_00.BUILD
    game.sessions.leave(session.key, HOST)
    assert not session.may_be_told_to(v1_00.BUILD)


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
    [event] = caught(caplog, "session.joined")
    assert record.levelno == logging.WARNING
    assert dict(event.fields) == {
        "principal": HOST,
        "session": 1,
        "principals": (HOST,),
        "offline": 3,
        "public": 1,
        "public_slots": 0,
        "private": 0,
        "private_slots": 0,
    }
    assert "3 not online" in str(event)
    assert "1 of 0 public and 0 of 0 private" in str(event)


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
        sessions.add(session.key, STRANGER, [STRANGER], [])
    with pytest.raises(NotInSession):
        sessions.remove(session.key, STRANGER, [GUEST])
    assert (session.properties, session.public, session.private) == (before, [HOST, GUEST], [])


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
    [event] = caught(caplog, "session.not_taken_over")
    assert told(event, "principal", "session") == (STRANGER, 1)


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


# Without a host


@pytest.mark.parametrize("way", ["leave", "remove", "drop"])
def test_a_session_waits_5_minutes_for_a_host(
    game: Game, caplog: pytest.LogCaptureFixture, way: str
) -> None:
    session = game.match()
    game.now += 1000
    if way == "leave":
        game.sessions.leave(session.key, HOST)
    elif way == "remove":
        game.sessions.remove(session.key, GUEST, [HOST])
    else:
        game.sessions.drop(HOST)
    game.now += 299
    game.sessions.tick()
    assert list(game.sessions) == [session]
    game.now += 1
    caplog.set_level(logging.INFO, "acb")
    game.sessions.tick()
    assert list(game.sessions) == []
    [record] = caplog.records
    assert record.levelno == logging.INFO
    [event] = caught(caplog, "session.ended")
    assert told(event, "session", "mode", "type") == (1, 4, 1)
    assert event.fields["reason"] == "nobody took it over"
    game.sessions.tick()
    game.sessions.leave(session.key, GUEST)
    assert game.sessions.drop(GUEST) == Departure(ended=[], left=[])


def test_only_so_many_sessions_wait_for_a_host(
    game: Game, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Each is left by another player, of whom a stranger can be any number."""
    monkeypatch.setattr("acb.game.sessions.MOST_WAITING", 3)
    played = game.create(game.stranger)
    left = []
    for number in range(5):
        host = player(70_000 + number)
        game.players.add(host)
        session = game.create(host)
        game.sessions.add(session.key, host.principal, [host.principal, GUEST], [])
        left.append(session)
    # The order in which they are left counts, and not that in which they were made.
    caplog.set_level(logging.INFO, "acb")
    for number in (1, 0, 2, 3, 4):
        game.now += 1
        game.sessions.drop(70_000 + number)
    assert list(game.sessions) == [played, left[2], left[3], left[4]]
    ended = caught(caplog, "session.ended")
    assert [event.fields["session"] for event in ended] == [
        left[1].key.session_id,
        left[0].key.session_id,
    ]
    assert {event.fields["reason"] for event in ended} == {"too many waited for a new host"}


def test_a_session_with_a_host_does_not_end_by_itself(game: Game) -> None:
    session = game.match()
    game.now += 100_000
    game.sessions.tick()
    assert list(game.sessions) == [session]


@pytest.mark.parametrize("way", ["migrate", "publish"])
def test_a_new_host_ends_the_wait(game: Game, way: str) -> None:
    session = game.match()
    game.sessions.leave(session.key, HOST)
    game.now += 299
    if way == "migrate":
        game.sessions.migrate(session.key, game.guest)
    else:
        game.sessions.publish(GUEST, [url(60)])
    game.now += 299
    game.sessions.tick()
    assert list(game.sessions) == [session]

    # It is not what the first host left behind any more.
    second = game.create()
    game.sessions.add(second.key, HOST, [STRANGER], [])
    game.sessions.leave(second.key, HOST)
    assert list(game.sessions) == [session, second]

    # The next wait starts when the new host goes.
    game.sessions.add(session.key, GUEST, [STRANGER], [])
    game.sessions.leave(session.key, GUEST)
    game.now += 299
    game.sessions.tick()
    assert session in list(game.sessions)
    game.now += 1
    game.sessions.tick()
    assert list(game.sessions) == []


@pytest.mark.parametrize("first", ["leave", "remove", "drop"])
@pytest.mark.parametrize("second", ["leave", "remove", "drop", "create"])
def test_a_player_leaves_one_session_without_a_host(
    game: Game, caplog: pytest.LogCaptureFixture, first: str, second: str
) -> None:
    def go(way: str, session: GameSession) -> None:
        if way == "leave":
            game.sessions.leave(session.key, HOST)
        elif way == "remove":
            game.sessions.remove(session.key, GUEST, [HOST])
        elif way == "drop":
            game.sessions.drop(HOST)
        else:
            game.create()

    old = game.match()
    go(first, old)
    new = game.match()
    assert list(game.sessions) == [old, new]
    assert GUEST in old and GUEST in new  # a guest stays in both
    caplog.set_level(logging.INFO, "acb")
    go(second, new)
    assert next(iter(game.sessions)) is new
    assert (new.host, new.public) == (None, [GUEST])
    [ended] = caught(caplog, "session.ended")
    assert told(ended, "session", "reason") == (1, "its host left another one")


@pytest.mark.parametrize("hosted", [0, 1])
def test_a_departure_tells_what_became_of_each_session(game: Game, hosted: int) -> None:
    """The guest hosts one, and is back as a guest in the one that it left without a host."""
    both = [game.match(), game.create(game.stranger)]
    game.sessions.add(both[1].key, STRANGER, [STRANGER, GUEST], [])
    session, left = both[hosted], both[1 - hosted]
    other = left.host
    assert other is not None
    game.sessions.migrate(left.key, game.guest)
    game.sessions.leave(left.key, GUEST)
    game.sessions.add(left.key, other, [GUEST], [])
    game.sessions.migrate(session.key, game.guest)
    assert left.host is None and GUEST in left
    assert game.sessions.drop(GUEST) == Departure(
        ended=[left.key.session_id], left=[session.key.session_id]
    )
    assert list(game.sessions) == [session]
    assert session.host is None


# Hosting one session only


def test_who_takes_a_session_over_leaves_the_one_it_hosts(game: Game) -> None:
    own, match = game.create(game.stranger), game.match()
    game.sessions.add(own.key, STRANGER, [STRANGER, GUEST], [])
    game.sessions.add(match.key, HOST, [STRANGER], [])
    game.sessions.migrate(match.key, game.stranger)
    assert (match.host, own.host, own.public) == (STRANGER, None, [GUEST])
    # It waits for the guest, as any session whose host went.
    game.sessions.migrate(own.key, game.guest)
    assert (own.host, match.host) == (GUEST, STRANGER)
    assert list(game.sessions) == [own, match]


def test_nobody_waits_in_the_session_that_is_left(game: Game) -> None:
    own, match = game.create(game.stranger), game.match()
    game.sessions.add(match.key, HOST, [STRANGER], [])
    game.sessions.migrate(match.key, game.stranger)
    assert list(game.sessions) == [match]
    assert own.host is None


def test_who_takes_nothing_over_leaves_nothing(game: Game) -> None:
    own, match = game.create(game.stranger), game.match()
    game.sessions.migrate(match.key, game.stranger)  # it is not in it
    game.sessions.migrate(own.key, game.stranger)  # it hosts it already
    assert (own.host, match.host) == (STRANGER, HOST)


def test_who_takes_over_stays_a_guest_elsewhere(game: Game) -> None:
    match, other = game.match(), game.create(game.stranger)
    game.sessions.add(other.key, STRANGER, [GUEST], [])
    game.sessions.migrate(match.key, game.guest)
    assert (match.host, other.host, other.public) == (GUEST, STRANGER, [GUEST])


def test_a_player_takes_back_what_it_left(game: Game) -> None:
    """The session that it leaves for it does not end it."""
    first = game.match()
    game.sessions.leave(first.key, HOST)
    second = game.create()
    game.sessions.add(second.key, HOST, [HOST, STRANGER], [])
    game.sessions.add(first.key, GUEST, [HOST], [])
    game.sessions.migrate(first.key, game.host)
    assert list(game.sessions) == [first, second]
    assert (first.host, second.host, second.public) == (HOST, None, [STRANGER])


def test_what_one_player_left_does_not_count_for_another(game: Game) -> None:
    first, second = game.match(), game.create(game.stranger)
    game.sessions.add(second.key, STRANGER, [GUEST], [])
    game.sessions.leave(first.key, HOST)
    game.sessions.leave(second.key, STRANGER)
    assert list(game.sessions) == [first, second]
    # A guest that goes does not leave it without a host: it had none.
    game.sessions.add(first.key, GUEST, [STRANGER], [])
    game.sessions.add(second.key, GUEST, [HOST], [])
    game.sessions.drop(GUEST)
    assert list(game.sessions) == [first, second]


# Looking up


def test_the_session_a_player_hosts_comes_before_one_it_joined_later(game: Game) -> None:
    own, other = game.match(), game.create(game.stranger)
    game.sessions.add(other.key, STRANGER, [HOST, GUEST], [])
    assert game.sessions.with_player(HOST) is own
    assert game.sessions.with_player(GUEST) is other
    game.sessions.leave(own.key, HOST)
    assert game.sessions.with_player(HOST) is other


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


# The log


@pytest.fixture
def everything(caplog: pytest.LogCaptureFixture) -> pytest.LogCaptureFixture:
    caplog.set_level(logging.DEBUG, "acb")
    return caplog


def test_the_log_of_a_match(game: Game, everything: pytest.LogCaptureFixture) -> None:
    session = game.match()
    game.sessions.migrate(session.key, game.guest)
    game.sessions.leave(session.key, HOST)
    game.sessions.leave(session.key, GUEST)
    events = caught(everything)
    assert [event.name for event in events] == [
        "session.created",
        "session.joined",
        "session.joined",
        "session.taken_over",
        "session.left",
        "session.left",
        "session.ended",
    ]
    assert {event.fields["session"] for event in events} == {1}
    assert {record.name for record in everything.records} == {"acb.matchmaking"}
    assert {record.levelno for record in everything.records} == {logging.INFO}
    assert all(event.who is None for event in events)
    created, _, joined, taken_over, left, _, ended = events
    assert dict(created.fields) == {"principal": HOST, "session": 1, "mode": 4, "type": 1}
    # Not the slots: they are properties, and only a warning needs them.
    assert dict(joined.fields) == {
        "principal": HOST,
        "session": 1,
        "principals": (GUEST,),
        "public": 2,
        "private": 0,
    }
    assert told(taken_over, "principal", "previous", "reason") == (GUEST, HOST, "asked to be host")
    assert dict(left.fields) == {
        "principal": HOST,
        "session": 1,
        "principals": (HOST,),
        "reason": "asked to leave",
        "waits": False,
    }
    assert dict(ended.fields) == {
        "session": 1,
        "mode": 4,
        "type": 1,
        "reason": "its last player went",
    }


@pytest.mark.parametrize("way", ["leave", "remove", "drop", "create", "migrate"])
def test_the_log_of_a_host_that_goes(
    game: Game, everything: pytest.LogCaptureFixture, way: str
) -> None:
    session = game.match()
    other = game.create(game.stranger)
    game.sessions.add(other.key, STRANGER, [HOST], [])
    everything.clear()
    actor = HOST
    if way == "leave":
        game.sessions.leave(session.key, HOST)
        reason = "asked to leave"
    elif way == "remove":
        game.sessions.remove(session.key, GUEST, [HOST, HOST, OFFLINE])
        actor, reason = GUEST, "removed by a player of the session"
    elif way == "drop":
        game.sessions.drop(HOST)
        reason = "went offline"
    elif way == "create":
        game.create()
        reason = "created another session"
    else:
        game.sessions.migrate(other.key, game.host)
        reason = "took over another session"
    [left] = [e for e in caught(everything, "session.left") if e.fields["session"] == 1]
    assert told(left, "principal", "principals", "reason", "waits") == (
        actor,
        (HOST,),
        reason,
        True,
    )
    assert "waits for a new host" in str(left)

    everything.clear()
    game.sessions.publish(GUEST, [url(60)])
    [taken_over] = caught(everything)
    assert told(taken_over, "session", "principal", "previous", "reason") == (
        1,
        GUEST,
        HOST,
        "published its addresses",
    )


def test_what_changes_nothing_is_not_logged(
    game: Game, everything: pytest.LogCaptureFixture
) -> None:
    session = game.match()
    everything.clear()
    game.sessions.leave(session.key, STRANGER)
    game.sessions.remove(session.key, HOST, list(range(OFFLINE, OFFLINE + 64)))
    game.sessions.add(session.key, HOST, [HOST, GUEST], [])  # both are in it
    game.sessions.migrate(session.key, game.host)  # it hosts it already
    game.sessions.publish(HOST, [url(50)])
    assert everything.records == []


def test_a_player_moved_between_the_lists_is_not_logged(
    game: Game, everything: pytest.LogCaptureFixture
) -> None:
    session = game.create(properties=PROPERTIES | {4: 2})
    game.sessions.add(session.key, HOST, [HOST, GUEST], [])
    everything.clear()
    game.sessions.add(session.key, HOST, [], [GUEST])
    assert (session.public, session.private) == ([HOST], [GUEST])
    assert everything.records == []


def test_a_guest_who_leaves_a_session_that_waits_for_a_host(
    game: Game, everything: pytest.LogCaptureFixture
) -> None:
    session = game.match()
    game.sessions.add(session.key, HOST, [STRANGER], [])
    game.sessions.leave(session.key, HOST)
    everything.clear()
    game.sessions.leave(session.key, GUEST)
    [left] = caught(everything)
    assert left.name == "session.left"
    assert told(left, "principal", "principals", "waits") == (GUEST, (GUEST,), True)
    assert "waits for a new host" in str(left)


def test_a_request_with_64_unknown_players_gives_one_event(
    game: Game, everything: pytest.LogCaptureFixture
) -> None:
    session = game.match()
    everything.clear()
    game.sessions.add(session.key, HOST, list(range(OFFLINE, OFFLINE + 64)), [])
    [record] = everything.records
    assert record.levelno == logging.WARNING
    [event] = caught(everything, "session.nobody_joined")
    assert told(event, "principal", "session", "offline") == (HOST, 1, 64)
    assert "principals" not in event.fields


def test_an_update_is_logged_without_the_values(
    game: Game, everything: pytest.LogCaptureFixture
) -> None:
    session = game.create()
    everything.clear()
    # The last is never stored, so nothing about it has changed.
    game.sessions.update(session.key, HOST, listed({0x65: 471147, 0x6F: 471148, 0: 471149}))
    [record] = everything.records
    assert record.levelno == logging.DEBUG
    [event] = caught(everything, "session.updated")
    assert dict(event.fields) == {"principal": HOST, "session": 1, "properties": (0x65, 0x6F)}
    assert "4711" not in repr(event) + str(event)


def test_a_refused_change_is_not_logged_here(
    game: Game, everything: pytest.LogCaptureFixture
) -> None:
    session = game.match()
    everything.clear()
    for change in (
        lambda: game.sessions.update(session.key, STRANGER, []),
        lambda: game.sessions.add(session.key, STRANGER, [STRANGER], []),
        lambda: game.sessions.remove(session.key, STRANGER, [GUEST]),
        lambda: game.create(properties=dict.fromkeys(range(1000, 1065), 0)),
    ):
        with pytest.raises((NotInSession, TooManyProperties)):
            change()
    assert everything.records == []
