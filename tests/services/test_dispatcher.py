"""The dispatcher, with services made for the test."""

import logging
from typing import ClassVar

import pytest

from acb.builds import v1_00
from acb.builds.all import ALL_BUILDS, UNIDENTIFIED, build_for_archive
from acb.messages import Url
from acb.messages.localization import SetLocaleCode, SetLocaleCodeReply
from acb.messages.nat_traversal import InitiateProbe
from acb.messages.persistent_store import GetItem
from acb.messages.privileges import GetPrivileges, GetPrivilegesReply
from acb.messages.secure import Register, RegisterEx, RegisterReply
from acb.messages.ubi_account import LinkAccount, LinkAccountReply
from acb.messages.virgin import SendInformation, SendInformationReply
from acb.rmc import (
    ErrorEnvelope,
    Protocol,
    Reply,
    ReplyEnvelope,
    Request,
    RequestEnvelope,
    decode_envelope,
)
from acb.services import Caller, CallRefused, Dispatcher, Service, Session, handles
from acb.services.dispatcher import encode_call

PASSWORD = "hunter2 secret"
FAILED = 0x80010009


class Echo(Service):
    """Answers a few calls, and fails when the text of one asks for it."""

    def __init__(self) -> None:
        self.seen: list[Request] = []

    @handles(SetLocaleCode)
    def locale(self, request: SetLocaleCode, caller: Caller) -> Reply:
        self.seen.append(request)
        if request.locale_code == "refuse":
            raise CallRefused(0x80030064)
        if request.locale_code == "fail":
            raise RuntimeError("the reason")
        if request.locale_code == "wrong class":
            return GetPrivilegesReply()
        if request.locale_code == "nothing":
            return None  # type: ignore[return-value]
        if request.locale_code == "bad code":
            raise CallRefused(5)
        return SetLocaleCodeReply()

    @handles(GetPrivileges)
    def privileges(self, request: GetPrivileges, caller: Caller) -> Reply:
        return GetPrivilegesReply(privileges=[7])  # cannot be encoded

    @handles(SendInformation)
    def information(self, request: SendInformation, caller: Caller) -> Reply:
        return SendInformationReply()


class Accounts(Service):
    @handles(LinkAccount)
    def link(self, request: LinkAccount, caller: Caller) -> Reply:
        if request.login == "fail":
            try:
                raise ValueError(f"no such password: {request.password}")
            except ValueError as error:
                raise RuntimeError(request.password) from error
        return LinkAccountReply()


@pytest.fixture
def echo() -> Echo:
    return Echo()


@pytest.fixture
def dispatcher(echo: Echo) -> Dispatcher:
    return Dispatcher([echo, Accounts()])


@pytest.fixture
def caller() -> Caller:
    return Caller(("192.0.2.7", 3074), Session())


def ask(dispatcher: Dispatcher, caller: Caller, kind: type[Request], body: bytes) -> object:
    call = RequestEnvelope(kind.protocol, 77, kind.method, body).encode()
    answer = dispatcher.answer(call, caller)
    assert answer is not None
    envelope = decode_envelope(answer)
    assert isinstance(envelope, ReplyEnvelope | ErrorEnvelope)
    assert (envelope.protocol, envelope.call_id) == (kind.protocol, 77)
    return envelope


def locale(text: str) -> bytes:
    return SetLocaleCode(locale_code=text).encode()


def error(kind: type[Request], code: int = FAILED) -> ErrorEnvelope:
    return ErrorEnvelope(kind.protocol, 77, code)


def test_a_call_gets_the_reply_of_its_handler(
    dispatcher: Dispatcher, caller: Caller, echo: Echo
) -> None:
    reply = ask(dispatcher, caller, SetLocaleCode, locale("en-US"))
    assert reply == ReplyEnvelope(Protocol.LOCALIZATION, 77, SetLocaleCode.method, b"")
    assert echo.seen == [SetLocaleCode(locale_code="en-US")]


def test_a_refusal_answers_with_its_own_code(dispatcher: Dispatcher, caller: Caller) -> None:
    refused = ask(dispatcher, caller, SetLocaleCode, locale("refuse"))
    assert refused == error(SetLocaleCode, 0x80030064)


@pytest.mark.parametrize("code", [0, 5, 0x00010001, 0x1_8000_0000, -1])
def test_a_refusal_needs_an_error_code(code: int) -> None:
    with pytest.raises(ValueError, match="is not an error code"):
        CallRefused(code)


