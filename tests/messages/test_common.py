import pytest

from acb.messages.common import (
    Gathering,
    ParticipationPolicy,
    ResultRange,
    SessionAttribute,
    SessionKey,
    SessionProperty,
    StatValue,
)
from acb.wire import Record


def _hex(text: str) -> bytes:
    return bytes.fromhex(text)


@pytest.mark.parametrize(
    "record, data",
    [
        (SessionKey(type_id=1, session_id=0x01020304), _hex("01000000 04030201")),
        (SessionProperty(id=0x66, value=6), _hex("66000000 06000000")),
        (ResultRange(offset=0, size=20), _hex("00000000 14000000")),
        (
            Gathering(
                id=1,
                owner_principal=2,
                host_principal=3,
                min_participants=4,
                max_participants=5,
                participation_policy=ParticipationPolicy.NEWS_CHANNEL_DEFAULT,
                unknown_policy_argument=6,
                unknown_flags=7,
                unknown_state=8,
                description="ab",
            ),
            _hex(
                "01000000 02000000 03000000 0400 0500 09000000"
                "06000000 07000000 08000000 0300 616200"
            ),
        ),
        (
            StatValue(int32=522, int64=1, double_bits=0x7FF4000000000001, type_tag=1),
            _hex("0a020000 0100000000000000 010000000000f47f 0100 00 01"),
        ),
    ],
)
def test_a_shared_record_has_the_layout_of_the_description(record: Record, data: bytes) -> None:
    assert record.encode() == data
    assert type(record).decode(data) == record


def test_values_outside_the_vocabulary_survive() -> None:
    data = _hex("72000000 02000000")  # sent by 1.05, and no attribute we know
    assert 0x72 not in set(SessionAttribute)
    assert SessionProperty.decode(data).encode() == data
