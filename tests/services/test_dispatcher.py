"""The dispatcher, with services made for the test."""

import logging
from dataclasses import replace
from typing import ClassVar

import pytest
from server_log import caught

from acb.builds import GameBuild, v1_00, v1_05
from acb.builds.all import ALL_BUILDS, UNIDENTIFIED, build_for_archive, calls_of_any
from acb.log import Who
from acb.messages import Url
from acb.messages.localization import SetLocaleCode, SetLocaleCodeReply
from acb.messages.nat_traversal import InitiateProbe
from acb.messages.persistent_store import GetItem
from acb.messages.privileges import GetPrivileges, GetPrivilegesReply
from acb.messages.secure import Register, RegisterEx, RegisterReply
from acb.messages.ubi_account import LinkAccount, LinkAccountReply
from acb.messages.virgin import SendInformation, SendInformationReply
from acb.rmc import (
    CallSet,
    ErrorEnvelope,
    Protocol,
    Reply,
    ReplyEnvelope,
    Request,
    RequestEnvelope,
    decode_envelope,
)
from acb.services import (
    Caller,
    CallRefused,
    Dispatcher,
    Outcome,
    Service,
    Session,
    StorageFailures,
    handles,
)
from acb.services.dispatcher import (
    _body,
    encode_call,
)
from acb.storage import StorageError
from acb.wire import SchemaError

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
        if request.locale_code == "storage":
            raise StorageError("database is locked")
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
        if request.login == "storage":
            raise StorageError("database is locked")
        return LinkAccountReply()


@pytest.fixture
def echo() -> Echo:
    return Echo()


@pytest.fixture
def dispatcher(echo: Echo) -> Dispatcher:
    return Dispatcher([echo, Accounts()], StorageFailures())


@pytest.fixture
def caller() -> Caller:
    return Caller(("192.0.2.7", 3074), Session())


def ask(dispatcher: Dispatcher, caller: Caller, kind: type[Request], body: bytes) -> object:
    call = RequestEnvelope(kind.protocol, 77, kind.method, body).encode()
    answer = dispatcher.answer(call, caller)
    assert answer is not None
    reply = decode_envelope(answer)
    assert isinstance(reply, ReplyEnvelope | ErrorEnvelope)
    assert (reply.protocol, reply.call_id) == (kind.protocol, 77)
    return reply


def locale(text: str) -> bytes:
    return SetLocaleCode(locale_code=text).encode()


def envelope(kind: type[Request], body: bytes) -> bytes:
    return RequestEnvelope(kind.protocol, 1, kind.method, body).encode()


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
    assert [r.levelno for r in caplog.records] == [logging.ERROR]
    [failed] = caught(caplog, "call.unhandled")
    assert failed.trace.startswith("Traceback")
    assert ("the reason" in failed.trace) == (text == "fail")
    assert isinstance(ask(dispatcher, caller, SetLocaleCode, locale("en-US")), ReplyEnvelope)


def test_a_reply_that_cannot_be_encoded_is_an_error(dispatcher: Dispatcher, caller: Caller) -> None:
    body = GetPrivileges(locale_code="en").encode()
    assert ask(dispatcher, caller, GetPrivileges, body) == error(GetPrivileges)


def test_an_unknown_call_is_logged_with_its_body(
    dispatcher: Dispatcher, caller: Caller, caplog: pytest.LogCaptureFixture
) -> None:
    for protocol, method, name in (
        (Protocol.LOCALIZATION, 99, "LOCALIZATION method 99"),
        (0x1234, 1, "protocol 0x1234 method 1"),
        (0x27, 0xFFFFFFFF, "LOCALIZATION method 4294967295"),
    ):
        caplog.clear()
        call = RequestEnvelope(protocol, 5, method, b"\xab\xcd").encode()
        answer = dispatcher.answer(call, caller)
        assert answer == ErrorEnvelope(protocol, 5, FAILED).encode()
        [event] = caught(caplog)
        assert event.name == "call.unknown"
        assert dict(event.fields) == {
            "call": name,
            "protocol": protocol,
            "method": method,
            "size": 2,
            "body": "abcd",
            "body_cut": False,
        }
        assert str(event) == f"sent an unknown call: {name}, 2 bytes [abcd]"


