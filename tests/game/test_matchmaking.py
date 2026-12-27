"""Who finds which session, and what is left of a player who goes."""

from dataclasses import replace

import pytest

from acb.builds import GameBuild, v1_00, v1_05
from acb.game import Departure, GameSession, Matchmaking, OnlinePlayer
from acb.messages import Moment, Url
from acb.messages.common import SessionKey, SessionProperty

HOST, GUEST, SEEKER = 65536, 65537, 65538
V1 = v1_00.BUILD
V1_05 = v1_05.BUILD
OTHER = replace(V1, name="other")

#: Both from capture 20260823-045319-rdv, a public match of mode 4.
CAPTURED_SESSION = {
    7: 0,
    3: 8,
    4: 0,
    0x6C: 4,
    0x6B: 1,
    0x6E: 1,
    0x67: 1,
    0x70: 0,
    0x65: 3484289820,
    0x66: 0,
    0x68: 17,
    0x64: 3326214704,
    0x6F: 0,
}
CAPTURED_SEARCH = {
    0x6D: 7,
    0x6C: 4,
    0x6B: 1,
    0x6E: 1,
    0x64: 3326214704,
    0x68: 17,
    0x67: 1,
    0x69: 0,
    0x6A: 0,
    0x70: 0,
}
#: What 1.05 has besides or instead, by the logs of the old server: a search names no country, and
#: both have 0x72.
OF_1_05 = {0x70: 4, 0x72: 2}
NOTHING = Departure(ended=[], left=[])


def listed(properties: dict[int, int]) -> list[SessionProperty]:
    return [SessionProperty(id=key, value=value) for key, value in properties.items()]


PROPERTIES = listed(CAPTURED_SESSION)


def player(principal: int) -> OnlinePlayer:
    number = principal - HOST + 1
    url = Url("prudp", {"address": f"192.0.2.{number}", "port": "3658"})
    return OnlinePlayer(principal, f"testplayer{number}", [url], url, push=lambda probe: True)


class Lobby:
    """Three players online, and a clock that stands still."""

    def __init__(self, cross_mode: bool = False) -> None:
        self.now = 0.0
        self.matchmaking = Matchmaking(cross_mode=cross_mode, clock=lambda: self.now)
        self.host, self.guest, self.seeker = player(HOST), player(GUEST), player(SEEKER)
        for one in (self.host, self.guest, self.seeker):
            assert self.matchmaking.arrive(one) == NOTHING

    def create(
        self,
        changes: dict[int, int] | None = None,
        *,
        host: OnlinePlayer | None = None,
        build: GameBuild | None = V1,
        public: int = 1,
        private: int = 0,
    ) -> GameSession:
        """A session with so many players. Who they are does not matter."""
        session = self.matchmaking.sessions.create(
            host or self.host, build, 1, listed(CAPTURED_SESSION | (changes or {}))
        )
        session.public.extend(range(70000, 70000 + public))
        session.private.extend(range(80000, 80000 + private))
        return session

    def match(self) -> GameSession:
        """A session with its host and the guest in it."""
        session = self.create(public=0)
        self.matchmaking.sessions.add(session.key, HOST, [HOST, GUEST], [])
        return session

    def search(
        self,
        changes: dict[int, int] | None = None,
        *,
        caller: int = SEEKER,
        build: GameBuild | None = V1,
        query_mode: int = 2,
        without: int | None = None,
    ) -> list[GameSession]:
        wanted = CAPTURED_SEARCH | (changes or {})
        if without is not None:
            del wanted[without]
        return self.matchmaking.search(caller, build, query_mode, listed(wanted))


@pytest.fixture
def lobby() -> Lobby:
    return Lobby()


# Searching


def test_a_captured_search_finds_a_captured_session(lobby: Lobby) -> None:
    session = lobby.create()
    assert lobby.search() == [session]


