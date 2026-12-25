"""PSN tickets. Every ticket here is built from invented values and signed with a key made here;
the one test over real captures shows nothing of what it reads."""

import builtins
import hashlib
import io
import os
import struct
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

import pytest
from psn_tickets import (
    EXPIRES_MS,
    OTHER_TITLE,
    PSN_ISSUER,
    TITLE,
    body_fields,
    body_section,
    der,
    footer_section,
    integer,
    pem,
    psn_key,
    psn_ticket,
    rpcn_key,
    rpcn_ticket,
    ticket_of,
    tlv,
    wrap,
    write_keys,
)

from acb.capture import Call, Direction
from acb.formats.ecdsa import SECP192R1, SECP224K1, write_public_key
from acb.formats.npticket import BadTicket, NpTicket, Signature, TicketChecker, Trust
from acb.formats.psn_key import candidates
from acb.messages.secure import RegisterEx
from acb.rmc import RequestEnvelope

TRACKED_KEY = Path(__file__).parents[2] / "runtime" / "assets" / "ticket_public.pem"

# SubjectPublicKeyInfo up to the point: id-ecPublicKey on secp224k1, then a bit string.
KEY_PREFIX = bytes.fromhex("304e301006072a8648ce3d020106052b81040020033a00")

KEY = rpcn_key()
PUBLIC = KEY.public
PSN_KEY = psn_key()
TITLES = (TITLE,)


def point_bytes(point: tuple[int, int]) -> bytes:
    return b"\x04" + point[0].to_bytes(28) + point[1].to_bytes(28)


def signed_login(issuer: bytes = b"RPCN", signature: bytes | None = None) -> bytes:
    body = body_section()
    if signature is None:
        signature = der(*KEY.sign(body))
    return wrap(ticket_of(body, footer_section(issuer, signature)))