def test_a_call_without_a_handler_is_logged_with_its_body(
    dispatcher: Dispatcher, caller: Caller, caplog: pytest.LogCaptureFixture
) -> None:
    assert not dispatcher.handles(GetItem)
    body = GetItem(name="a file").encode()
    assert ask(dispatcher, caller, GetItem, body) == error(GetItem)
    [event] = caught(caplog, "call.no_handler")
    assert (event.fields["call"], event.fields["body"]) == ("GetItem", body.hex())
    assert "GetItem" in str(event)
    assert body.hex() in str(event)


def test_a_server_request_from_a_client_is_refused(
    dispatcher: Dispatcher, caller: Caller, caplog: pytest.LogCaptureFixture
) -> None:
    body = InitiateProbe().encode()
    assert ask(dispatcher, caller, InitiateProbe, body) == error(InitiateProbe)
    [event] = caught(caplog, "call.server_only")
    assert (event.fields["call"], event.fields["body"]) == ("InitiateProbe", body.hex())
    assert "InitiateProbe" in str(event)


def test_parameters_that_cannot_be_read_are_refused(
    dispatcher: Dispatcher, caller: Caller, echo: Echo, caplog: pytest.LogCaptureFixture
) -> None:
    assert ask(dispatcher, caller, SetLocaleCode, locale("en")[:-1]) == error(SetLocaleCode)
    assert not echo.seen
    [event] = caught(caplog, "call.unreadable")
    assert "SetLocaleCode.locale_code" in str(event.fields["reason"])
    assert event.fields["body"] == locale("en")[:-1].hex()


def test_leftover_bytes_are_logged_and_the_call_is_run(
    dispatcher: Dispatcher, caller: Caller, echo: Echo, caplog: pytest.LogCaptureFixture
) -> None:
    reply = ask(dispatcher, caller, SetLocaleCode, locale("en") + b"\1\2\3")
    assert isinstance(reply, ReplyEnvelope)
    assert len(echo.seen) == 1
    [event] = caught(caplog, "call.left_over")
    body = locale("en") + b"\1\2\3"
    assert (event.fields["left_over"], event.fields["body"]) == (3, body.hex())
    assert "3 bytes left over" in str(event)


def test_replies_and_errors_from_a_client_are_logged_and_not_answered(
    dispatcher: Dispatcher, caller: Caller, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG, "acb")
    probe = InitiateProbe
    for message, name, text in (
        (
            ReplyEnvelope(probe.protocol, 1, probe.method, b"").encode(),
            "call.reply_received",
            "answered call 1, InitiateProbe, with 0 bytes",
        ),
        (
            ErrorEnvelope(probe.protocol, 1, FAILED).encode(),
            "call.error_received",
            "answered call 1 of NAT_TRAVERSAL_RELAY with error 0x80010009",
        ),
    ):
        caplog.clear()
        assert dispatcher.answer(message, caller) is None
        [event] = caught(caplog)
        assert (event.name, str(event)) == (name, text)
        assert (event.fields["protocol"], event.fields["call_id"]) == (probe.protocol, 1)


@pytest.mark.parametrize("data", [b"", b"\0", b"\xff" * 40, bytes(4), b"\5\0\0\0\x8a\1\0\0\0"])
def test_what_is_no_call_is_logged_and_not_answered(
    dispatcher: Dispatcher, caller: Caller, caplog: pytest.LogCaptureFixture, data: bytes
) -> None:
    assert dispatcher.answer(data, caller) is None
    [event] = caught(caplog)
    assert (event.name, event.fields["size"]) == ("call.malformed", len(data))
    assert event.fields["reason"]
    assert f"{len(data)} bytes that are no call" in str(event)


