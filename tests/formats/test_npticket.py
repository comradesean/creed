"""PSN tickets. Every ticket here is built from invented values and signed with a key made here;
the one test over real captures shows nothing of what it reads."""

import base64
import hashlib
import secrets
import struct
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

import pytest

from acb.capture import Call, Direction
from acb.formats import secp224k1
from acb.formats.npticket import BadTicket, NpTicket, Signature, TicketChecker, Trust
from acb.messages.secure import RegisterEx
from acb.rmc import RequestEnvelope

TRACKED_KEY = Path(__file__).parents[2] / "runtime" / "assets" / "ticket_public.pem"

# SubjectPublicKeyInfo up to the point: id-ecPublicKey on secp224k1, then a bit string.
KEY_PREFIX = bytes.fromhex("304e301006072a8648ce3d020106052b81040020033a00")

EXPIRES_MS = 1_900_000_000_500


def pem(der: bytes, label: str = "PUBLIC KEY") -> bytes:
    body = base64.encodebytes(der).decode()
    return f"-----BEGIN {label}-----\n{body}-----END {label}-----\n".encode()


def point_bytes(point: tuple[int, int]) -> bytes:
    return b"\x04" + point[0].to_bytes(28) + point[1].to_bytes(28)


def make_key() -> tuple[int, tuple[int, int]]:
    private = secrets.randbelow(secp224k1.N - 1) + 1
    public = secp224k1.multiply(private, secp224k1.G)
    assert public is not None
    return private, public


PRIVATE, PUBLIC = make_key()


def sign(message: bytes) -> tuple[int, int]:
    n = secp224k1.N
    e = int.from_bytes(hashlib.sha224(message).digest())
    k = secrets.randbelow(n - 1) + 1
    point = secp224k1.multiply(k, secp224k1.G)
    assert point is not None
    r = point[0] % n
    return r, pow(k, -1, n) * (e + r * PRIVATE) % n


