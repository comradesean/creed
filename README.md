# acb-server

A custom server for the multiplayer of **Assassin's Creed Brotherhood**, targeting the **PS3** release
(`BLUS30537`), versions 1.0 and 1.05, running under RPCS3.

The game's backend is Ubisoft's **Quazal Rendez-Vous / NetZ** middleware
(`Copyright (c) 1998-2009 Quazal Technologies Inc, 2009-2010 Ubisoft Entertainment`), which has been
offline for years. This project rebuilds the infrastructure side of it: bootstrap configuration,
authentication, lobby services, matchmaking, the peer handoff, player accounts and the Uplay overlay.
Actual gameplay traffic is peer-to-peer UDP between clients and is not proxied.

It is one program in Python, in `src/acb`, without dependencies. It replaces a server in Go, which this
project began with and which is still in the repository until the owner has moved to the new one.
[The comparison](research/notes/go-parity.md) says what works better, what works differently and what is
missing. The protocol notes in [`docs/`](docs/README.md) were won with the Go server and hold for both.

## The versions of the game

**1.0**, the disc, and **1.05**, with the title update, can be used at the same time, without any setting. The server
knows each by the settings that it asks for.

- **Shared:** accounts, level, progress and the leaderboards. A player can change between the two.
- **Apart:** lobbies. The server shows a player only those of the same version, so there is no match between 1.0 and 1.05.
- **Only in 1.05:** more modes, and the weekly [templar grades](docs/templar-grades.md), which the server makes. Some of
  their rules are our own, as nobody knows the original ones.

**The real 1.05 has not been tried with this server yet**, only simulated players of it. [Live
test 5](research/notes/live-test-5.md) is the guide for that. The versions in between, such as 1.01, and those for the PC and
the Xbox 360 are not supported in multiplayer.

## What was shown