@pytest.mark.parametrize(("ours", "theirs"), [(V1, OTHER), (V1, None), (None, V1), (None, None)])
def test_builds_do_not_mix(lobby: Lobby, ours: GameBuild | None, theirs: GameBuild | None) -> None:
    lobby.create(build=theirs)
    assert lobby.search(build=ours) == []


@pytest.mark.parametrize("content", [0, 4])
@pytest.mark.parametrize(("ours", "theirs"), [(V1, V1_05), (V1_05, V1)])
def test_equal_properties_do_not_mix_1_0_and_1_05(
    lobby: Lobby, ours: GameBuild, theirs: GameBuild, content: int
) -> None:
    """1.05 without any downloadable content sends 0, as 1.0 does."""
    session = lobby.create({0x70: content}, build=theirs)
    assert lobby.search({0x70: content}, build=ours) == []
    assert lobby.search({0x70: content}, build=theirs) == [session]


@pytest.mark.parametrize("hosts", [0, 1, 2, 3])
@pytest.mark.parametrize("wanted", [1, 2])
def test_the_kind_of_nat_hides_nothing(lobby: Lobby, hosts: int, wanted: int) -> None:
    session = lobby.create(OF_1_05 | {0x72: hosts}, build=V1_05)
    found = lobby.search(OF_1_05 | {0x72: wanted}, build=V1_05, without=0x68)
    assert found == [session]
    told = {each.id: each.value for each in session.result().properties}
    assert told[0x72] == hosts


@pytest.mark.parametrize(("hosts", "wanted"), [(0, 4), (4, 0), (1, 4)])
def test_other_downloadable_content_is_not_found(lobby: Lobby, hosts: int, wanted: int) -> None:
    """Its maps could not be loaded."""
    lobby.create(OF_1_05 | {0x70: hosts}, build=V1_05)
    assert lobby.search(OF_1_05 | {0x70: wanted}, build=V1_05, without=0x68) == []


@pytest.mark.parametrize("country", [0, 17, 99])
def test_a_search_without_a_country_finds_every_country(lobby: Lobby, country: int) -> None:
    session = lobby.create(OF_1_05 | {0x68: country}, build=V1_05)
    assert lobby.search(OF_1_05, build=V1_05, without=0x68) == [session]


def test_nobody_finds_a_session_they_are_in(lobby: Lobby) -> None:
    session = lobby.create()
    assert lobby.search(caller=HOST) == []  # it hosts it, and has not added itself
    lobby.matchmaking.sessions.add(session.key, HOST, [GUEST], [])
    assert lobby.search(caller=GUEST) == []
    assert lobby.search() == [session]


def test_a_dead_host_is_not_found(lobby: Lobby) -> None:
    session = lobby.match()
    assert lobby.search() == [session]
    assert lobby.matchmaking.depart(lobby.host) == Departure([], [session.key.session_id])
    assert lobby.search() == []
    lobby.matchmaking.sessions.migrate(session.key, lobby.guest)
    assert lobby.search() == [session]


@pytest.mark.parametrize("missing", [0x65, 0x66, 0x67, 0x6B, 0x6C, 0x6E])
def test_an_incomplete_session_is_not_found(lobby: Lobby, missing: int) -> None:
    session = lobby.create()
    del session.properties[missing]
    assert lobby.search() == []


@pytest.mark.parametrize(
    ("slots", "public", "private", "search", "found"),
    [
        ({0x6E: 1, 3: 8, 4: 0}, 3, 0, {0x6E: 1, 0x6D: 7}, True),
        ({0x6E: 1, 3: 8, 4: 0}, 8, 0, {0x6E: 1, 0x6D: 8}, False),
        ({0x6E: 2, 3: 0, 4: 8}, 0, 3, {0x6E: 2, 0x6D: 7}, True),
        ({0x6E: 2, 3: 0, 4: 8}, 0, 8, {0x6E: 2, 0x6D: 8}, False),
        # It is its type that hides a private session.
        ({0x6E: 2, 3: 0, 4: 8}, 0, 1, {0x6E: 1, 0x6D: 7}, False),
        # The other pool does not count.
        ({0x6E: 1, 3: 8, 4: 8}, 8, 0, {0x6E: 1, 0x6D: 8}, False),
        ({0x6E: 2, 3: 8, 4: 8}, 0, 8, {0x6E: 2, 0x6D: 8}, False),
        ({0x6E: 1, 3: 8, 4: 8}, 1, 8, {0x6E: 1, 0x6D: 1}, True),
    ],
)
def test_room_is_counted_in_the_session_s_own_pool(
    lobby: Lobby,
    slots: dict[int, int],
    public: int,
    private: int,
    search: dict[int, int],
    found: bool,
) -> None:
    session = lobby.create(slots, public=public, private=private)
    assert lobby.search(search) == ([session] if found else [])


