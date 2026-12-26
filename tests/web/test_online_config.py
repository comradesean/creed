"""The bootstrap reply over real HTTP, on loopback, and what the log says of it."""

import logging
from collections.abc import Iterator

import pytest
from http_client import ask
from server_log import caught

from acb.web import HttpListener, online_config, online_config_route

PATH = "/OnlineConfigService.svc/GetOnlineConfig"
MULTIPLAYER = "1ebebc7e4d514f60a3f15f90029adf1e"
SINGLE_PLAYER = "d2f9d73de80e4e10971ff979e9d25649"
TICKET = "aW52ZW50ZWQgdGlja2V0"

#: The names, order and values of `entries("")` in the Go server's service.go of onlineconfig.
BODY = (
    b'[{"Name":"SandboxUrlPS3","Values":["prudp:/address=192.0.2.10;port=21030"]},'
    b'{"Name":"TrackingSandboxURLPS3","Values":["prudp:/address=192.0.2.10;port=21030"]},'
    b'{"Name":"SandboxUrl","Values":["prudp:/address=192.0.2.10;port=21030"]},'
    b'{"Name":"SandboxUrlWS","Values":["192.0.2.10:21030"]},'
    b'{"Name":"uplay_WebServiceBaseUrl","Values":["http://192.0.2.10/UplayServices/UplayFacade/'
    b'ProfileServicesFacadeRESTXML.svc/REST/"]},'
    b'{"Name":"uplay_PackageBaseUrl","Values":["http://192.0.2.10/u/Uplay/Packages/1.0.1/"]},'
    b'{"Name":"uplay_DynContentBaseUrl","Values":["http://192.0.2.10/u/Uplay/"]},'
    b'{"Name":"uplay_DynContentSecureBaseUrl","Values":["http://192.0.2.10/"]},'
    b'{"Name":"uplay_DownloadServiceUrl","Values":["http://192.0.2.10/UplayServices/UplayFacade/'
    b'DownloadServicesRESTXML.svc/REST/XML/?url="]},'
    b'{"Name":"uplay_LinkappBaseUrl","Values":["http://192.0.2.10/u/Uplay/Packages/linkapp/1.1/"]}]'
)


@pytest.fixture
def server(caplog: pytest.LogCaptureFixture) -> Iterator[HttpListener]:
    caplog.set_level(logging.DEBUG)
    route = online_config_route(online_config("192.0.2.10", 21030))
    server = HttpListener("127.0.0.1", 0, {PATH: route})
    server.start()
    yield server
    server.stop()


@pytest.mark.parametrize(
    "query", ["", f"?onlineConfigID={MULTIPLAYER}&target=client&psnTicket={TICKET}"]
)
def test_the_reply_is_the_same_with_and_without_a_ticket(server: HttpListener, query: str) -> None:
    assert ask(server, PATH + query) == (200, "application/json; charset=utf-8", BODY)


def test_a_target_with_the_host_in_it(server: HttpListener) -> None:
    assert ask(server, f"http://onlineconfigservice.ubi.com{PATH}?target=client")[2] == BODY


@pytest.mark.parametrize("path", ["/", "/OnlineConfigService.svc", PATH + "/x"])
def test_other_paths_are_not_found(server: HttpListener, path: str) -> None:
    status, _, body = ask(server, path)
    assert (status, body) == (404, b"")


def test_only_get_is_answered(server: HttpListener) -> None:
    assert ask(server, PATH, "POST", b"x")[0] == 405


@pytest.mark.parametrize(
    ("identifier", "program"),
    [
        (SINGLE_PLAYER, "single-player program"),
        (MULTIPLAYER, "multiplayer program"),
        (MULTIPLAYER.upper(), "multiplayer program"),
        ("0123456789", "unknown program"),
    ],
)
def test_the_log_names_the_program_and_nothing_else_of_the_query(
    server: HttpListener,
    caplog: pytest.LogCaptureFixture,
    capfd: pytest.CaptureFixture[str],
    identifier: str,
    program: str,
) -> None:
    ask(server, f"{PATH}?onlineConfigID={identifier}&psnTicket={TICKET}")
    [event] = caught(caplog)
    assert event.name == "web.request"
    assert dict(event.fields) == {
        "method": "GET",
        "path": PATH,
        "status": 200,
        "token_label": "-",
        "note": program,
    }
    assert str(event) == f"GET {PATH}: 200, {program}"
    assert event.who
    assert event.who.address.startswith("127.0.0.1:")
    assert identifier not in caplog.text
    assert TICKET not in caplog.text
    assert capfd.readouterr() == ("", "")