| What | Shown by |
|---|---|
| The game signs in and reaches the multiplayer menu | The real game, 1.0 in RPCS3: [live test 1](research/notes/live-test-1.md) passed |
| The Uplay overlay opens and shows its menu | The real game, on 2026-12-25. Its text is clean only with [two settings of RPCS3](#the-uplay-overlay-in-rpcs3) |
| Two players share a match | Simulated players and recorded calls. [Live test 2](research/notes/live-test-2.md) was not run |
| Progress and boards are kept over a restart | The real game, 1.0, on 2026-12-26: [live test 3](research/notes/live-test-3.md), parts 1 to 3 |
| The overlay sells a reward, changes the profile and makes an account | The real game, 1.0, on 2026-12-26: [live test 4](research/notes/live-test-4.md). Signing in to an account that is there was not tried |
| Version 1.05, beside 1.0, and its templar grades | Simulated players. [Live test 5](research/notes/live-test-5.md) was not run |
| It runs on Linux or in Docker | Nothing: [not tried yet](TODO/linux-and-docker/README.md) |

**With the Go server** the real game did more: register an account, sign in, host, play, leave, the
boards, the overlay's store, and a complete two-player match in RPCS3. Joining a friend's private match
did not work there: it is gated by client-side contact state that no reply from a server writes.
[`docs/README.md`](docs/README.md#status) has the detail.

## Start it

On Windows, with Python 3.12 or newer. In a PowerShell window in this folder:

```powershell
py -m venv .venv
.venv\Scripts\python -m pip install -e .
Copy-Item acb.example.toml acb.toml
.venv\Scripts\python -m acb check
.venv\Scripts\python -m acb serve
```

The third command would replace an `acb.toml` that you have already. As it is, only a game on this same PC
can connect: for others, put the address of this PC into `acb.toml` before the check. `serve` runs until
Ctrl-C.

**[Running the server](docs/running.md) is the guide**, one step at a time: the settings, the ports, start and
stop, a backup, an update. It also says what to do if `check` reports an error. If your players come from
the Go server, read [Moving from the Go server](docs/players-and-accounts.md#moving-from-the-go-server)
before the first start.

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

| Protocol | Port | Purpose |
|---|---|---|
| TCP/HTTP | 80 | online config bootstrap, and the Uplay overlay's calls and files |
| UDP | 21030 | authentication (PRUDP) |
| UDP | 21031 | secure / Rendez-Vous services (PRUDP) |

The two HTTP surfaces share one listener because the Uplay URLs the client is given carry no port of
their own. See [docs/uplay.md](docs/uplay.md).

### The Uplay overlay in RPCS3

With RPCS3 0.0.44-20783 and OpenGL most letters in the overlay are noise. In the **custom configuration of
this game**, turn on both, then start the game anew:

- GPU tab: **Write Color Buffers**
- Debug tab: **Force CPU Blit Emulation**

One of them alone is not enough. RPCS3 warns that the second can cost much speed, so do not turn them on for
other games. It is not a fault of the overlay's files. [What is known, and what is only
suspected](TODO/rpcs3-garbled-text/README.md).

The overlay's files are Ubisoft's, and most are not in git. [`docs/uplay-package.md`](docs/uplay-package.md) tells how
to make them. The game runs without them.

## Commands

```
.venv\Scripts\python -m acb check      # says what would stop the server from starting
.venv\Scripts\python -m acb serve      # runs the server until Ctrl-C
.venv\Scripts\python -m acb status     # says whether the server runs, how many are on and what went wrong; also --follow
.venv\Scripts\python -m acb logs       # shows the log of the newest run; --follow goes on with new events
.venv\Scripts\python -m acb simulate   # takes a simulated player to the menu, losing 20 % of datagrams
.venv\Scripts\python -m acb simulate --players 2   # two simulated players share a match, a third looks on
.venv\Scripts\python -m acb simulate --game both   # players of 1.0 and 1.05 on one server; --game 1.05 for 1.05 alone
.venv\Scripts\python -m acb simulate --overlay   # a simulated Uplay overlay buys a reward, and the game is told
.venv\Scripts\python -m acb accounts list   # shows the players and their Ubisoft accounts
.venv\Scripts\python -m acb grant privilege --list   # shows the extras that a player can be given
.venv\Scripts\python -m acb overlay build   # makes the files that the Uplay overlay downloads
.venv\Scripts\python -m acb docs   # writes the reference of all calls anew from the classes
```

These need a file of yours. Put its name in the place of the word in capitals:

```
.venv\Scripts\python -m acb decode RECORDING   # lists the calls in a recording of the traffic
.venv\Scripts\python -m acb psn-key RECORDING RECORDING   # finds the key that checks the tickets of real PS3s
.venv\Scripts\python -m acb overlay list FILE   # shows what is in the overlay's package, Main.pkz.cpf; also extract and verify
.venv\Scripts\python -m acb import-go FILE   # makes the database from the Go server's, runtime\data\acbserver.sqlite
```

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
three players sign in, about once in 550, both measured with version 1.0. On a server given by `--server`,
nobody else with the same version may have a public match of mode 4 meanwhile, or of any mode if
`cross_mode_matchmaking` is on.

## The Python package

It has no runtime dependencies. For work on it, `dev` brings the test tools and `research` the
disassembler:

```
.venv\Scripts\python -m pip install -e ".[dev,research]"
.venv\Scripts\python -m pytest -n auto --dist worksteal
.venv\Scripts\python -m acb --help
```

The tests take one to two minutes, and about 10 without `-n auto`. Those that replay recorded traffic read it
from `ref/captures` and `runtime/logs`, or from the folders that `ACB_CAPTURES` and `ACB_LOGS` name, and are
skipped without it.
Captures and logs hold names, tickets and passwords: keep them private.

[`CONVENTIONS.md`](CONVENTIONS.md) has the rules for the code,
[`docs/adding-a-handler.md`](docs/adding-a-handler.md) tells how to add a call, and
[`docs/protocol/reference.md`](docs/protocol/reference.md) has every call and its fields.

## Layout

```
src/acb/wire           the primitive types of the game's messages
src/acb/rmc            the call layer: envelopes, protocol numbers, the base classes of a call
src/acb/messages       every call of the game as a class, one module for each protocol
src/acb/builds         what differs between the versions of the game
src/acb/prudp          the PRUDP transport over UDP
src/acb/services       the handlers that answer the calls
src/acb/game           who is online, sessions, matchmaking, invitations
src/acb/storage        the database: players, accounts, statistics, rewards
src/acb/web            the HTTP listener: bootstrap, the overlay's calls and files
src/acb/overlay        makes the files that the Uplay overlay downloads
src/acb/formats        file formats: settings archive, GEAR BigFile, zlib, PSN tickets
src/acb/log            the event log and its viewer
src/acb/capture        reads and writes recordings of the traffic
src/acb/sim            the simulated players and the simulated overlay
src/acb/commands       the commands of `python -m acb`, each a class
tests/                 its tests

docs/                  guides, protocol notes, the generated reference and extracted DDL definitions
research/              notes, the list of the calls the game can make, and the tools that found them
patches/               RPCS3 patches applied in memory at boot (see patches/README.md)
runtime/assets/        what the server sends: settings, news, privacy text, the overlay's catalog
ref/                   reference material (the PC community server, for comparison)
TODO/                  what was put off, each with its reason

acb.toml               your settings; acb.example.toml describes them
data/                  the database, and the overlay's files; private
runs/                  a folder with the log for each start; private

tools/                 make_fixtures.py (anonymous test messages, from private captures),
                       cxb_toolkit.py (an independent settings-archive round trip),
                       ppuhash.py (the PPU executable hash RPCS3 files a patch under, so a patch
                       can be aimed at a build without booting it),
                       feu/ (the .feu/SWF decompiler and the scripts that first made the edits of
                       the Uplay overlay's page),
                       grant.py (gives rewards in the Go server's database only)
```

The Go server's own files are not listed. Once they are removed, they are in the tag `go-final`.

## Reference material

`ref/acb-rdv` is a third-party community server for the **PC** build of the game, kept here for
protocol comparison. It is not used at runtime and is not part of the build.

## Licence

MIT, see [`LICENSE`](LICENSE).

All code here is original, with one exception noted below. Other Quazal server implementations were
consulted for protocol behaviour but none was copied, which is what leaves the licence unencumbered —
several of them are AGPL-3.0 or GPL-2.0 and vendoring one would have imposed those terms on this
server.

The exception is [`src/acb/formats/deflate.py`](src/acb/formats/deflate.py): a port to Python of the
deflate algorithm of the zlib compression library, under [zlib's own
licence](src/acb/formats/deflate.LICENSE), which is permissive and compatible with this one. It is there
because the game's archives were produced by C zlib, and another implementation gives a valid but visibly
different file. Python's own `zlib` module may be such another one.
