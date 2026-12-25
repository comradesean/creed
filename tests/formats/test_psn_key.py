"""Finding the public key of PSN tickets. Every key and ticket is made here."""

import hashlib
import os
from itertools import count
from pathlib import Path

import pytest
from psn_tickets import (
    OTHER_TITLE,
    PSN_ISSUER,
    TITLE,
    Key,
    body_section,
    der,
    footer_section,
    psn_key,
    record,
    record_bodies,
    rpcn_key,
    rpcn_ticket,
    ticket_of,
    wrap,
)
from psn_tickets import psn_ticket as ticket_with_serial

from acb.__main__ import main
from acb.formats.ecdsa import SECP192R1
from acb.formats.npticket import NpTicket, Signature, TicketChecker, Trust
from acb.formats.psn_key import candidates, find_key

N, P = SECP192R1.n, SECP192R1.p
ISSUER = PSN_ISSUER.hex()
OTHER_ISSUER = bytes.fromhex("90a1b2c4")


_serials = count(1)


def psn_ticket(
    key: Key,
    name: str = "testplayer1",
    account: int = 1234,
    *,
    issuer: bytes = PSN_ISSUER,
    title: str = TITLE,
) -> bytes:
    """Another ticket at every call, as Sony makes them."""
    serial = next(_serials)
    return ticket_with_serial(key, name, account, issuer=issuer, serial=serial, title=title)


def ticket(key: Key, name: str = "testplayer1", *, issuer: bytes = PSN_ISSUER) -> NpTicket:
    return NpTicket.from_login_data(psn_ticket(key, name, issuer=issuer))


def with_signature(signature: bytes, name: bytes = b"1") -> NpTicket:
    """A ticket with any signature. `name` tells two of them apart."""
    footer = footer_section(PSN_ISSUER, signature)
    body = body_section().replace(b"testplayer1", b"testplayer" + name)
    return NpTicket.from_login_data(wrap(ticket_of(body, footer)))


