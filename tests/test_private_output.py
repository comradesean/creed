"""What a failing test prints holds no captured contents: captures hold names and tickets.

Everything here is made up.
"""

import logging
import subprocess
import sys
from contextlib import closing
from itertools import count
from pathlib import Path
from typing import Any

import pytest
from psn_tickets import OTHER_TITLE, psn_key, psn_ticket, record, rpcn_key, rpcn_ticket

from acb.__main__ import main
from acb.capture import Call, Cause, Datagram, Direction, Problem
from acb.game import OnlinePlayer
from acb.log import Levels, LogSettings, start_logging, stop_logging
from acb.messages.ubi_account import LinkAccount
from acb.prudp import (
    Connection,
    Flag,
    Login,
    PacketType,
    TicketOffice,
    Transport,
    UdpPort,
    VPort,
    encode_packet,
    open_ticket,
    seal_challenge,
    split,
)
from acb.rmc import ErrorEnvelope, Protocol, ReplyEnvelope, RequestEnvelope
from acb.services import Caller, Session
from acb.wire import (
    F64,
    U8,
    U32,
    AnyData,
    AnyValue,
    Bool,
    Buffer,
    Bytes,
    DateTime,
    EncodeError,
    Field,
    List,
    Map,
    Moment,
    Nested,
    Record,
    StationUrl,
    String,
    Url,
)

PEER = "192.0.2.7:3074"
TEXT = b"testplayer1"
# source, destination, DATA, session, signature, sequence, part, payload, checksum
PACKET = bytes.fromhex("31 3f 02 00 00000000 0100 00") + TEXT + b"\0"

[(DECODED, _)] = split(PACKET)
PASSWORD = "invented-password"
SECRETS = (PASSWORD, PASSWORD.encode().hex(), "192.0.2.7")


class Account(Record):
    name = String(evidence="test")
    password = Buffer(evidence="test")


class Everything(Record):
    number = U32(evidence="test")
    protocol = U8(evidence="test")
    flag = Bool(evidence="test")
    account = Nested(Account, evidence="test")
    accounts = List(Account, evidence="test")
    names = List(String, evidence="test")
    by_name = Map(String, Account, evidence="test")
    data = AnyData(evidence="test")
    url = StationUrl(evidence="test")
    when = DateTime(evidence="test")


ACCOUNT = Account(name=PASSWORD, password=PASSWORD.encode())
URL = Url("prudp", {"address": "192.0.2.7", PASSWORD: PASSWORD})
EVERYTHING = Everything(
    number=5,
    protocol=Protocol.SECURE,
    flag=True,
    account=ACCOUNT,
    accounts=[ACCOUNT],
    names=[PASSWORD],
    by_name={PASSWORD: ACCOUNT},
    data=AnyValue(PASSWORD, PASSWORD.encode()),
    url=URL,
    when=Moment(1),
)

REQUEST = RequestEnvelope(protocol=10, call_id=1, method=1, body=TEXT)
REPLY = ReplyEnvelope(protocol=10, call_id=1, method=1, body=TEXT)
STATION = Url("prudp", {"address": "192.0.2.7", "port": "3074"})
PLAYER = OnlinePlayer(65536, "testplayer1", [STATION], STATION, push=lambda probe: True)


@pytest.mark.parametrize(
    "value",
    [
        REQUEST,
        REPLY,
        Datagram(1, Direction.INBOUND, PEER, TEXT),
        Call(Direction.OUTBOUND, PEER, REPLY, REQUEST),
        Problem(Cause.BAD_CALL, Direction.INBOUND, PEER, 11),
        DECODED,
        PLAYER,
        Caller(("192.0.2.7", 3074), Session(), 65536, "testplayer1", player=PLAYER),
    ],
    ids=lambda value: type(value).__name__,
)
def test_a_repr_holds_no_contents_and_no_peer(value: object) -> None:
    assert "testplayer1" not in repr(value)
    assert "192.0.2.7" not in repr(value)


def test_a_repr_still_says_how_much_there_was() -> None:
    assert repr(REQUEST) == "RequestEnvelope(protocol=10, call_id=1, method=1, body=<11 bytes>)"
    assert "data=<11 bytes>" in repr(Datagram(1, Direction.INBOUND, PEER, TEXT))
    assert "raw_payload=<11 bytes>" in repr(DECODED)
    assert "code=5" in repr(ErrorEnvelope(protocol=10, call_id=1, code=5))


def test_the_repr_of_a_record_shows_text_and_bytes_by_size_only() -> None:
    shown = "Account(name=<str of 17>, password=<bytes of 17>)"
    assert repr(EVERYTHING) == (
        f"Everything(number=5, protocol=<Protocol.SECURE: 11>, flag=True, account={shown}, "
        f"accounts=[{shown}], names=[<str of 17>], by_name={{<str of 17>: {shown}}}, "
        "data=AnyValue(class_name=<str of 17>, contents=<bytes of 17>), "
        "url=Url(scheme=<str of 5>, params=<dict of 2>), when=Moment(packed=1))"
    )
    assert EVERYTHING.encode()  # the values are all valid


