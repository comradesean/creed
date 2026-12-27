"""Records that more than one protocol sends.

Addresses are in the 1.0 multiplayer program. The reasoning behind the short remarks here is
in research/notes/2026-12-24-message-port.md.
"""

from enum import IntEnum

from acb.wire import I32, U8, U16, U32, U64, Record, String

_GATHERING = "decoder 0x13d79a0, encoder 0x13d7af0"
_UNTESTED = f"{_GATHERING}; nothing in the program tests it"
_VARIANT = "decoder 0x14b459c, read by 0x13ccff4"
_RANGE = "captures of News 0x1F GetNewsHeaders"


class SessionAttribute(IntEnum):
    """The `id` of a `SessionProperty`. A search never carries the slot counts or `LEVEL_BAND`."""

    QUERY_MODE = 0  # never on a session: the client moves it to the search header (0x13b607c)
    MAX_PUBLIC_SLOTS = 3
    MAX_PRIVATE_SLOTS = 4  # a private session has only these
    CURRENT_PUBLIC_SLOTS = 5
    CURRENT_PRIVATE_SLOTS = 6
    IS_PRIVATE = 7  # 1 when SESSION_TYPE is 2, in captures; the name is a hypothesis
    FREE_PUBLIC_SLOTS = 0x32
    FREE_PRIVATE_SLOTS = 0x33
    OPAQUE_CALLER_VALUE = 0x64  # echo what the client sent
    MAP = 0x65  # not proven: docs/findings-log.md saw it differ on one map
    LEVEL_BAND = 0x66  # an index into 0x20d1520, not a level
    LANGUAGE = 0x67  # the PS3 system language id
    COUNTRY_INDEX = 0x68  # into the table at 0x21aa12c; 0 is no country
    LEVEL_BAND_MINIMUM = 0x69  # search only: bounds LEVEL_BAND; 0xffffffff was captured
    LEVEL_BAND_MAXIMUM = 0x6A  # search only: 6 is no upper limit
    CONSTANT_ONE = 0x6B  # always 1, and matched in every search
    GAME_MODE = 0x6C
    #: Search only: the most players that the session may hold. It is the capacity of the mode less
    #: the players in the caller's own party (0x14d4f8 to 0x14d51c).
    MAX_CURRENT_SLOTS = 0x6D
    SESSION_TYPE = 0x6E  # 0 ranked, 1 public, 2 private
    #: A byte of host flags; bit 0 is unexplained (0x13a3b68). The server must echo what the
    #: host last sent; absent, it reads as 0.
    SESSION_FLAGS = 0x6F
    #: The downloadable content that the player chose in the menu (mp 01.05 0x4d179c), 0 for none.
    #: 1.0 sends 0.
    DLC_SELECTION = 0x70
    #: The kind of NAT; what it is for is a hypothesis. Only 1.05 has it. A session had 0, 1 or 2 in
    #: the logs, from a byte of its task (mp 01.05 0x15da8c). A search sends 2 if that byte is 2,
    #: and 1 if it is 3 (0x15e1b4).
    NAT_TYPE = 0x72


class ParticipationPolicy(IntEnum):
    """The names are the reference server's: hypotheses. The program has no such enum."""

    OPEN = 1  # what the client's SetDefaults stores (0x13d7774)
    GROUP = 2
    ON_INVITATION = 3
    PASSWORD_PROTECTED = 4
    CAPABILITY_BASED = 5
    NEWS_CHANNEL_DEFAULT = 9  # what NewsChannel::Reset stores (0x13e6e8c)


class VariantType(IntEnum):
    """Which member of a `StatValue` is live (jump table 0x13cd030)."""

    EMPTY = 0
    INT32 = 1
    INT64 = 2
    DOUBLE = 3
    DOUBLE_TOO = 4  # read as DOUBLE is
    STRING = 5


class SessionKey(Record):
    type_id = U32(evidence="session search result decoder 0x14a3608")
    session_id = U32(evidence="session search result decoder 0x14a3608")


class SessionProperty(Record):
    """A numbered property of a session: all that matchmaking has to go on."""

    #: A `SessionAttribute`, or a number we have no name for.
    id = U32(evidence="addAttribute 0x15bd208; 0x13b607c")
    #: What it means depends on `id`. A session that lacks one the client reads crashes it.
    value = U32(evidence="result reader 0x11afd0; level bands at 0x20d1520")


class ResultRange(Record):
    """A page of a longer list."""

    offset = U32(evidence=_RANGE, meaning="hypothesis")
    size = U32(evidence=_RANGE, meaning="hypothesis")


class Gathering(Record):
    """Quazal's base for what players gather around: a news channel, a chat room, a session."""

    id = U32(evidence=_GATHERING)
    owner_principal = U32(evidence=_GATHERING)
    host_principal = U32(evidence=_GATHERING)
    min_participants = U16(evidence=_GATHERING)
    max_participants = U16(evidence=_GATHERING)
    #: A `ParticipationPolicy`, or a number we have no name for.
    participation_policy = U32(
        evidence=f"{_GATHERING}; client writes 1 at 0x13d7774 and 9 at 0x13e6e8c",
        meaning="hypothesis",
    )
    unknown_policy_argument = U32(evidence=_UNTESTED, meaning="unknown")
    unknown_flags = U32(evidence=_UNTESTED, meaning="unknown")  # bit 0 set by 0x13e6e78
    unknown_state = U32(evidence=_UNTESTED, meaning="unknown")
    description = String(evidence=_GATHERING)


class StatValue(Record):
    """A variant: all four members are sent, and `type_tag` says which one is live."""

    int32 = I32(evidence=f"{_VARIANT}; loaded as signed at 0x13cd068")
    int64 = U64(evidence=_VARIANT)
    double_bits = U64(evidence=_VARIANT)  # raw, as a float would not keep every NaN
    string = String(evidence=_VARIANT)
    #: A `VariantType`. The getter at 0x1397544 reads nothing unless it is 1.
    type_tag = U8(evidence=f"{_VARIANT}; getter 0x1397544")