@pytest.mark.parametrize("text", ["fail", "wrong class", "nothing", "bad code"])
def test_a_failing_handler_answers_with_an_error_and_the_next_call_works(
    dispatcher: Dispatcher, caller: Caller, caplog: pytest.LogCaptureFixture, text: str
) -> None:
    assert ask(dispatcher, caller, SetLocaleCode, locale(text)) == error(SetLocaleCode)
    [record] = [r for r in caplog.records if r.levelno == logging.ERROR]
    assert record.exc_info  # the traceback
    assert isinstance(ask(dispatcher, caller, SetLocaleCode, locale("en-US")), ReplyEnvelope)


def test_a_reply_that_cannot_be_encoded_is_an_error(dispatcher: Dispatcher, caller: Caller) -> None:
    body = GetPrivileges(locale_code="en").encode()
    assert ask(dispatcher, caller, GetPrivileges, body) == error(GetPrivileges)


def test_an_unknown_call_is_logged_with_its_body(
    dispatcher: Dispatcher, caller: Caller, caplog: pytest.LogCaptureFixture
) -> None:
    for protocol, method in (Protocol.LOCALIZATION, 99), (0x1234, 1), (0x27, 0xFFFFFFFF):
        caplog.clear()
        call = RequestEnvelope(protocol, 5, method, b"\xab\xcd").encode()
        answer = dispatcher.answer(call, caller)
        assert answer == ErrorEnvelope(protocol, 5, FAILED).encode()
        assert "abcd" in caplog.text


def test_a_call_without_a_handler_is_logged_with_its_body(
    dispatcher: Dispatcher, caller: Caller, caplog: pytest.LogCaptureFixture
) -> None:
    assert not dispatcher.handles(GetItem)
    body = GetItem(name="a file").encode()
    assert ask(dispatcher, caller, GetItem, body) == error(GetItem)
    assert "GetItem" in caplog.text
    assert body.hex() in caplog.text


def test_a_server_request_from_a_client_is_refused(
    dispatcher: Dispatcher, caller: Caller, caplog: pytest.LogCaptureFixture
) -> None:
    body = InitiateProbe().encode()
    assert ask(dispatcher, caller, InitiateProbe, body) == error(InitiateProbe)
    assert "InitiateProbe" in caplog.text


def test_parameters_that_cannot_be_read_are_refused(
    dispatcher: Dispatcher, caller: Caller, echo: Echo, caplog: pytest.LogCaptureFixture
) -> None:
    assert ask(dispatcher, caller, SetLocaleCode, locale("en")[:-1]) == error(SetLocaleCode)
    assert not echo.seen
    assert "SetLocaleCode.locale_code" in caplog.text


def test_leftover_bytes_are_logged_and_the_call_is_run(
    dispatcher: Dispatcher, caller: Caller, echo: Echo, caplog: pytest.LogCaptureFixture
) -> None:
    reply = ask(dispatcher, caller, SetLocaleCode, locale("en") + b"\1\2\3")
    assert isinstance(reply, ReplyEnvelope)
    assert len(echo.seen) == 1
    assert "3 bytes left over" in caplog.text


def test_replies_and_errors_from_a_client_are_logged_and_not_answered(
    dispatcher: Dispatcher, caller: Caller, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG, "acb.services")
    probe = InitiateProbe
    for message in (
        ReplyEnvelope(probe.protocol, 1, probe.method, b"").encode(),
        ErrorEnvelope(probe.protocol, 1, FAILED).encode(),
    ):
        caplog.clear()
        assert dispatcher.answer(message, caller) is None
        assert len(caplog.records) == 1


@pytest.mark.parametrize("data", [b"", b"\0", b"\xff" * 40, bytes(4), b"\5\0\0\0\x8a\1\0\0\0"])
def test_what_is_no_call_is_logged_and_not_answered(
    dispatcher: Dispatcher, caller: Caller, caplog: pytest.LogCaptureFixture, data: bytes
) -> None:
    assert dispatcher.answer(data, caller) is None
    assert f"{len(data)} bytes that are no call" in caplog.text


@pytest.mark.parametrize("protocol", [0x0A, 0x0B, 0x19, 0x1D, 0x23])
@pytest.mark.parametrize("method", [1, 2, 3, 4, 77])
def test_of_a_secret_protocol_only_the_size_is_logged(
    dispatcher: Dispatcher,
    caller: Caller,
    caplog: pytest.LogCaptureFixture,
    protocol: int,
    method: int,
) -> None:
    caplog.set_level(logging.DEBUG, "acb.services")
    body = PASSWORD.encode()
    dispatcher.answer(RequestEnvelope(protocol, 1, method, body).encode(), caller)
    assert f"{len(body)} bytes" in caplog.text
    assert_no_password(caplog)


def assert_no_password(caplog: pytest.LogCaptureFixture) -> None:
    shown = caplog.text + "".join(repr(vars(record)) for record in caplog.records)
    for part in PASSWORD.split():
        assert part not in shown
        assert part.encode().hex() not in shown