@pytest.mark.parametrize(("most", "found"), [(4, False), (5, True), (6, True)])
def test_a_party_needs_a_session_that_is_empty_enough(lobby: Lobby, most: int, found: bool) -> None:
    lobby.create(public=5)
    assert bool(lobby.search({0x6D: most})) is found


def test_a_first_search_has_no_limit_of_players(lobby: Lobby) -> None:
    session = lobby.create(public=7)
    assert lobby.search(query_mode=1, without=0x6D) == [session]


@pytest.mark.parametrize("number", [0x6C, 0x6E, 0x64, 0x67, 0x68, 0x6B, 0x70])
def test_what_differs_is_not_found(lobby: Lobby, number: int) -> None:
    session = lobby.create()
    assert lobby.search({number: 99}) == []
    assert lobby.search(without=number) == [session]


@pytest.mark.parametrize("number", [0x64, 0x68, 0x70, 0x73])
def test_what_the_session_does_not_have_is_not_compared(lobby: Lobby, number: int) -> None:
    session = lobby.create()
    session.properties.pop(number, None)
    assert lobby.search({number: 99}) == [session]


def test_level_bands_are_ignored(lobby: Lobby) -> None:
    session = lobby.create({0x66: 0, 0x69: 0, 0x6A: 6})
    assert lobby.search({0x69: 4, 0x6A: 5}) == [session]


def test_the_fullest_comes_first_then_the_oldest(lobby: Lobby) -> None:
    sizes = [(1, 0), (3, 0), (2, 0), (3, 0), (1, 0), (1, 3)]  # public and private players
    made = [
        lobby.create(host=player(66000 + number), public=public, private=private)
        for number, (public, private) in enumerate(sizes)
    ]
    assert lobby.search() == [made[5], made[1], made[3], made[2], made[0], made[4]]


def test_at_most_100_are_returned(lobby: Lobby) -> None:
    made = [lobby.create(host=player(66000 + number)) for number in range(101)]
    fullest = lobby.create(host=player(67000), public=2)
    assert lobby.search() == [fullest, *made[:99]]


# Other modes


def test_other_modes_are_found_from_the_second_search() -> None:
    lobby = Lobby(cross_mode=True)
    session = lobby.create({0x6C: 12})
    assert lobby.search(query_mode=1) == []
    assert lobby.search(query_mode=1) == [session]
    assert lobby.search(query_mode=2) == [session]
    lobby.now = 31.0
    assert lobby.search(query_mode=2) == []


def test_version_1_05_counts_with_3_and_4() -> None:
    lobby = Lobby(cross_mode=True)
    session = lobby.create({0x6C: 12})
    found = [lobby.search(query_mode=mode) for mode in (3, 4, 3, 3, 4)]
    assert found == [[], [], [], [session], [session]]


def test_other_modes_are_not_found_unless_it_is_on(lobby: Lobby) -> None:
    lobby.create({0x6C: 12})
    assert [lobby.search(query_mode=mode) for mode in (1, 1, 1, 2)] == [[], [], [], []]


def test_the_searches_of_who_is_not_online_are_not_counted() -> None:
    """Nothing would forget them."""
    lobby = Lobby(cross_mode=True)
    lobby.create({0x6C: 12})
    lobby.search(query_mode=1)
    lobby.matchmaking.depart(lobby.seeker)
    assert [lobby.search(query_mode=1) for _ in range(3)] == [[], [], []]