def integer(value: int) -> bytes:
    content = value.to_bytes(value.bit_length() // 8 + 1)
    return bytes([2, len(content)]) + content


def der(r: int, s: int) -> bytes:
    content = integer(r) + integer(s)
    return bytes([0x30, len(content)]) + content


def tlv(kind: int, data: bytes) -> bytes:
    return struct.pack(">HH", kind, len(data)) + data


def body_fields(online_id: bytes = b"testplayer1") -> list[bytes]:
    return [
        tlv(8, b"1".ljust(20, b"\0")),  # serial
        tlv(1, struct.pack(">I", 0x100)),  # issuer identifier
        tlv(7, struct.pack(">Q", EXPIRES_MS - 900_000)),
        tlv(7, struct.pack(">Q", EXPIRES_MS)),
        tlv(2, struct.pack(">Q", 1234)),  # account
        tlv(4, online_id.ljust(32, b"\0")),
        tlv(8, b"zz\0\0"),  # region
        tlv(4, b"un\0\0"),  # domain
        tlv(8, b"XX0000-TEST00000_00".ljust(24, b"\0")),
        tlv(1, bytes(4)),  # status
    ]


def body_section(fields: list[bytes] | None = None) -> bytes:
    return tlv(0x3000, b"".join(body_fields() if fields is None else fields))


def footer_section(issuer: bytes, signature: bytes) -> bytes:
    return tlv(0x3002, tlv(8, issuer) + tlv(8, signature))


def ticket_of(*sections: bytes) -> bytes:
    content = b"".join(sections)
    return struct.pack(">II", 0x21010000, len(content)) + content


def wrap(ticket: bytes) -> bytes:
    """As Quazal's `SonyNPTicket` carries it."""
    return struct.pack("<IIH", len(ticket) + 6, len(ticket), len(ticket)) + ticket


def signed_login(issuer: bytes = b"RPCN", signature: bytes | None = None) -> bytes:
    body = body_section()
    if signature is None:
        signature = der(*sign(body))
    return wrap(ticket_of(body, footer_section(issuer, signature)))


@pytest.fixture(scope="module")
def key_file(tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("key") / "ticket_public.pem"
    path.write_bytes(pem(KEY_PREFIX + point_bytes(PUBLIC)))
    return path


def checked(key_file: Path, data: bytes) -> Signature:
    return TicketChecker(Trust.ENFORCE, key_file).check(NpTicket.from_login_data(data))


def test_the_curve() -> None:
    assert secp224k1.on_curve(secp224k1.G)
    assert secp224k1.multiply(secp224k1.N, secp224k1.G) is None
    assert secp224k1.multiply(secp224k1.N + 1, secp224k1.G) == secp224k1.G


def test_each_value_is_its_name() -> None:
    assert [str(value) for value in Trust] == ["off", "log", "enforce"]
    assert [str(value) for value in Signature] == [value.name.lower() for value in Signature]


def test_the_fields_of_a_ticket() -> None:
    ticket = NpTicket.from_login_data(signed_login())
    assert ticket.online_id == "testplayer1"
    assert ticket.account_id == 1234
    assert ticket.service_id == "XX0000-TEST00000_00"
    assert ticket.issuer == "RPCN"
    assert ticket.expires == datetime.fromtimestamp(EXPIRES_MS / 1000, UTC)
    assert ticket.signed_bytes == body_section()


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
    r, s = sign(body_section())
    signature = der(r ^ 1, s) if half == "r" else der(r, s ^ 1)
    assert checked(key_file, signed_login(signature=signature)) is Signature.INVALID


def test_a_signature_outside_the_range_is_invalid(key_file: Path) -> None:
    r, s = sign(body_section())
    for signature in der(0, s), der(r, secp224k1.N), der(secp224k1.N, s), der(r, 0):
        assert checked(key_file, signed_login(signature=signature)) is Signature.INVALID


def test_a_signature_that_is_not_strict_der_is_invalid(key_file: Path) -> None:
    r, s = sign(body_section())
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


def test_another_issuer_is_foreign_and_admitted(key_file: Path) -> None:
    checker = TicketChecker(Trust.ENFORCE, key_file)
    result = checker.check(NpTicket.from_login_data(signed_login(issuer=b"np\0\0")))
    assert result is Signature.FOREIGN_ISSUER
    assert checker.admits(result)


@pytest.mark.parametrize("trust", Trust)
def test_only_enforce_refuses(key_file: Path, trust: Trust) -> None:
    checker = TicketChecker(trust, key_file)
    refused = {result for result in Signature if not checker.admits(result)}
    expected = {Signature.INVALID, Signature.UNSIGNED} if trust is Trust.ENFORCE else set()
    assert refused == expected


def test_off_checks_nothing_and_needs_no_key(tmp_path: Path) -> None:
    checker = TicketChecker(Trust.OFF, tmp_path / "none.pem")
    ticket = NpTicket.from_login_data(signed_login(signature=b""))
    assert checker.check(ticket) is Signature.UNCHECKED


@pytest.mark.parametrize("trust", [Trust.LOG, Trust.ENFORCE])
def test_a_missing_key_is_refused(tmp_path: Path, trust: Trust) -> None:
    with pytest.raises(BadTicket):
        TicketChecker(trust, tmp_path / "none.pem")


def bad_keys() -> dict[str, bytes]:
    good = KEY_PREFIX + point_bytes(PUBLIC)
    p256 = bytes.fromhex("3059301306072a8648ce3d020106082a8648ce3d030107034200")
    off_curve = KEY_PREFIX + point_bytes((PUBLIC[0], PUBLIC[1] ^ 1))
    beyond = KEY_PREFIX + point_bytes((secp224k1.P, PUBLIC[1]))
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
        TicketChecker(Trust.ENFORCE, path)


def test_the_tracked_key_loads() -> None:
    TicketChecker(Trust.ENFORCE, TRACKED_KEY)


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
        "issuer not text": wrap(ticket_of(body, footer_section(b"\xff", b""))),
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
    checker = TicketChecker(Trust.ENFORCE, TRACKED_KEY)
    registration = (RegisterEx.protocol, RegisterEx.method)
    counts = Counter(
        outcome(checker, call.envelope.body)
        for call in captured_calls
        if call.direction is Direction.INBOUND
        and isinstance(call.envelope, RequestEnvelope)
        and (call.envelope.protocol, call.envelope.method) == registration
    )
    assert list(counts) == [Signature.VALID.value], dict(counts)
