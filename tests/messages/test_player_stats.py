"""Statistics and Uplay layouts that the captures do not fully show. All values are made up."""

from pathlib import Path

from acb.messages.common import StatValue
from acb.messages.player_stats import (
    ReadLeaderboardByRangeReply,
    ReadLeaderboardForPlayerReply,
    StatContainer,
)
from acb.messages.single_player_stats import WritePlayerStats
from acb.messages.uplay_win import Action, ActionPlatform, Reward, RewardPlatform

_FIXTURE = Path(__file__).parents[1] / "fixtures" / "writeplayerstats.hex"


def test_the_bits_of_a_double_are_kept() -> None:
    # A signalling NaN, which would not come back as it went through a float.
    data = bytes.fromhex("00000000 0000000000000000 010000000000f07f 0100 00 01")
    value = StatValue.decode(data)
    assert value.double_bits == 0x7FF0000000000001
    assert value.encode() == data


def test_the_integer_of_a_value_is_signed() -> None:
    data = bytes.fromhex("ffffffff 0000000000000000 0000000000000000 0100 00 01")
    assert StatValue.decode(data).int32 == -1


def test_a_recorded_single_player_report_replays() -> None:
    body = bytes.fromhex(_FIXTURE.read_text().strip())
    report = WritePlayerStats.decode(body)
    assert [stat.property_id for stat in report.stats] == list(range(1, 73))
    assert all(not stat.value_string for stat in report.stats)
    assert report.encode() == body


def test_a_leaderboard_reply_ends_with_the_total() -> None:
    row = StatContainer(principal=0, player_name="testplayer1", statistics=[])
    # count, principal, the name with its length, an entry count, the total
    data = bytes.fromhex("01000000 00000000 0c00") + b"testplayer1\0"
    data += bytes.fromhex("00000000 07000000")
    for reply in (ReadLeaderboardByRangeReply, ReadLeaderboardForPlayerReply):
        assert reply(rows=[row], board_total=7).encode() == data


def test_a_reward_has_the_layout_of_the_description() -> None:
    reward = Reward(
        code="a",
        name="b",
        description="c",
        value=5,
        reward_type_name="d",
        game_code="e",
        platforms=[RewardPlatform(platform_code="f", purchased=True)],
    )
    data = bytes.fromhex("02006100 02006200 02006300 05000000 02006400 02006500")
    data += bytes.fromhex("01000000 02006600 01")
    assert reward.encode() == data
    assert Reward.decode(data) == reward


def test_an_action_has_the_layout_of_the_description() -> None:
    action = Action(
        code="a",
        name="b",
        description="c",
        value=5,
        game_code="e",
        platforms=[ActionPlatform(platform_code="f", completed=True, unknown_text="g")],
    )
    data = bytes.fromhex("02006100 02006200 02006300 05000000 02006500")
    data += bytes.fromhex("01000000 02006600 01 02006700")
    assert action.encode() == data
    assert Action.decode(data) == action