def test_nothing_but_the_mode_is_widened() -> None:
    lobby = Lobby(cross_mode=True)
    session = lobby.create({0x6C: 12})
    lobby.search(query_mode=1)
    assert lobby.search(query_mode=1) == [session]
    for changes in ({0x6E: 0}, {0x6D: 0}, {0x70: 4}):
        assert lobby.search(changes, query_mode=1) == []
    assert lobby.search(query_mode=1, build=OTHER) == []
    session.public.extend(range(71000, 71007))
    assert lobby.search({0x6D: 8}, query_mode=1) == []  # full

    lobby.search(query_mode=1, caller=HOST)
    assert lobby.search(query_mode=1, caller=HOST) == []  # its own


# Arrivals and departures


def test_a_restarted_game_leaves_its_old_session(lobby: Lobby) -> None:
    matchmaking, first, again = lobby.matchmaking, lobby.host, player(HOST)
    old = lobby.create(public=0)
    matchmaking.sessions.add(old.key, HOST, [HOST], [])
    assert matchmaking.arrive(again) == Departure([old.key.session_id], [])
    assert list(matchmaking.sessions) == []
    assert matchmaking.players.find(HOST) is again
    new = matchmaking.sessions.create(again, V1, 1, PROPERTIES)
    assert matchmaking.depart(first) == Departure([], [])
    assert list(matchmaking.sessions) == [new]
    assert matchmaking.depart(again) == Departure([new.key.session_id], [])
    assert matchmaking.players.find(HOST) is None


def test_a_restarted_game_that_quits_before_the_old_connection_ends(lobby: Lobby) -> None:
    matchmaking, first, second = lobby.matchmaking, lobby.host, player(HOST)
    matchmaking.arrive(second)
    session = matchmaking.sessions.create(second, V1, 1, PROPERTIES)
    matchmaking.sessions.add(session.key, HOST, [HOST], [])
    assert lobby.search() == [session]
    assert matchmaking.depart(second) == Departure([session.key.session_id], [])
    assert lobby.search() == []
    assert matchmaking.players.find(HOST) is None

    other = lobby.create(host=lobby.guest)
    assert matchmaking.depart(first) == NOTHING
    assert list(matchmaking.sessions) == [other]
    assert matchmaking.players.find(HOST) is None


def test_a_guest_who_goes_frees_its_place(lobby: Lobby) -> None:
    session = lobby.match()
    assert lobby.matchmaking.depart(lobby.guest) == Departure([], [session.key.session_id])
    assert (session.host, session.public) == (HOST, [HOST])
    assert lobby.matchmaking.depart(lobby.guest) == NOTHING


def test_who_arrives_starts_its_searches_again() -> None:
    lobby = Lobby(cross_mode=True)
    session = lobby.create({0x6C: 12})
    lobby.search(query_mode=1)
    assert lobby.search(query_mode=1) == [session]
    lobby.matchmaking.arrive(player(SEEKER))
    assert lobby.search(query_mode=1) == []
    lobby.matchmaking.depart(lobby.seeker)  # the old registration
    assert lobby.search(query_mode=1) == [session]


def test_who_departs_leaves_no_searches_and_no_invitations() -> None:
    lobby = Lobby(cross_mode=True)
    matchmaking = lobby.matchmaking
    lobby.create({0x6C: 12})
    lobby.search(query_mode=1)
    key = SessionKey(type_id=1, session_id=1)
    matchmaking.invitations.send(HOST, key, [SEEKER], "join", Moment(1))

    again = player(SEEKER)
    matchmaking.arrive(again)
    matchmaking.depart(lobby.seeker)
    assert len(matchmaking.invitations.received(SEEKER, 0, 0, 0)) == 1  # it is still online

    matchmaking.depart(again)
    assert matchmaking.invitations.received(SEEKER, 0, 0, 0) == []
    assert lobby.search(query_mode=1) == []
