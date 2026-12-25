"""Invitations wait for their recipient to ask."""

import logging

import pytest
from server_log import caught

from acb.game import Invitations, OnlinePlayer, OnlinePlayers
from acb.messages import Moment, Url
from acb.messages.common import SessionKey
from acb.messages.game_session import Invitation

SENDER, RECIPIENT, OTHER = 65536, 65537, 65538
OFFLINE = 65539
KEY = SessionKey(type_id=1, session_id=42)


@pytest.fixture
def invitations() -> Invitations:
    players = OnlinePlayers()
    for number, principal in enumerate((SENDER, RECIPIENT, OTHER), 1):
        url = Url("prudp", {"address": f"192.0.2.{number}", "port": "3658"})
        players.add(OnlinePlayer(principal, f"testplayer{number}", [url], url, lambda probe: True))
    return Invitations(players)


def send(
    invitations: Invitations, number: int, key: SessionKey = KEY, sender: int = SENDER
) -> None:
    invitations.send(sender, key, [RECIPIENT], f"message {number}", Moment(number))


def messages(
    invitations: Invitations, session_type: int = 0, offset: int = 0, size: int = 0
) -> list[str]:
    found = invitations.received(RECIPIENT, session_type, offset, size)
    return [one.message for one in found]


def test_an_invitation_waits_until_it_is_accepted(invitations: Invitations) -> None:
    invitations.send(SENDER, KEY, [RECIPIENT, OTHER], "join", Moment(7))
    expected = Invitation(key=KEY, sender_principal=SENDER, message="join", created=Moment(7))
    assert invitations.received(RECIPIENT, 0, 0, 0) == [expected]
    assert invitations.received(RECIPIENT, 0, 0, 0) == [expected]
    assert invitations.received(SENDER, 0, 0, 0) == []
    invitations.accept(RECIPIENT, expected)
    assert invitations.received(RECIPIENT, 0, 0, 0) == []
    assert invitations.received(OTHER, 0, 0, 0) == [expected]
    invitations.accept(RECIPIENT, expected)  # it is gone already


def test_accepting_goes_by_session_and_sender(invitations: Invitations) -> None:
    send(invitations, 1)
    send(invitations, 2, SessionKey(type_id=1, session_id=43))
    send(invitations, 3, sender=OTHER)
    send(invitations, 4)
    invitations.accept(
        RECIPIENT,
        Invitation(key=KEY, sender_principal=SENDER, message="", created=Moment(0)),
    )
    assert messages(invitations) == ["message 3", "message 2"]


def test_a_recipient_who_is_offline_gets_none(invitations: Invitations) -> None:
    invitations.send(SENDER, KEY, [OFFLINE, RECIPIENT], "join", Moment(1))
    assert invitations.received(OFFLINE, 0, 0, 0) == []
    assert messages(invitations) == ["join"]


def test_all_who_are_offline_are_counted_in_one_event(
    invitations: Invitations, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG, "acb")
    offline = list(range(OFFLINE, OFFLINE + 63))
    invitations.send(SENDER, KEY, [RECIPIENT, *offline], "a private message", Moment(1))
    [event] = caught(caplog)
    assert event.name == "invitation.recipients_offline"
    assert dict(event.fields) == {"principal": SENDER, "session": 42, "count": 63}
    assert caplog.records[0].levelno == logging.INFO
    assert "private" not in str(event)


def test_a_recipient_named_twice_gets_one(invitations: Invitations) -> None:
    invitations.send(SENDER, KEY, [RECIPIENT, OTHER, RECIPIENT], "join", Moment(1))
    assert messages(invitations) == ["join"]
    assert len(invitations.received(OTHER, 0, 0, 0)) == 1


def test_the_newest_20_are_kept_newest_first(invitations: Invitations) -> None:
    for number in range(25):
        send(invitations, number)
    assert messages(invitations) == [f"message {number}" for number in range(24, 4, -1)]


def test_a_page_of_one_type(invitations: Invitations) -> None:
    for number in range(6):
        send(invitations, number, SessionKey(type_id=1 + number % 2, session_id=number))
    assert messages(invitations, session_type=2) == ["message 5", "message 3", "message 1"]
    assert messages(invitations, session_type=2, offset=1, size=1) == ["message 3"]
    assert messages(invitations, offset=4) == ["message 1", "message 0"]
    assert messages(invitations, offset=5, size=9) == ["message 0"]
    assert messages(invitations, offset=9) == []
    assert messages(invitations, session_type=3) == []


def test_a_forgotten_player_has_none(invitations: Invitations) -> None:
    send(invitations, 1)
    invitations.forget(RECIPIENT)
    invitations.forget(OTHER)  # it had none
    assert messages(invitations) == []
