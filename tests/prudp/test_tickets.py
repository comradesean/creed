"""Tickets and the CONNECT challenge. Every name, key and number here is made up.

The last test reads the private captures and reports only counts and lengths.
"""

import hmac
import struct
from collections import Counter
from typing import Any

import pytest

from acb.prudp import (
    FALLBACK_KEY,
    Challenge,
    Flag,
    Login,
    PacketType,
    TicketOffice,
    challenge_answer,
    derive_key,
    open_challenge,
    open_ticket,
    rc4,
    seal_challenge,
    split,
    tickets,
    unseal,
)
from acb.wire import DecodeError, Reader

_LOGIN = Login(105, "testplayer1", bytes(range(16)))
_BODY = bytes(range(100, 132))
_PAYLOAD_SIZE = 4 + 32 + 4 + 12 + 16


def _key_for(body: bytes) -> bytes:
    return _LOGIN.session_key


@pytest.mark.parametrize(
    ("principal", "key"),
    [
        (105, "7ce6e06ea5fb20081b92a9bd91defda9"),
        (65536, "b98e723080b2f80ccfd74495608a3ed3"),
        (65537, "b5bea6487e9d2d3dde3c2790aca8f9e5"),
        (66559, "f20b931e85673a6d3f0e100c47ea96a9"),
    ],
)
def test_derived_key(principal: int, key: str) -> None:
    assert derive_key(principal).hex() == key


def test_no_player_waits_for_a_key(monkeypatch: pytest.MonkeyPatch) -> None:
    def hash_again(*_: object) -> None:
        raise AssertionError("a key is derived while somebody plays")

    office = TicketOffice()
    monkeypatch.setattr(tickets.hashlib, "md5", hash_again)
    for principal in range(65536, 65536 + 2000):
        office.issue(principal, "testplayer1", 4096)


def test_the_game_can_open_its_ticket() -> None:
    office = TicketOffice()
    ticket = office.issue(105, "testplayer1", 4096)
    assert len(ticket) == 72
    key, target, body = open_ticket(ticket, 105)
    assert target == 4096
    assert len(body) == 32
    assert office.find(body) == Login(105, "testplayer1", key)
    assert len(key) == 16


def test_the_ticket_is_laid_out_as_the_game_reads_it() -> None:
    ticket = TicketOffice().issue(105, "testplayer1", 4096)
    sealed, mac = ticket[:-16], ticket[-16:]
    assert mac == hmac.digest(derive_key(105), sealed, "md5")
    plain = rc4(derive_key(105), sealed)
    assert plain[16:24] == struct.pack("<II", 4096, 32)
    assert len(plain) == 56


def test_every_ticket_has_its_own_key_and_body() -> None:
    office = TicketOffice()
    first = open_ticket(office.issue(105, "testplayer1", 4096), 105)
    second = open_ticket(office.issue(105, "testplayer1", 4096), 105)
    assert first[0] != second[0]
    assert first[2] != second[2]


@pytest.mark.parametrize("spoil", [0, 20, -1])
def test_a_changed_ticket_does_not_open(spoil: int) -> None:
    ticket = bytearray(TicketOffice().issue(105, "testplayer1", 4096))
    ticket[spoil] ^= 1
    with pytest.raises(DecodeError):
        open_ticket(bytes(ticket), 105)


def test_a_short_ticket_is_a_decode_error() -> None:
    ticket = TicketOffice().issue(105, "testplayer1", 4096)
    for cut in range(len(ticket)):
        with pytest.raises(DecodeError):
            open_ticket(ticket[:cut], 105)


def test_a_ticket_works_twice_and_not_after_ten_minutes() -> None:
    now = [1000.0]
    office = TicketOffice(lambda: now[0])
    body = open_ticket(office.issue(105, "testplayer1", 4096), 105)[2]
    now[0] += 599
    first = office.find(body)
    assert first is not None
    assert office.find(body) == first
    now[0] += 2
    assert office.find(body) is None
    assert office.find(b"\x00" * 32) is None


def test_issuing_removes_the_expired_logins_only() -> None:
    now = [0.0]
    office = TicketOffice(lambda: now[0])
    old = open_ticket(office.issue(105, "testplayer1", 4096), 105)[2]
    now[0] = 500.0
    kept = open_ticket(office.issue(106, "testplayer2", 4096), 106)[2]
    now[0] = 700.0
    office.issue(107, "testplayer3", 4096)
    now[0] = 100.0  # back to when the first was still valid: it is gone, not only refused
    assert office.find(old) is None
    assert office.find(kept) is not None


def body_for(office: TicketOffice, host: str, principal: int = 65536) -> bytes:
    return open_ticket(office.issue(principal, "testplayer1", 4096, host), principal)[2]


def test_an_address_that_asks_for_many_tickets_loses_its_own() -> None:
    """Anybody gets a ticket for each Login, and each stays for ten minutes."""
    office = TicketOffice()
    other = body_for(office, "192.0.2.2")
    bodies = [body_for(office, "192.0.2.1") for _ in range(300)]
    assert office.find(other) is not None
    found = [office.find(body) is not None for body in bodies]
    assert found == [False] * 44 + [True] * 256


def test_all_tickets_together_have_a_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("acb.prudp.tickets._MOST_TICKETS", 512)
    now = [0.0]
    office = TicketOffice(lambda: now[0])
    first = [body_for(office, "192.0.2.1") for _ in range(400)]
    assert len(office) == 256
    second = [body_for(office, "192.0.2.2") for _ in range(400)]
    # Half of what was free: some room is left for whoever has none.
    assert len(office) == 256 + 128
    # Many addresses with one ticket each: the oldest of all goes when nothing is free.
    many = [body_for(office, f"198.51.100.{host}") for host in range(200)]
    assert len(office) == 512
    assert all(office.find(body) is not None for body in many)
    assert office.find(first[-1]) is not None
    assert office.find(first[144]) is None
    assert office.find(second[-1]) is not None
    now[0] = 601.0
    body_for(office, "192.0.2.3")
    assert len(office) == len(office._by_host) == 1


