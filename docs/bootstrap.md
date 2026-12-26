# Bootstrap

How the client finds the server, and how to point it at yours.

## The one hostname that matters

Before anything else the client fetches its configuration over **plain HTTP**:

```
GET http://onlineconfigservice.ubi.com/OnlineConfigService.svc/GetOnlineConfig
      ?onlineConfigID=<id>&target=client&psnTicket=<base64>
Host: onlineconfigservice.ubi.com
```

The response carries the address of every other service, so **redirecting this single hostname is
enough**. No binary patching, no hosts file inside the game, nothing else to intercept.

The `psnTicket` parameter carries the player's PlayStation Network ticket. The server does not look at it:
who the player is gets established later, over RMC, where the same kind of ticket can be checked
([Strict mode](authentication.md#strict-mode)).

## The response

A JSON array of name and value-list pairs:

```json
[{"Name":"SandboxUrlPS3","Values":["prudp:/address=192.168.1.50;port=21030"]}, ...]
```

The client's reader is hand-rolled and scans for the literals `"Name":"` and `","Values":[`, so the
encoding must not gain whitespace between those tokens. Emit **plain forward slashes**: the reader is
not guaranteed to unescape `\/`, and a plain slash is correct either way.

### Keys the PS3 build reads

| Key | Value |
|---|---|
| `SandboxUrlPS3` | `prudp:/address=<addr>;port=21030` |
| `TrackingSandboxURLPS3` | the same |
| `uplay_WebServiceBaseUrl` | `http://<addr>/UplayServices/UplayFacade/ProfileServicesFacadeRESTXML.svc/REST/` |
| `uplay_PackageBaseUrl` | `http://<addr>/u/Uplay/Packages/1.0.1/` |
| `uplay_DynContentBaseUrl` | `http://<addr>/u/Uplay/` |
| `uplay_DynContentSecureBaseUrl` | `http://<addr>/` |

The values appear in no binary -- they arrived at runtime in Ubisoft's config response -- but the
**paths are the retail ones**, not this server's invention. Only the host is ours. The retail
service returned:

```
uplay_PackageBaseUrl   http://static8.cdn.ubi.com/u/Uplay/Packages/1.0.1/
uplay_DynContentBaseUrl  http://static8.cdn.ubi.com/u/Uplay/
```

Confirmed by fetching them: that CDN outlived the game services and still serves the overlay's
packages today. A capture of a live response from 2022 records
`Packages/1.0.3-RC-Shop/` for the PC build, whose payload is byte-identical to `1.0.1/`. So swapping
the host for ours and keeping the path is exactly right, and a mirror taken from the original host
drops in without rewriting anything.

The client appends the rest itself: `XML/` and a URI template on the web service base, `Main.pkg` on
the package base.

The PC build reads `SandboxUrl` and `SandboxUrlWS` instead. Serving both sets is harmless: unknown
names are ignored, so one response works for either platform.

The Uplay browser builds each setting name by concatenating a stored `uplay_` prefix with the bare
key, and appends `XML/` to the web service base before resolving its REST templates. Those requests
therefore land on this same listener, under

```
/UplayServices/UplayFacade/ProfileServicesFacadeRESTXML.svc/REST/XML/
```

See [uplay.md](uplay.md) for the templates and their responses.

The reply has four more names: `SandboxUrl` and `SandboxUrlWS` for the PC build, and `uplay_DownloadServiceUrl`
and `uplay_LinkappBaseUrl` (`src/acb/web/online_config.py`). It is the same for everybody, and only `GET` is
answered.

## Station URL syntax

Addresses travel as plain strings:

```
prudp:/address=192.168.1.50;port=21030
prudps:/address=192.168.1.50;port=21031;CID=1;PID=4096;sid=1;stream=3;type=2
```

A scheme, then `:/`, then semicolon-separated `key=value` pairs. `prudps` is the secure variant.
Which keys appear varies, and **unrecognised ones must survive a round trip**, because a peer's URL
is republished to other peers verbatim.

Known keys: `address`, `port`, `stream`, `type`, `sid`, `CID`, `PID`, `RVCID`. Stream 3 is the secure
stream that carries RMC.

## Redirecting under RPCS3

Settings → Network:

| Setting | Value |
|---|---|
| Internet enabled | `Connected` |
| IP swap list | `onlineconfigservice.ubi.com=<server address>` |
| PSN status | `RPCN` or `Simulated` |

The IP swap list intercepts the hostname at the emulator's socket layer, which is why nothing inside
the game needs changing.

The game always asks on port 80. On Windows the server needs no administrator rights for it, and if it cannot
have the port, another program or Windows itself holds it ([Running the server](running.md#before-the-first-start)).

## Title constants

Recovered from the binaries. See [binaries.md](binaries.md) for where.

| Value | Purpose |
|---|---|
| `HgBfd54p` | Quazal access key; seeds the packet checksum |
| `AC_BH_PS3_LT_MULTI_A` | game code |
| `d2f9d73de80e4e10971ff979e9d25649` | online config identifier, single player |
| `1ebebc7e4d514f60a3f15f90029adf1e` | online config identifier, multiplayer |
| `h7fyctiuucf` | service identifier |
| `UP0001-BLUS30537_00` | PlayStation Network title identifier |
| `NPWR01254` | PlayStation Network communication identifier |

The server accepts any configuration identifier, so the ambiguity between them does not matter.