@pytest.mark.parametrize("protocol", [0x0A, 0x0B, 0x19, 0x1D, 0x23])
@pytest.mark.parametrize("method", [1, 2, 3, 4, 77])
def test_of_a_secret_protocol_only_the_size_is_logged(
    dispatcher: Dispatcher,
    caller: Caller,
    caplog: pytest.LogCaptureFixture,
    protocol: int,
    method: int,
) -> None:
    caplog.set_level(logging.DEBUG, "acb")
    body = PASSWORD.encode()
    dispatcher.answer(RequestEnvelope(protocol, 1, method, body).encode(), caller)
    [event] = caught(caplog)
    assert event.fields["size"] == len(body)
    assert not event.fields.get("body")
    assert f"{len(body)} bytes" in str(event)
    assert_no_password(caplog)


def assert_no_password(caplog: pytest.LogCaptureFixture) -> None:
    shown = caplog.text + "".join(repr(vars(record)) for record in caplog.records)
    for part in PASSWORD.split():
        assert part not in shown
        assert part.encode().hex() not in shown


def test_no_password_is_logged(
    dispatcher: Dispatcher, caller: Caller, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG, "acb")
    good = LinkAccount(login="testplayer1", password=PASSWORD).encode()
    failing = LinkAccount(login="fail", password=PASSWORD).encode()
    assert isinstance(ask(dispatcher, caller, LinkAccount, good), ReplyEnvelope)
    assert isinstance(ask(dispatcher, caller, LinkAccount, good + b"hunter2"), ReplyEnvelope)
    assert ask(dispatcher, caller, LinkAccount, good[:-1]) == error(LinkAccount)
    assert ask(dispatcher, caller, LinkAccount, failing) == error(LinkAccount)
    assert_no_password(caplog)
    # What is left still says what went wrong and where, for both exceptions.
    last = caught(caplog)[-1]
    assert (last.name, last.error) == ("call.unhandled", "RuntimeError")
    assert "after ValueError" in last.trace
    assert "test_dispatcher.py" in last.trace


def test_the_calls_are_those_of_the_build(dispatcher: Dispatcher, caller: Caller) -> None:
    body = SendInformation().encode()
    assert isinstance(ask(dispatcher, caller, SendInformation, body), ReplyEnvelope)
    caller.session.build = v1_05.BUILD
    assert isinstance(ask(dispatcher, caller, SendInformation, body), ReplyEnvelope)
    caller.session.build = v1_00.BUILD
    assert ask(dispatcher, caller, SendInformation, body) == error(SendInformation)


def test_a_subclass_of_a_call_reaches_the_same_handler() -> None:
    class Secure(Service):
        @handles(Register)
        def register(self, request: Register, caller: Caller) -> Reply:
            return RegisterReply()

    dispatcher = Dispatcher([Secure()], StorageFailures())
    assert dispatcher.handles(Register)
    assert dispatcher.handles(RegisterEx)
    assert not dispatcher.handles(LinkAccount)


def test_two_handlers_of_one_call_are_an_error() -> None:
    with pytest.raises(TypeError, match="two services handle LinkAccount"):
        Dispatcher([Accounts(), Accounts()], StorageFailures())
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

    answer = ask(
        Dispatcher([Lenient()], StorageFailures()), caller, SetLocaleCode, locale("en")[:-1]
    )
    assert answer == ReplyEnvelope(SetLocaleCode.protocol, 77, SetLocaleCode.method, b"")
    [event] = caught(caplog)
    assert event.name == "call.unreadable"
    assert "sent SetLocaleCode that cannot be read" in str(event)


def test_an_error_can_be_named_in_the_place_of_a_reply(
    caller: Caller, caplog: pytest.LogCaptureFixture
) -> None:
    class Strict(Echo):
        if_unreadable: ClassVar = {SetLocaleCode: CallRefused(0x80090004)}
        if_storage_fails: ClassVar = {SetLocaleCode: CallRefused(0x80090005)}

    dispatcher = Dispatcher([Strict()], StorageFailures())
    for body, code in (locale("en")[:-1], 0x80090004), (locale("storage"), 0x80090005):
        assert ask(dispatcher, caller, SetLocaleCode, body) == ErrorEnvelope(
            SetLocaleCode.protocol, 77, code
        )
    names = [event.name for event in caught(caplog)]
    assert names == ["call.unreadable", "server.storage_failed", "call.refused"]


