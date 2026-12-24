"""Which searches may be answered with another game mode than the one they name.

Play Now draws a mode and asks for it until the player leaves the menu. So two players who drew
different modes never meet, which with few players is most of the time. The client takes over the
mode of the session it joins without comparing the two (0x155604 in the 1.0 multiplayer program).

In Player Match the player chose the mode. The two menus send the same searches
(docs/matchmaking.md), so only their number tells them apart: Player Match searches once and hosts,
Play Now goes on to its next search. Hence the first search is always answered exactly. That is all
that is promised: a player who backs out of Player Match and queues again for the same mode within
`_LONGEST_PAUSE` looks like Play Now, and the new search is widened.

This rests on two things that the server sends:

- `MergeSystem` in `communityinfo.xml` must not be 0, or Player Match repeats its search too.
- 1.05 takes the number of searches from `SearchParams` in `gamemode_wanted_2.xml`. With a single
  step, Play Now would search once and nothing would be widened. 1.0 has its six built in.
"""

from dataclasses import dataclass

#: The first search without a session that is widened.
_WIDENED_FROM = 2

#: Seconds. The searches of one streak are up to about 6 apart, and the first one after hosting
#: comes some 20 after it.
_LONGEST_PAUSE = 30.0


@dataclass
class _Streak:
    mode: int
    last: float  # when the last search came
    in_session: bool = False  # whether the last search came from a session
    searches: int = 0  # those without a session
    widened: bool = False


class SearchStreaks:
    """The searches that each player made in a row."""

    def __init__(self) -> None:
        self._streaks: dict[int, _Streak] = {}

    def widened(self, principal: int, mode: int, in_session: bool, now: float) -> bool:
        """Count a search, and say whether it may be answered with any mode.

        `in_session` is what the client says of itself. The mode of a search from a session does
        not matter: the player may have joined a session of another mode.
        """
        streak = self._streaks.get(principal)
        if (
            streak is None
            or now - streak.last > _LONGEST_PAUSE
            or (not in_session and (streak.in_session or mode != streak.mode))
        ):
            streak = self._streaks[principal] = _Streak(mode, now)
        if not in_session:
            streak.searches += 1
            if streak.searches >= _WIDENED_FROM:
                # It stays so for the session that follows. Two hosts who drew different modes
                # find each other by the searches they make while they wait.
                streak.widened = True
        streak.in_session = in_session
        streak.last = now
        return streak.widened

    def forget(self, principal: int) -> None:
        self._streaks.pop(principal, None)