def test_no_password_is_logged(
    dispatcher: Dispatcher, caller: Caller, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG, "acb.services")
    good = LinkAccount(login="testplayer1", password=PASSWORD).encode()
    failing = LinkAccount(login="fail", password=PASSWORD).encode()
    assert isinstance(ask(dispatcher, caller, LinkAccount, good), ReplyEnvelope)
    assert isinstance(ask(dispatcher, caller, LinkAccount, good + b"hunter2"), ReplyEnvelope)
    assert ask(dispatcher, caller, LinkAccount, good[:-1]) == error(LinkAccount)
    assert ask(dispatcher, caller, LinkAccount, failing) == error(LinkAccount)
    assert_no_password(caplog)
    # What is left still says what went wrong and where, for both exceptions.
    last = caplog.records[-1].getMessage()
    assert "RuntimeError" in last
    assert "ValueError" in last
    assert "test_dispatcher.py" in last


def test_the_calls_are_those_of_the_build(dispatcher: Dispatcher, caller: Caller) -> None:
    body = SendInformation().encode()
    assert isinstance(ask(dispatcher, caller, SendInformation, body), ReplyEnvelope)
    caller.session.build = v1_00.BUILD
    assert ask(dispatcher, caller, SendInformation, body) == error(SendInformation)


def test_a_subclass_of_a_call_reaches_the_same_handler() -> None:
    class Secure(Service):
        @handles(Register)
        def register(self, request: Register, caller: Caller) -> Reply:
            return RegisterReply()

    dispatcher = Dispatcher([Secure()])
    assert dispatcher.handles(Register)
    assert dispatcher.handles(RegisterEx)
    assert not dispatcher.handles(LinkAccount)


def test_two_handlers_of_one_call_are_an_error() -> None:
    with pytest.raises(TypeError, match="two services handle LinkAccount"):
        Dispatcher([Accounts(), Accounts()])
    with pytest.raises(TypeError, match="both handle LinkAccount"):

        class Twice(Service):
            @handles(LinkAccount)
            def one(self, request: LinkAccount, caller: Caller) -> Reply:
                return LinkAccountReply()

            @handles(LinkAccount)
            def two(self, request: LinkAccount, caller: Caller) -> Reply:
                return LinkAccountReply()


def test_a_call_that_cannot_be_read_gets_the_reply_named_for_it(
    caller: Caller, caplog: pytest.LogCaptureFixture
) -> None:
    class Lenient(Echo):
        if_unreadable: ClassVar = {SetLocaleCode: SetLocaleCodeReply()}

    answer = ask(Dispatcher([Lenient()]), caller, SetLocaleCode, locale("en")[:-1])
    assert answer == ReplyEnvelope(SetLocaleCode.protocol, 77, SetLocaleCode.method, b"")
    assert "sent SetLocaleCode that cannot be read" in caplog.text


@pytest.mark.parametrize(
    ("entries", "problem"),
    [
        ({SetLocaleCode: LinkAccountReply()}, "LinkAccountReply is not the reply to SetLocaleCode"),
        ({LinkAccount: LinkAccountReply()}, "Wrong does not handle LinkAccount"),
        ({GetPrivileges: GetPrivilegesReply(privileges=[7])}, "GetPrivilegesReply"),
    ],
    ids=["another reply", "no handler", "cannot be encoded"],
)
def test_a_wrong_reply_to_an_unreadable_call_is_found_at_the_start(
    entries: dict[type[Request], Reply], problem: str
) -> None:
    class Wrong(Echo):
        if_unreadable = entries

    with pytest.raises((TypeError, ValueError), match=problem):
        Dispatcher([Accounts(), Wrong()])


def test_a_build_is_found_by_its_archive() -> None:
    assert ALL_BUILDS == (v1_00.BUILD,)
    name = v1_00.BUILD.settings_archive
    assert build_for_archive(name) is build_for_archive(name.upper()) is v1_00.BUILD
    assert build_for_archive("gamesettings_C1_D1_S1.cxb") is None


def test_an_unidentified_client_may_make_the_calls_of_every_build() -> None:
    assert set(v1_00.BUILD.calls) < set(UNIDENTIFIED)
    assert SendInformation in set(UNIDENTIFIED)


def test_a_call_of_the_server() -> None:
    probe = InitiateProbe(url=Url("prudp", {"address": "192.0.2.1", "port": "3658"}))
    call = decode_envelope(encode_call(probe, 7))
    assert call == RequestEnvelope(Protocol.NAT_TRAVERSAL_RELAY, 7, 2, probe.encode())
