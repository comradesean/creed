"""Who is online, their sessions and the search for one, together."""

import time
from collections.abc import Callable, Iterable

from acb.builds import GameBuild
from acb.game.cross_mode import SearchStreaks
from acb.game.invitations import Invitations
from acb.game.players import OnlinePlayer, OnlinePlayers
from acb.game.sessions import Departure, GameSession, Sessions
from acb.messages.common import SessionAttribute, SessionProperty

_PRIVATE = 2  # of SessionAttribute.SESSION_TYPE
_MOST_RESULTS = 100

#: Not compared, so a search may find more than it asked for. Whether the level bands describe the
#: player or the sessions it wants is not settled (docs/services.md). The kind of NAT has other
#: numbers in a search than on a session, and to compare them would hide lobbies.
_IGNORED = frozenset(
    {
        SessionAttribute.LEVEL_BAND_MINIMUM,
        SessionAttribute.LEVEL_BAND_MAXIMUM,
        SessionAttribute.NAT_TYPE,
    }
)


class Matchmaking:
    def __init__(self, *, cross_mode: bool, clock: Callable[[], float] = time.monotonic) -> None:
        self.players = OnlinePlayers()
        self.sessions = Sessions(self.players, clock)
        self.invitations = Invitations(self.players)
        self._cross_mode = cross_mode
        self._streaks = SearchStreaks()
        self._clock = clock

    def arrive(self, player: OnlinePlayer) -> Departure:
        """A player registered. What it was in before belongs to a game that is gone."""
        gone = self.sessions.drop(player.principal, "registered again")
        self._streaks.forget(player.principal)
        self.players.add(player)
        return gone

    def depart(self, player: OnlinePlayer) -> Departure:
        """A registration ended. If a newer one replaced it, the game was restarted, and the
        sessions are those of the new game: nothing changes."""
        if not self.players.remove(player):
            return Departure(ended=[], left=[])
        self._streaks.forget(player.principal)
        self.invitations.forget(player.principal)
        return self.sessions.drop(player.principal)

    def tick(self) -> None:
        """What happens without a call. To be called every 100 ms or so."""
        self.sessions.tick()

    def search(
        self,
        caller: int,
        build: GameBuild | None,
        query_mode: int,
        parameters: Iterable[SessionProperty],
    ) -> list[GameSession]:
        """The fullest first, then the oldest: the client tries only the first few."""
        wanted = [(each.id, each.value) for each in parameters]
        # Only of who is online, as `depart` is what forgets a player's searches.
        if self._cross_mode and self.players.find(caller) is not None:
            mode = dict(wanted).get(SessionAttribute.GAME_MODE, 0)
            # Odd before the player has a session, even from then on: 1 and 2 in 1.0, 3 and 4 in
            # 1.05 (docs/matchmaking.md).
            in_session = query_mode % 2 == 0
            if self._streaks.widened(caller, mode, in_session, self._clock()):
                wanted = [each for each in wanted if each[0] != SessionAttribute.GAME_MODE]
        found = [
            session
            for session in self.sessions
            if session.may_be_told_to(build) and caller not in session and _matches(session, wanted)
        ]
        found.sort(key=lambda session: len(session.public) + len(session.private), reverse=True)
        return found[:_MOST_RESULTS]


def _matches(session: GameSession, wanted: list[tuple[int, int]]) -> bool:
    """Whether the session has room and is what the search asks for. The request holds only pairs
    of number and value, so what a match is, is decided here."""
    properties = session.properties
    # The search does not say which slots it wants. The type of the session does.
    if properties[SessionAttribute.SESSION_TYPE] == _PRIVATE:
        players, slots = len(session.private), properties[SessionAttribute.MAX_PRIVATE_SLOTS]
    else:
        players, slots = len(session.public), properties[SessionAttribute.MAX_PUBLIC_SLOTS]
    if players >= slots:
        return False
    for number, value in wanted:
        if number == SessionAttribute.MAX_CURRENT_SLOTS:
            if players > value:
                return False
        elif number not in _IGNORED and properties.get(number, value) != value:
            return False
    return True
