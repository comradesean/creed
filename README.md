# acb-server

A custom server for **Assassin's Creed Brotherhood** multiplayer, targeting the **PS3** build
(`BLUS30537`) running under RPCS3.

The game's backend is Ubisoft's **Quazal Rendez-Vous / NetZ** middleware
(`Copyright (c) 1998-2009 Quazal Technologies Inc, 2009-2010 Ubisoft Entertainment`), which has been
offline for years. This project rebuilds the infrastructure side of it: bootstrap configuration,
authentication, lobby services, matchmaking and the peer handoff. Actual gameplay traffic is
peer-to-peer UDP between clients and is not proxied.

It is two processes. **`cmd/acbserver`** is the PRUDP/RMC multiplayer backend -- everything the game
itself calls. **`cmd/uplayserver`** is the Uplay browser overlay's HTTP surface -- the bootstrap and
the Uplay REST/content facade. Uplay was Ubisoft's cross-title platform, not something specific to
this game, so it runs separately; the two share nothing in memory, only the player database (see
`internal/store`) and an agreement on the game server's advertise address and auth port, which
`uplayserver` needs in order to hand out `acbserver`'s station URL in its bootstrap replies.

A **rewrite in Python** is under way in `src/acb`; see [The Python server](#the-python-server). It is
not finished: **the Go server is still the one to play on**.

## The Python server

Not finished. It aims to take version 1.0 from its first request to the multiplayer menu and into a
match. The real game has reached the menu ([live test 1](research/notes/live-test-1.md)). A match has
only been shared by simulated players so far; [live test 2](research/notes/live-test-2.md) is the guide
for two consoles. Players, their Ubisoft accounts and what they earn are kept in `data/acb.sqlite`, which
is private. That they are still there after a restart was shown with simulated players only, and [live
test 3](research/notes/live-test-3.md) is the guide for the real game. The Uplay overlay
opens and shows its menu. In the real one nothing has been bought and no profile edited so far; [live
test 4](research/notes/live-test-4.md) is the guide for that.
Settings go in `acb.toml`, described in `acb.example.toml`. After installing the package
([below](#the-python-package)), from the repository folder:

```
.venv\Scripts\python -m acb check      # says what would stop the server from starting
.venv\Scripts\python -m acb serve      # runs the server until Ctrl-C
.venv\Scripts\python -m acb simulate   # takes a simulated player to the menu, losing 20 % of datagrams
.venv\Scripts\python -m acb simulate --players 2   # two simulated players share a match, a third looks on
.venv\Scripts\python -m acb simulate --overlay   # a simulated Uplay overlay buys a reward, and the game is told
.venv\Scripts\python -m acb logs       # shows the log of the newest run; --follow goes on with new events
.venv\Scripts\python -m acb status     # says whether the server runs, how many are on and what went wrong; also --follow
.venv\Scripts\python -m acb psn-key RECORDING   # finds the key that checks the tickets of real PS3s
.venv\Scripts\python -m acb accounts list   # shows the players and their Ubisoft accounts
.venv\Scripts\python -m acb grant privilege --list   # shows the extras that a player can be given
.venv\Scripts\python -m acb overlay build   # makes the files that the Uplay overlay downloads
.venv\Scripts\python -m acb overlay list FILE   # shows what is in the Uplay overlay's package; also extract and verify
.venv\Scripts\python -m acb import-go runtime\data\acbserver.sqlite   # makes the database from the Go server's
```

**Running it.** [Running the server](docs/running.md) is the guide for its owner on Windows, one step at a time: the
settings, the ports, start and stop, a backup, an update. On Linux and in Docker it was [not tried
yet](TODO/linux-and-docker/README.md).

**Players and accounts.** `accounts` also sets a new password and lets a player with a changed online ID in, and
`grant` gives extras, Uplay units and rewards. Both work while the server runs. `import-go` moves everybody over from
the Go server.
[Players and accounts](docs/players-and-accounts.md) is the guide.

**The log.** The server says what it does in named events, in its window and in a file.

- **Levels:** `DEBUG`, `INFO`, `WARNING`, `ERROR` and `OFF`, set for the window and for the file, and for
  each area if you like, under `[logging.console]` and `[logging.file]` in `acb.toml`. Both start at
  `INFO`.
- **Looking into it:** `logs` shows the newest run as the window does, also while the server runs. It can
  look for a player, a connection, a session, an event or a level, such as
  `logs --player testplayer1 --level warning`.
- **Files:** `runs/<start>/events.jsonl`, a folder for each start of the server, and `status.json` beside
  it with the live numbers, which `status` shows. Those of the last 30 runs are kept, with up to 100 MB each.
- **Private:** the files hold online IDs and network addresses, so do not share them. Tickets, keys and
  passwords are never in them. The traffic recording beside them, `traffic.acbcap`, does hold those. It
  is only made with `traffic_log = true`.

[The log](docs/logging.md) has every option and every event by name.

At 20 % loss a `simulate` run fails by chance about once in 1,300 runs, and with `--players 2`, where
three players sign in, about once in 550. On a server given by `--server`, nobody else may have a public
match of mode 4 meanwhile, or of any mode if `cross_mode_matchmaking` is on. This repository's Go server
cannot pass `--players 2`, as it sends each introduction twice.

## Status

A full lobby flow works end to end against a real console: register an account, sign in, log in,
host a session, play, leave and log out — with real accounts, the Uplay overlay, the Project Legacy
link, session discovery, invitations, the NAT introduction between peers and host migration all
answered. The frontier is the peer-to-peer join: the server's introduction is confirmed correct and
a complete two-player match has been logged under RPCS3 with the peer-port correction on, while
joining a friend's private match is gated by client-side contact state that no reply from this
server writes. See
[`docs/README.md`](docs/README.md)'s Status section for the detail, `docs/` for the protocol notes,
and [`docs/protocol/reference.md`](docs/protocol/reference.md) for every call and its fields.

## Layout

```
cmd/acbserver          the multiplayer backend: PRUDP transport, RMC services
cmd/uplayserver        the Uplay overlay's HTTP surface: bootstrap, REST facade, content

cmd/tools/capscan      dev tool: analyses a captured PRUDP session: byte order, checksum base, RC4 key
cmd/tools/cxbgen       dev tool: builds game settings archive candidates
cmd/tools/ddlparse     dev tool: extracts Quazal DDL parse trees from the game binaries
cmd/tools/forge        dev tool: lists and extracts entries from Scimitar .forge archives
cmd/tools/gearbig      dev tool: reads, writes and verifies GEAR BigFile archives
cmd/tools/uplayclient  dev tool: feeds a server reply through the real Uplay browser's own decoding steps
cmd/tools/uplayprobe   dev tool: impersonates the Uplay browser overlay against this server
cmd/tools/internal     shared code for the dev tools: prudpclient, the PRUDP client transport they drive

internal/prudp         PRUDP transport codec
internal/rmc           RMC remote-method-call layer and protocol dispatch
internal/qtypes        Quazal primitive (de)serialisation
internal/auth          Kerberos tickets, Sony NP and Ubisoft authentication
internal/obs           logging: levels, output formats, per-run files
internal/scimitar      the block container and its LZSS codec
internal/cxb           reads the game settings archive the client fetches at login
internal/gearbig       the GEAR BigFile archive format
internal/forge         reads the Scimitar .forge archives that hold the game data
internal/zlibexact     zlib, transpiled to Go, for byte-identical archives
internal/settings      builds the settings archive from XML at startup
internal/schema        the client's reflection table, for validating settings
internal/services      one file per cluster of RMC protocols
internal/web           the shared HTTP listener
internal/onlineconfig  the bootstrap the client contacts first
internal/uplay         the REST API the Uplay browser overlay talks to
internal/ddl           DDL parse-tree types and parser, consumed by cmd/tools/ddlparse
internal/dotenv        reads a .env file of KEY=VALUE settings
internal/envflag       resolves a setting from its env var and its command-line flag
internal/gateway       the UDP endpoints the game connects to
internal/npticket      decodes PlayStation Network tickets, and verifies RPCN signatures
internal/store         persists what a player accumulates: who they are, and what they have done
internal/ubiid         formats and parses the identifier a Ubisoft account is known by

docs/                  protocol notes, the generated reference and extracted DDL definitions
patches/               RPCS3 patches applied in memory at boot (see patches/README.md)
ref/                   reference material (the PC community server, for comparison)
runtime/               what the running server reads and writes: assets, logs, the player database

src/acb/               the Python rewrite; the rules for it are in CONVENTIONS.md
tests/                 its tests
research/              notes, the list of the calls the game can make, and the tools that found them

tools/                 make_fixtures.py (anonymous test messages, from private captures), and
                        standalone Python with no Go dependency: cxb_toolkit.py (pure-Python
                        settings-archive round trip, for verifying internal/cxb+internal/scimitar
                        against an independent implementation), grant.py (an operator's tool for
                        granting an existing player a privilege, reward or unit balance directly
                        against the Go server's database), ppuhash.py (computes the PPU executable hash
                        RPCS3 files a patch under, so a patch can be aimed at a build without booting
                        it), feu/ (the .feu/SWF decompiler and patch scripts
                        used to build the Uplay overlay content mirror)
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

| Process       | Protocol | Port  | Purpose                                      |
|---------------|----------|-------|-----------------------------------------------|
| `uplayserver` | TCP/HTTP | 80    | online config bootstrap, and the Uplay REST API |
| `acbserver`   | UDP      | 21030 | authentication (PRUDP)                       |
| `acbserver`   | UDP      | 21031 | secure / Rendez-Vous services (PRUDP)        |

`uplayserver`'s two HTTP surfaces share one listener because the Uplay URLs the client is given carry
no port of their own. See [docs/uplay.md](docs/uplay.md).

## Building

Requires Go 1.26 or newer.

```
go build ./...
```

### The Python package

Requires Python 3.12 or newer. It has no runtime dependencies; `dev` brings the test tools and
`research` the disassembler. On Windows:

```
py -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev,research]"
.venv\Scripts\python -m pytest
.venv\Scripts\python -m acb --help
```

The tests that replay recorded traffic read it from `ref/captures` and `runtime/logs`, or from the
folders that `ACB_CAPTURES` and `ACB_LOGS` name, and are skipped without it. Captures and logs hold
names, tickets and passwords: keep them private.

## Running

Two processes, side by side, sharing one `.env` and one player database:

```
make run-game      # go run ./cmd/acbserver, in one terminal
make run-uplay      # go run ./cmd/uplayserver, in another
```

or `make run` to background both under one command. Build and run the binaries directly with
`make build && ./bin/acbserver` / `./bin/uplayserver`. See `.env.example` for every setting; `-h` on
either binary lists its command-line flags, which take precedence over `.env`.

### Docker

```
cp .env.example .env        # then set ACB_ADVERTISE to this host's LAN IP
make docker-up               # docker compose build && up -d, both services
make docker-logs
make docker-down
```

One image, two containers (`docker-compose.yml`'s `acbserver` and `uplayserver` services), built from
the same `Dockerfile`. Both are unprivileged and `uplayserver` cannot bind port 80 itself, so compose
maps host `80` to its container's `8080`; RPCS3's IP swap list only cares about the advertised
address, not this mapping. `ACB_ADVERTISE` must be set in `.env` — auto-detection would otherwise see
each container's internal bridge address, which RPCS3 on the LAN cannot reach.

`runtime/assets/` (which includes `privacy.txt`), `runtime/logs/`, `runtime/data/` (the shared player
database) and `ref/captures/` are bind mounts, not baked into the image, so an extracted Uplay content
mirror or an existing database carries over with no rebuild — moving the setup to another machine is
copying the repo checkout plus these directories and `.env`.

## Conventions

**Runtime state lives under `runtime/`, and nowhere else.** Settings XML, the Uplay catalog and
content mirror, `privacy.txt`, per-run logs, the player database — everything the running server
reads or writes is one directory, kept apart from source and docs. A new setting that needs a file or
directory of its own belongs there too, not loose at the repo root.

**A binary's local-dev default and its container path are never assumed to coincide.** The two
binaries' flag/env defaults point under `runtime/`, which is correct for a plain local run, but the
Docker image's own filesystem is flat (`/app/assets`, `/app/data`, `/app/logs`). `docker-compose.yml`
spells out every one of those paths explicitly in `command:`/`environment:` rather than relying on the
binary's default matching both layouts — because the day it doesn't, the container fails silently
until someone reads the log. Adding a new path-shaped flag or env var means adding its container
override too, not just its default.

**Reference or verification data too large, third-party, or copyrighted to commit is named by an env
var, not a hardcoded path.** `ACB_SETTINGS` and `ACB_CXB_REFERENCE` both work this way: the variable
names a filesystem path, and whether it's a file or a directory selects the mode (serve a finished
archive directly, versus build one from source documents) — nothing is hardcoded to one committed
fixture, and nothing breaks when the path is unset, it just skips. See
`internal/settings/reference_test.go` for the pattern to copy.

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
