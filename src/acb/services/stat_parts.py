"""How the replies of protocol 0x6C carry the value of a part of a statistic."""

from acb.messages.common import StatValue, VariantType
from acb.messages.player_stats import StatPart
from acb.storage.statistics import is_added

EXPERIENCE = 1  # the statistic


def write_policy(statistic: int, part: int) -> int:
    """What the client itself sends with a value: 0 if it is to be added, 2 if it replaces."""
    return 0 if is_added(statistic, part) else 2


def stat_part(statistic: int, part: int, value: int) -> StatPart:
    """`part` and `value` are unsigned, as they are stored."""
    return StatPart(
        part=_signed(part, 1),
        value=_number(value),
        write_policy=write_policy(statistic, part & 0xFF),
        value2=_number(0),
        value3=_number(0),
    )


def _number(value: int) -> StatValue:
    return StatValue(int32=_signed(value, 4), type_tag=VariantType.INT32)


def _signed(value: int, size: int) -> int:
    """The same bits as a signed number of `size` bytes, which is how the reply has them."""
    bits = 8 * size
    value &= (1 << bits) - 1
    return value - (1 << bits) if value >> (bits - 1) else value
