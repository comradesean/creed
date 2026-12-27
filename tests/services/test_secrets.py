"""Of a call that carries a password, a key, a ticket or a code, only the size is logged.

The calls are found by what their fields are called and hold, so a class that is added later is
tested too, or fails here until somebody has decided about it.
"""

import logging
import pkgutil
import re
from collections.abc import Iterator
from importlib import import_module
from pathlib import Path
from typing import Any

import pytest
from server_log import caught

from acb import messages
from acb.log import Levels, LogSettings, start_logging, stop_logging
from acb.messages.common import SessionKey
from acb.messages.ubi_account import LinkAccount
from acb.rmc import Reply, Request, RequestEnvelope
from acb.services import Caller, Dispatcher, Service, Session, StorageFailures, handles
from acb.wire import AnyData, Buffer, Bytes, Field, List, Map, Nested, QBuffer, Record

#: A field with one of these in its name is taken for a secret.
WORDS = re.compile(
    r"(^|[._])(auth|codes?|credentials?|keys?|login|passphrase|passwd|password|pin|private|pwd"
    r"|secret|signature|tickets?|tokens?)($|[._])"
)
#: So is one that holds bytes of which the class does not say what they are.
OPAQUE = (AnyData, Buffer, Bytes, QBuffer)

#: The fields that this finds and that are no secret, and why.
HARMLESS = {
    "AddParticipants.private_participants": "principals in private slots",
    "GetPrivileges.locale_code": "a language",
    "GetTOS.country_code": "a country",
    "SetLocaleCode.locale_code": "a language",
    "SetActionCompleted.action_code": "the number of an action, 1 to 4",
    "SetActionsCompleted.action_codes": "the numbers of actions, 1 to 4",
    "ActivateKey.locale_code": "a language",
    "ActivateKeyWithExpectedPrivileges.locale_code": "a language",
    "CreateAccount.account.country_code": "a country",
    "InsertItem.contents": "a file for the store",
    "LookupPrincipalIds.npids": "online IDs",
    "SendConnectionInformation.information": "unknown, nothing hints at a secret",
    "ValidateConnectionWithInformation.information": "unknown, nothing hints at a secret",
    "UpdateNewHostWithInformation.information": "unknown, nothing hints at a secret",
}


def requests() -> list[type[Request]]:
    """Every request class in `acb.messages`, in a `CALLS` or not."""
    found: dict[type[Request], None] = {}
    for info in pkgutil.iter_modules(messages.__path__):
        module = import_module(f"{messages.__name__}.{info.name}")
        for value in vars(module).values():
            if isinstance(value, type) and issubclass(value, Request) and "method" in vars(value):
                found[value] = None
    return list(found)


def leaves(record: type[Record], path: str) -> Iterator[tuple[str, Field[Any]]]:
    """The fields that hold no record, with their paths."""
    for field in record.fields():
        yield from _leaves(field, f"{path}.{field.name}")


def _leaves(field: Field[Any], path: str) -> Iterator[tuple[str, Field[Any]]]:
    if isinstance(field, Nested):
        if field.record is not SessionKey:  # the number of a session, which others are told
            yield from leaves(field.record, path)
    elif isinstance(field, List):
        yield from _leaves(field.item, path)
    elif isinstance(field, Map):
        yield from _leaves(field.key, path)
        yield from _leaves(field.value, path)
    else:
        yield path, field


def suspects(request: type[Request]) -> set[str]:
    return {
        path
        for path, field in leaves(request, request.__name__)
        if isinstance(field, OPAQUE) or WORDS.search(path.partition(".")[2])
    }


SECRET = [request for request in requests() if suspects(request) - HARMLESS.keys()]


def test_the_known_secrets_are_found() -> None:
    names = {f"{request.protocol:#04x} {request.__name__}" for request in SECRET}
    assert names >= {
        "0x0a LoginEx",
        "0x0b RegisterEx",
        "0x19 ChangePassword",
        "0x1d LinkAccount",
        "0x23 ActivateKey",
    }


def test_every_harmless_field_exists() -> None:
    found = set().union(*(suspects(request) for request in requests()))
    assert not sorted(HARMLESS.keys() - found)


@pytest.mark.parametrize("kind", SECRET, ids=lambda kind: f"{kind.protocol:#04x}-{kind.__name__}")
def test_only_the_size_of_a_secret_is_logged(
    caplog: pytest.LogCaptureFixture, kind: type[Request]
) -> None:
    caplog.set_level(logging.DEBUG, "acb")
    body = kind().encode() + b"hunter2"
    call = RequestEnvelope(kind.protocol, 1, kind.method, body)
    Dispatcher([], StorageFailures()).answer(call.encode(), Caller(("192.0.2.7", 3074), Session()))
    [event] = caught(caplog)
    assert event.fields["size"] == len(body)
    assert f"{len(body)} bytes" in str(event)
    # The repr has every field, and the trace too.
    assert body.hex() not in caplog.text + repr(event)
    assert b"hunter2".hex() not in caplog.text + repr(event)


def test_no_secret_is_in_either_output(tmp_path: Path, capfd: pytest.CaptureFixture[str]) -> None:
    """With everything turned on, and also when the handler fails and quotes the call."""

    class Failing(Service):
        @handles(LinkAccount)
        def link(self, request: LinkAccount, caller: Caller) -> Reply:
            raise RuntimeError(f"cannot link {request!r} with {request.password}")

    everything = Levels(logging.DEBUG)
    start_logging(tmp_path, LogSettings(console=everything, file=everything))
    try:
        caller = Caller(("192.0.2.7", 3074), Session())
        for dispatcher in (
            Dispatcher([], StorageFailures()),
            Dispatcher([Failing()], StorageFailures()),
        ):
            for kind in SECRET:
                body = kind().encode() + b"hunter2"
                call = RequestEnvelope(kind.protocol, 1, kind.method, body)
                dispatcher.answer(call.encode(), caller)
            body = LinkAccount(login="testplayer1", password="hunter2").encode()
            call = RequestEnvelope(LinkAccount.protocol, 1, LinkAccount.method, body)
            dispatcher.answer(call.encode(), caller)
    finally:
        stop_logging()
    file = (tmp_path / "events.jsonl").read_text(encoding="ascii")
    console = capfd.readouterr().err
    expected = 2 * (len(SECRET) + 1)
    assert len(file.splitlines()) == len(console.splitlines()) == expected
    assert file.count('"call.unhandled"') == 2  # the call with and without what is left over
    for secret in ("hunter2", b"hunter2".hex()):
        assert secret not in file
        assert secret not in console