@pytest.mark.parametrize(
    ("entries", "problem"),
    [
        ({SetLocaleCode: LinkAccountReply()}, "LinkAccountReply is not the reply to SetLocaleCode"),
        ({LinkAccount: LinkAccountReply()}, "Wrong does not handle LinkAccount"),
        ({GetPrivileges: GetPrivilegesReply(privileges=[7])}, "GetPrivilegesReply"),
    ],
    ids=["another reply", "no handler", "cannot be encoded"],
)
def test_a_wrong_reply_in_the_place_of_a_handler_is_found_at_the_start(
    entries: dict[type[Request], Reply], problem: str
) -> None:
    class Wrong(Echo):
        if_unreadable = entries

    class AlsoWrong(Echo):
        if_storage_fails = entries

    class WrongAsWell(Echo):
        if_handler_fails = entries

    for service in (Wrong(), AlsoWrong(), WrongAsWell()):
        with pytest.raises((TypeError, ValueError), match=problem.replace("Wrong", r"\w*Wrong\w*")):
            Dispatcher([Accounts(), service], StorageFailures())


def test_the_reply_of_if_handler_fails_is_sent(
    caller: Caller, caplog: pytest.LogCaptureFixture
) -> None:
    class Unshaken(Echo):
        if_handler_fails: ClassVar = {SetLocaleCode: SetLocaleCodeReply()}

    dispatcher = Dispatcher([Unshaken()], StorageFailures())
    for text in "fail", "wrong class":
        answer = ask(dispatcher, caller, SetLocaleCode, locale(text))
        assert answer == ReplyEnvelope(SetLocaleCode.protocol, 77, SetLocaleCode.method, b"")
    assert [event.name for event in caught(caplog)] == ["call.unhandled"] * 2
    # Only for what nobody expected.
    assert ask(dispatcher, caller, SetLocaleCode, locale("storage")) == error(SetLocaleCode)


class Forgiving(Echo):
    if_storage_fails: ClassVar = {SetLocaleCode: SetLocaleCodeReply()}


def test_the_reply_of_if_storage_fails_is_sent(
    caller: Caller, caplog: pytest.LogCaptureFixture
) -> None:
    dispatcher = Dispatcher([Forgiving()], StorageFailures())
    for _ in range(100):
        answer = ask(dispatcher, caller, SetLocaleCode, locale("storage"))
        assert answer == ReplyEnvelope(SetLocaleCode.protocol, 77, SetLocaleCode.method, b"")
    [event] = caught(caplog)
    assert event.name == "server.storage_failed"
    assert dict(event.fields) == {"call": "SetLocaleCode", "reason": "database is locked"}
    assert event.who == caller.who
    assert "test_dispatcher.py" in event.trace
    assert caplog.records[0].name == "acb.server"
    assert caplog.records[0].levelno == logging.ERROR


def test_without_such_a_reply_a_storage_failure_is_the_usual_error(
    dispatcher: Dispatcher, caller: Caller, caplog: pytest.LogCaptureFixture
) -> None:
    assert ask(dispatcher, caller, SetLocaleCode, locale("storage")) == error(SetLocaleCode)
    # The call has its own event, as every call does.
    assert [event.name for event in caught(caplog)] == ["server.storage_failed", "call.refused"]


def test_one_call_does_not_hide_the_storage_failures_of_another(
    dispatcher: Dispatcher, caller: Caller, caplog: pytest.LogCaptureFixture
) -> None:
    other = LinkAccount(login="storage", password=PASSWORD).encode()
    for _ in range(3):
        ask(dispatcher, caller, SetLocaleCode, locale("storage"))
        ask(dispatcher, caller, LinkAccount, other)
    failed = caught(caplog, "server.storage_failed")
    assert [event.fields["call"] for event in failed] == ["SetLocaleCode", "LinkAccount"]
    assert_no_password(caplog)