def test_the_repr_of_a_real_request_holds_no_password() -> None:
    values = {field.name: PASSWORD for field in LinkAccount.fields() if isinstance(field, String)}
    assert "password" in values
    request = LinkAccount(**values)
    for shown in repr(request), repr(LinkAccount.decode(request.encode())), f"{[request]}":
        assert PASSWORD not in shown
        assert "password=<str of 17>" in shown


@pytest.mark.parametrize(
    "value",
    [
        PASSWORD,
        PASSWORD + "\u20ac",
        PASSWORD.encode(),
        bytearray(PASSWORD.encode()),
        [PASSWORD],
        (PASSWORD,),
        {PASSWORD: PASSWORD},
        {PASSWORD},
        ACCOUNT,
        Account(name=PASSWORD.encode()),
        Account(password=PASSWORD),
        AnyValue(PASSWORD, PASSWORD),  # type: ignore[arg-type]
        AnyValue(PASSWORD.encode(), b""),  # type: ignore[arg-type]
        URL,
        Url("prudp", {"a": f"1;{PASSWORD}=2"}),
        Url("prudp", PASSWORD),  # type: ignore[arg-type]
        Moment(PASSWORD),  # type: ignore[arg-type]
        Path(PASSWORD),
    ],
    ids=lambda value: type(value).__name__,
)
def test_neither_repr_nor_encode_error_shows_a_value(value: Any) -> None:
    fields: list[Field[Any]] = [
        U32(evidence="test"),
        F64(evidence="test"),
        Bool(evidence="test"),
        String(evidence="test"),
        Buffer(evidence="test"),
        Bytes(4, evidence="test"),
        DateTime(evidence="test"),
        StationUrl(evidence="test"),
        AnyData(evidence="test"),
        Nested(Account, evidence="test"),
        List(Account, evidence="test"),
        List(U8, evidence="test"),
        Map(U8, String, evidence="test"),
        Map(String, U8, evidence="test"),
    ]
    errors = 0
    for field in fields:
        for wrong in value, [value], {1: value}:
            try:
                field.write(wrong)
            except EncodeError as error:
                errors += 1
                for secret in SECRETS:
                    assert secret not in f"{error} {error!r}"
    assert errors > len(fields)
    for secret in SECRETS:
        assert secret not in repr(Everything(number=value, names=[value], by_name={1: value}))


def test_an_encode_error_names_the_type_and_the_size() -> None:
    with pytest.raises(EncodeError) as caught:
        Account(password=PASSWORD).encode()
    assert str(caught.value) == "Account.password: <str of 17> is not bytes"
    with pytest.raises(EncodeError) as caught:
        Everything(number=-1).encode()
    assert str(caught.value) == "Everything.number: -1 does not fit in 4 unsigned bytes"


def test_equality_still_sees_what_the_repr_leaves_out() -> None:
    assert REQUEST != RequestEnvelope(protocol=10, call_id=1, method=1, body=b"testplayer2")
    record = Datagram(1, Direction.INBOUND, PEER, TEXT)
    assert record != Datagram(1, Direction.INBOUND, "peer:2", TEXT)
    assert record != Datagram(1, Direction.INBOUND, PEER, b"testplayer2")


_CONFTEST = """
import pytest

from acb.capture import Call, Datagram, Direction
from acb.messages.ubi_account import LinkAccount
from acb.rmc import ReplyEnvelope, RequestEnvelope


@pytest.fixture
def traffic():
    peer, body = "192.0.2.7:3074", b"testplayer1"
    request = RequestEnvelope(10, 1, 1, body)
    calls = [Call(Direction.OUTBOUND, peer, ReplyEnvelope(10, 1, 1, body), request)]
    login = LinkAccount(password=body.decode())
    return [("a.acbcap", calls)], [Datagram(1, Direction.INBOUND, peer, body)], [login]
"""

_FAILING = """
def test_fails(traffic):
    assert not traffic
"""


# The options of the project, and the longest output someone could ask for by hand.
@pytest.mark.parametrize("options", [[], ["--tb=long", "-vv"]], ids=["project", "long"])
def test_a_failing_test_prints_no_contents(tmp_path: Path, options: list[str]) -> None:
    (tmp_path / "conftest.py").write_text(_CONFTEST, encoding="utf-8")
    (tmp_path / "test_fails.py").write_text(_FAILING, encoding="utf-8")
    project = Path(__file__).parents[1] / "pyproject.toml"
    command = [sys.executable, "-m", "pytest", "-c", str(project), f"--rootdir={tmp_path}"]
    command += [f"--confcutdir={tmp_path}", "-p", "no:cacheprovider", *options]
    command.append(str(tmp_path / "test_fails.py"))
    run = subprocess.run(command, capture_output=True, text=True, cwd=tmp_path, check=False)
    output = run.stdout + run.stderr
    assert run.returncode == 1, output  # it ran, and failed
    assert "testplayer1" not in output
    assert "192.0.2.7" not in output


