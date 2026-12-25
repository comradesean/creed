"""The bootstrap: the first request of the game, whose reply says where everything else is.

    GET /OnlineConfigService.svc/GetOnlineConfig?onlineConfigID=<id>&target=client&psnTicket=<...>
    Host: onlineconfigservice.ubi.com

docs/bootstrap.md describes it. The client reads the reply by looking for the literals `"Name":"`
and `","Values":[`, so it has no spaces, and slashes are not escaped.
"""

import json

from acb.web.listener import Response, Route, WebRequest

PATH = "/OnlineConfigService.svc/GetOnlineConfig"

_PROGRAMS = {
    "d2f9d73de80e4e10971ff979e9d25649": "single-player program",
    "1ebebc7e4d514f60a3f15f90029adf1e": "multiplayer program",
}

# As the original service answered. The client is not known to care.
_HEADERS = {
    "Cache-Control": "private",
    "Content-Type": "application/json; charset=utf-8",
    "Server": "Microsoft-IIS/7.5",
    "X-AspNet-Version": "2.0.50727",
    "X-Powered-By": "ASP.NET",
}


def online_config(address: str, login_port: int) -> bytes:
    """The settings for a client that reaches the server at `address`.

    The PS3 reads the names that end in PS3 and the first four with `uplay_`. The others are for
    the PC version, and a client ignores the names it does not know. The paths are those of the
    original service. The overlay adds `XML/` to the first `uplay_` address by itself.
    """
    station = f"prudp:/address={address};port={login_port}"
    base = f"http://{address}"
    facade = f"{base}/UplayServices/UplayFacade"
    settings = {
        "SandboxUrlPS3": station,
        "TrackingSandboxURLPS3": station,
        "SandboxUrl": station,
        "SandboxUrlWS": f"{address}:{login_port}",
        "uplay_WebServiceBaseUrl": f"{facade}/ProfileServicesFacadeRESTXML.svc/REST/",
        "uplay_PackageBaseUrl": f"{base}/u/Uplay/Packages/1.0.1/",
        "uplay_DynContentBaseUrl": f"{base}/u/Uplay/",
        "uplay_DynContentSecureBaseUrl": f"{base}/",
        "uplay_DownloadServiceUrl": f"{facade}/DownloadServicesRESTXML.svc/REST/XML/?url=",
        "uplay_LinkappBaseUrl": f"{base}/u/Uplay/Packages/linkapp/1.1/",
    }
    entries = [{"Name": name, "Values": [value]} for name, value in settings.items()]
    return json.dumps(entries, separators=(",", ":")).encode()


def online_config_route(body: bytes) -> Route:
    """Answers everybody with `body`. The ticket in the request is not looked at."""

    def answer(request: WebRequest) -> Response:
        if request.method != "GET":
            return Response(405, headers={"Allow": "GET"})
        program = _PROGRAMS.get(request.query.get("onlineConfigID", "").lower(), "unknown program")
        return Response(200, body, _HEADERS, note=program)

    return answer