def test_challenge_round_trip() -> None:
    payload = seal_challenge(_LOGIN, _BODY, 0x11223344, 0xAABBCCDD)
    assert open_challenge(payload, _key_for) == Challenge(
        _BODY, 105, 0x11223344, 0xAABBCCDD, verified=True
    )
    assert challenge_answer(7) == bytes.fromhex("0400000008000000")
    assert challenge_answer(0xFFFFFFFF) == bytes.fromhex("0400000000000000")


def test_the_challenge_is_laid_out_as_the_game_sends_it() -> None:
    payload = seal_challenge(_LOGIN, _BODY, 2, 3)
    assert len(payload) == _PAYLOAD_SIZE
    assert payload[:36] == struct.pack("<I", 32) + _BODY
    assert payload[36:40] == struct.pack("<I", 28)  # counts the HMAC
    ciphertext, mac = payload[40:52], payload[52:]
    assert rc4(_LOGIN.session_key, ciphertext) == struct.pack("<III", 105, 2, 3)
    assert mac == hmac.digest(_LOGIN.session_key, ciphertext, "md5")


def test_the_key_is_asked_for_by_the_ticket_body() -> None:
    asked: list[bytes] = []

    def key_for(body: bytes) -> bytes:
        asked.append(body)
        return FALLBACK_KEY

    fallback = Login(105, "testplayer1", FALLBACK_KEY)
    assert open_challenge(seal_challenge(fallback, _BODY, 2, 3), key_for).verified
    assert asked == [_BODY]


def test_a_wrong_hmac_does_not_refuse() -> None:
    payload = bytearray(seal_challenge(_LOGIN, _BODY, 2, 3))
    payload[-1] ^= 1
    challenge = open_challenge(bytes(payload), _key_for)
    assert challenge == Challenge(_BODY, 105, 2, 3, verified=False)


@pytest.mark.parametrize("cut", range(_PAYLOAD_SIZE))
def test_a_truncated_payload_is_a_decode_error(cut: int) -> None:
    payload = seal_challenge(_LOGIN, _BODY, 2, 3)
    assert len(payload) == _PAYLOAD_SIZE
    with pytest.raises(DecodeError):
        open_challenge(payload[:cut], _key_for)


@pytest.mark.parametrize("sealed_size", [0, 15, 16, 27])
def test_a_challenge_with_too_little_in_it_is_a_decode_error(sealed_size: int) -> None:
    payload = struct.pack("<I", 0) + struct.pack("<I", sealed_size) + bytes(64)
    with pytest.raises(DecodeError):
        open_challenge(payload, _key_for)


def test_no_repr_shows_a_key() -> None:
    office = TicketOffice()
    ticket = office.issue(105, "testplayer1", 4096)
    key, _, body = open_ticket(ticket, 105)
    challenge = open_challenge(seal_challenge(_LOGIN, _BODY, 2, 3), _key_for)
    shown = f"{office.find(body)!r} {_LOGIN!r} {challenge!r} {office!r}"
    for secret in (key, body, _LOGIN.session_key, _BODY):
        assert repr(secret) not in shown
        assert secret.hex() not in shown


def test_captured_tickets_and_challenges_open(captured_files: list[Any]) -> None:
    """The layouts against what the Go server issued and the game sent back."""
    logins: dict[bytes, tuple[bytes, int]] = {}  # ticket body to session key and principal
    tickets = 0
    for replayed in captured_files:
        for call in replayed.calls:
            found = _ticket_of(call)
            if found is None:
                continue
            principal, ticket = found
            key, _, body = open_ticket(ticket, principal)
            logins[body] = key, principal
            tickets += 1
    seen: Counter[str] = Counter()
    for replayed in captured_files:
        for payload in _challenges(replayed.file.records):
            body = Reader(payload).take(int.from_bytes(payload[:4], "little") + 4)[4:]
            if body not in logins:
                seen["unknown ticket"] += 1
                continue
            principal = logins[body][1]
            challenge = open_challenge(payload, lambda body: logins[body][0])
            seen["verified" if challenge.verified else "wrong HMAC"] += 1
            seen["other principal"] += challenge.principal != principal
    if not tickets or not seen:
        pytest.skip("the captures hold no login or no CONNECT with a challenge")
    assert seen["verified"] > 0
    assert seen["wrong HMAC"] == 0
    assert seen["other principal"] == 0


def _ticket_of(call: Any) -> tuple[int, bytes] | None:
    """The principal and ticket of a reply to Login, LoginEx or RequestTicket."""
    envelope = call.envelope
    if envelope.protocol != 0x0A or call.request is None or not hasattr(envelope, "body"):
        return None
    reply = Reader(envelope.body)
    reply.take_int(4)  # result
    if envelope.method in (1, 2):
        principal = reply.take_int(4)
    else:
        principal = Reader(call.request.body).take_int(4)  # the source
    ticket = reply.take(reply.take_int(4))
    return (principal, ticket) if ticket else None


def _challenges(records: list[Any]) -> list[bytes]:
    """The payloads of the client's CONNECT packets that carry one."""
    return [
        unseal(packet)
        for record in records
        if record.direction == 0  # from the client
        for packet, _ in split(record.data)
        if packet.type == PacketType.CONNECT and Flag.ACK not in packet.flags and packet.raw_payload
    ]