def test_the_storage_failures_that_were_not_logged_are_counted(
    caller: Caller, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    failures = StorageFailures()
    now = 100.0
    monkeypatch.setattr("acb.services.storage_failures.time.monotonic", lambda: now)

    def fail(times: int) -> None:
        for _ in range(times):
            failures.log("GetItem", caller, StorageError("disk I/O error"))

    def left_out() -> list[dict[str, object]]:
        return [dict(e.fields) for e in caught(caplog, "server.storage_failures_left_out")]

    fail(5)
    failures.tick(now + 9)
    assert left_out() == []
    failures.tick(now + 10)
    assert left_out() == [{"call": "GetItem", "count": 4}]
    now += 10
    fail(3)
    assert len(caught(caplog, "server.storage_failed")) == 2
    failures.close()
    assert left_out()[1:] == [{"call": "GetItem", "count": 2}]
    fail(1)  # after a stop everything begins anew
    assert len(caught(caplog, "server.storage_failed")) == 3


def test_two_servers_share_no_count_of_storage_failures(
    caller: Caller, caplog: pytest.LogCaptureFixture
) -> None:
    one, other = StorageFailures(), StorageFailures()
    for failures in one, one, one, other:
        failures.log("GetItem", caller, StorageError("disk I/O error"))
    assert len(caught(caplog, "server.storage_failed")) == 2
    other.close()
    assert not caught(caplog, "server.storage_failures_left_out")
    one.close()
    [left_out] = caught(caplog, "server.storage_failures_left_out")
    assert dict(left_out.fields) == {"call": "GetItem", "count": 2}


def test_a_build_is_found_by_its_archive() -> None:
    assert ALL_BUILDS == (v1_00.BUILD, v1_05.BUILD)
    for build in ALL_BUILDS:
        name = build.settings_archive
        assert build_for_archive(name) is build_for_archive(name.upper()) is build
    assert build_for_archive("gamesettings_C1_D1_S1.cxb") is None


def test_an_unidentified_client_may_make_the_calls_of_every_build() -> None:
    assert set(UNIDENTIFIED) == {*v1_00.BUILD.calls, *v1_05.BUILD.calls}
    assert SendInformation in set(UNIDENTIFIED)


def test_two_builds_cannot_read_one_call_in_two_ways() -> None:
    class Other(Request, protocol=SetLocaleCode.protocol, method=SetLocaleCode.method):
        pass

    def build(*calls: type[Request]) -> GameBuild:
        return replace(v1_00.BUILD, calls=CallSet(*calls))

    first = build(SetLocaleCode)
    assert set(calls_of_any([first, build(SetLocaleCode, GetItem)])) == {SetLocaleCode, GetItem}
    with pytest.raises(SchemaError, match="SetLocaleCode and Other"):
        calls_of_any([first, build(Other)])


@pytest.mark.parametrize(
    ("data", "name", "level"),
    [
        (envelope(SetLocaleCode, locale("en")), "call.answered", "DEBUG"),
        (envelope(SetLocaleCode, locale("en") + b"x"), "call.left_over", "WARNING"),
        (envelope(SetLocaleCode, locale("refuse")), "call.refused", "WARNING"),
        (envelope(SetLocaleCode, locale("refuse") + b"x"), "call.refused", "WARNING"),
        (envelope(SetLocaleCode, locale("fail")), "call.unhandled", "ERROR"),
        (envelope(SetLocaleCode, locale("fail") + b"x"), "call.unhandled", "ERROR"),
        (envelope(SetLocaleCode, locale("wrong class")), "call.unhandled", "ERROR"),
        (envelope(SetLocaleCode, b""), "call.unreadable", "WARNING"),
        (envelope(LinkAccount, b"x"), "call.unreadable", "WARNING"),
        (envelope(LinkAccount, LinkAccount(login="fail").encode()), "call.unhandled", "ERROR"),
        (envelope(GetItem, b"x"), "call.no_handler", "WARNING"),
        (envelope(InitiateProbe, b"x"), "call.server_only", "WARNING"),
        (RequestEnvelope(0x1234, 1, 1, b"x").encode(), "call.unknown", "WARNING"),
        (ReplyEnvelope(0x1234, 1, 1, b"x").encode(), "call.reply_received", "INFO"),
        (ErrorEnvelope(0x1234, 1, FAILED).encode(), "call.error_received", "WARNING"),
        (b"nonsense", "call.malformed", "WARNING"),
    ],
    ids=range(16),
)
def test_every_message_leaves_exactly_one_event(
    dispatcher: Dispatcher,
    caller: Caller,
    caplog: pytest.LogCaptureFixture,
    data: bytes,
    name: str,
    level: str,
) -> None:
    caplog.set_level(logging.DEBUG, "acb")
    caller.connection, caller.principal, caller.name = 4, 65536, "testplayer1"
    dispatcher.answer(data, caller)
    [record] = caplog.records
    assert (record.name, record.levelname) == ("acb.call", level)
    [event] = caught(caplog, name)
    assert event.who == Who(4, "192.0.2.7:3074", "testplayer1", 65536)


def test_an_answered_call_has_its_sizes_and_time(
    dispatcher: Dispatcher, caller: Caller, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG, "acb")
    ask(dispatcher, caller, SetLocaleCode, locale("en"))
    [event] = caught(caplog, "call.answered")
    fields = dict(event.fields)
    milliseconds = fields.pop("milliseconds")
    assert isinstance(milliseconds, float)
    assert 0 <= milliseconds < 10_000
    assert fields == {
        "call": "SetLocaleCode",
        "protocol": Protocol.LOCALIZATION,
        "method": SetLocaleCode.method,
        "size": len(locale("en")),
        "reply_size": 0,
        "waited_ms": 0,
    }


@pytest.mark.parametrize("extra", [b"", b"\1\2\3"])
def test_a_refusal_has_its_code_and_what_was_left_over(
    dispatcher: Dispatcher, caller: Caller, caplog: pytest.LogCaptureFixture, extra: bytes
) -> None:
    body = locale("refuse") + extra
    ask(dispatcher, caller, SetLocaleCode, body)
    [event] = caught(caplog)
    assert (event.name, event.fields["code"]) == ("call.refused", 0x80030064)
    assert "SetLocaleCode" in str(event)
    assert "refused with 0x80030064" in str(event)
    # A refused call is logged without its body, unless something about the body is odd.
    assert event.fields.get("left_over", 0) == len(extra)
    assert event.fields.get("body", "") == (body.hex() if extra else "")


@pytest.mark.parametrize(("size", "cut"), [(512, False), (513, True), (32 * 1024, True)])
def test_of_a_long_body_only_the_start_is_logged(
    dispatcher: Dispatcher, caller: Caller, caplog: pytest.LogCaptureFixture, size: int, cut: bool
) -> None:
    dispatcher.answer(RequestEnvelope(0x1234, 1, 1, b"\xab" * size).encode(), caller)
    [event] = caught(caplog)
    assert (event.fields["size"], event.fields["body_cut"]) == (size, cut)
    assert event.fields["body"] == "ab" * 512


def test_a_body_that_nobody_wants_is_not_turned_to_hex(caplog: pytest.LogCaptureFixture) -> None:
    request = RequestEnvelope(0x1234, 1, 1, b"\xab")
    assert _body(request, logging.WARNING) == ("ab", False)
    caplog.set_level(logging.ERROR, "acb.call")
    assert _body(request, logging.WARNING) == ("", False)
    assert _body(request, logging.ERROR) == ("ab", False)


def test_a_caller_is_described_anew_only_when_something_changed(caller: Caller) -> None:
    before = caller.who
    assert before == Who(0, "192.0.2.7:3074")
    assert caller.who is before
    caller.principal, caller.name = 65536, "testplayer1"
    assert caller.who == Who(0, "192.0.2.7:3074", "testplayer1", 65536)
    assert caller.who is caller.who


def test_a_call_of_the_server() -> None:
    probe = InitiateProbe(url=Url("prudp", {"address": "192.0.2.1", "port": "3658"}))
    call = decode_envelope(encode_call(probe, 7))
    assert call == RequestEnvelope(Protocol.NAT_TRAVERSAL_RELAY, 7, 2, probe.encode())


# The limit on what one address can log


def unknown(dispatcher: Dispatcher, caller: Caller) -> None:
    ask(dispatcher, caller, GetItem, b"")  # which has no handler here


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """The time that the dispatcher sees, for a test to change."""
    now = [100.0]
    monkeypatch.setattr("acb.services.dispatcher.time.monotonic", lambda: now[0])
    return now


def test_a_flood_of_unknown_calls_is_counted(
    dispatcher: Dispatcher, caller: Caller, caplog: pytest.LogCaptureFixture, clock: list[float]
) -> None:
    for _ in range(1000):  # each is answered all the same
        unknown(dispatcher, caller)
    assert [event.name for event in caught(caplog)] == ["call.no_handler"] * 200
    caplog.clear()
    dispatcher.tick(109.9)
    assert not caplog.records
    dispatcher.tick(110.0)
    [event] = caught(caplog)
    assert (event.name, event.fields["count"]) == ("call.events_left_out", 800)
    assert event.who == Who(address="192.0.2.7")
    clock[0] = 110.0
    unknown(dispatcher, caller)
    assert len(caught(caplog, "call.no_handler")) == 1


def test_one_flood_does_not_hide_another_players_event(
    dispatcher: Dispatcher, caller: Caller, caplog: pytest.LogCaptureFixture, clock: list[float]
) -> None:
    for number in range(300):
        caller = Caller(("192.0.2.7", 3074 + number), Session())  # one flood, though
        unknown(dispatcher, caller)
    caplog.clear()
    unknown(dispatcher, caller)
    assert not caplog.records
    other = Caller(("192.0.2.8", 3074), Session())
    unknown(dispatcher, other)
    [event] = caught(caplog)
    assert (event.name, event.who) == ("call.no_handler", other.who)


@pytest.mark.parametrize(
    ("message", "name"),
    [
        (b"\0", "call.malformed"),
        (ErrorEnvelope(Protocol.SECURE, 1, FAILED).encode(), "call.error_received"),
        (ReplyEnvelope(Protocol.SECURE, 1, 1, b"").encode(), "call.reply_received"),
        (RequestEnvelope(Protocol.LOCALIZATION, 1, 99, b"").encode(), "call.unknown"),
        (envelope(InitiateProbe, b""), "call.server_only"),
        (envelope(SetLocaleCode, b"\xff"), "call.unreadable"),
        (envelope(SetLocaleCode, locale("en-US") + b"!"), "call.left_over"),
        (envelope(SetLocaleCode, locale("refuse")), "call.refused"),
        (envelope(SetLocaleCode, locale("fail")), "call.unhandled"),
    ],
    ids=lambda value: value if isinstance(value, str) else "",
)
def test_every_event_about_a_call_counts(
    dispatcher: Dispatcher,
    caller: Caller,
    caplog: pytest.LogCaptureFixture,
    clock: list[float],
    message: bytes,
    name: str,
) -> None:
    caplog.set_level(logging.INFO, "acb.call")
    dispatcher.answer(message, caller)
    assert [event.name for event in caught(caplog)] == [name]
    for _ in range(199):
        unknown(dispatcher, caller)
    caplog.clear()
    dispatcher.answer(message, caller)
    assert not caplog.records
    dispatcher.close()
    [event] = caught(caplog)
    assert (event.name, event.fields["count"]) == ("call.events_left_out", 1)


def test_a_call_that_is_answered_does_not_count(
    dispatcher: Dispatcher, caller: Caller, caplog: pytest.LogCaptureFixture, clock: list[float]
) -> None:
    caplog.set_level(logging.DEBUG, "acb.call")
    for _ in range(300):
        ask(dispatcher, caller, SetLocaleCode, locale("en-US"))
    assert len(caught(caplog, "call.answered")) == 300
    unknown(dispatcher, caller)
    assert len(caught(caplog, "call.no_handler")) == 1


# What the live numbers get


@pytest.mark.parametrize(
    ("message", "kind", "outcome"),
    [
        (envelope(SetLocaleCode, locale("en-US")), "SetLocaleCode", Outcome.ANSWERED),
        (envelope(SetLocaleCode, locale("en-US") + b"!"), "SetLocaleCode", Outcome.ANSWERED),
        (envelope(SetLocaleCode, locale("refuse")), "SetLocaleCode", Outcome.REFUSED),
        (envelope(SetLocaleCode, b"\xff"), "SetLocaleCode", Outcome.REFUSED),
        (envelope(GetItem, b""), "GetItem", Outcome.REFUSED),
        (envelope(InitiateProbe, b""), "InitiateProbe", Outcome.REFUSED),
        (RequestEnvelope(Protocol.LOCALIZATION, 1, 99, b"").encode(), "unknown", Outcome.REFUSED),
        (RequestEnvelope(200, 1, 7, b"").encode(), "unknown", Outcome.REFUSED),
        (envelope(SetLocaleCode, locale("fail")), "SetLocaleCode", Outcome.FAILED),
        (envelope(SetLocaleCode, locale("wrong class")), "SetLocaleCode", Outcome.FAILED),
        (envelope(SetLocaleCode, locale("storage")), "SetLocaleCode", Outcome.FAILED),
        (envelope(GetPrivileges, GetPrivileges().encode()), "GetPrivileges", Outcome.FAILED),
    ],
)
def test_every_call_is_counted_once_also_without_its_event(
    echo: Echo,
    caller: Caller,
    clock: list[float],
    caplog: pytest.LogCaptureFixture,
    message: bytes,
    kind: str,
    outcome: Outcome,
) -> None:
    counted: list[tuple[str, float, Outcome]] = []
    dispatcher = Dispatcher([echo], StorageFailures(), count=lambda *values: counted.append(values))
    for _ in range(300):  # more than the log takes
        dispatcher.answer(message, caller)
    assert [(each[0], each[2]) for each in counted] == [(kind, outcome)] * 300
    assert all(each[1] > 0 for each in counted)


def test_a_failure_with_a_reply_in_its_place_is_counted_as_one(caller: Caller) -> None:
    class Unshaken(Echo):
        if_storage_fails: ClassVar = {SetLocaleCode: SetLocaleCodeReply()}
        if_handler_fails: ClassVar = {SetLocaleCode: SetLocaleCodeReply()}

    counted: list[Outcome] = []
    dispatcher = Dispatcher(
        [Unshaken()], StorageFailures(), count=lambda *values: counted.append(values[2])
    )
    for text in "storage", "fail":
        assert isinstance(ask(dispatcher, caller, SetLocaleCode, locale(text)), ReplyEnvelope)
    assert counted == [Outcome.FAILED] * 2


@pytest.mark.parametrize(
    "message",
    [
        b"\0",
        ErrorEnvelope(Protocol.SECURE, 1, FAILED).encode(),
        ReplyEnvelope(Protocol.SECURE, 1, 1, b"").encode(),
    ],
)
def test_what_is_no_call_is_not_counted(caller: Caller, message: bytes) -> None:
    counted: list[object] = []
    Dispatcher([], StorageFailures(), count=lambda *values: counted.append(values)).answer(
        message, caller
    )
    assert counted == []


def test_a_count_that_fails_costs_nobody_the_reply(
    echo: Echo, caller: Caller, caplog: pytest.LogCaptureFixture, clock: list[float]
) -> None:
    def fail(*_: object) -> None:
        raise RuntimeError("invented")

    dispatcher = Dispatcher([echo], StorageFailures(), count=fail)
    for _ in range(300):
        reply = ask(dispatcher, caller, SetLocaleCode, locale("en-US"))
        assert isinstance(reply, ReplyEnvelope)
    events = caught(caplog)
    assert [event.name for event in events] == ["server.step_failed"] * 200  # the limit of calls
    assert events[0].error == "RuntimeError"