def test_the_log_holds_nothing_of_a_connection_that_fails(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """A ticket and a password in every place that a client can put them, with all levels on."""

    class Failing:
        def opened(self, connection: Connection) -> None: ...

        def identified(self, connection: Connection) -> None:
            raise RuntimeError(PASSWORD)

        def message(self, connection: Connection, data: bytes) -> bytes | None:
            raise RuntimeError(f"cannot take {data!r}")

        def closed(self, connection: Connection, reason: str) -> None:
            raise RuntimeError(PASSWORD)

    def give(kind: PacketType, sequence: int, payload: bytes, part: int = 0) -> None:
        flags = Flag.RELIABLE | Flag.NEED_ACK | Flag.HAS_SIZE
        source, dest = VPort(3, 15), VPort(3, 1)
        raw = encode_packet(
            source, dest, kind, flags, sequence=sequence, payload=payload, part=part
        )
        transport.receive(raw, ("192.0.2.7", 3074), 0.0)

    everything = Levels(logging.DEBUG)
    start_logging(tmp_path, LogSettings(console=everything, file=everything))
    try:
        with closing(UdpPort("127.0.0.1", 0)) as port:
            tickets = TicketOffice()
            transport = Transport(
                Failing(),
                port,
                address="192.0.2.10",
                port=21031,
                tickets=tickets,
                enforce=False,
                numbers=count(1),
            )
            key, _, body = open_ticket(tickets.issue(65536, "testplayer1", 1), 65536)
            secret = PASSWORD.encode()
            proof = seal_challenge(Login(65536, "", key), body, 1, 2)
            give(PacketType.SYN, 0, b"")
            give(PacketType.CONNECT, 1, proof[:-1] + bytes((proof[-1] ^ 1,)))
            give(PacketType.CONNECT, 1, secret)
            give(PacketType.DATA, 2, len(secret).to_bytes(4, "little") + secret)
            give(PacketType.SYN, 0, b"")
            give(PacketType.CONNECT, 1, proof)
            give(PacketType.DATA, 2, secret, part=1)
            give(PacketType.USER, 3, secret)
            transport.receive(secret, ("192.0.2.7", 3074), 0.0)
    finally:
        stop_logging()
    file = (tmp_path / "events.jsonl").read_text(encoding="ascii")
    console = capfd.readouterr().err
    for name in ("wrong_hmac", "challenge_unreadable", "handler_failed", "closed", "opened"):
        assert f'"connection.{name}"' in file
    for private in (secret, key, body):
        for shown in (private.hex(), repr(private)[2:-1]):
            assert shown not in file
            assert shown not in console


def test_the_key_finder_shows_nothing_of_a_ticket(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Whether it finds a key, does not, or meets something that it cannot read."""
    key = psn_key()
    account = 0x1122334455667788
    first, second = (psn_ticket(key, account=account, serial=n) for n in (1, 2))
    other = psn_ticket(psn_key(), account=account, serial=3)
    unnamed = psn_ticket(key, account=account, issuer=b"testplayer1-and-more")
    named = [psn_ticket(key, account=account, issuer=b"testplayer1", serial=n) for n in (4, 5)]
    another_title = psn_ticket(key, account=account, serial=6, title=OTHER_TITLE)
    logins = {
        "found": [first, second, rpcn_ticket(rpcn_key(), account=account)],
        "alone": [first],
        "different": [first, other],
        "damaged": [first[:-1], b"testplayer1", unnamed, unnamed],
        "named": [*named, another_title],
    }
    settings = tmp_path / "acb.toml"
    settings.write_text("[server]\n", encoding="utf-8")
    for name, recorded in logins.items():
        path = record(tmp_path / f"{name}.acbcap", *recorded)
        with path.open("ab") as file:
            file.write(first[:40])
        try:
            main(["psn-key", "--config", str(settings), str(path)])
        except SystemExit as error:
            assert error.code == 1
        output = capsys.readouterr()
        shown = output.out + output.err
        assert "1 recording with " in shown
        assert "testplayer1" not in shown
        assert b"testplayer1".hex() not in shown
        assert "192.0.2.7" not in shown
        assert str(account) not in shown and f"{account:x}" not in shown
        for login in recorded:
            for start in range(0, len(login) - 8, 4):
                part = login[start : start + 8]
                assert not any(part) or part.hex() not in shown
