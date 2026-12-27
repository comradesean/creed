import dataclasses
from typing import Any

import pytest

from acb.builds import GameBuild, v1_00, v1_05
from acb.messages.virgin import SendInformation
from acb.rmc import CallSet, Protocol, Reply, Request, ServerRequest
from acb.wire import U32, SchemaError

AUTH = Protocol.AUTHENTICATION


def _request(method: int, protocol: Protocol = AUTH) -> type[Request]:
    class Throwaway(Request, protocol=protocol, method=method):
        pass

    return Throwaway


def _reply(request: type[Request]) -> type[Reply]:
    class ThrowawayReply(Reply, to=request):
        pass

    return ThrowawayReply


def test_the_class_arguments_are_class_attributes() -> None:
    class Login(Request, protocol=AUTH, method=1):
        user = U32(evidence="test")

    class LoginReply(Reply, to=Login):
        pass

    assert (Login.protocol, Login.method, LoginReply.request) == (AUTH, 1, Login)
    assert Login(user=7).encode() == b"\x07\0\0\0"
    assert LoginReply().encode() == b""


def test_two_requests_with_one_number_are_refused() -> None:
    with pytest.raises(SchemaError, match="AUTHENTICATION method 1"):
        CallSet(_request(1), _request(1))


def test_two_replies_to_one_request_are_refused() -> None:
    request = _request(1)
    first = _reply(request)
    with pytest.raises(SchemaError, match="ThrowawayReply"):
        _reply(request)
    assert CallSet(request).reply_to(request) is first


@pytest.mark.parametrize(
    "arguments",
    [
        {},
        {"protocol": AUTH},
        {"method": 1},
        {"protocol": 10, "method": 1},
        {"protocol": AUTH, "method": "1"},
        {"protocol": AUTH, "method": True},
        {"protocol": AUTH, "method": 0},
        {"protocol": AUTH, "method": 0x8001},  # the reply bit
    ],
)
def test_a_missing_or_wrong_request_argument_is_refused(arguments: dict[str, Any]) -> None:
    with pytest.raises(SchemaError):

        class Wrong(Request, **arguments):
            pass


@pytest.mark.parametrize("to", [None, Request, ServerRequest, Reply, int, 1])
def test_a_missing_or_wrong_reply_argument_is_refused(to: Any) -> None:
    with pytest.raises(SchemaError):

        class Wrong(Reply, to=to):
            pass


@pytest.mark.parametrize("name", ["protocol", "method"])
def test_a_field_may_not_hide_a_request_attribute(name: str) -> None:
    with pytest.raises(SchemaError, match=name):
        type("Wrong", (Request,), {name: U32(evidence="test")}, protocol=AUTH, method=1)


def test_a_field_may_not_hide_the_request_of_a_reply() -> None:
    request = _request(1)
    with pytest.raises(SchemaError, match="request"):
        type("Wrong", (Reply,), {"request": U32(evidence="test")}, to=request)
    _reply(request)  # the refused class left nothing behind


def test_a_server_call_is_told_apart_by_its_base() -> None:
    class Probe(ServerRequest, protocol=Protocol.NAT_TRAVERSAL_RELAY, method=2):
        pass

    assert CallSet(Probe).find(3, 2) is Probe
    assert issubclass(Probe, ServerRequest)
    assert not issubclass(_request(1), ServerRequest)
    with pytest.raises(SchemaError):
        CallSet(ServerRequest)


def test_a_call_set_finds_by_numbers_and_iterates_in_order() -> None:
    late = _request(2)
    early = _request(1)
    other = _request(1, Protocol.SECURE)
    calls = CallSet(other, late, early)
    assert list(calls) == [early, late, other]
    assert calls.find(AUTH, 2) is late
    assert calls.find(0x0B, 1) is other
    assert calls.find(0x0B, 2) is None


def test_a_request_without_a_reply_or_outside_the_set_has_none() -> None:
    lonely = _request(1)
    with pytest.raises(SchemaError, match="no reply"):
        CallSet(lonely).reply_to(lonely)
    _reply(lonely)
    with pytest.raises(SchemaError, match="not in"):
        CallSet().reply_to(lonely)


def test_with_calls_replaces_and_adds_without_changing_the_first_set() -> None:
    old = _request(1)
    kept = _request(2)
    old_reply = _reply(old)

    class Newer(old, protocol=AUTH, method=1):  # type: ignore[valid-type, misc]
        extra = U32(evidence="test")

    newer_reply = _reply(Newer)
    added = _request(3)
    first = CallSet(old, kept)
    second = first.with_calls(Newer, added)
    assert list(second) == [Newer, kept, added]
    assert second.reply_to(Newer) is newer_reply
    assert list(first) == [old, kept]
    assert first.reply_to(old) is old_reply
    with pytest.raises(SchemaError):
        first.with_calls(added, _request(3))


def test_every_request_has_a_reply() -> None:
    calls = v1_00.BUILD.calls
    for request in calls:
        assert issubclass(calls.reply_to(request), Reply)


def test_the_archive_name() -> None:
    assert v1_00.BUILD.settings_archive == "gamesettings_C50049_D50041_S6155.cxb"


def test_the_1_0_programs() -> None:
    assert v1_00.BUILD.name == "1.0"
    assert v1_00.BUILD.programs == {
        "EBOOT.elf": "d26ad03546e70e81793ded4887f95bcb",
        "mp_scimitar_fin.elf": "eef169923c5734543d2efafe15a2084b",
    }
    assert isinstance(v1_00.BUILD, GameBuild)
    with pytest.raises(dataclasses.FrozenInstanceError):
        v1_00.BUILD.name = "1.05"  # type: ignore[misc]


def test_what_1_05_has_of_its_own() -> None:
    build = v1_05.BUILD
    assert build.name == "1.05"
    assert build.settings_archive == "gamesettings_C60257_D50041_S6155.cxb"
    assert build.programs == {
        "scimitar_final.elf": "d50b91e46a241354e9ed77a8dc5680be",
        "mp_scimitar_fin.elf": "45da115c8b9f8b2a88123a15f1577143",
    }
    assert set(build.calls) - set(v1_00.BUILD.calls) == {SendInformation}
    assert set(v1_00.BUILD.calls) < set(build.calls)