def root(square: int) -> int | None:
    found = pow(square, (P + 1) // 4, P)
    return found if found * found % P == square % P else None


def on_curve(x: int) -> bool:
    return root(x**3 + SECP192R1.a * x + SECP192R1.b) is not None


def test_two_tickets_give_the_key() -> None:
    for _ in range(5):
        key = psn_key()
        assert find_key([ticket(key), ticket(key)]) == key.public
        assert find_key([ticket(key, f"testplayer{n}") for n in range(1, 5)]) == key.public


def test_one_signature_gives_two_candidates() -> None:
    key = psn_key()
    digest = hashlib.sha1(b"text").digest()
    signature = der(*key.sign(b"text"))
    found = candidates(digest, signature)
    assert len(found) == 2
    assert key.public in found
    for each in found:
        assert SECP192R1.verify(each, digest, signature)


def test_an_x_that_is_no_point_gives_no_candidate() -> None:
    # Too large to be r + n as well.
    r = next(r for r in range(P - N, N) if not on_curve(r))
    assert candidates(bytes(20), der(r, 1)) == set()


def test_an_x_above_the_order_is_tried_too() -> None:
    """r is x modulo n, and n is below p. So a small r may come from two values of x."""
    digest = hashlib.sha1(b"text").digest()
    both = next(r for r in range(1, 1000) if on_curve(r) and on_curve(r + N))
    above = next(r for r in range(1, 1000) if not on_curve(r) and on_curve(r + N))
    for r, expected in (both, 4), (above, 2):
        found = candidates(digest, der(r, 5))
        assert len(found) == expected
        assert all(SECP192R1.verify(each, digest, der(r, 5)) for each in found)


@pytest.mark.parametrize(
    "signature",
    [b"", b"\x30", bytes(56), der(0, 1), der(1, 0), der(N, 1), der(1, N), der(P, P)],
    ids=lambda signature: signature.hex()[:12] or "empty",
)
def test_a_signature_that_cannot_be_one_is_left_out(signature: bytes) -> None:
    assert candidates(bytes(20), signature) == set()
    key = psn_key()
    assert find_key([ticket(key), with_signature(signature)]) is None
    assert find_key([ticket(key), ticket(key), with_signature(signature)]) == key.public


def test_one_ticket_is_not_enough(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    key = psn_key()
    assert find_key([]) is None
    assert find_key([ticket(key)]) is None
    output = fails(tmp_path, capsys, record(tmp_path / "a.acbcap", psn_ticket(key)))
    assert f"issuer {ISSUER}: 1 registration, 1 different ticket, 1 account, 1 address" in output
    assert "two different tickets with a readable signature are needed" in output


def test_tickets_of_two_keys_give_none(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    one, two = psn_key(), psn_key()
    assert find_key([ticket(one), ticket(two)]) is None
    assert find_key([ticket(one), ticket(one), ticket(two)]) is None
    path = record(tmp_path / "a.acbcap", psn_ticket(one), psn_ticket(two))
    output = fails(tmp_path, capsys, path)
    assert "not signed as expected" in output
    assert "record two more starts of the game" in output


def test_repeats_of_one_ticket_count_once(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    key = psn_key()
    first = ticket(key)
    assert find_key([first, first, first]) is None
    # Signed again, and with the other valid signature: both cover the same bytes.
    r, s = key.sign(first.whole)
    assert find_key([first, with_whole(first, der(r, s)), with_whole(first, der(r, N - s))]) is None
    # One signature on two tickets.
    signature = der(r, s)
    assert find_key([with_signature(signature), with_signature(signature, b"2")]) is None
    assert find_key([first, first, ticket(key)]) == key.public
    login = psn_ticket(key)
    one = record(tmp_path / "a.acbcap", login, login)
    two = record(tmp_path / "b.acbcap", login)
    output = fails(tmp_path, capsys, one, two)
    assert f"issuer {ISSUER}: 3 registrations, 1 different ticket, 1 account" in output


def with_whole(like: NpTicket, signature: bytes) -> NpTicket:
    return NpTicket(
        like.online_id,
        like.account_id,
        like.service_id,
        like.issuer,
        like.expires,
        like.signed_bytes,
        like.whole,
        signature,
    )


# The command.


def arguments(folder: Path, *recordings: Path, issuer: str | None = None) -> list[str]:
    settings = folder / "acb.toml"
    settings.write_text("[server]\ndata = 'kept'\n", encoding="utf-8")
    named = [] if issuer is None else ["--issuer", issuer]
    return ["psn-key", "--config", str(settings), *named, *map(str, recordings)]


def finds(
    folder: Path, capsys: pytest.CaptureFixture[str], *recordings: Path, issuer: str | None = None
) -> str:
    main(arguments(folder, *recordings, issuer=issuer))
    output = capsys.readouterr()
    return output.out + output.err


def fails(
    folder: Path, capsys: pytest.CaptureFixture[str], *recordings: Path, issuer: str | None = None
) -> str:
    """What it says when it fails, and it has written nothing."""
    before = keys(folder)
    with pytest.raises(SystemExit) as caught:
        main(arguments(folder, *recordings, issuer=issuer))
    assert caught.value.code == 1
    assert keys(folder) == before
    output = capsys.readouterr()
    return output.out + output.err


def keys(folder: Path) -> dict[str, bytes]:
    """Every file in the folder of the keys."""
    return {file.name: file.read_bytes() for file in (folder / "kept" / "psn_keys").glob("*")}


def test_the_server_takes_the_key(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    key = psn_key()
    one = record(tmp_path / "a.acbcap", psn_ticket(key))
    two = record(tmp_path / "b.acbcap", psn_ticket(key), rpcn_ticket(rpcn_key()))
    output = finds(tmp_path, capsys, one, two)
    assert "2 recordings with 3 registrations" in output
    assert "1 with a ticket of RPCN, skipped" in output
    assert f"issuer {ISSUER}: 2 registrations, 2 different tickets, 1 account, 1 address" in output
    assert "restart the server" in output
    assert "python -m acb check" in output
    assert keys(tmp_path) == {f"{ISSUER}.pem": key.pem}
    rpcn = tmp_path / "ticket_public.pem"
    rpcn.write_bytes(rpcn_key().pem)
    checker = TicketChecker(Trust.ENFORCE, rpcn, tmp_path / "kept" / "psn_keys", (TITLE,))
    assert checker.issuers == ["RPCN", ISSUER]
    assert checker.check(ticket(key, "testplayer2")) is Signature.VALID
    assert checker.check(ticket(psn_key())) is Signature.INVALID


def test_another_key_is_not_overwritten(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    key = psn_key()
    path = record(tmp_path / "a.acbcap", psn_ticket(key), psn_ticket(key))
    file = tmp_path / "kept" / "psn_keys" / f"{ISSUER}.pem"
    file.parent.mkdir(parents=True)
    for present in psn_key().pem, b"hello", b"":
        file.write_bytes(present)
        assert "was not changed" in fails(tmp_path, capsys, path)
        assert file.read_bytes() == present


def test_the_same_key_again_is_no_error(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    key = psn_key()
    path = record(tmp_path / "a.acbcap", psn_ticket(key), psn_ticket(key))
    finds(tmp_path, capsys, path)
    file = tmp_path / "kept" / "psn_keys" / f"{ISSUER}.pem"
    file.write_bytes(key.pem.replace(b"\n", b"\r\n"))  # as an editor may leave it
    before = keys(tmp_path)
    output = finds(tmp_path, capsys, path)
    assert "already there" in output
    assert "restart" not in output
    assert keys(tmp_path) == before


@pytest.mark.parametrize("step", ["fsync", "rename"])
def test_a_failed_write_leaves_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, step: str
) -> None:
    key = psn_key()
    path = record(tmp_path / "a.acbcap", psn_ticket(key), psn_ticket(key))

    def full(*_: object) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(os, step, full)
    assert "No space left on device" in fails(tmp_path, capsys, path)
    assert keys(tmp_path) == {}
    monkeypatch.undo()
    finds(tmp_path, capsys, path)
    assert keys(tmp_path) == {f"{ISSUER}.pem": key.pem}


def strangers(tmp_path: Path) -> tuple[Key, Path]:
    """Two tickets of the console, and two that somebody else signed under an issuer of theirs."""
    own, stranger = psn_key(), psn_key()
    logins = [
        psn_ticket(own),
        psn_ticket(stranger, issuer=OTHER_ISSUER),
        psn_ticket(own),
        psn_ticket(stranger, issuer=OTHER_ISSUER),
    ]
    return own, record(tmp_path / "a.acbcap", *logins)


def test_a_strangers_key_is_not_installed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _, path = strangers(tmp_path)
    output = fails(tmp_path, capsys, path)
    assert f"issuer {ISSUER}: 2 registrations" in output
    assert f"issuer {OTHER_ISSUER.hex()}: 2 registrations" in output
    assert "tickets of 2 issuers" in output
    assert "--issuer" in output
    assert keys(tmp_path) == {}


def test_only_the_issuer_that_is_named_gets_its_key(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    own, path = strangers(tmp_path)
    output = finds(tmp_path, capsys, path, issuer=ISSUER.upper())
    assert keys(tmp_path) == {f"{ISSUER}.pem": own.pem}
    assert output.index("will believe whoever made these tickets") < output.index("now in")
    assert "no ticket of issuer 01020304" in fails(tmp_path, capsys, path, issuer="01020304")


@pytest.mark.parametrize("issuer", ["90a1b2c", "90a1b2c3d", "RPCN", "90a1b2cg", "../a1b2c3"])
def test_an_issuer_is_named_by_eight_hex_digits(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], issuer: str
) -> None:
    with pytest.raises(SystemExit) as caught:
        main(arguments(tmp_path, tmp_path / "a.acbcap", issuer=issuer))
    assert caught.value.code == 2
    assert "8 hex digits" in capsys.readouterr().err


def test_two_accounts_under_one_issuer_need_the_issuer_named(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    key = psn_key()
    logins = [psn_ticket(key, account=1), psn_ticket(key, account=2)]
    path = record(tmp_path / "a.acbcap", *logins)
    output = fails(tmp_path, capsys, path)
    assert f"issuer {ISSUER}: 2 registrations, 2 different tickets, 2 accounts" in output
    assert "only your own console should have played" in output
    finds(tmp_path, capsys, path, issuer=ISSUER)
    assert keys(tmp_path) == {f"{ISSUER}.pem": key.pem}


def test_an_issuer_that_is_no_key_number_is_not_shown(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Its name comes from the client, and a file of it could stop the server from starting."""
    key = psn_key()
    for issuer in bytes(range(1, 10)), b"testplayer1", b"aBcx":
        logins = [psn_ticket(key, issuer=issuer) for _ in range(2)]
        output = fails(tmp_path, capsys, record(tmp_path / f"{len(issuer)}.acbcap", *logins))
        name = NpTicket.from_login_data(logins[0]).issuer
        assert f"an issuer of {len(name)} characters: 2 registrations" in output
        assert name not in output
        assert "cannot be the number of a key" in output


def test_an_unreadable_signature_is_left_out(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    key = psn_key()
    broken = bytearray(psn_ticket(key))
    broken[-56] = 0x31  # the signature, no longer a DER sequence
    path = record(tmp_path / "a.acbcap", psn_ticket(key), bytes(broken), psn_ticket(key))
    output = finds(tmp_path, capsys, path)
    assert "3 registrations, 2 different tickets" in output
    assert "1 without a readable signature, left out" in output
    assert keys(tmp_path) == {f"{ISSUER}.pem": key.pem}


def test_a_ticket_of_another_title_is_skipped(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    key = psn_key()
    logins = [psn_ticket(key, title=OTHER_TITLE) for _ in range(2)]
    output = fails(tmp_path, capsys, record(tmp_path / "a.acbcap", *logins))
    assert "2 for a title that is not in server.titles, skipped" in output
    assert "no ticket of Sony's PSN" in output


def test_what_cannot_be_read_is_counted(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    key = psn_key()
    good = record(tmp_path / "good.acbcap", psn_ticket(key), psn_ticket(key), psn_ticket(key))
    good.write_bytes(good.read_bytes()[:-20])  # cut in the last registration
    strange = record_bodies(tmp_path / "strange.acbcap", b"", b"\xff" * 40, bytes(9))
    bad_tickets = record(tmp_path / "bad.acbcap", psn_ticket(key)[:-1], b"testplayer1", b"")
    another = record(tmp_path / "another.acbcap", b"invented", class_name="Invented")
    unsigned = record(tmp_path / "unsigned.acbcap", rpcn_ticket(rpcn_key(), issuer=b""))
    text = tmp_path / "text.acbcap"
    text.write_text("hello", encoding="utf-8")
    missing = tmp_path / "missing.acbcap"
    paths = [missing, text, tmp_path, strange, bad_tickets, another, unsigned, good]
    output = finds(tmp_path, capsys, *paths)
    assert "good.acbcap: record cut off" in output
    assert "text.acbcap: no ACBCAP01 header" in output
    assert "missing.acbcap: " in output
    assert "6 recordings with 10 registrations" in output
    assert "6 that cannot be read" in output
    assert "1 without a PSN ticket" in output
    assert "1 with a ticket that nobody signed" in output
    assert keys(tmp_path) == {f"{ISSUER}.pem": key.pem}


def test_without_a_ticket_of_psn_it_says_what_is_needed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    key = rpcn_key()
    path = record(tmp_path / "a.acbcap", rpcn_ticket(key), rpcn_ticket(key))
    output = fails(tmp_path, capsys, path)
    assert "2 with a ticket of RPCN, skipped" in output
    assert "no ticket of Sony's PSN" in output


def test_the_output_names_nobody(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    key = psn_key()
    logins = [psn_ticket(key, account=987654321) for _ in range(2)]
    output = finds(tmp_path, capsys, record(tmp_path / "a.acbcap", *logins))
    assert ISSUER in output
    assert "testplayer" not in output
    assert "987654321" not in output
    assert "192.0.2.7" not in output
    for login in logins:
        assert login[-56:-30].hex() not in output


def test_settings_that_cannot_be_read(tmp_path: Path) -> None:
    settings = tmp_path / "acb.toml"
    settings.write_text("[server]\nport = 1\n", encoding="utf-8")
    with pytest.raises(SystemExit, match=r"error: .*server\.port"):
        main(["psn-key", "--config", str(settings), "a.acbcap"])
