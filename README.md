# acb-server

A custom server for **Assassin's Creed Brotherhood** multiplayer, targeting the **PS3** build
(`BLUS30537`) running under RPCS3.

The game's backend is Ubisoft's **Quazal Rendez-Vous / NetZ** middleware
(`Copyright (c) 1998-2009 Quazal Technologies Inc, 2009-2010 Ubisoft Entertainment`), which has been
offline for years. This project rebuilds the infrastructure side of it: bootstrap configuration,
authentication, lobby services, matchmaking and the peer handoff. Actual gameplay traffic is
peer-to-peer UDP between clients and is not proxied.

## Status

Early. See `docs/` for the protocol catalog and `ksy/` for the Kaitai Struct definitions.

## Layout

```
cmd/acbserver      server entrypoint
cmd/ddlparse       extracts Quazal DDL parse trees from the game binaries
cmd/gearbig        reads, writes and verifies GEAR BigFile archives
cmd/ksygen         generates the .ksy catalog and Wireshark dissector from DDL output
internal/prudp     PRUDP transport codec
internal/rmc       RMC remote-method-call layer and protocol dispatch
internal/qtypes    Quazal primitive (de)serialisation
internal/auth      Kerberos tickets, Sony NP and Ubisoft authentication
internal/obs       logging: levels, output formats, per-run files
internal/scimitar  the block container and its LZSS codec
internal/gearbig   the GEAR BigFile archive format
internal/zlibexact  zlib, transpiled to Go, for byte-identical archives
internal/settings  builds the settings archive from XML at startup
internal/schema    the client's reflection table, for validating settings
internal/services  one file per cluster of RMC protocols
internal/web       the shared HTTP listener
internal/onlineconfig  the bootstrap the client contacts first
internal/uplay     the REST API the Uplay browser overlay talks to
protos/            Kaitai Struct (.ksy) protocol catalog
docs/              protocol notes and extracted DDL definitions
ref/               reference material (the PC community server, for comparison)
```

## How the client reaches this server

The game bootstraps over plain HTTP:

```
GET http://onlineconfigservice.ubi.com/OnlineConfigService.svc/GetOnlineConfig
      ?onlineConfigID=<id>&target=client&psnTicket=<ticket>
```

The JSON response supplies `SandboxUrlPS3` / `TrackingSandboxURLPS3` as Quazal station URLs
(`prudp:/address=...;port=...`), which is how the client discovers every other service. Redirecting
that single hostname is therefore enough — no binary patching is required.

Under RPCS3 this is done with **Settings → Network → IP swap list**:

```
onlineconfigservice.ubi.com=<server ip>
```

with `Internet enabled` set to `Connected`.

## Services

| Protocol | Port  | Purpose                                      |
|----------|-------|----------------------------------------------|
| TCP/HTTP | 80    | online config bootstrap, and the Uplay REST API |
| UDP      | 21030 | authentication (PRUDP)                       |
| UDP      | 21031 | secure / Rendez-Vous services (PRUDP)        |

Both HTTP surfaces share one listener because the Uplay URLs the client is given carry no port of
their own. See [docs/uplay.md](docs/uplay.md).

## Building

Requires Go 1.26 or newer.

```
go build ./...
```

## Reference material

`ref/acb-rdv` is a third-party community server for the **PC** build of the game, kept here for
protocol comparison. It is not used at runtime and is not part of the build.

## Licence

MIT, see `LICENSE`.

All code here is original, with one exception noted below. Other Quazal server implementations were
consulted for protocol behaviour but none was copied, which is what leaves the licence unencumbered —
several of them are AGPL-3.0 or GPL-2.0 and vendoring one would have imposed those terms on this
server.

The exception is `internal/zlibexact`: the zlib compression library, mechanically transpiled to Go
and redistributed under [zlib's own licence](internal/zlibexact/LICENSE), which is permissive and
compatible with this one. It is there because the game's archives were produced by C zlib and Go's
`compress/flate` reproduces its output at no level, so repacking one without it yields a valid but
visibly different file.