@pytest.fixture(scope="module")
def key_file(tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("key") / "ticket_public.pem"
    path.write_bytes(pem(KEY_PREFIX + point_bytes(PUBLIC)))
    return path


def checked(key_file: Path, data: bytes) -> Signature:
    return TicketChecker(Trust.ENFORCE, key_file, None, TITLES).check(
        NpTicket.from_login_data(data)
    )


def test_each_value_is_its_name() -> None:
    assert [str(value) for value in Trust] == ["off", "log", "enforce"]
    assert [str(value) for value in Signature] == [value.name.lower() for value in Signature]


def test_the_fields_of_a_ticket() -> None:
    signed = signed_login()
    ticket = NpTicket.from_login_data(signed)
    assert ticket.online_id == "testplayer1"
    assert ticket.account_id == 1234
    assert ticket.service_id == TITLE
    assert ticket.issuer == "RPCN"
    assert ticket.expires == datetime.fromtimestamp(EXPIRES_MS / 1000, UTC)
    assert ticket.signed_bytes == body_section()
    # Up to the signature: its header is a part of what is signed, and its length with it.
    signature = ticket.signature
    assert ticket.whole + signature == signed[10:]
    assert len(signature) > 50


def test_no_expiry() -> None:
    fields = body_fields()
    fields[3] = tlv(7, bytes(8))
    data = wrap(ticket_of(body_section(fields), footer_section(b"np", b"")))
    assert NpTicket.from_login_data(data).expires is None


def test_the_repr_shows_only_the_issuer() -> None:
    assert repr(NpTicket.from_login_data(signed_login())) == "NpTicket(issuer='RPCN')"


def test_a_signed_ticket_is_valid(key_file: Path) -> None:
    assert checked(key_file, signed_login()) is Signature.VALID


def test_a_changed_body_is_invalid(key_file: Path) -> None:
    data = signed_login().replace(b"testplayer1", b"testplayer2")
    assert checked(key_file, data) is Signature.INVALID


@pytest.mark.parametrize("half", ["r", "s"])
def test_a_changed_signature_is_invalid(key_file: Path, half: str) -> None:
    r, s = KEY.sign(body_section())
    signature = der(r ^ 1, s) if half == "r" else der(r, s ^ 1)
    assert checked(key_file, signed_login(signature=signature)) is Signature.INVALID


def test_a_signature_outside_the_range_is_invalid(key_file: Path) -> None:
    r, s = KEY.sign(body_section())
    for signature in der(0, s), der(r, SECP224K1.n), der(SECP224K1.n, s), der(r, 0):
        assert checked(key_file, signed_login(signature=signature)) is Signature.INVALID


def test_a_signature_that_is_not_strict_der_is_invalid(key_file: Path) -> None:
    r, s = KEY.sign(body_section())
    good = der(r, s)
    content = good[2:]
    padded = b"\x02" + bytes([integer(r)[1] + 1, 0]) + integer(r)[2:] + integer(s)
    for signature in (
        b"",
        bytes(56),
        good[:-1],
        good + b"\0",
        bytes([0x31]) + good[1:],
        bytes([0x30, 0x81, len(content)]) + content,
        bytes([0x30, len(padded)]) + padded,
        bytes([0x30, len(content) + 3]) + content + integer(1),
        bytes([0x30, 6, 2, 1, 0x81, 2, 1, 1]),  # a negative number
        bytes([0x30, 5, 2, 0, 2, 1, 1]),  # an empty number
    ):
        assert checked(key_file, signed_login(signature=signature)) is Signature.INVALID


def test_no_issuer_is_unsigned(key_file: Path) -> None:
    data = signed_login(issuer=bytes(4), signature=bytes(56))
    assert checked(key_file, data) is Signature.UNSIGNED


def test_another_issuer_is_foreign(key_file: Path) -> None:
    assert checked(key_file, signed_login(issuer=b"np\0\0")) is Signature.FOREIGN_ISSUER


@pytest.mark.parametrize("trust", Trust)
def test_only_enforce_refuses_and_only_a_valid_ticket_passes(key_file: Path, trust: Trust) -> None:
    checker = TicketChecker(trust, key_file, None, TITLES)
    admitted = {result for result in Signature if checker.admits(result)}
    assert admitted == ({Signature.VALID} if trust is Trust.ENFORCE else set(Signature))
    assert checker.trust is trust


# Sony's


def psn_checker(key_file: Path, folder: Path, issuer: str = PSN_ISSUER.hex()) -> TicketChecker:
    keys = write_keys(folder / "keys", issuer, PSN_KEY)
    return TicketChecker(Trust.ENFORCE, key_file, keys, TITLES)


def test_a_psn_ticket_with_our_key_is_valid(key_file: Path, tmp_path: Path) -> None:
    checker = psn_checker(key_file, tmp_path)
    ticket = NpTicket.from_login_data(psn_ticket(PSN_KEY))
    assert ticket.issuer == "90a1b2c3"
    assert checker.check(ticket) is Signature.VALID
    assert checker.issuers == ["RPCN", "90a1b2c3"]
    # Every part is covered: the body, and the issuer and the headers as well.
    changed = psn_ticket(PSN_KEY).replace(b"testplayer1", b"testplayer2")
    assert checker.check(NpTicket.from_login_data(changed)) is Signature.INVALID
    data = bytearray(psn_ticket(PSN_KEY))
    data[10] ^= 1  # the version
    assert checker.check(NpTicket.from_login_data(bytes(data))) is Signature.INVALID
    other = NpTicket.from_login_data(psn_ticket(psn_key()))
    assert checker.check(other) is Signature.INVALID


def test_a_key_counts_for_its_issuer_only(key_file: Path, tmp_path: Path) -> None:
    checker = psn_checker(key_file, tmp_path)
    foreign = NpTicket.from_login_data(psn_ticket(PSN_KEY, issuer=b"\x90\xa1\xb2\xc4"))
    assert checker.check(foreign) is Signature.FOREIGN_ISSUER
    # Signed by the holder of the other key, in the name of RPCN.
    claimed = NpTicket.from_login_data(psn_ticket(PSN_KEY, issuer=b"RPCN"))
    assert checker.check(claimed) is Signature.INVALID
    rpcn = NpTicket.from_login_data(signed_login(issuer=PSN_ISSUER))
    assert checker.check(rpcn) is Signature.INVALID


def short_signature(field: int, r: int, s: int, fill: bytes) -> tuple[bytes, tuple[int, int]]:
    """A ticket whose signature field has `field` bytes, with the DER of (r, s) at its start and
    `fill` after it, and a key for which that signature is right. Sony's own key would rarely make
    an r or s this short, so the key is found from the signature."""
    unsigned = ticket_of(body_section(), footer_section(PSN_ISSUER, bytes(field)))[:-field]
    signature = der(r, s)
    key = min(candidates(hashlib.sha1(unsigned).digest(), signature))
    rest = field - len(signature)
    return wrap(unsigned + signature + (fill * rest)[:rest]), key


# r and s of 24 to 25 bytes in DER, of 21, of 9 and of 1.
SHORT = [(SECP192R1.n - 1000, SECP192R1.n - 1), (1 << 159, 1 << 158), (1 << 63, 7), (3, 5)]


@pytest.mark.parametrize("fill", [b"\0", b"\xff", b"0"], ids=["zeros", "ones", "text"])
@pytest.mark.parametrize("numbers", SHORT, ids=["long", "20", "8", "1"])
def test_what_follows_a_psn_signature_in_56_bytes_is_ignored(
    key_file: Path, tmp_path: Path, numbers: tuple[int, int], fill: bytes
) -> None:
    r, s = numbers
    r = next(x for x in range(r, r + 1000) if x < SECP192R1.n and candidates(bytes(20), der(x, s)))
    for field in range(len(der(r, s)), 58):
        data, key = short_signature(field, r, s, fill)
        keys = tmp_path / f"keys{field}"
        keys.mkdir()
        (keys / f"{PSN_ISSUER.hex()}.pem").write_bytes(write_public_key(SECP192R1, key))
        checker = TicketChecker(Trust.ENFORCE, key_file, keys, TITLES)
        expected = Signature.VALID if field <= 56 else Signature.INVALID
        assert checker.check(NpTicket.from_login_data(data)) is expected, field


@pytest.mark.parametrize("signature", [b"", b"0", b"\x30\x80", bytes(56), b"\xff" * 56, b"0" * 56])
def test_a_psn_signature_that_is_none_is_invalid(
    key_file: Path, tmp_path: Path, signature: bytes
) -> None:
    data = signed_login(issuer=PSN_ISSUER, signature=signature)
    ticket = NpTicket.from_login_data(data)
    assert psn_checker(key_file, tmp_path).check(ticket) is Signature.INVALID


@pytest.mark.parametrize(
    ("content", "issuer"),
    [
        (b"np\0\0", "np"),
        (b"\x90\xa1\xb2\xc3", "90a1b2c3"),
        (b"\x90\xa1\xb2\0", "90a1b200"),
        (b"a\nb", "610a62"),
        (b"\0\0\0\0", ""),
        (b"\0a", "0061"),
        (b"aBcx", "aBcx"),
        (b"abc\0", "abc"),
        # Printable, but a file name takes letters and digits only.
        (b"8-Ej", "382d456a"),
        (b"8-E\0", "382d4500"),
        # These read as the hex form of other bytes, and would have the same name.
        (b"90a1b2c3", "3930613162326333"),
        (b"abcd", "61626364"),
        (b"ABCD", "41424344"),
    ],
)
def test_the_name_of_an_issuer(content: bytes, issuer: str) -> None:
    assert NpTicket.from_login_data(signed_login(issuer=content)).issuer == issuer


@pytest.mark.parametrize(
    "issuer", ["..\\x", "../x", "a/b", "a" * 17, "a.b", "a b", "", "C:x", "NUL", "x\0y"]
)
def test_an_issuer_cannot_name_a_path(
    key_file: Path, tmp_path: Path, issuer: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    keys = write_keys(tmp_path / "keys", "abc", PSN_KEY)
    write_keys(tmp_path, "x", PSN_KEY)  # where "../x" would lead
    write_keys(keys / "a", "b", PSN_KEY)
    checker = TicketChecker(Trust.ENFORCE, key_file, keys, TITLES)
    data = psn_ticket(PSN_KEY, issuer=issuer.encode())

    def opened(*args: object, **kwargs: object) -> None:
        raise AssertionError("a file was opened")

    with monkeypatch.context() as patched:
        for place, name in ((io, "open"), (builtins, "open"), (os, "open"), (os, "stat")):
            patched.setattr(place, name, opened)
        result = checker.check(NpTicket.from_login_data(data))
    assert result is (Signature.FOREIGN_ISSUER if issuer else Signature.UNSIGNED)


@pytest.mark.parametrize("trust", Trust)
def test_without_psn_keys_there_is_only_rpcn(key_file: Path, tmp_path: Path, trust: Trust) -> None:
    for folder in None, tmp_path / "none":
        expected = [] if trust is Trust.OFF else ["RPCN"]
        assert TicketChecker(trust, key_file, folder, TITLES).issuers == expected
    assert not (tmp_path / "none").exists()


@pytest.mark.parametrize(
    ("name", "content"),
    [
        ("90a1b2c3.pem", b"hello"),
        ("90a1b2c3.pem", write_public_key(SECP224K1, PUBLIC)),
        ("my key.pem", PSN_KEY.pem),
        ("abcdefghijklmnopq.pem", PSN_KEY.pem),
        ("RPCN.pem", PSN_KEY.pem),
        ("90A1B2C3.pem", PSN_KEY.pem),
        ("90a1b2c3.PEM", PSN_KEY.pem),
        ("90a1b2c3.Pem", PSN_KEY.pem),
        ("8-Ej.pem", PSN_KEY.pem),
        ("ABCD.pem", PSN_KEY.pem),
        ("6e70.pem", PSN_KEY.pem),  # np
        ("5250434e.pem", PSN_KEY.pem),  # RPCN
        ("00000000.pem", PSN_KEY.pem),  # nobody
    ],
)
def test_a_psn_key_that_cannot_be_used_is_named(
    key_file: Path, tmp_path: Path, name: str, content: bytes
) -> None:
    (tmp_path / name).write_bytes(content)
    (tmp_path / "readme.txt").write_bytes(b"of no interest")
    for trust in Trust.LOG, Trust.ENFORCE:
        with pytest.raises(BadTicket) as caught:
            TicketChecker(trust, key_file, tmp_path, TITLES)
        assert name in str(caught.value)
    TicketChecker(Trust.OFF, key_file, tmp_path, TITLES)


@pytest.mark.parametrize(
    ("wrong", "right"), [("90A1B2C3", "90a1b2c3"), ("ABCD", "abcd"), ("6e70", "np")]
)
def test_the_right_name_of_a_key_file_is_told(
    key_file: Path, tmp_path: Path, wrong: str, right: str
) -> None:
    with pytest.raises(BadTicket, match=rf"{right}\.pem"):
        TicketChecker(Trust.LOG, key_file, write_keys(tmp_path, wrong, PSN_KEY), TITLES)


@pytest.mark.parametrize(
    "content", [PSN_ISSUER, b"8-Ej", b"aBcx", b"abcd", b"np\0\0", b"90a1b2c3", b"\x90\xa1\xb2\0"]
)
def test_every_issuer_can_have_a_key(key_file: Path, tmp_path: Path, content: bytes) -> None:
    ticket = NpTicket.from_login_data(psn_ticket(PSN_KEY, issuer=content))
    checker = psn_checker(key_file, tmp_path, ticket.issuer)
    assert checker.issuers == ["RPCN", ticket.issuer]
    assert checker.check(ticket) is Signature.VALID


def test_only_a_ticket_for_one_of_the_titles_is_for_the_game(key_file: Path) -> None:
    checker = TicketChecker(Trust.LOG, key_file, None, ["XX0000-TEST00000_01", TITLE])
    assert checker.titles == ("XX0000-TEST00000_01", TITLE)
    for title, expected in (TITLE, True), (OTHER_TITLE, False), ("", False), (TITLE[:-1], False):
        ticket = NpTicket.from_login_data(rpcn_ticket(KEY, title=title))
        assert checker.is_for_the_game(ticket) is expected


def test_off_checks_nothing_and_needs_no_key(tmp_path: Path) -> None:
    checker = TicketChecker(Trust.OFF, tmp_path / "none.pem", None, TITLES)
    ticket = NpTicket.from_login_data(signed_login(signature=b""))
    assert checker.check(ticket) is Signature.UNCHECKED


@pytest.mark.parametrize("trust", [Trust.LOG, Trust.ENFORCE])
def test_a_missing_key_is_refused(tmp_path: Path, trust: Trust) -> None:
    with pytest.raises(BadTicket):
        TicketChecker(trust, tmp_path / "none.pem", None, TITLES)


def bad_keys() -> dict[str, bytes]:
    good = KEY_PREFIX + point_bytes(PUBLIC)
    p256 = bytes.fromhex("3059301306072a8648ce3d020106082a8648ce3d030107034200")
    off_curve = KEY_PREFIX + point_bytes((PUBLIC[0], PUBLIC[1] ^ 1))
    beyond = KEY_PREFIX + point_bytes((SECP224K1.p, PUBLIC[1]))
    return {
        "P-256": pem(p256 + b"\x04" + bytes(64)),
        "secp256k1 named": pem(good.replace(bytes.fromhex("2b81040020"), b"\x2b\x81\x04\x00\x0a")),
        "off the curve": pem(off_curve),
        "outside the field": pem(beyond),
        "cut": pem(good[:-1]),
        "longer": pem(good + b"\0"),
        "not PEM": b"hello",
        "not text": b"\xff\xfe",
        "another label": pem(good, "CERTIFICATE"),
        "not base64": b"-----BEGIN PUBLIC KEY-----\n!!\n-----END PUBLIC KEY-----\n",
    }


@pytest.mark.parametrize("name", bad_keys())
def test_a_bad_key_is_refused(tmp_path: Path, name: str) -> None:
    path = tmp_path / "key.pem"
    path.write_bytes(bad_keys()[name])
    with pytest.raises(BadTicket):
        TicketChecker(Trust.ENFORCE, path, None, TITLES)


def test_the_tracked_key_loads() -> None:
    TicketChecker(Trust.ENFORCE, TRACKED_KEY, None, TITLES)


def test_every_cut_is_a_bad_ticket() -> None:
    data = signed_login()
    for length in range(len(data)):
        with pytest.raises(BadTicket):
            NpTicket.from_login_data(data[:length])
    ticket = data[10:]
    for length in range(len(ticket)):
        with pytest.raises(BadTicket):
            NpTicket.from_login_data(wrap(ticket[:length]))


def malformed() -> dict[str, bytes]:
    body = body_section()
    footer = footer_section(b"RPCN", b"")

    def with_field(place: int, field: bytes) -> bytes:
        fields = body_fields()
        fields[place] = field
        return wrap(ticket_of(body_section(fields), footer))

    return {
        "structure size": struct.pack("<I", 9999) + wrap(ticket_of(body, footer))[4:],
        "buffer length": struct.pack("<IIH", 6, 0, 1),
        "ticket length": wrap(struct.pack(">II", 0x21010000, 0xFFFF_FFFF)),
        "no body": wrap(ticket_of(footer)),
        "no footer": wrap(ticket_of(body)),
        "two bodies": wrap(ticket_of(body, body, footer)),
        "two footers": wrap(ticket_of(body, footer, footer)),
        "part of a header": wrap(ticket_of(body, footer, b"\0\0")),
        "field too long": wrap(ticket_of(body, footer, struct.pack(">HH", 0, 1))),
        "few body fields": wrap(ticket_of(body_section(body_fields()[:8]), footer)),
        "no signature field": wrap(ticket_of(body, tlv(0x3002, tlv(8, b"RPCN")))),
        "short account": with_field(4, tlv(2, bytes(4))),
        "short expiry": with_field(3, tlv(7, bytes(4))),
        "endless expiry": with_field(3, tlv(7, b"\xff" * 8)),
        "online ID not text": with_field(5, tlv(4, b"testplayer\xff")),
        "service ID not text": with_field(8, tlv(8, b"\xff")),
    }


@pytest.mark.parametrize("name", malformed())
def test_a_malformed_ticket_is_a_bad_ticket(name: str) -> None:
    with pytest.raises(BadTicket) as caught:
        NpTicket.from_login_data(malformed()[name])
    assert "testplayer" not in str(caught.value)


def test_any_changed_byte_gives_a_ticket_or_a_bad_ticket() -> None:
    data = signed_login()
    for place in range(len(data)):
        for value in 0, 0x80, 0xFF:
            try:
                NpTicket.from_login_data(data[:place] + bytes([value]) + data[place + 1 :])
            except BadTicket:
                pass


def outcome(checker: TicketChecker, body: bytes) -> str:
    """One captured registration, as a word that says nothing of the player."""
    try:
        data = RegisterEx.decode(body).login_data
        if data.class_name != "SonyNPTicket":
            return "not a ticket"
        return checker.check(NpTicket.from_login_data(data.contents)).value
    except Exception as error:  # noqa: BLE001
        # Only the type: a traceback could show what was read.
        return type(error).__name__


def test_captured_tickets_are_valid(captured_calls: list[Call]) -> None:
    checker = TicketChecker(Trust.ENFORCE, TRACKED_KEY, None, TITLES)
    registration = (RegisterEx.protocol, RegisterEx.method)
    counts = Counter(
        outcome(checker, call.envelope.body)
        for call in captured_calls
        if call.direction is Direction.INBOUND
        and isinstance(call.envelope, RequestEnvelope)
        and (call.envelope.protocol, call.envelope.method) == registration
    )
    assert list(counts) == [Signature.VALID.value], dict(counts)
