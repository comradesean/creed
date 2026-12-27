"""What a simulated console does differently from one version of the game to the other: how it
searches, what it says of a session, which statistics it has, and whether it reports its matches.

The calls themselves are those of its `GameBuild`. All that belongs to one version is here, so a
scenario asks the console's `Behaviour` and never which version it is.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import date
from enum import IntEnum

from acb.builds import GameBuild
from acb.builds.all import ALL_BUILDS
from acb.game import ModeGroup, game_week
from acb.messages.common import SessionAttribute
from acb.messages.player_stats import StatQuery

#: Of a console of which nothing else is said: the version on the disc.
USUAL_BUILD: GameBuild = ALL_BUILDS[0]

type Figure = tuple[int, int]  # a statistic and a part of it
type Figures = Mapping[Figure, int]

# Of these two the second is on the first ranked board (docs/leaderboards.md).
EXPERIENCE: Figure = 1, 1
SCORE: Figure = 11, 2


class Policy(IntEnum):
    """What the game asks for with a value."""

    ADD = 0
    REPLACE = 2


@dataclass(frozen=True)
class Outcome:
    """What a match brought one player."""

    experience: int
    score: int
    kills: int = 0


@dataclass(frozen=True)
class Burst:
    """The searches that a console makes one after the other, until one of them finds something."""

    query_mode: int
    searches: int
    also: Mapping[SessionAttribute, int] = field(default_factory=dict)  # beside the usual ones


@dataclass(frozen=True)
class Behaviour:
    """This class is version 1.0."""

    queries: list[StatQuery]  # of `ReadPlayerStats`, on the way to the menu
    session: Mapping[SessionAttribute, int]  # the mode is replaced by that of the match
    search: Mapping[SessionAttribute, int]
    looking: Burst  # of a player who is in no session
    waiting: Burst | None  # of a host who waits for others, or `None` if that is not simulated
    #: Whether a match is reported at its start and its end, and its result sent. The result of 1.0
    #: is left out of its simulated match, though the game sends one.
    reports_matches: bool

    def held(self, figures: Figures, today: date) -> Figures:
        """What the console adds a match of `today` to, of the `figures` that the server has."""
        return figures

    def result(
        self, held: Figures, outcome: Outcome, mode: int, today: date
    ) -> dict[Figure, tuple[int, Policy]]:
        """What it sends after a match of this mode."""
        return {
            EXPERIENCE: (outcome.experience, Policy.ADD),
            SCORE: (held[SCORE] + outcome.score, Policy.REPLACE),
        }

    def is_of_the_week(self, figure: Figure) -> bool:
        """Whether the figure begins anew with each week."""
        return False


# The parts of statistic 4: the number of the week, and the best three matches of each group.
_BEST_MATCHES = 4
_WEEK_NUMBER: Figure = _BEST_MATCHES, 1
_BEST_THREE = {
    ModeGroup.FREE_FOR_ALL: (2, 3, 4),
    ModeGroup.CO_OP: (5, 6, 7),
    ModeGroup.TEAM: (8, 9, 10),
}
# The parts of a week's statistic.
_WEEK_SCORE, _MATCHES, _IMPROVED = 1, 2, 3

# The settings documents of 1.05 name these families. The other modes are free for all.
_GROUP_OF_MODE = {
    3: ModeGroup.CO_OP,
    8: ModeGroup.CO_OP,
    2: ModeGroup.TEAM,
    7: ModeGroup.TEAM,
    12: ModeGroup.TEAM,
}


class UpdatedBehaviour(Behaviour):
    """Version 1.05, which adds the week of the templar grades.

    Addresses are in its multiplayer program. In the first hour of a week the game sends nothing of
    a week, which is not imitated.
    """

    def held(self, figures: Figures, today: date) -> Figures:
        """If the server's week is another one, the console begins again from 0 (0x25d0b4)."""
        if figures[_WEEK_NUMBER] == game_week(today):
            return figures
        return {
            figure: 0 if self.is_of_the_week(figure) else value for figure, value in figures.items()
        }

    def result(
        self, held: Figures, outcome: Outcome, mode: int, today: date
    ) -> dict[Figure, tuple[int, Policy]]:
        """The writer is 0x2733bc. A match that is better than the lowest of the best three takes
        its place (0x2751d8). After any other, statistic 4 is not sent (0x273510)."""
        group = _GROUP_OF_MODE.get(mode, ModeGroup.FREE_FOR_ALL)
        best = {(_BEST_MATCHES, part): held[_BEST_MATCHES, part] for part in range(2, 11)}
        lowest = min(((_BEST_MATCHES, part) for part in _BEST_THREE[group]), key=best.__getitem__)
        gained = max(outcome.score - best[lowest], 0)
        sent = super().result(held, outcome, mode, today)
        for each in group, ModeGroup.ALL:
            statistic = each.week_statistic
            score = held[statistic, _WEEK_SCORE] + gained
            sent[statistic, _WEEK_SCORE] = score, Policy.REPLACE
            sent[statistic, _MATCHES] = 1, Policy.ADD
            sent[statistic, _IMPROVED] = int(gained > 0), Policy.ADD
        if gained:
            best[lowest] = outcome.score
            sent[_WEEK_NUMBER] = game_week(today), Policy.REPLACE
            sent |= {figure: (value, Policy.REPLACE) for figure, value in best.items()}
        return sent

    def is_of_the_week(self, figure: Figure) -> bool:
        statistic, _ = figure
        return statistic == _BEST_MATCHES or any(
            statistic == group.week_statistic for group in ModeGroup
        )


