"""Protocol 0x78, UplayWin: Uplay rewards and actions.

The multiplayer program never registers it. EBOOT 1.0 and the overlay (UPlayBrowser.ppu.elf
1.0) both do. No DDL for it survives, so the names are inferred or come from outside. Only
`GetRewards` is in our captures.
"""

from acb.rmc import Protocol, Reply, Request
from acb.wire import U32, Bool, List, Nested, Record, String

_REWARDS = "capture 20260811-190203-rdv"
_REWARD = "UPlayBrowser.ppu.elf 1.0 element reader 0x1709ac"
_ACTION = "UPlayBrowser.ppu.elf 1.0 element reader 0x170710"
_PLATFORM = "UPlayBrowser.ppu.elf 1.0 element reader 0x170940"
_LIST = "UPlayBrowser.ppu.elf 1.0 list reader 0x3f898c"
_LOGGED = "body in a server log, docs/uplay.md"
_COMPLETED = f"EBOOT 1.0 writer 0x4422b8; {_LOGGED}"
_TOKEN = (
    "UPlayBrowser.ppu.elf 1.0 arm 0x13f660, string reader 0x3046c0; asked for at 0x1366c8, kept "
    "at RVOS+4, handed on at 0x16a924 to 0xdf2f0, sent as the header at 0x196200"
)
_ALL_COMPLETED = f"EBOOT 1.0 writer 0x4420b0; {_LOGGED}"


class RewardPlatform(Record):
    #: The game takes only "PS3".
    platform_code = String(evidence=f"{_REWARD}; EBOOT 1.0 compared at 0x454968")
    purchased = Bool(evidence=f"{_REWARD}; EBOOT 1.0 read at 0x45497c")


class Reward(Record):
    """The game reads the code and the platforms, and nothing else."""

    #: `ACBREWARD02` to `ACBREWARD06` are believed to each unlock something in single player.
    code = String(evidence=f"{_REWARD}; EBOOT 1.0 read at 0x45498c")
    name = String(evidence=_REWARD, meaning="hypothesis")
    description = String(evidence=_REWARD, meaning="hypothesis")
    value = U32(evidence=_REWARD, meaning="hypothesis")
    reward_type_name = String(evidence=_REWARD, meaning="hypothesis")
    game_code = String(evidence=_REWARD, meaning="hypothesis")
    platforms = List(RewardPlatform, evidence=f"{_REWARD}; EBOOT 1.0 0x4548c8")


class ActionPlatform(Record):
    platform_code = String(evidence=_PLATFORM, meaning="hypothesis")
    completed = Bool(evidence=_PLATFORM, meaning="hypothesis")
    #: A third string that rewards do not have. We send it empty.
    unknown_text = String(evidence=_PLATFORM, meaning="unknown")


class Action(Record):
    """Something a player can do to earn Uplay units: a `Reward` without its type name."""

    code = String(evidence=_ACTION, meaning="hypothesis")
    name = String(evidence=_ACTION, meaning="hypothesis")
    description = String(evidence=_ACTION, meaning="hypothesis")
    value = U32(evidence=_ACTION, meaning="hypothesis")
    game_code = String(evidence=_ACTION, meaning="hypothesis")
    platforms = List(ActionPlatform, evidence=_ACTION)


class GetRewards(Request, protocol=Protocol.UPLAY_WIN, method=5):
    """The game asks at every start and waits for the answer."""

    offset = U32(evidence=_REWARDS, meaning="hypothesis")
    count = U32(evidence=_REWARDS, meaning="hypothesis")
    sort_expression = String(evidence=_REWARDS, meaning="hypothesis")
    #: A culture code of the form xx-XX in every captured request.
    culture_name = String(evidence=_REWARDS)


class GetRewardsReply(Reply, to=GetRewards):
    """Only our server's empty list was captured; the game accepts it."""

    rewards = List(Reward, evidence="UPlayBrowser.ppu.elf 1.0 0x3f9d44; EBOOT 1.0 0x4548c8")


class GetActions(Request, protocol=Protocol.UPLAY_WIN, method=7):
    """Sent by the overlay in its account-linking role."""

    culture_name = String(evidence="UPlayBrowser.ppu.elf 1.0 stub 0x13fb84", meaning="hypothesis")


class GetActionsReply(Reply, to=GetActions):
    """Only whether the list is empty is used: a non-empty one shows the welcome text for a
    new account (UPlayBrowser.ppu.elf 1.0 0x13ef94)."""

    actions = List(Action, evidence=f"{_LIST}, arm 0x13f610")


class SetActionCompleted(Request, protocol=Protocol.UPLAY_WIN, method=8):
    """The game reports an action as the player earns it. The overlay has no stub for it."""

    action_code = String(evidence=_COMPLETED)
    culture_name = String(evidence=_COMPLETED, meaning="hypothesis")


class SetActionCompletedReply(Reply, to=SetActionCompleted):
    #: One action, with no count before it.
    action = Nested(Action, evidence="UPlayBrowser.ppu.elf 1.0 arm 0x13f624, reader 0x170710")


class SetActionsCompleted(Request, protocol=Protocol.UPLAY_WIN, method=9):
    """The game repeats every completed action at each start, so recording must tolerate
    repeats."""

    #: "1" to "4".
    action_codes = List(String, evidence=f"{_ALL_COMPLETED}; constants at 0x1c6ab20")
    culture_name = String(evidence=_ALL_COMPLETED, meaning="hypothesis")


class SetActionsCompletedReply(Reply, to=SetActionsCompleted):
    actions = List(Action, evidence=f"{_LIST}, arm 0x13f638")


class GetUserToken(Request, protocol=Protocol.UPLAY_WIN, method=11):
    """The overlay asks at its start. Left unanswered, the game has reported Uplay as
    unavailable."""


class GetUserTokenReply(Reply, to=GetUserToken):
    #: The overlay sends it as the HTTP header `Token` with all its web requests but the two for
    #: its package, which come first. Any string is accepted.
    token = String(evidence=_TOKEN)


CALLS = (
    GetRewards,
    GetActions,
    SetActionCompleted,
    SetActionsCompleted,
    GetUserToken,
)