# As many as 1.0 asks for. Which parts is our choice: the reply only has to match.
_QUERIES = [StatQuery(statistic=number, parts=list(range(1, 10))) for number in (1, 10, 11)]
# The reader of 1.05 looks these parts up, 0x25ce6c.
_WEEKS = [StatQuery(statistic=group.week_statistic, parts=[1, 2, 3]) for group in ModeGroup]
_GRADES = [
    StatQuery(statistic=group.grade_statistic, parts=list(range(1, 9))) for group in ModeGroup
]
_BEST = StatQuery(statistic=_BEST_MATCHES, parts=list(range(1, 11)))

# From the capture of 1.0. The logs of 1.05 have other values, and what they stand for is not known.
# Here both versions have the same one, so that it is not what keeps them apart.
_OPAQUE_VALUE = 3326214704

# The properties are those of capture 20260823-045319-rdv, a public match of mode 4, in the
# captured order.
_DISC = Behaviour(
    queries=_QUERIES,
    session={
        SessionAttribute.IS_PRIVATE: 0,
        SessionAttribute.MAX_PUBLIC_SLOTS: 8,
        SessionAttribute.MAX_PRIVATE_SLOTS: 0,
        SessionAttribute.GAME_MODE: 4,
        SessionAttribute.CONSTANT_ONE: 1,
        SessionAttribute.SESSION_TYPE: 1,
        SessionAttribute.LANGUAGE: 1,
        SessionAttribute.DLC_SELECTION: 0,
        SessionAttribute.MAP: 3484289820,
        SessionAttribute.LEVEL_BAND: 0,
        SessionAttribute.COUNTRY_INDEX: 17,
        SessionAttribute.OPAQUE_CALLER_VALUE: _OPAQUE_VALUE,
        SessionAttribute.SESSION_FLAGS: 0,
    },
    search={
        SessionAttribute.MAX_CURRENT_SLOTS: 7,
        SessionAttribute.GAME_MODE: 4,
        SessionAttribute.CONSTANT_ONE: 1,
        SessionAttribute.SESSION_TYPE: 1,
        SessionAttribute.OPAQUE_CALLER_VALUE: _OPAQUE_VALUE,
        SessionAttribute.COUNTRY_INDEX: 17,
        SessionAttribute.LANGUAGE: 1,
        SessionAttribute.LEVEL_BAND_MINIMUM: 0,
        SessionAttribute.LEVEL_BAND_MAXIMUM: 0,
        SessionAttribute.DLC_SELECTION: 0,
    },
    # Once, as Player Match does. Play Now makes up to six searches.
    looking=Burst(query_mode=1, searches=1),
    waiting=None,
    reports_matches=False,
)

# From the Go server's logs, as docs/play-now-lifecycle.md has them. The bounds of the level are
# those of the widest search, in all four.
_UPDATE = UpdatedBehaviour(
    queries=[*_QUERIES, *_WEEKS, *_GRADES, _BEST],
    session={
        SessionAttribute.IS_PRIVATE: 0,
        SessionAttribute.MAX_PUBLIC_SLOTS: 8,
        SessionAttribute.MAX_PRIVATE_SLOTS: 0,
        SessionAttribute.GAME_MODE: 4,
        SessionAttribute.CONSTANT_ONE: 1,
        SessionAttribute.SESSION_TYPE: 1,
        SessionAttribute.LANGUAGE: 1,
        SessionAttribute.DLC_SELECTION: 4,
        SessionAttribute.MAP: 2479111139,
        SessionAttribute.LEVEL_BAND: 4,
        SessionAttribute.COUNTRY_INDEX: 17,
        SessionAttribute.OPAQUE_CALLER_VALUE: _OPAQUE_VALUE,
        SessionAttribute.NAT_TYPE: 2,
        SessionAttribute.SESSION_FLAGS: 0,
    },
    search={
        SessionAttribute.GAME_MODE: 4,
        SessionAttribute.CONSTANT_ONE: 1,
        SessionAttribute.SESSION_TYPE: 1,
        SessionAttribute.OPAQUE_CALLER_VALUE: _OPAQUE_VALUE,
        SessionAttribute.NAT_TYPE: 2,
        SessionAttribute.LEVEL_BAND_MINIMUM: 0,
        SessionAttribute.LEVEL_BAND_MAXIMUM: 6,
        SessionAttribute.DLC_SELECTION: 4,
    },
    looking=Burst(query_mode=3, searches=4),
    waiting=Burst(query_mode=4, searches=4, also={SessionAttribute.MAX_CURRENT_SLOTS: 7}),
    reports_matches=True,
)

_BEHAVIOURS = {
    build.name: behaviour
    for build, behaviour in zip(ALL_BUILDS, (_DISC, _UPDATE), strict=True)  # in the same order
}


def behaviour_of(build: GameBuild) -> Behaviour:
    return _BEHAVIOURS[build.name]


def without_content(behaviour: Behaviour) -> Behaviour:
    """The same for a player who has chosen no downloadable content in the menu."""
    none = {SessionAttribute.DLC_SELECTION: 0}
    return replace(
        behaviour, session={**behaviour.session, **none}, search={**behaviour.search, **none}
    )
